# routers/partner_requests.py

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import logging

from app.db import get_db
from app.partner_emails import (
    send_partner_request_admin_notice,
    send_partner_request_received_email,
    send_partner_welcome_email,
)
from app.partner_levels import LEVEL_PCT
from models.partner_requests import PartnerRequest, PartnerRequestStatus, PartnerTier
from models.partners import Partner, PartnerType
from schemas.partner_requests import PartnerRequestCreate, PartnerRequestOut

router = APIRouter(prefix="/partner-requests", tags=["Partner Requests"])
logger = logging.getLogger(__name__)


# ---------------------------------------------------------
# ✅ Payload "pubblico" dal sito (Vercel)
# ---------------------------------------------------------
class PartnerRequestPublicIn(BaseModel):
    name: str
    email: EmailStr
    organization: Optional[str] = None
    message: Optional[str] = None
    # Lingua del sito, per l'email di conferma (form nuovo, 2026-10)
    language: Optional[str] = None


def _tier_from_organization(org: Optional[str]) -> str:
    """
    Converte una stringa 'organization' in un tier valido per DB.
    Se non riconosciamo, mettiamo BASE.
    """
    if not org:
        return "BASE"

    v = org.strip().lower()

    # euristiche: personalizzabili
    if "elite" in v or "enterprise" in v:
        return "ELITE"
    if (
        "pro" in v
        or "agen" in v
        or "agency" in v
        or "tour operator" in v
        or v in {"to", "tour"}
    ):
        return "PRO"

    return "BASE"


def _looks_like_public(payload: dict) -> bool:
    """
    Decide se il payload arriva dal sito (public form) o dal flusso interno.
    Il problema che stai vedendo nasce quando il modello interno "accetta"
    campi extra e quindi 'message' viene ignorato.
    """
    keys = set(payload.keys())
    # se vedo organization/message, è quasi sicuramente il form del sito
    if "organization" in keys or "message" in keys:
        return True
    # se NON vedo partner_tier/notes ma vedo name+email, trattalo come public
    if ("partner_tier" not in keys and "notes" not in keys) and (
        "name" in keys and "email" in keys
    ):
        return True
    return False


# ---------------------------------------------------------
# POST /partner-requests
# Accetta sia:
# - PartnerRequestPublicIn (sito)  ✅ PRIORITÀ
# - PartnerRequestCreate (interno)
# ---------------------------------------------------------
@router.post("", response_model=PartnerRequestOut)
def create_partner_request(payload: dict, db: Session = Depends(get_db)):
    """
    Riceviamo dict per supportare 2 shape diverse.
    ✅ FIX: priorità al payload pubblico (per non perdere 'message').
    """
    parsed_internal: Optional[PartnerRequestCreate] = None
    parsed_public: Optional[PartnerRequestPublicIn] = None

    # 1) Se sembra "public", valida prima come public
    if _looks_like_public(payload):
        try:
            parsed_public = PartnerRequestPublicIn.model_validate(payload)
        except Exception:
            parsed_public = None

    # 2) Se non è public (o validazione fallita), prova interno
    if parsed_public is None:
        try:
            parsed_internal = PartnerRequestCreate.model_validate(payload)
        except Exception:
            parsed_internal = None

    # 3) Se ancora nulla, ultimo tentativo: prova public anche se non "sembra" public
    if parsed_internal is None and parsed_public is None:
        try:
            parsed_public = PartnerRequestPublicIn.model_validate(payload)
        except Exception:
            parsed_public = None

    if parsed_internal is None and parsed_public is None:
        raise HTTPException(
            status_code=422,
            detail="Invalid payload. Expected PartnerRequestCreate or public partner form payload.",
        )

    # Normalizziamo campi comuni
    if parsed_public is not None:
        name = parsed_public.name.strip()
        email = str(parsed_public.email).lower().strip()

        # organization -> partner_tier
        partner_tier = _tier_from_organization(parsed_public.organization)

        # message -> notes
        notes = parsed_public.message.strip() if parsed_public.message else None
    else:
        name = parsed_internal.name.strip()
        email = str(parsed_internal.email).lower().strip()
        partner_tier = parsed_internal.partner_tier.value  # enum -> string
        notes = parsed_internal.notes.strip() if parsed_internal.notes else None

    if not name:
        raise HTTPException(status_code=422, detail="Missing field: name")
    if not email:
        raise HTTPException(status_code=422, detail="Missing field: email")

    if parsed_public is not None:
        return _public_signup(db, parsed_public, name, email, notes)

    # Anti-duplicati applicativo (se già pending)
    existing = (
        db.query(PartnerRequest)
        .filter(
            PartnerRequest.email == email,
            PartnerRequest.status == PartnerRequestStatus.PENDING,
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail="A request for this email is already pending.",
        )

    req = PartnerRequest(
        name=name,
        email=email,
        partner_tier=partner_tier,  # string coerente col DB ENUM
        notes=notes,
        status=PartnerRequestStatus.PENDING,
        language=None,
    )

    db.add(req)

    # ✅ Gestione robusta del vincolo UNIQUE su email
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="A request for this email already exists.",
        )

    db.refresh(req)
    return req


