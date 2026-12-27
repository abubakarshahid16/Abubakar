"""Each step of a reply is kept beside the database (`technical_query_steps`, 27 Dec 2026). Invented papers only; no model."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import json

import pytest

from app import technical_query_steps as S
from app.config import settings
from tests.test_tq_direct import draft
from tests.test_tq_g_feature_off import storage  # noqa: F401
from tests.test_tq_second_reader import choice, full, on, point, sessions  # noqa: F401
from tests.test_wp009_tq_agent import library  # noqa: F401


@pytest.fixture
def folder(monkeypatch, tmp_path):
    monkeypatch.setattr(S.settings, "data_dir", tmp_path)
    return tmp_path / S.FOLDER


def test_each_session_is_one_step_with_its_words_and_pages(library, on, folder):
    first, points, second = full(choice(used=2)), json.dumps([point()]), full(choice())
    made = draft(*library, sessions(first, points, second))
    (path,) = folder.iterdir()
    kept = json.loads(path.read_text("utf-8"))
    assert [s["text"] for s in kept["steps"]] == [first, points, second] and kept["query"] == library[0]["id"]
    assert kept["steps"][0]["opened"] == [["spec", 1]]
    assert path.stat().st_mode & 0o077 == 0 and S.FOLDER not in json.dumps(made["result"]["answer"])


def test_two_writings_never_share_a_file(library, on, folder):
    for _ in range(2):
        draft(*library, sessions(full(choice()), "[]"))
    assert len(list(folder.iterdir())) == 2


def test_a_record_that_cannot_be_written_never_costs_the_reply(library, on, monkeypatch, tmp_path):
    (tmp_path / S.FOLDER).write_text("a file stands where the folder should be")
    monkeypatch.setattr(S.settings, "data_dir", tmp_path)
    assert "Plan 53B is required" in draft(*library, sessions(full(choice()), "[]"))["result"]["answer"]


def test_broken_characters_and_odd_ids_are_kept(folder):
    from app.claude_session import Answer

    class Reader:
        def __init__(self):
            self.opened = set()

    S.kept("../odd id", lambda *a, **k: Answer(text="a \ud800 b"))("s", "t", Reader(), step="x")
    (path,) = folder.iterdir()
    assert path.parent == folder and json.loads(path.read_text("utf-8"))["steps"][0]["text"].startswith("a ")
    assert settings is S.settings
