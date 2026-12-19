"""Pubblicazione del PDF nella libreria degli spartiti: solo PDF.

    locale:  ~/Music/sheets/<nome>.pdf
    Drive:   voloirex:Music/sheets/<nome>.pdf   (rclone; account voloire@voloirex.com)

Tutti gli altri output della pipeline restano nella work dir temporanea e vengono rimossi.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

HOME = Path.home()
LOCAL_SHEETS = HOME / "Music" / "sheets"
DRIVE_REMOTE = "voloirex:Music/sheets"


def pdf_stem(title: str) -> str:
    """Titolo -> nome file PDF sicuro per Windows (senza estensione)."""
    t = str(title or "").strip()
    for a, b in (("＂", '"'), ("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'"), ("\ufffd", " - ")):
        t = t.replace(a, b)
    t = t.replace('"', "").replace("'", "")
    t = re.sub(r'[<>:"/\\|?*\u2022\u00b7\u2013\u2014]+', " - ", t)
    t = re.sub(r"\s+", " ", t).strip(" .-")
    if len(t) > 90:
        t = t[:90].rsplit(" ", 1)[0].strip(" .-")
    return t or "sheet"


def publish_pdf(pdf_path: str | Path, stem: str, local_dir: Path | None = None,
                drive_remote: str | None = DRIVE_REMOTE) -> dict:
    """Copia il PDF in ~/Music/sheets e su Drive (se rclone e' disponibile). Ritorna i percorsi."""
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF da pubblicare non trovato: {src}")
    local_dir = Path(local_dir) if local_dir else LOCAL_SHEETS
    local_dir.mkdir(parents=True, exist_ok=True)
    local_path = local_dir / f"{stem}.pdf"
    if local_path.resolve() != src.resolve():
        shutil.copy2(src, local_path)

    drive_path = None
    exe = shutil.which("rclone")
    if drive_remote and exe:
        target = f"{drive_remote.rstrip('/')}/{local_path.name}"
        done = subprocess.run([exe, "copyto", str(local_path), target],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode == 0:
            drive_path = target
        else:
            msg = (done.stderr or done.stdout or "").strip().splitlines()
            print(f"[publish] copia su Drive fallita: {msg[-1] if msg else done.returncode}")
    return {"local": str(local_path), "drive": drive_path, "bytes": local_path.stat().st_size}
