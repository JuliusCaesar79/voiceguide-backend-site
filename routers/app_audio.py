# routers/app_audio.py
"""
Audio ripulito in automatico per le tappe registrate dalle guide (2026-11-23).

POST /api/app/audio/clean   (Authorization: Bearer <token Supabase della guida>)
  body: {"source_url": "<audio originale su R2>", "upload_url": "<URL firmato R2 per il file ripulito>"}
  → {"ok": true, "duration_s": 83.4}

Niente chiavi R2 sul server: l'app chiede a Itinerarium (/api/app/uploads) un
URL firmato per il file nuovo e lo passa qui; il server scarica l'originale
(pubblico), lo ripulisce (app/audio_clean.py) e lo carica con quell'URL.
Controlli: entrambi gli indirizzi devono essere nella cartella audio della
guida che chiama (guides/<id>/audio/) e sui domini di Cloudflare R2.
"""
from __future__ import annotations

import logging
import os
import tempfile
from typing import Optional
from urllib.parse import urlparse

import requests
from fastapi import APIRouter, Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.audio_clean import clean_file
from routers.app_tour_purchases import _user_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/app/audio", tags=["App - Audio ripulito"])

MAX_BYTES = 80 * 1024 * 1024  # ~80 MB: oltre un'ora di voce
UA = {"User-Agent": "VoiceGuide-AudioClean/1.0"}


class CleanBody(BaseModel):
    source_url: str
    upload_url: str


def _check_urls(uid: str, source_url: str, upload_url: str) -> None:
    src, up = urlparse(source_url), urlparse(upload_url)
    folder = f"/guides/{uid}/audio/"
    ok_src = src.scheme == "https" and src.hostname and src.hostname.endswith(".r2.dev") and src.path.startswith(folder)
    ok_up = (
        up.scheme == "https"
        and up.hostname
        and up.hostname.endswith(".r2.cloudflarestorage.com")
        and folder in up.path
        and up.path.endswith(".m4a")
    )
    if not (ok_src and ok_up):
        logger.warning("audio clean: indirizzi rifiutati per %s (src=%s up=%s)", uid, src.hostname, up.hostname)
        raise HTTPException(status_code=400, detail="bad_urls")


def _work(source_url: str, upload_url: str) -> float:
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "in")
        dst = os.path.join(tmp, "out.m4a")
        with requests.get(source_url, headers=UA, stream=True, timeout=30) as r:
            if r.status_code != 200:
                raise RuntimeError(f"download {r.status_code}")
            size = 0
            with open(src, "wb") as f:
                for chunk in r.iter_content(1024 * 256):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise RuntimeError("file troppo grande")
                    f.write(chunk)
        duration = clean_file(src, dst)
        with open(dst, "rb") as f:
            put = requests.put(upload_url, data=f, headers={"Content-Type": "audio/mp4"}, timeout=120)
        if put.status_code not in (200, 201):
            raise RuntimeError(f"upload {put.status_code}")
        return duration


@router.post("/clean")
async def clean_audio(body: CleanBody, authorization: Optional[str] = Header(default=None)):
    uid = _user_id(authorization)
    _check_urls(uid, body.source_url, body.upload_url)
    try:
        duration = await run_in_threadpool(_work, body.source_url, body.upload_url)
    except Exception as e:
        logger.error("audio clean: fallito per %s: %s", uid, e)
        raise HTTPException(status_code=422, detail="clean_failed")
    logger.info("audio clean: ok per %s (%.1f s)", uid, duration)
    return {"ok": True, "duration_s": round(duration, 1)}
