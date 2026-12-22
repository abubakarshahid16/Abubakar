"""The two steps of the settings-leak check, run in file order in ONE process by
`test_n8_settings_isolation.py` (not collected by name: this file does not match `test_*.py`)."""

from __future__ import annotations

from pathlib import Path

from app.config import settings

_FIELDS = ("db_path", "match_enabled", "startup_warmup", "allowed_hosts", "upload_dir")
_ORIGINAL: dict = {}


def test_a_aaa_changes_settings_without_restoring_them():
    _ORIGINAL.update({n: getattr(settings, n) for n in _FIELDS})
    settings.db_path = Path("/nonexistent/live.sqlite")
    settings.match_enabled = not settings.match_enabled
    settings.startup_warmup = not settings.startup_warmup
    settings.upload_dir = Path("/nonexistent/uploads")
    settings.allowed_hosts = "elsewhere.invalid"
    assert settings.db_path != _ORIGINAL["db_path"]


def test_b_the_next_test_sees_the_original_values():
    assert _ORIGINAL, "step a did not run first in this process"
    for name in _FIELDS:
        assert getattr(settings, name) == _ORIGINAL[name], name
