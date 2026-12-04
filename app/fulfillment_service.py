# app/fulfillment_service.py

from __future__ import annotations

from app.partner_levels import commission_for, maybe_promote

from decimal import Decimal, ROUND_HALF_UP
import os
import uuid
import logging
from typing import Any, Optional

import requests
from sqlalchemy.orm import Session

from models.orders import Order, OrderType, PaymentStatus
from models.licenses import License, LicenseType
from models.partners import Partner
from models.partner_payouts import PartnerPayout
from models.packages import Package

from app.email_service import send_payment_received_email

logger = logging.getLogger(__name__)

# -----------------------------
# AGORA COST (internal)
# -----------------------------
# Listino pubblico Agora RTC, verificato in Console l'11/09/2026 (nessun costo
# reale sostenuto finora: consumo sempre sotto la soglia free 10.000 min/mese).
AGORA_AUDIO_PRICE_PER_1000_MIN = Decimal("0.59")
STANDARD_TOUR_MINUTES = 240  # 4 hours

# PARTNER DISCOUNT (5%)
PARTNER_DISCOUNT_PCT = Decimal("5")


def _get_env(name: str, default: str | None = None) -> str | None:
    v = os.getenv(name, default)
    if v in ("", None):
        return default
    return v


def money2(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def estimate_agora_cost_for_single_license(max_guests: int) -> Decimal:
    participants = max_guests + 1
    total_minutes = Decimal(participants * STANDARD_TOUR_MINUTES)
    cost = (total_minutes / Decimal("1000")) * AGORA_AUDIO_PRICE_PER_1000_MIN
    return money2(cost)


def estimate_agora_cost_for_n_licenses(n: int, max_guests_per_license: int) -> Decimal:
    per_license = estimate_agora_cost_for_single_license(max_guests_per_license)
    return money2(per_license * Decimal(n))


def generate_license_code() -> str:
    raw = uuid.uuid4().hex[:8].upper()
    return f"VG-LIC-{raw}"


def _airlink_create_license(
    *,
    code: str,
    max_listeners: int,
    duration_minutes: int = STANDARD_TOUR_MINUTES,
) -> dict[str, Any]:
    base = _get_env("AIRLINK_BASE_URL")
    secret = _get_env("AIRLINK_ADMIN_SECRET")
    if not base or not secret:
        raise RuntimeError("AIRLINK_BASE_URL / AIRLINK_ADMIN_SECRET mancanti nelle env")

    url = base.rstrip("/") + "/api/admin/licenses"

    payload = {
        "code": code,
        "max_listeners": max_listeners,
        "duration_minutes": duration_minutes,
        "is_active": False,
    }

    headers = {
        "X-Admin-Secret": secret,
        "Content-Type": "application/json",
    }

    r = requests.post(url, json=payload, headers=headers, timeout=20)
    if r.status_code >= 400:
        try:
            detail = r.json()
        except Exception:
            detail = r.text
        raise RuntimeError(f"AirLink error {r.status_code}: {detail}")
    return r.json() if r.content else {}


def _get_active_partner_by_code(db: Session, referral_code: Optional[str]) -> Optional[Partner]:
    if not referral_code:
        return None
    return (
        db.query(Partner)
        .filter(Partner.referral_code == referral_code, Partner.is_active == True)  # noqa
        .first()
    )


def _calc_partner_discount(*, subtotal: Decimal, partner: Optional[Partner], order: Order) -> Decimal:
    """
    - sconto 5% SOLO se partner valido
    - NON applicabile ai pacchetti SCHOOL (coerente con descrizione pacchetto)
    """
    if not partner:
        return Decimal("0.00")
    if order.order_type == OrderType.PACKAGE_SCHOOL:
        return Decimal("0.00")
    return money2((subtotal * PARTNER_DISCOUNT_PCT) / Decimal("100"))


def _product_label_for_email(order: Order, package: Optional[Package]) -> str:
    if order.order_type == OrderType.SINGLE:
        mg = int(package.max_guests) if package else 0
        return f"SINGLE_{mg}"
    # "NxG" = N licenze da G ospiti: serve all'email per distinguere il
    # Tour Operator (10x25) dai "5 Tour" (5x25/5x35/5x50), stesso package_type TO.
    if order.order_type == OrderType.PACKAGE_TO:
        nl = int(package.num_licenses) if package else int(order.quantity or 0)
        mg = int(package.max_guests) if package else 25
        return f"PACKAGE_TO_{nl}x{mg}"
    if order.order_type == OrderType.PACKAGE_SCHOOL:
        nl = int(package.num_licenses) if package else int(order.quantity or 0)
        mg = int(package.max_guests) if package else 100
        return f"PACKAGE_SCHOOL_{nl}x{mg}"
    return str(order.order_type.value)


def _load_package(db: Session, order: Order) -> Package:
    if not order.package_id:
        raise RuntimeError("Order missing package_id.")
    pkg = db.query(Package).filter(Package.id == int(order.package_id)).first()
    if not pkg:
        raise RuntimeError(f"Package not found for package_id={order.package_id}")
    if hasattr(pkg, "is_active") and pkg.is_active is False:
        raise RuntimeError("Package is not active.")
    return pkg


def _send_payment_email_safe(
    *,
    order: Order,
    product: Optional[str],
    license_code: Optional[str],
    license_codes: Optional[list[str]],
) -> None:
    """
    Wrapper con log espliciti (così su Railway vedi chiaramente cosa succede).
    ✅ Ora supporta invio multi-licenza.
    """
    try:
        logger.info(
            "EMAIL: send_payment_received_email START order_id=%s to=%s product=%s first_code=%s codes_count=%s",
            order.id,
            order.buyer_email,
            product,
            license_code,
            (len(license_codes) if license_codes else 0),
        )
        send_payment_received_email(
            to_email=order.buyer_email,
            order_id=order.id,
            product=product,
            license_code=license_code,      # retro-compatibilità
            license_codes=license_codes,    # ✅ multi
            language=getattr(order, "language", None),  # lingua del sito all'acquisto
        )
        logger.info("EMAIL: OK order_id=%s to=%s", order.id, order.buyer_email)
    except Exception as e:
        logger.exception("EMAIL: FAIL order_id=%s to=%s err=%s", order.id, order.buyer_email, e)


def fulfill_paid_order(
    *,
    db: Session,
    order: Order,
    stripe_session: Optional[dict[str, Any]] = None,
    license_notes: Optional[str] = None,
    issued_to_email: Optional[str] = None,
) -> dict[str, Any]:
    """
    Fulfillment idempotente:
    - se esistono già licenze per order_id -> non rigenerare (webhook può arrivare più volte)
    - crea licenza/e su AirLink
    - salva license/e su DB Site
    - invia email Payment confirmed (✅ ora con lista codici completa)
    """
    if order.payment_status != PaymentStatus.PAID:
        raise RuntimeError("Order is not PAID. Refusing fulfillment.")

    # idempotenza
    existing = (
        db.query(License)
        .filter(License.order_id == order.id)
        .order_by(License.id.asc())
        .all()
    )
    if existing:
        all_codes = [x.code for x in existing]
        first_code = all_codes[0] if all_codes else None

        pkg = None
        try:
            pkg = _load_package(db, order)
        except Exception:
            pkg = None

        _send_payment_email_safe(
            order=order,
            product=_product_label_for_email(order, pkg) if pkg else None,
            license_code=first_code,
            license_codes=all_codes,  # ✅ invia tutti i codici anche in retry
        )
        return {"ok": True, "status": "already_fulfilled", "licenses": all_codes}

    partner = _get_active_partner_by_code(db, order.referral_code)
    # Acquisto con il proprio codice (stessa email del partner): niente sconto
    # né commissione (programma partner 2026-12).
    if partner and (partner.email or "").strip().lower() == (order.buyer_email or "").strip().lower():
        partner = None

    # usa la tabella packages (FK)
    pkg = _load_package(db, order)

    # mapping license_type
    if order.order_type == OrderType.SINGLE:
        license_type = LicenseType.SINGLE
    elif order.order_type == OrderType.PACKAGE_TO:
        license_type = LicenseType.TO
    elif order.order_type == OrderType.PACKAGE_SCHOOL:
        license_type = LicenseType.SCHOOL
    else:
        raise RuntimeError(f"Unsupported order_type: {order.order_type}")

    max_guests = int(pkg.max_guests or 0)
    num_licenses_per_unit = int(pkg.num_licenses or 1)
    units = int(order.quantity or 1)

    total_licenses_to_create = units * num_licenses_per_unit

    # prezzi + costi
    subtotal = money2(Decimal(str(pkg.price)) * Decimal(units))
    discount = _calc_partner_discount(subtotal=subtotal, partner=partner, order=order)
    total = money2(subtotal - discount)

    est_cost = estimate_agora_cost_for_n_licenses(total_licenses_to_create, max_guests)

    # aggiorna breakdown ordine
    order.subtotal_amount = subtotal
    order.discount_amount = discount
    order.total_amount = total
    order.estimated_agora_cost = est_cost
    if partner and order.order_type != OrderType.PACKAGE_SCHOOL:
        order.partner_id = partner.id

    # crea licenze
    created_codes: list[str] = []
    for _ in range(total_licenses_to_create):
        code = generate_license_code()

        _airlink_create_license(
            code=code,
            max_listeners=max_guests,
            duration_minutes=STANDARD_TOUR_MINUTES,
        )

        lic = License(
            code=code,
            license_type=license_type,
            max_guests=max_guests,
            order_id=order.id,
            # Acquisti in app (RevenueCat): traccia della transazione dello
            # store e email dell'account, per "Le mie licenze".
            notes=license_notes,
            issued_to_email=issued_to_email,
        )
        db.add(lic)
        created_codes.append(code)

    # partner (non per SCHOOL): livello automatico + commissione sul prezzo
    # senza IVA (programma partner 2026-12, vedi app/partner_levels.py)
    if partner and order.order_type != OrderType.PACKAGE_SCHOOL:
        try:
            db.flush()  # le licenze di questo ordine contano per il livello
            maybe_promote(db, partner)
            payout = PartnerPayout(
                partner_id=partner.id,
                order_id=order.id,
                amount=commission_for(total, Decimal(str(partner.commission_pct))),
                paid=False,
            )
            db.add(payout)
        except Exception:
            logger.exception("Partner payout creation failed for order_id=%s", order.id)

    db.add(order)
    db.commit()
    db.refresh(order)

    # ✅ email: invio lista completa (e primo codice per compat)
    _send_payment_email_safe(
        order=order,
        product=_product_label_for_email(order, pkg),
        license_code=(created_codes[0] if created_codes else None),
        license_codes=created_codes,
    )

    # Notifica push "La tua licenza è pronta" sul telefono dell'account con questa email
    try:
        from app.push import push_license_ready

        push_license_ready(issued_to_email or order.buyer_email, len(created_codes), max_guests)
    except Exception:
        logger.exception("Push licenza pronta non avviata per order_id=%s", order.id)

    return {"ok": True, "status": "fulfilled", "licenses": created_codes}
