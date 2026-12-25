"""The microphone's words (`heard`). The Mac's speech tool is played by a stand-in; the sounds are made here."""

import io
import json
import subprocess
import threading
import wave

import pytest
from fastapi.testclient import TestClient

from app import heard, main
from app.config import settings
from tests.test_chat_analyst import ready, storage  # noqa: F401 - an empty database


def sound(seconds=1.0, *, rate=heard.RATE, channels=1) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\0\0" * int(rate * seconds) * channels)
    return out.getvalue()


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """A Mac with the tool for US and British English. `calls`: what the tool was given, and the sound file as it stood then."""
    calls: list = []
    source = tmp_path / "hear.swift"
    source.write_text("// invented")
    monkeypatch.setattr(heard.sys, "platform", "darwin")
    monkeypatch.setattr(heard, "SOURCE", source)
    monkeypatch.setattr(heard, "_state", {})
    monkeypatch.setattr(heard, "_build", lambda: True)
    monkeypatch.setattr(heard, "sandbox_exec", lambda: "/invented/sandbox-exec")

    def run(argv, **kw):
        rest = argv[4:]
        if rest[0] == "--check":
            return subprocess.CompletedProcess(argv, 0, json.dumps({"ready": rest[1] != "en-IN"}), "")
        with open(rest[0], "rb") as f:
            calls.append({"argv": argv, "sound": f.read(), "told": kw["input"], "file": rest[0]})
        return subprocess.CompletedProcess(argv, 0, json.dumps({"text": " how many  TQs are late "}), "")

    monkeypatch.setattr(heard.subprocess, "run", run)
    assert heard.ready(wait=True) == ["en-US", "en-GB"]
    return calls


def test_the_words_come_back_and_the_sound_is_gone(mac, caplog):
    said = sound()
    assert heard.hear(said, "en-GB") == "how many TQs are late"
    call = mac[0]
    assert call["sound"] == said and "SAES" in call["told"] and call["argv"][-1] == "en-GB"
    assert "(deny network-outbound (remote tcp))" in call["argv"][2]
    with pytest.raises(FileNotFoundError):
        open(call["file"], "rb")
    assert "late" not in caplog.text


@pytest.mark.parametrize("bad,words", ((b"no sound", "could not be read"), (sound(rate=8000), "could not be read"), (sound(channels=2), "could not be read"), (sound(63), "one minute")))
def test_only_a_short_recording_of_the_right_kind_is_read(mac, bad, words):
    with pytest.raises(heard.NotHeard, match=words):
        heard.hear(bad, "en-US")
    assert not mac


def test_a_tool_that_fails_says_so_in_plain_words(mac, monkeypatch):
    for fault in (lambda argv, **kw: subprocess.CompletedProcess(argv, 4, "", "private words"), lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "no json", ""), lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "[]", "")):
        monkeypatch.setattr(heard.subprocess, "run", fault)
        with pytest.raises(heard.NotHeard, match="Try again, or type it"):
            heard.hear(sound(), "en-US")
    assert heard._EAR.acquire(blocking=False)  # the next one is not blocked by a fault
    heard._EAR.release()


def test_without_the_box_that_keeps_the_sound_here_nothing_is_read(mac, monkeypatch):
    monkeypatch.setattr(heard, "sandbox_exec", lambda: None)
    with pytest.raises(heard.NotHeard):
        heard.hear(sound(), "en-US")
    monkeypatch.setattr(heard, "_state", {})
    assert heard.ready(wait=True) == []


def test_no_mac_no_source_or_switched_off_means_no_microphone(mac, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "assistant_voice_enabled", False)
    assert heard.ready() == []
    monkeypatch.setattr(settings, "assistant_voice_enabled", True)
    assert heard.ready()
    monkeypatch.setattr(heard, "SOURCE", tmp_path / "none.swift")
    assert heard.ready() == []
    monkeypatch.setattr(heard.sys, "platform", "linux")
    assert heard.ready(wait=True) == []


def test_the_first_look_does_not_keep_the_screen_waiting(mac, monkeypatch):
    monkeypatch.setattr(heard, "_state", {})
    go = threading.Event()
    monkeypatch.setattr(heard, "_build", lambda: go.wait(5))
    assert heard.ready() == []
    go.set()
    next(t for t in threading.enumerate() if t.name == "voice-ready").join(5)
    assert heard.ready() == ["en-US", "en-GB"]


def test_the_route(mac, monkeypatch):
    with TestClient(main.app) as client:
        assert client.get("/api/assistant/voice").json() == {"languages": ["en-US", "en-GB"]}
        assert client.post("/api/assistant/voice?language=en-GB", content=sound()).json() == {"text": "how many TQs are late"}
        assert client.post("/api/assistant/voice?language=ur-PK", content=sound()).status_code == 200 and mac[-1]["argv"][-1] == "en-US"
        assert client.post("/api/assistant/voice", content=b"\0" * (heard.MOST_BYTES + 1)).status_code == 422
        assert client.post("/api/assistant/voice", content=b"").status_code == 422
        monkeypatch.setattr(settings, "assistant_voice_enabled", False)
        assert client.post("/api/assistant/voice", content=sound()).status_code == 404
