# app/partner_emails.py
"""
Email alla ricezione di una candidatura partner (restyle 2026-10):
- conferma a chi si candida, in 5 lingue, stesso stile delle email nuove;
- avviso all'admin (PARTNER_NOTIFY_EMAIL, default stefano@voiceguideapp.com);
- approvazione, rifiuto, cambio di livello e chiusura, in 5 lingue (in fondo).
"""
import os
from html import escape

from app.email_service import _send_email
from app.email_layout import SITE_URL, WHATSAPP_URL, details, layout as _layout, p

TEXTS = {
    "it": ("Abbiamo ricevuto la tua candidatura", "Grazie {name}! Abbiamo ricevuto la tua candidatura al programma partner di VoiceGuide AirLink. La valutiamo e ti rispondiamo in ogni caso via email. Se viene approvata, riceverai il tuo codice partner personale.", "Il team VoiceGuide"),
    "en": ("We've received your application", "Thank you {name}! We've received your application to the VoiceGuide AirLink partner program. We'll review it and reply by email either way. If it's approved, you'll receive your personal partner code.", "The VoiceGuide team"),
    "fr": ("Nous avons bien reçu votre candidature", "Merci {name} ! Nous avons bien reçu votre candidature au programme partenaire VoiceGuide AirLink. Nous l'étudions et vous répondons par e-mail dans tous les cas. Si elle est acceptée, vous recevrez votre code partenaire personnel.", "L'équipe VoiceGuide"),
    "es": ("Hemos recibido tu solicitud", "¡Gracias {name}! Hemos recibido tu solicitud al programa de partners de VoiceGuide AirLink. La revisamos y te respondemos por email en cualquier caso. Si se aprueba, recibirás tu código de partner personal.", "El equipo de VoiceGuide"),
    "de": ("Wir haben Ihre Bewerbung erhalten", "Vielen Dank, {name}! Wir haben Ihre Bewerbung für das Partnerprogramm von VoiceGuide AirLink erhalten. Wir prüfen sie und antworten Ihnen in jedem Fall per E-Mail. Wird sie angenommen, erhalten Sie Ihren persönlichen Partnercode.", "Ihr VoiceGuide-Team"),
}


def send_partner_request_received_email(to_email: str, name: str, language: str = "it") -> None:
    lang = (language or "it").strip().lower()
    if lang not in TEXTS:
        lang = "en"
    title, body, signoff = TEXTS[lang]
    text = body.format(name=name)
    inner = f"""
      <p style="margin:0 0 18px;font-size:15px;line-height:1.6;color:#4A4F5A;">{escape(text)}</p>
      <p style="margin:0;font-size:14px;color:#14161B;">{escape(signoff)}</p>
    """
    _send_email(
        to_email=to_email,
        subject=f"VoiceGuide AirLink — {title}",
        text_body=f"{title}\n\n{text}\n\n{signoff}",
        html_body=_layout(title, inner, lang),
    )


def send_partner_request_admin_notice(
    name: str, email: str, organization: str | None, message: str | None, referral_code: str | None = None
) -> None:
    to = os.getenv("PARTNER_NOTIFY_EMAIL") or "stefano@voiceguideapp.com"
    # Dal 2026-12-04 l'iscrizione dal sito e' attiva subito: l'avviso lo dice.
    active = bool(referral_code)
    lines = [
        "Nuovo partner iscritto dal sito (già attivo, livello Base 10%)." if active else "Nuova candidatura partner dal sito.",
        "",
        f"Nome: {name}",
        f"Email: {email}",
        f"Attività: {organization or '-'}",
        f"Messaggio: {message or '-'}",
    ] + ([f"Codice: {referral_code}"] if active else []) + [
        "",
        "Lo trovi nella dashboard admin, tra i partner. Se non va bene, puoi chiudere la collaborazione da lì." if active
        else "La trovi nella dashboard admin, tra le richieste partner.",
    ]
    rows = "".join(
        f'<tr><td style="padding:6px 10px;color:#5A5F6B;font-size:13px;">{escape(k)}</td><td style="padding:6px 10px;font-size:14px;">{escape(v)}</td></tr>'
        for k, v in [("Nome", name), ("Email", email), ("Attività", organization or "-"), ("Messaggio", message or "-")]
        + ([("Codice", referral_code)] if active else [])
    )
    footer = (
        "Lo trovi nella dashboard admin, tra i partner. Se non va bene, puoi chiudere la collaborazione da lì."
        if active else "La trovi nella dashboard admin, tra le richieste partner."
    )
    inner = f"""
      <table role="presentation" cellspacing="0" cellpadding="0" style="border-collapse:collapse;margin:0 0 16px;">{rows}</table>
      <p style="margin:0;font-size:14px;color:#4A4F5A;">{escape(footer)}</p>
    """
    title = "Nuovo partner iscritto" if active else "Nuova candidatura partner"
    _send_email(
        to_email=to,
        subject=f"{title}: {name}",
        text_body="\n".join(lines),
        html_body=_layout(title, inner, "it"),
    )


