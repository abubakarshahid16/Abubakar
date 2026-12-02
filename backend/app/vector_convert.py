"""EMF/WMF pictures of a Word file, turned into PNG so the existing picture route can read them (owner approved LibreOffice, 2 Dec 2026).

LOCAL ONLY: one `soffice --headless --convert-to png` child process on this computer, no socket of ours, no Claude, no model.
The converter is found by the setting SOFFICE_PATH, else `soffice` on the PATH, else the macOS app path. No new Python dependency.

SAFE: an argv list (never a shell string), a private temp folder that is removed afterwards, a fixed file name made from the kind
only (never from the document), a private LibreOffice profile in that folder, a time limit, and ONE conversion at a time in this
process. No converter, a failure or a time-out is NEVER silent: the picture keeps "picture not readable: EMF/WMF (...)" with the
reason. Nothing from the picture is logged.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from .config import settings

log = logging.getLogger(__name__)

MAC_APP_PATH = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
TIMEOUT_S = 60
#: The sentence every reading of this kind starts with (the counter `word_pictures` keys on it).
WHY_PREFIX = "picture not readable: EMF/WMF"
WHY_NO_CONVERTER = f"{WHY_PREFIX} (an old vector picture; this computer has no converter for it)"
WHY_FAILED = f"{WHY_PREFIX} (the conversion to PNG failed)"
WHY_TIMEOUT = f"{WHY_PREFIX} (the conversion to PNG took longer than {TIMEOUT_S} seconds)"
#: What a reading made from a converted picture says about its method.
CONVERTED_NOTE = "converted from EMF/WMF"
_ONE_AT_A_TIME = threading.Lock()


def converter_path() -> str | None:
    """The converter to run, or None. Setting first, then the PATH, then the macOS app path."""
    for candidate in (str(getattr(settings, "soffice_path", "") or "").strip(), shutil.which("soffice") or "", MAC_APP_PATH):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def to_png(data: bytes, kind: str = "emf") -> tuple[bytes | None, str]:
    """(PNG bytes, "") or (None, why). `kind` is "emf" or "wmf" (it only names the temporary file)."""
    exe = converter_path()
    if exe is None:
        return None, WHY_NO_CONVERTER
    suffix = "wmf" if str(kind).lower() == "wmf" else "emf"
    with _ONE_AT_A_TIME, tempfile.TemporaryDirectory(prefix="vector-convert-") as folder:
        root = Path(folder)
        source, out = root / f"picture.{suffix}", root / "out"
        out.mkdir()
        source.write_bytes(data)
        argv = [
            exe,
            f"-env:UserInstallation={(root / 'profile').as_uri()}",
            "--headless",
            "--convert-to",
            "png",
            "--outdir",
            str(out),
            str(source),
        ]
        try:
            subprocess.run(argv, capture_output=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT_S, check=True)  # noqa: S603 - argv list, fixed names
        except subprocess.TimeoutExpired:
            log.info("vector convert: timed out")
            return None, WHY_TIMEOUT
        except (OSError, subprocess.SubprocessError) as exc:
            log.info("vector convert: failed (%s)", type(exc).__name__)
            return None, WHY_FAILED
        made = out / "picture.png"
        try:
            png = made.read_bytes() if made.is_file() else b""
        except OSError:
            png = b""
        return (png, "") if png.startswith(b"\x89PNG") else (None, WHY_FAILED)
