# app/resume_reminders.py
"""
Promemoria "Riprendi da dove eri" (approvato da Stefano il 2026-11-23).

L'app (con un account) salva l'avanzamento dei tour a tappe nella tabella
Supabase tour_progress. Ogni CHECK_EVERY_SECONDS questo giro cerca i tour
lasciati a metà e manda UNA notifica:
  - il giorno dopo l'ultimo ascolto, dalle 10 alle 21 ora del telefono
    (tz_offset_min salvato dall'app);
  - una sola volta per tour (reminded_at), mai se il tour è finito;
  - solo se si è ascoltata almeno una tappa fino in fondo e ne mancano;
  - non oltre MAX_AGE_DAYS dall'ultimo ascolto;
  - solo per tour ancora nel catalogo (vista public_tours, per il titolo).
Toccando la notifica l'app riapre il tour (data.type = resume).

Variabile: RESUME_REMINDERS=0 per spegnere il giro.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import requests

from app.push import send_push_i18n
from routers.admin_licenses import _env

logger = logging.getLogger(__name__)

CHECK_EVERY_SECONDS = 15 * 60
FIRST_RUN_DELAY_SECONDS = 120
LOCAL_FROM_HOUR = 10
LOCAL_TO_HOUR = 21
MAX_AGE_DAYS = 7


def _sb():
    from routers.revenuecat_pro import _headers, _supabase

    base, key = _supabase()
    return base, key, _headers


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))


def _texts(title: str, left: int, nxt: int) -> dict[str, tuple[str, str]]:
    one = left == 1
    return {
        "it": (
            f"🐥 {'Ti manca 1 tappa' if one else f'Ti mancano {left} tappe'} di «{title}»",
            f"Riprendi da dove eri: si riparte dalla tappa {nxt}.",
        ),
        "en": (
            f"🐥 {'1 stop' if one else f'{left} stops'} left in “{title}”",
            f"Pick up where you left off: you'll start again at stop {nxt}.",
        ),
        "es": (
            f"🐥 {'Te queda 1 parada' if one else f'Te quedan {left} paradas'} de «{title}»",
            f"Sigue donde lo dejaste: vuelves a la parada {nxt}.",
        ),
        "fr": (
            f"🐥 {'Il vous reste 1 étape' if one else f'Il vous reste {left} étapes'} de « {title} »",
            f"Reprenez là où vous en étiez : on repart de l'étape {nxt}.",
        ),
        "de": (
            f"🐥 {'Noch 1 Station' if one else f'Noch {left} Stationen'} von „{title}“",
            f"Mach dort weiter, wo du aufgehört hast: weiter geht's bei Station {nxt}.",
        ),
    }


def is_due(row: dict, now: datetime) -> bool:
    """Il giorno dopo l'ultimo ascolto (ora del telefono), tra le 10 e le 21."""
    tz = timedelta(minutes=int(row.get("tz_offset_min") or 0))
    last_local = _parse(row["updated_at"]) + tz
    now_local = now + tz
    return now_local.date() > last_local.date() and LOCAL_FROM_HOUR <= now_local.hour < LOCAL_TO_HOUR


def _mark(base: str, key: str, headers, row: dict) -> None:
    r = requests.patch(
        f"{base}/rest/v1/tour_progress",
        params={"user_id": f"eq.{row['user_id']}", "book_id": f"eq.{row['book_id']}"},
        json={"reminded_at": _iso(datetime.now(timezone.utc))},
        headers=headers(key, {"Prefer": "return=minimal"}),
        timeout=10,
    )
    r.raise_for_status()


def run_once() -> dict:
    base, key, headers = _sb()
    now = datetime.now(timezone.utc)
    r = requests.get(
        f"{base}/rest/v1/tour_progress",
        params={
            "select": "user_id,book_id,current_stop,heard_count,audio_total,tz_offset_min,updated_at",
            "finished": "eq.false",
            "reminded_at": "is.null",
            "heard_count": "gt.0",
            "updated_at": f"gt.{_iso(now - timedelta(days=MAX_AGE_DAYS))}",
            "order": "updated_at.asc",
            "limit": "200",
        },
        headers=headers(key),
        timeout=15,
    )
    r.raise_for_status()
    rows = r.json() or []
    result = {"candidates": len(rows), "sent": 0, "pushes": 0}
    titles: dict[str, str | None] = {}
    for row in rows:
        try:
            left = int(row.get("audio_total") or 0) - int(row.get("heard_count") or 0)
            if left <= 0 or not is_due(row, now):
                continue
            book_id = row["book_id"]
            if book_id not in titles:
                found = requests.get(
                    f"{base}/rest/v1/public_tours",
                    params={"select": "title", "id": f"eq.{book_id}"},
                    headers=headers(key),
                    timeout=10,
                ).json() or []
                titles[book_id] = ((found[0].get("title") or "").strip() or None) if found else None
            title = titles[book_id]
            # Segniamo PRIMA di inviare: niente doppioni se qualcosa si rompe.
            _mark(base, key, headers, row)
            if not title:
                continue  # tour tolto dal catalogo: nessun avviso
            texts = _texts(title, left, int(row.get("current_stop") or 0) + 1)
            result["pushes"] += send_push_i18n(row["user_id"], texts, {"type": "resume", "tour_id": book_id})
            result["sent"] += 1
        except Exception as e:
            logger.error("Riprendi da dove eri: riga %s/%s non gestita: %s", row.get("user_id"), row.get("book_id"), e)
    return result


async def _loop() -> None:
    await asyncio.sleep(FIRST_RUN_DELAY_SECONDS)
    while True:
        try:
            res = await asyncio.to_thread(run_once)
            if res.get("sent"):
                logger.info("Riprendi da dove eri: %s", res)
        except Exception as e:
            logger.error("Riprendi da dove eri: giro fallito: %s", e)
        await asyncio.sleep(CHECK_EVERY_SECONDS)


def start_resume_reminders_loop() -> None:
    if _env("RESUME_REMINDERS", "1") == "0":
        return
    asyncio.get_event_loop().create_task(_loop())