# ---------------------------------------------------------------------------
# Email ai partner (14 lingue, 2026-12-04): benvenuto con iscrizione attiva
# subito, rifiuto, cambio di livello, chiusura. Testi in partner_email_texts.
# La lingua e' quella del sito da cui si e' iscritto (partners.language).
# ---------------------------------------------------------------------------
from app.partner_email_texts import PARTNER_LANGS, T as PT  # noqa: E402

PARTNER_PORTAL_URL = os.getenv("PARTNER_PORTAL_URL") or "https://voiceguide-partner-production.up.railway.app"

# (livello, licenze minime negli ultimi 12 mesi, commissione) come in app/partner_levels.py
_LEVEL_ROWS = [("Base", 0, 10), ("Pro", 25, 20), ("Elite", 100, 30), ("Senior", 300, 40)]


def partner_lang(language: str | None) -> str:
    lang = (language or "en").strip().lower()[:2]
    return lang if lang in PARTNER_LANGS else "en"


def _pt(language: str | None) -> tuple[str, dict]:
    lang = partner_lang(language)
    return lang, PT[lang]


def portal_url(lang: str) -> str:
    return f"{PARTNER_PORTAL_URL}/?lang={lang}"


def _greeting(t: dict, name: str | None, sentence: str) -> tuple[str, str]:
    """("Ciao Mario,", "Frase...") : saluto su una riga, poi la frase con la maiuscola."""
    return t["hello"].format(name=(name or "Partner").strip()), sentence[:1].upper() + sentence[1:]


def _rows(pairs: list[tuple[str, str]]) -> str:
    return details(pairs) if pairs else ""


def _send(to_email: str, subject: str, title: str, lang: str, paragraphs_html: str, text_lines: list[str]) -> None:
    _send_email(
        to_email=to_email,
        subject=subject,
        text_body="\n".join([title, ""] + text_lines),
        html_body=_layout(title, paragraphs_html, lang),
    )


def _levels(t: dict) -> tuple[str, list[str]]:
    rows = []
    for name, n, pct in _LEVEL_ROWS:
        cond = t["w_from_start"] if n == 0 else t["w_from_n"].format(n=n)
        rows.append((name, cond, pct))
    trs = "".join(
        f'<tr><td style="padding:8px 14px;font-size:15px;font-weight:bold;">{escape(name)}</td>'
        f'<td style="padding:8px 14px;font-size:13px;color:#5A5F6B;">{escape(cond)}</td>'
        f'<td style="padding:8px 14px;font-size:15px;font-weight:bold;text-align:right;">{pct}%</td></tr>'
        for name, cond, pct in rows
    )
    html = f"""
      <p style="margin:0 0 8px;font-size:15px;font-weight:bold;">{escape(t["w_levels"])}</p>
      <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;background:#FBF8F1;border-radius:14px;margin:0 0 10px;">{trs}</table>
      {p(t["w_levels_note"], muted=True)}"""
    text = [t["w_levels"]] + [f"- {name} {pct}%: {cond}" for name, cond, pct in rows] + [t["w_levels_note"]]
    return html, text


