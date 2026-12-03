# app/partner_levels.py
# Programma partner 2026-12 (decisione di Stefano): 4 livelli AUTOMATICI.
#
#   BASE    10%  da subito
#   PRO     20%  da 25 licenze vendute negli ultimi 12 mesi
#   ELITE   30%  da 100
#   SENIOR  40%  da 300
#
# - La commissione si calcola sul prezzo SENZA IVA (pagato dal cliente / 1,22).
# - Chi compra con il codice partner ha sempre il 5% di sconto.
# - Si conta solo quello che è stato davvero venduto e pagato (niente
#   guadagni sull'iscrizione di altri: legge italiana contro le piramidi).
# - Il livello sale da solo alla vendita che supera la soglia, con una email
#   al partner; non scende da solo (eventuali cambi li fa l'admin).
# - Niente commissione sui pacchetti Scuole (regola già in vigore).
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.licenses import License
from models.orders import Order, OrderType, PaymentStatus
from models.partners import Partner, PartnerType

logger = logging.getLogger(__name__)

VAT_RATE = Decimal("0.22")

# (livello, licenze minime negli ultimi 12 mesi, commissione %)
LEVELS: list[tuple[PartnerType, int, Decimal]] = [
    (PartnerType.BASE, 0, Decimal("10")),
    (PartnerType.PRO, 25, Decimal("20")),
    (PartnerType.ELITE, 100, Decimal("30")),
    (PartnerType.SENIOR, 300, Decimal("40")),
]
LEVEL_PCT: dict[str, Decimal] = {lvl.value: pct for lvl, _, pct in LEVELS}
_RANK = {lvl.value: i for i, (lvl, _, _) in enumerate(LEVELS)}


def money2(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def net_of_vat(total: Decimal) -> Decimal:
    return money2(Decimal(total) / (Decimal("1") + VAT_RATE))


def commission_for(total: Decimal, pct: Decimal) -> Decimal:
    """Commissione sul prezzo pagato SENZA IVA."""
    return money2(net_of_vat(total) * Decimal(pct) / Decimal("100"))


def licences_sold_12m(db: Session, partner_id: int) -> int:
    """Licenze vendute col codice del partner negli ultimi 12 mesi (ordini
    pagati, Scuole escluse). Le licenze dell'ordine in corso contano se sono
    già state aggiunte alla sessione (flush)."""
    since = datetime.now(timezone.utc) - timedelta(days=365)
    n = (
        db.query(func.count(License.id))
        .join(Order, License.order_id == Order.id)
        .filter(
            Order.partner_id == partner_id,
            Order.created_at >= since,
            Order.payment_status == PaymentStatus.PAID,
            Order.order_type != OrderType.PACKAGE_SCHOOL,
        )
        .scalar()
    )
    return int(n or 0)


def level_for(count: int) -> tuple[PartnerType, Decimal]:
    lvl, pct = LEVELS[0][0], LEVELS[0][2]
    for l, minimum, p in LEVELS:
        if count >= minimum:
            lvl, pct = l, p
    return lvl, pct


def maybe_promote(db: Session, partner: Partner) -> bool:
    """Sale di livello se le vendite degli ultimi 12 mesi lo permettono.
    Non scende mai da solo. Ritorna True se il livello è cambiato (la
    commissione dell'ordine in corso usa già il livello nuovo)."""
    count = licences_sold_12m(db, partner.id)
    new_lvl, new_pct = level_for(count)
    old = partner.partner_type.value if partner.partner_type else "BASE"
    if _RANK[new_lvl.value] <= _RANK.get(old, 0):
        return False
    partner.partner_type = new_lvl
    partner.commission_pct = new_pct
    db.add(partner)
    logger.info("PARTNER LEVEL UP partner_id=%s %s -> %s (%s licenze/12m)", partner.id, old, new_lvl.value, count)
    try:
        from app.email_service import send_partner_tier_changed_email

        send_partner_tier_changed_email(
            to_email=partner.email,
            partner_name=partner.name,
            old_tier=old,
            new_tier=new_lvl.value,
            commission_pct=str(new_pct.normalize()),
            language=partner.language,
        )
    except Exception:
        logger.exception("Partner level-up email failed partner_id=%s", partner.id)
    return True
