# app/audio_clean.py
"""
Audio ripulito in automatico (approvato da Stefano il 2026-11-21, "automatica
per tutti" il 2026-11-23).

Le guide registrano camminando col telefono: vento, traffico, volume diverso da
una tappa all'altra, silenzi all'inizio e alla fine. Qui ffmpeg (pacchetto
imageio-ffmpeg: il programma viaggia dentro il pacchetto, niente da installare
sul server) fa, in ordine:
  1. taglia i silenzi all'inizio e alla fine (ne lascia 0,3 s per non tagliare
     la prima sillaba);
  2. passa-alto a 80 Hz: via il rombo del vento e i bassi del traffico;
  3. riduzione del fruscio leggera (afftdn), così la voce resta naturale;
  4. volume standard dei podcast (loudnorm -16 LUFS, picchi max -1,5 dB);
  5. AAC mono 64 kbps in .m4a (leggero da scaricare, ottimo per la voce).
L'originale non viene mai toccato: la guida può sempre tornare indietro.
"""
from __future__ import annotations

import logging
import re
import subprocess
from typing import Optional

logger = logging.getLogger(__name__)

FILTERS = ",".join(
    [
        # silenzi all'inizio
        "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB:start_silence=0.3",
        # silenzi alla fine (si gira l'audio, si taglia l'inizio, si rigira)
        "areverse",
        "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB:start_silence=0.5",
        "areverse",
        "highpass=f=80",
        "afftdn=nf=-25:nr=12",
        "loudnorm=I=-16:TP=-1.5:LRA=11",
    ]
)

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def ffmpeg_exe() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def duration_s(path: str) -> Optional[float]:
    """Durata del file letta da ffmpeg (nessun ffprobe nel pacchetto)."""
    p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", path], capture_output=True, text=True, timeout=30)
    m = _DURATION_RE.search(p.stderr or "")
    if not m:
        return None
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def clean_file(src: str, dst: str, timeout_s: int = 240) -> float:
    """Ripulisce src in dst (.m4a). Restituisce la durata in secondi. Errore = eccezione."""
    cmd = [
        ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        src,
        "-vn",
        "-af",
        FILTERS,
        "-ac",
        "1",
        "-ar",
        "44100",
        "-c:a",
        "aac",
        "-b:a",
        "64k",
        "-movflags",
        "+faststart",
        dst,
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg {p.returncode}: {(p.stderr or '')[-400:]}")
    d = duration_s(dst)
    if not d or d < 0.5:
        # tutto silenzio o file rovinato: meglio tenere l'originale
        raise RuntimeError(f"audio ripulito troppo corto ({d})")
    return d
