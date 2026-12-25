"""The abbreviation lists of a library that grows (25 Dec 2026): a question never reads the library's text again.

With more papers than a fixed limit, every search threw out the lists it was about to need and read 650,000 passages inside the server."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app import acronyms, db, helper_process, live_guard, search
from app.config import settings
from app.db import connect

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import backup_data  # noqa: E402

WORDS = "alpha bravo carbon delta echo foxtrot golf hotel iron joint kilo lead metal nickel".split()


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    from app import fts_index

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "startup_warmup", True)
    monkeypatch.setattr(live_guard, "is_server_process", lambda: True)
    db.reset_connection()
    db.init_db()
    fts_index.ensure_schema()
    acronyms.reset_cache()
    yield
    if acronyms._warm_thread is not None:
        acronyms._warm_thread.join(20)
    acronyms.reset_cache()
    db.reset_connection()


@pytest.fixture
def read(monkeypatch) -> list[str]:
    """The papers whose text was read, in order."""
    out, real = [], acronyms.read_document_map
    monkeypatch.setattr(acronyms, "read_document_map", lambda d: out.append(d) or real(d))
    monkeypatch.setattr(helper_process.LOOKUP, "run", lambda fn, *a: fn(*a))  # counted here, not in the helper process
    return out


def _phrase(n: int) -> tuple[str, str]:
    """An invented abbreviation of its own for each paper."""
    words = [WORDS[n % 14], WORDS[n // 14 % 14], WORDS[n // 196 % 14], "zinc"]
    return "".join(w[0] for w in words).upper(), " ".join(words)


def _add(n: int, *, ordinal: int = 0, phrase: int | None = None) -> str:
    doc = f"p{n:05d}"
    short, long = _phrase(n if phrase is None else phrase)
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at)"
            " VALUES (?, ?, ?, 1, 'x', 'ready', 't')",
            (doc, f"{doc}.pdf", doc),
        )
        conn.execute(
            "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash, retrievable)"
            " VALUES (?, ?, 'f', ?, 1, 1, ?, 8, 'h', 1)",
            (f"{doc}-{ordinal}", doc, ordinal, f"The {long} ({short}) applies."),
        )
    return doc


def _restart() -> None:
    acronyms.reset_cache()


def _ask(papers) -> dict:
    return acronyms.harvest(allowed_document_ids=frozenset(papers))


def test_more_papers_than_the_old_limit_are_each_read_once(read):
    papers = [_add(n) for n in range(4_300)]  # the limit was 4,096
    assert acronyms.warm_all() == len(papers)
    for scope in (papers, papers[:-1], papers[1:]):
        assert len(_ask(scope)) > 1_000
    assert acronyms.warm_all() == 0
    assert len(read) == len(papers)
    _restart()
    assert len(_ask(papers)) > 1_000
    assert len(read) == len(papers), "a restart read the library again"


def test_after_a_restart_only_a_changed_or_new_paper_is_read(read):
    papers = [_add(n) for n in range(5)]
    before = _ask(papers)
    _restart()
    read.clear()
    assert _ask(papers) == before and read == []
    _add(2, ordinal=1, phrase=90)
    papers.append(_add(6))
    _restart()
    after = _ask(papers)
    assert sorted(read) == ["p00002", "p00006"]
    assert _phrase(90)[0] in after and _phrase(6)[0] in after


def test_a_question_does_not_read_many_papers_itself(read, monkeypatch):
    monkeypatch.setattr(acronyms, "READ_IN_A_QUESTION", 2)
    started = []
    monkeypatch.setattr(acronyms, "warm_in_background", lambda: started.append(1) or True)
    papers = [_add(n) for n in range(5)]
    assert _ask(papers[:2]).keys() == {_phrase(0)[0], _phrase(1)[0]} and not started  # few: read at once
    left_out = acronyms.left_out()
    assert _ask(papers).keys() == {_phrase(0)[0], _phrase(1)[0]}  # what is known is used
    assert len(read) == 2 and started and acronyms.left_out() > left_out
    acronyms.warm_all()
    left_out = acronyms.left_out()
    assert len(_ask(papers)) == 5 and acronyms.left_out() == left_out


@pytest.mark.parametrize("server, warm", [(False, True), (True, False)])
def test_without_a_background_to_wait_for_everything_is_read_at_once(read, monkeypatch, server, warm):
    monkeypatch.setattr(acronyms, "READ_IN_A_QUESTION", 2)
    monkeypatch.setattr(live_guard, "is_server_process", lambda: server)
    monkeypatch.setattr(settings, "startup_warmup", warm)
    papers = [_add(n) for n in range(5)]
    assert len(_ask(papers)) == 5 and len(read) == 5
    assert acronyms._file().exists() is server, "only the server writes the file"


def test_a_search_made_without_some_papers_is_not_kept(monkeypatch):
    monkeypatch.setattr(acronyms, "READ_IN_A_QUESTION", 1)
    monkeypatch.setattr(acronyms, "warm_in_background", lambda: True)
    monkeypatch.setattr(search, "SEARCH_CACHE_SECONDS", 60.0)
    search.clear_search_cache()
    papers = frozenset(_add(n) for n in range(4))

    def ask():
        return search.search(_phrase(3)[0], rerank=False, dense=False, allowed_document_ids=papers)

    ask()
    assert not ask().get("cached") and not search._fields
    acronyms.warm_all()
    ask()
    assert ask().get("cached") is True
    search.clear_search_cache()


@pytest.mark.parametrize("damage", ["cut", "noise", "line", "empty", "rules", "database"])
def test_a_damaged_or_foreign_file_is_read_again_from_the_text(read, monkeypatch, damage):
    papers = [_add(n) for n in range(4)]
    before = _ask(papers)
    file = acronyms._file()
    whole = file.read_bytes()
    if damage == "cut":
        file.write_bytes(whole[:-9])
    elif damage == "noise":
        file.write_bytes(whole.replace(b"\n", b"\n\xff\xfe[1, 2]\n{}\nnull\n", 2))
    elif damage == "line":
        file.write_bytes(whole.replace(b"\n[", b"\n[1, 2]\n{}\nnull\nnot json [", 1))
    elif damage == "empty":
        file.write_bytes(b"")
    elif damage == "rules":
        monkeypatch.setattr(acronyms, "_RULES", "another")
    else:
        file.write_bytes(whole.replace(b"t.sqlite", b"u.sqlite"))
    read.clear()
    _restart()
    assert _ask(papers) == before
    assert len(read) == 1 if damage in ("cut", "line") else read
    _restart()
    read.clear()
    assert _ask(papers) == before and read == [], "the repaired file was not kept"


def test_a_paper_that_is_gone_leaves_the_file():
    papers = [_add(n) for n in range(3)]
    acronyms.warm_all()
    with connect() as conn:
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (papers[1],))
    acronyms.warm_all()
    assert papers[1] not in acronyms._file().read_text() and papers[2] in acronyms._file().read_text()


def test_old_lines_do_not_grow_without_end(monkeypatch):
    monkeypatch.setattr(acronyms, "STALE_LINES", 3)
    _add(0)
    for n in range(1, 12):
        _add(0, ordinal=n)
        acronyms.warm_all()
        assert len(acronyms._file().read_text().splitlines()) <= 1 + 1 + 3


def test_a_folder_that_cannot_be_written_changes_no_answer(tmp_path, caplog):
    (tmp_path / "acronym_maps").write_text("in the way")
    papers = [_add(n) for n in range(5)]
    assert len(_ask(papers)) == 5
    assert caplog.text.count("not saved") == 1


def test_the_backup_leaves_the_file_out():
    assert acronyms._file().parent.name in backup_data.DERIVED_FOLDERS


def test_a_paper_forgotten_while_its_list_is_saved_fails_no_question(monkeypatch):
    papers = [_add(n) for n in range(2)]
    _ask(papers[:1])
    real = acronyms._save

    def forgotten(document_id=None):  # the background tidies up right before the line is written
        acronyms._doc_cache.pop((str(settings.db_path), document_id), None)
        return real(document_id)

    monkeypatch.setattr(acronyms, "_save", forgotten)
    assert len(_ask(papers)) == 2


def test_a_list_read_while_its_paper_was_changing_is_not_kept(monkeypatch):
    papers = [_add(0), _add(1)]
    _add(0, ordinal=1, phrase=50)
    real = acronyms.read_document_map

    def read(doc):
        with connect() as conn:
            conn.execute("UPDATE chunks SET retrievable = 0 WHERE id = 'p00000-1'")
        return real(doc)

    monkeypatch.setattr(acronyms, "read_document_map", read)
    _ask(papers)
    monkeypatch.setattr(acronyms, "read_document_map", real)
    with connect() as conn:
        conn.execute("UPDATE chunks SET retrievable = 1 WHERE id = 'p00000-1'")
    _restart()
    assert _phrase(50)[0] in _ask(papers)
