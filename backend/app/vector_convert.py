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
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from .config import settings

log = logging.getLogger(__name__)

MAC_APP_PATH = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
TIMEOUT_S = 60
#: At most this many EMF/WMF pictures of ONE file are converted; the rest say so and are counted.
MAX_PER_FILE = 20
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
#: The sentence every reading of this kind starts with (the counter `word_pictures` keys on it).
WHY_PREFIX = "picture not readable: EMF/WMF"
WHY_NO_CONVERTER = f"{WHY_PREFIX} (an old vector picture; this computer has no converter for it)"
WHY_FAILED = f"{WHY_PREFIX} (the conversion to PNG failed)"
WHY_TIMEOUT = f"{WHY_PREFIX} (the conversion to PNG took longer than {TIMEOUT_S} seconds)"
WHY_OVER_LIMIT = f"{WHY_PREFIX} (over the limit of {MAX_PER_FILE} converted per file)"
#: LibreOffice's own update check, off in the private profile (the sandbox also denies the network).
_NO_UPDATE_CHECK = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
    '<item oor:path="/org.openoffice.Office.Jobs/Jobs/org.openoffice.Office.Jobs:Job[\'UpdateCheck\']/Arguments">'
    '<prop oor:name="AutoCheckEnabled" oor:op="fuse"><value>false</value></prop></item>\n'
    "</oor:items>\n"
)
#: What a reading made from a converted picture says about its method.
CONVERTED_NOTE = "converted from EMF/WMF"
_ONE_AT_A_TIME = threading.Lock()


def converter_path() -> str | None:
    """The converter to run, or None. Setting first, then the PATH, then the macOS app path."""
    for candidate in (str(getattr(settings, "soffice_path", "") or "").strip(), shutil.which("soffice") or "", MAC_APP_PATH):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def version_tag() -> str:
    """Who converted: the converter's size and time, or "none". A failure is kept until the file or this tag changes."""
    exe = converter_path()
    if exe is None:
        return "vector_convert none"
    try:
        st = Path(exe).stat()
    except OSError:
        return f"vector_convert {exe}"
    return f"vector_convert soffice {st.st_size}:{st.st_mtime_ns}"


def sandbox_exec() -> str | None:
    """The macOS sandbox program, or None (not macOS, or not there)."""
    if sys.platform != "darwin":
        return None
    found = shutil.which("sandbox-exec") or SANDBOX_EXEC
    return found if Path(found).is_file() else None


def _sandbox_profile(folder: Path) -> str:
    """No outbound TCP or UDP (the program talks to itself over a local pipe, which stays open: a whole-network deny stops it), and
    no write except inside the private folder, the devices and /private/tmp (LibreOffice makes its local pipe file there; measured:
    it does not start without it). The real path is used: macOS temp folders are links."""
    real = str(folder.resolve()).replace("\\", "\\\\").replace('"', '\\"')
    return (
        "(version 1)(allow default)(deny network-outbound (remote tcp))(deny network-outbound (remote udp))(deny file-write*)"
        f'(allow file-write* (subpath "{real}") (subpath "/dev") (subpath "/private/tmp"))'
    )


def _argv(exe: str, root: Path, out: Path, source: Path, fmt: str = "png") -> list[str]:
    argv = [
        exe,
        f"-env:UserInstallation={(root / 'profile').as_uri()}",
        "--headless",
        "--norestore",
        "--nologo",
        "--nolockcheck",
        "--nodefault",
        "--convert-to",
        fmt,
        "--outdir",
        str(out),
        str(source),
    ]
    boxed = sandbox_exec()
    if boxed is None:
        log.info("vector convert: no sandbox here; the converter runs without one")
        return argv
    return [boxed, "-p", _sandbox_profile(root), *argv]


def _run(argv: list[str], env: dict) -> str:
    """"" when the program ended well, else "timeout" or "failed". Its own process group, killed whole on the time limit; no pipes."""
    proc = subprocess.Popen(  # noqa: S603 - argv list, fixed names, no shell
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=env
    )
    try:
        code = proc.wait(timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # the converter and every child it started
        except OSError:
            proc.kill()
        proc.wait()
        return "timeout"
    return "" if code == 0 else "failed"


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
        (root / "profile" / "user").mkdir(parents=True)
        (root / "profile" / "user" / "registrymodifications.xcu").write_text(_NO_UPDATE_CHECK, encoding="utf-8")
        source.write_bytes(data)
        env = {**os.environ, "TMPDIR": str(root), "HOME": str(root)}
        try:
            ended = _run(_argv(exe, root, out, source), env)
        except (OSError, subprocess.SubprocessError) as exc:
            log.info("vector convert: failed (%s)", type(exc).__name__)
            return None, WHY_FAILED
        if ended == "timeout":
            log.info("vector convert: timed out")
            return None, WHY_TIMEOUT
        if ended:
            log.info("vector convert: failed")
            return None, WHY_FAILED
        made = out / "picture.png"
        try:
            png = made.read_bytes() if made.is_file() else b""
        except OSError:
            png = b""
        return (png, "") if png.startswith(b"\x89PNG") else (None, WHY_FAILED)


WHY_NO_CONVERTER_DOC = "LibreOffice is not installed on this computer, so a Word file's pages cannot be drawn"
WHY_FAILED_DOC = "LibreOffice could not convert this Word file to pages"
WHY_TIMEOUT_DOC = f"converting this Word file to pages took longer than {TIMEOUT_S} seconds"


def docx_to_pdf(source: Path) -> tuple[bytes | None, str]:
    """(PDF bytes, "") or (None, why): a Word file turned into pages by the same local, boxed, one-at-a-time, time-limited
    LibreOffice call as a picture (nothing leaves this computer; the file is copied into a private folder under a fixed name)."""
    exe = converter_path()
    if exe is None:
        return None, WHY_NO_CONVERTER_DOC
    with _ONE_AT_A_TIME, tempfile.TemporaryDirectory(prefix="word-convert-") as folder:
        root = Path(folder)
        copy, out = root / "paper.docx", root / "out"
        out.mkdir()
        (root / "profile" / "user").mkdir(parents=True)
        (root / "profile" / "user" / "registrymodifications.xcu").write_text(_NO_UPDATE_CHECK, encoding="utf-8")
        try:
            shutil.copyfile(source, copy)
            ended = _run(_argv(exe, root, out, copy, "pdf"), {**os.environ, "TMPDIR": str(root), "HOME": str(root)})
        except (OSError, subprocess.SubprocessError) as exc:
            log.info("word convert: failed (%s)", type(exc).__name__)
            return None, WHY_FAILED_DOC
        if ended == "timeout":
            log.info("word convert: timed out")
            return None, WHY_TIMEOUT_DOC
        if ended:
            return None, WHY_FAILED_DOC
        made = out / "paper.pdf"
        try:
            data = made.read_bytes() if made.is_file() else b""
        except OSError:
            data = b""
        return (data, "") if data.startswith(b"%PDF") else (None, WHY_FAILED_DOC)
