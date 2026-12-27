"""WHAT A PERSON SAID, AS TEXT (owner, 25 Dec 2026: "a voice feature like Duet"; asked for by a press on the microphone).

LOCAL ONLY: the sound goes from the browser to this server on the same computer and into Apple's own on-device speech tool (`native/hear.swift`,
compiled here once with the Mac's `swiftc`); no socket of ours, no Claude, no model of ours, nothing downloaded. The child process has no way out
to the network (`vector_convert`'s sandbox). The sound file stands in a private temporary folder for the seconds of the reading and is removed;
neither the sound nor the words are stored or logged.

THE WORDS ARE A PROPOSAL: they are put in the question box for the person to read and send. Speech never asks, approves or sends anything.
Where the computer has no such tool (not a Mac, an older macOS, a language not installed) the screen shows no microphone.
"""

from __future__ import annotations

import difflib
import hashlib
import io
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path

from .config import settings
from .db import connect
from .vector_convert import _sandbox_profile, sandbox_exec

log = logging.getLogger(__name__)

SOURCE = Path(__file__).parent / "native" / "hear.swift"
LANGUAGES = ("en-US", "en-GB", "en-IN")
RATE = 16_000
LONGEST_S = 60
#: one minute of 16 kHz, 16 bit, one channel, and its head
MOST_BYTES = RATE * 2 * (LONGEST_S + 1) + 4096
BUILD_S, HEAR_S, CHECK_S = 180, 45, 20
#: What the tool makes of "SAES" (tried on the Mac with three voices, 25 Dec 2026: "CCL 150", "C's L 150", "sees D100", "these W 017"). Put right only
#: when the letter and the number after it are a standard the person may open: "these" alone stays "these". A list of names given to the tool changed nothing.
_SAES = re.compile(r"\b(?:(?i:SAES|SAS|SES|CC|CZ|CS|C[\u2019']s|CES|sees|these|says))[\s-]*([A-Z])[\s-]*(\d{3})\b")
_ALWAYS = ((re.compile(r"(?i)\bhydro[\s-]test"), "hydrotest"), (re.compile(r"\bT\.?G\.?[\s-]?(\d{1,2})\b"), r"TQ \1"), (re.compile(r"\bP and ID"), "P&ID"), (re.compile(r"(?i)\bhazock\b"), "HAZOP"))

_BUILD = threading.Lock()
_EAR = threading.Lock()  # one reading at a time
_state: dict[str, bool] = {}


def put_right(text: str, *, standards: frozenset[str] = frozenset(), names: str = "") -> str:
    """The words of this work the tool cannot know. `standards`: "SAES-L-150", those the person may open; `names`: the public names an administrator typed."""
    for wrong, right in _ALWAYS:
        text = wrong.sub(right, text)
    text = _SAES.sub(lambda m: said if (said := f"SAES-{m[1]}-{m[2]}") in standards else m[0], text)
    own = {w for w in re.findall(r"[^\W\d_]{4,}", names) if w[0].isupper()}
    return re.sub(r"\b[A-Z][a-z]{3,}\b", lambda m: next(iter(difflib.get_close_matches(m[0], [w for w in own if len(w) >= len(m[0])], n=1, cutoff=0.85)), m[0]), text)


def standards_of(scope) -> frozenset[str]:
    with connect() as conn:
        rows = conn.execute("SELECT d.id, d.filename, d.display_name, k.document_number FROM documents d LEFT JOIN document_classification k ON k.document_id = d.id "
                            "WHERE d.filename LIKE '%SAES%' OR d.display_name LIKE '%SAES%' OR k.document_number LIKE '%SAES%'").fetchall()
    # many a book is known by its file's name alone
    return frozenset(f"SAES-{letter.upper()}-{number}" for r in rows if scope.may_read(r["id"])
                     for letter, number in re.findall(r"(?i)SAES[-_\s]*([A-Z])[-_\s]*(\d{3})(?!\d)", f"{r['document_number'] or ''} {r['display_name'] or ''} {r['filename'] or ''}"))