def send_partner_welcome_email(
    to_email: str,
    referral_code: str,
    partner_name: str | None = None,
    language: str | None = None,
) -> None:
    """Benvenuto al nuovo partner (iscrizione attiva subito): codice, link
    personale, i 4 livelli, il pannello partner da installare sul telefono."""
    lang, t = _pt(language)
    site_lang = lang  # il sito ha le stesse 14 lingue
    link = f"{SITE_URL}/{site_lang}?ref={referral_code}"
    portal = portal_url(lang)
    hi, intro = _greeting(t, partner_name, t["w_intro"])
    levels_html, levels_text = _levels(t)
    html = f"""
      {p(hi)}
      {p(intro)}
      <p style="margin:0 0 8px;font-size:15px;font-weight:bold;">{escape(t["w_code"])}</p>
      <div style="text-align:center;margin:0 0 18px;">
        <span style="display:inline-block;background:#FFF1C7;border:2px dashed #FFC226;border-radius:14px;padding:12px 22px;font-size:24px;font-weight:bold;letter-spacing:2px;">{escape(referral_code)}</span>
      </div>
      {p(t["w_dash"])}
      <p style="margin:0 0 16px;"><a href="{escape(portal)}" style="display:inline-block;background:#FFC226;color:#14161B;text-decoration:none;font-weight:bold;font-size:15px;padding:14px 22px;border-radius:999px;">{escape(t["w_button"])} →</a></p>
      <p style="margin:0 0 6px;font-size:14px;font-weight:bold;">{escape(t["w_install"])}</p>
      {p(t["w_android"], muted=True)}
      {p(t["w_iphone"], muted=True)}
      <hr style="border:0;border-top:1px solid #EEE6D6;margin:8px 0 22px;">
      {p(t["w_how"])}
      {p(t["w_link"])}
      <p style="margin:0 0 20px;font-size:14px;word-break:break-all;"><a href="{escape(link)}" style="color:#9A6B00;font-weight:bold;">{escape(link)}</a></p>
      {levels_html}
      {p(t["w_rules"], muted=True)}
      {p(t["help"])}
      <p style="margin:0;font-size:14px;color:#14161B;">{escape(t["signoff"])}</p>
    """
    text = [hi, "", intro, "", f"{t['w_code']}: {referral_code}", "", t["w_dash"], portal, "", t["w_install"], t["w_android"], t["w_iphone"], ""]
    text += [t["w_how"], "", t["w_link"], link, ""] + levels_text
    text += ["", t["w_rules"], "", t["help"], WHATSAPP_URL, "", t["signoff"]]
    _send(to_email, t["w_subject"], t["w_title"], lang, html, text)


def send_partner_approved_email(
    to_email: str,
    referral_code: str,
    partner_name: str | None = None,
    commission_pct: str | None = None,
    tier: str | None = None,
    language: str | None = None,
) -> None:
    """Approvazione a mano dall'admin (vecchie richieste): stessa email di benvenuto."""
    send_partner_welcome_email(to_email, referral_code, partner_name, language)


def send_partner_rejected_email(to_email: str, partner_name: str | None = None, language: str | None = None) -> None:
    lang, t = _pt(language)
    hi, body = _greeting(t, partner_name, t["no_body"])
    html = f"""
      {p(hi)}
      {p(body)}
      {p(t["no_more"])}
      <p style="margin:0;font-size:14px;color:#14161B;">{escape(t["signoff"])}</p>
    """
    _send(to_email, t["no_subject"], t["no_title"], lang, html, [hi, "", body, "", t["no_more"], WHATSAPP_URL, "", t["signoff"]])


def send_partner_tier_email(
    to_email: str,
    partner_name: str | None = None,
    old_tier: str | None = None,
    new_tier: str | None = None,
    commission_pct: str | None = None,
    language: str | None = None,
) -> None:
    lang, t = _pt(language)
    nice = lambda x: str(x).split(".")[-1].capitalize() if x else x  # "BASE" / PartnerType.BASE -> "Base"
    old_tier, new_tier = nice(old_tier), nice(new_tier)
    pairs = []
    if new_tier:
        pairs.append((t["tier"], f"{old_tier} → {new_tier}" if old_tier and old_tier != new_tier else str(new_tier)))
    if commission_pct:
        pairs.append((t["commission"], f"{commission_pct}%"))
    hi, body = _greeting(t, partner_name, t["tier_body"])
    portal = portal_url(lang)
    html = f"""
      {p(hi)}
      {p(body)}
      {_rows(pairs)}
      <p style="margin:0 0 22px;"><a href="{escape(portal)}" style="color:#9A6B00;font-weight:bold;">{escape(t["w_button"])} →</a></p>
      {p(t["help"])}
      <p style="margin:0;font-size:14px;color:#14161B;">{escape(t["signoff"])}</p>
    """
    text = [hi, "", body, ""] + [f"{k}: {v}" for k, v in pairs] + ["", portal, "", t["help"], WHATSAPP_URL, "", t["signoff"]]
    _send(to_email, t["tier_subject"], t["tier_title"], lang, html, text)


def send_partner_closed_email(
    to_email: str,
    partner_name: str | None = None,
    reason: str | None = None,
    language: str | None = None,
) -> None:
    lang, t = _pt(language)
    hi, body = _greeting(t, partner_name, t["end_body"])
    reason = (reason or "").strip()
    html = f"""
      {p(hi)}
      {p(body)}
      {_rows([(t["end_reason"], reason)]) if reason else ""}
      {p(t["end_more"])}
      {p(t["end_thanks"])}
      <p style="margin:0;font-size:14px;color:#14161B;">{escape(t["signoff"])}</p>
    """
    text = [hi, "", body, ""] + ([f"{t['end_reason']}: {reason}", ""] if reason else []) + [t["end_more"], WHATSAPP_URL, "", t["end_thanks"], "", t["signoff"]]
    _send(to_email, t["end_subject"], t["end_title"], lang, html, text)
