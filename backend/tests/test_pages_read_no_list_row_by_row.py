"""Opening a query, and the calls beside it, fetch no list of the whole library row by row (28 Dec 2026: one query took 11 s in the middle and
33 s at worst while replies were being written, because Python gives its turn away at every row it fetches). Invented papers and mail.

  P1 the rows a page fetches do not grow with the library;
  P2 the lists read at once hold the same papers, in the same order;
  P3 the words of a type are looked up once for each type, not for each paper."""

from __future__ import annotations

import sqlite3
from functools import partial

import pytest

from app import access, applicability, dashboard_insight, db, document_index, document_register, document_register_list, money_terms, other_edition, standards
from app import technical_queries as tq
from app import technical_query_contracts, technical_query_named, technical_query_revisions, technical_query_rulings
from app.access import ADMIN_CAPABILITY, AccessScope
from app.aim_review import kept_out_books
from app.api import technical_queries as api
from app.api import technical_query_approval as approval
from tests.test_tq_g_feature_off import REVIEWER, on, storage  # noqa: F401 - storage is the autouse database fixture
from tests.test_technical_queries import envelope

ROLES = ("CONTRACT_DOCUMENT", "COMPANY_STANDARD", None)


def _papers(first: int, last: int) -> None:
    with db.connect() as conn:
        for i in range(first, last):
            doc = f"p{i:04d}"
            conn.execute(
                "INSERT INTO documents(id, filename, sha256, size_bytes, stored_path, uploaded_at, status, page_count, indexed_at)"
                " VALUES (?, ?, ?, 1, 'x', '2026-12-25', 'ready', 1, '2026-12-25')",
                (doc, f"9999-ZZ-DW-{i:04d}.pdf", doc),
            )
            conn.execute("INSERT INTO pages(document_id, page_no, text, char_count, batch_no) VALUES (?, 1, 'Invented words of a paper.', 9, 0)", (doc,))
            conn.execute(
                "INSERT INTO document_classification(document_id, document_role, document_number, title, suggested_by) VALUES (?, ?, ?, ?, 'test')",
                (doc, ROLES[i % 3], f"9999-ZZ-DW-{i:04d}", f"Invented title {i}"),
            )


def _query() -> str:
    data = envelope("m-rows")
    data.update(provider_thread_id="m-rows", subject="PRJ-ABC-OWN-TQ-90013 - see 9999-ZZ-DW-0004")
    item, _ = tq.import_message(data, "u1", False, False)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO query_evidence(id, query_id, document_id, page_start, page_end, exact_quote, quote_hash, created_at) VALUES ('e1', ?, 'p0003', 1, 1, 'Invented words', 'h', ?)",
            (item["id"], tq.now()),
        )
        conn.execute("INSERT INTO query_drafts(id, query_id, version, answer, created_at) VALUES ('d1', ?, 1, 'Invented reply [S1].', '2026-01-01T00:00:00Z')", (item["id"],))
    return item["id"]


def _scope() -> AccessScope:
    with db.connect() as conn:
        every = frozenset(r[0] for r in conn.execute("SELECT id FROM documents"))
    return AccessScope("u1", every, capabilities=REVIEWER)


def _rows(call) -> int:
    """How many rows Python fetches in `call`, on this thread's connection; its second time, when what may be remembered is remembered."""
    call()
    conn, seen = db.connect(), [0]

    def counted(cursor, row):
        seen[0] += 1
        return sqlite3.Row(cursor, row)

    conn.row_factory = counted
    try:
        call()
    finally:
        conn.row_factory = sqlite3.Row
    return seen[0]


@pytest.fixture
def library(monkeypatch):
    on(monkeypatch)
    _papers(0, 60)


def test_p1_the_rows_of_a_page_do_not_grow_with_the_library(library):
    qid = _query()

    def lists(scope: AccessScope) -> None:
        every, conn = scope.allowed_document_ids, db.connect()
        applicability._library(every)
        dashboard_insight._say_held(conn, [])
        technical_query_rulings.same_query_reply_ids(conn, {"id": qid, "ref_type": "TQ", "ref_number": 90013})
        other_edition.others(conn, ["p0001"], every)
        money_terms.missing(AccessScope("a", every, capabilities=frozenset({ADMIN_CAPABILITY})))

    pages = {
        "query": lambda s: api.get_technical_query(qid, scope=s),
        "query, sign-in off": lambda s: api.get_technical_query(qid, scope=AccessScope(None, s.allowed_document_ids, unrestricted=True)),
        "clauses": lambda s: api.query_letter_clauses(qid, scope=s),
        "approval": lambda s: approval.reply_approval(qid, scope=s),
        "lists": lists,
        "who may read": lambda s: access.scope_for_user("u1"),
    }

    def rows_of_each() -> dict[str, int]:
        scope = _scope()
        return {name: _rows(partial(page, scope)) for name, page in pages.items()}

    small = rows_of_each()
    _papers(60, 300)
    large = rows_of_each()
    assert {name: large[name] - small[name] for name in pages if large[name] - small[name] > 24} == {}  # 240 more papers


def test_p2_the_same_papers_in_the_same_order(library):
    conn, every = db.connect(), _scope().allowed_document_ids
    plain = [r[0] for r in conn.execute("SELECT document_id FROM document_classification WHERE document_role = 'CONTRACT_DOCUMENT' ORDER BY document_id")]
    assert len(plain) == 20
    assert technical_query_contracts.contract_ids(every) == plain == list(technical_query_revisions._facts(conn, sorted(every)))
    assert [r["id"] for r in technical_query_named._candidates(conn, every)] == sorted(every)
    assert set(kept_out_books.named_books(conn, frozenset({"p0005"}))[0]) == {"id", "filename", "page_count", "document_number", "document_role", "committee", "title"}
    assert {r["id"] for r in kept_out_books.named_books(conn)} == every
    held = standards.selectable_standard_ids(allowed_document_ids=every)
    assert held == {f"p{i:04d}" for i in range(1, 60, 3)} and [r["id"] for r in applicability._library(every)] == sorted(held)
    assert not standards.selectable_standard_ids(allowed_document_ids=frozenset())
    assert document_index.titles(conn, every) == {}


def test_p3_a_type_is_looked_up_once_for_each_type(library, monkeypatch):
    asked: list = []
    real = document_register.button_of
    monkeypatch.setattr(document_register, "button_of", lambda kind, role: asked.append((kind, role)) or real(kind, role))
    every = set(_scope().allowed_document_ids)
    kinds = document_register_list._kinds(db.connect(), every)
    assert set(kinds) == every and len(asked) == len(set(asked)) <= 2 * len(ROLES)