def _new_referral_code(db: Session) -> str:
    from routers.admin_partner_requests import generate_referral_code

    code = generate_referral_code()
    while db.query(Partner).filter(Partner.referral_code == code).first():
        code = generate_referral_code()
    return code


def _public_signup(db: Session, data: PartnerRequestPublicIn, name: str, email: str, notes: Optional[str]):
    """Iscrizione dal sito (decisione di Stefano, 2026-12-04): il partner è
    attivo SUBITO, livello Base 10% (poi sale da solo, app/partner_levels.py).
    Email di benvenuto con codice, link, livelli e pannello da installare;
    avviso a Stefano, che può sempre chiudere la collaborazione dall'admin.

    Se l'email è già di un partner attivo: rimandiamo il benvenuto (con il
    suo codice) a quella stessa email, senza creare nulla. Se il partner era
    stato chiuso: 409, decide l'admin."""
    language = (data.language or "it")[:5]

    partner = db.query(Partner).filter(Partner.email == email).first()
    req = db.query(PartnerRequest).filter(PartnerRequest.email == email).first()
    if partner is not None:
        if not partner.is_active:
            raise HTTPException(status_code=409, detail="partner_closed")
        try:
            send_partner_welcome_email(email, partner.referral_code, partner.name, partner.language or language)
        except Exception as e:
            logger.warning("Partner welcome (again) FAILED for %s: %s", email, e)
        if req is None:
            req = PartnerRequest(
                name=name, email=email, partner_tier=PartnerTier.BASE, notes=notes,
                status=PartnerRequestStatus.APPROVED, language=language,
            )
            db.add(req)
            db.commit()
            db.refresh(req)
        return req

    if req is not None and req.status == PartnerRequestStatus.REJECTED:
        raise HTTPException(status_code=409, detail="partner_rejected")

    code = _new_referral_code(db)
    partner = Partner(
        name=name,
        email=email,
        partner_type=PartnerType.BASE,
        commission_pct=LEVEL_PCT["BASE"],
        referral_code=code,
        notes=(f"Iscritto dal sito. Attività: {data.organization}" if data.organization else "Iscritto dal sito")[:1000],
        is_active=True,
        language=language,
    )
    db.add(partner)
    if req is None:
        req = PartnerRequest(name=name, email=email, partner_tier=PartnerTier.BASE, notes=notes, language=language,
                             status=PartnerRequestStatus.APPROVED)
        db.add(req)
    else:  # una vecchia richiesta ancora in attesa: la chiudiamo come approvata
        req.status = PartnerRequestStatus.APPROVED
        req.partner_tier = PartnerTier.BASE
        req.language = language
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A request for this email already exists.")
    db.refresh(req)
    logger.info("PARTNER SIGNUP auto-active email=%s code=%s lang=%s", email, code, language)

    # Email non bloccanti: un errore di invio non annulla l'iscrizione.
    try:
        send_partner_welcome_email(email, code, name, language)
    except Exception as e:
        logger.warning("Partner welcome email FAILED for %s: %s", email, e)
    try:
        send_partner_request_admin_notice(name, email, data.organization, notes, referral_code=code)
    except Exception as e:
        logger.warning("Partner signup admin notice FAILED for %s: %s", email, e)
    return req