class NotHeard(Exception):
    """Plain words for the person."""


def _program() -> Path:
    """Named by its source, so a changed source is compiled anew and an old program is never run for it."""
    return settings.data_dir / "voice" / f"hear-{hashlib.sha256(SOURCE.read_bytes()).hexdigest()[:16]}"


def _build() -> bool:
    program, compiler = _program(), shutil.which("swiftc") or ""
    if program.is_file():
        return True
    if not compiler:
        return False
    program.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="voice-build-", dir=program.parent) as folder:
        made = Path(folder) / "hear"
        subprocess.run([compiler, "-O", str(SOURCE), "-o", str(made)], check=True, timeout=BUILD_S, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        made.replace(program)
    return True


def _call(arguments: list[str], *, folder: Path, seconds: int) -> subprocess.CompletedProcess:
    box = sandbox_exec()
    if box is None:  # without the box nothing proves that the sound stays here
        raise FileNotFoundError("sandbox-exec")
    return subprocess.run([box, "-p", _sandbox_profile(folder), str(_program()), *arguments], input="", capture_output=True, text=True, timeout=seconds, check=False)


def _find_out() -> None:
    with _BUILD:
        if _state:
            return
        found: dict[str, bool] = {}
        try:
            if _build():
                with tempfile.TemporaryDirectory(prefix="voice-") as folder:
                    for language in LANGUAGES:
                        got = _call(["--check", language], folder=Path(folder), seconds=CHECK_S)
                        found[language] = got.returncode == 0 and json.loads(got.stdout or "{}").get("ready") is True
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            log.warning("voice: not ready (%s)", type(exc).__name__)
            return  # looked at again when the panel is opened next
        _state.update(found or dict.fromkeys(LANGUAGES, False))


def ready(*, wait: bool = False) -> list[str]:
    """The languages this computer can read by itself. The first call finds out on a line of its own (the program is compiled once), and says none."""
    if not settings.assistant_voice_enabled or sys.platform != "darwin" or not SOURCE.is_file():
        return []
    if not _state:
        if wait:
            _find_out()
        elif not _BUILD.locked():
            threading.Thread(target=_find_out, name="voice-ready", daemon=True).start()
    return [language for language in LANGUAGES if _state.get(language)]


def _checked(sound: bytes) -> None:
    try:
        with wave.open(io.BytesIO(sound)) as w:
            right = (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RATE)
            long = w.getnframes() / RATE
    except (wave.Error, EOFError, ValueError) as exc:
        raise NotHeard("The recording could not be read. Try again.") from exc
    if not right:
        raise NotHeard("The recording could not be read. Try again.")
    if long > LONGEST_S + 1:
        raise NotHeard("Speak for one minute at most.")


def hear(sound: bytes, language: str) -> str:
    """The words, "" when nothing was said."""
    _checked(sound)
    if language not in ready():
        raise NotHeard("This computer cannot turn speech into text.")
    if not _EAR.acquire(timeout=HEAR_S):
        raise NotHeard("Another recording is being read. Try again in a moment.")
    try:
        with tempfile.TemporaryDirectory(prefix="voice-") as folder:
            file = Path(folder) / "said.wav"
            file.write_bytes(sound)
            got = _call([str(file), language], folder=Path(folder), seconds=HEAR_S)
        if got.returncode != 0:
            log.warning("voice: the speech tool ended with %s", got.returncode)
            raise NotHeard("I could not read that recording. Try again, or type it.")
        return " ".join(str(json.loads(got.stdout).get("text") or "").split())
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError) as exc:
        log.warning("voice: not read (%s)", type(exc).__name__)
        raise NotHeard("I could not read that recording. Try again, or type it.") from exc
    finally:
        _EAR.release()
