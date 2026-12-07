"""Owner's correction C.5 (6 Dec 2026): a part of a contract is never suggested as a contractor submittal (`role_suggestion_guard`),
on every path that offers, serves or writes a suggestion; a person's own choice is never overruled; the guard writes nothing.

Invented documents and words only: no client identifier, no real text. Each rule has a test that a planted fault breaks (named in the
test's own note). Split from test_o14_contract_applicability.py (file size)."""

from __future__ import annotations

import json

import pytest

from app import db
from tests.test_aim_method_helpers import _doc, open_aim_db


@pytest.fixture
def conn(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


# ---- C.5: a part of a contract is never suggested as a contractor submittal ----------------------------------------------------


@pytest.fixture
def loose(conn):
    """Two role-less papers whose kind reads "procedure": one carries a contract part's label on its first page, one does not."""
    with conn:
        for d, first in (("doc_ca_sched", "SCHEDULE \"Q\" - ATTACHMENT 2\nInvented inspection procedure\n"),
                         ("doc_ca_proc", "INSPECTION PROCEDURE\nInvented steps of an inspection\n")):  # fmt: skip
            _doc(conn, d, f"{d}.pdf", "CONTRACTOR_SUBMITTAL", {1: first})
            conn.execute(
                "UPDATE document_classification SET document_role = NULL WHERE document_id = ?",
                (d,),
            )
            conn.execute(
                "INSERT INTO document_kinds (document_id, kind, state, evidence, router_version, routed_at)"
                " VALUES (?, 'procedure', 'suggested', ?, '1', 'x')",
                (
                    d,
                    json.dumps(
                        {
                            "role_suggestion": {
                                "role": "CONTRACTOR_SUBMITTAL",
                                "basis": "kind",
                                "kind": "procedure",
                            }
                        }
                    ),
                ),
            )
    return conn


def test_the_one_click_offer_never_groups_a_contract_part_as_a_submittal(loose):
    """Planted fault: the guard removed from `pending_groups` (the schedule's attachment offered as a contractor submittal)."""
    from app.api import upload_role_suggestion as U

    class All:
        is_admin = True

        def may_read(self, _d):
            return True

    roles = {
        d: g["role"] for g in U.pending_groups(loose, All()) for d in g["document_ids"]
    }
    assert roles == {
        "doc_ca_sched": "CONTRACT_DOCUMENT",
        "doc_ca_proc": "CONTRACTOR_SUBMITTAL",
    }
    # the group says WHY its role differs from a loose paper of the same kind, so the screen never claims two roles for one look
    flags = {g["role"]: g["contract_part"] for g in U.pending_groups(loose, All())}
    assert flags == {"CONTRACT_DOCUMENT": True, "CONTRACTOR_SUBMITTAL": False}


def test_the_one_click_offer_reads_nothing_of_a_paper_the_caller_may_not_read(
    loose, monkeypatch
):
    """Reviewer A of #2145: access first. Planted fault: the contract-part check run on every role-less paper before the caller's
    access is applied (it reads the first page of a paper the caller may not read)."""
    from app import role_suggestion_guard as G
    from app.api import upload_role_suggestion as U

    asked: list[str] = []
    real = G.contract_part_ids
    monkeypatch.setattr(
        G, "contract_part_ids", lambda c, ids: (asked.extend(ids), real(c, ids))[1]
    )

    class OnlyProc:
        is_admin = False

        def may_read(self, d):
            return d == "doc_ca_proc"

    groups = U.pending_groups(loose, OnlyProc())
    assert "doc_ca_sched" not in asked and "doc_ca_proc" in asked
    assert {d for g in groups for d in g["document_ids"]} == {"doc_ca_proc"}


def test_the_served_suggestion_of_a_contract_part_is_a_contract_document(loose):
    """Planted fault: the guard removed from `doc_router.of_documents` (the stored submittal suggestion served as it was)."""
    from app import doc_router

    served = doc_router.of_documents(["doc_ca_sched", "doc_ca_proc"])
    said = {
        d: v["document_kind_evidence"].get("role_suggestion", {}).get("role")
        for d, v in served.items()
    }
    assert said == {
        "doc_ca_sched": "CONTRACT_DOCUMENT",
        "doc_ca_proc": "CONTRACTOR_SUBMITTAL",
    }
    assert served["doc_ca_sched"]["document_kind_evidence"]["role_suggestion"][
        "why"
    ].startswith("a part of a contract")


def test_a_stored_contract_kind_keeps_its_evidence_but_not_a_submittal_suggestion(
    loose,
):
    """Planted fault: the served evidence of a paper whose stored kind is a contract (served as stored) keeps the page's
    "contractor submittal" suggestion."""
    from app import doc_router

    stored = {"cue": "router", "role_suggestion": {"role": "CONTRACTOR_SUBMITTAL", "basis": "page", "page": "review",
                                                   "kind": "contract", "kind_says": "CONTRACT_DOCUMENT"}}  # fmt: skip
    with loose:
        loose.execute(
            "UPDATE document_kinds SET kind = 'contract', evidence = ? WHERE document_id = 'doc_ca_proc'",
            (json.dumps(stored),),
        )
    got = doc_router.of_documents(["doc_ca_proc"])["doc_ca_proc"]
    assert (
        got["document_kind"] == "contract"
        and got["document_kind_evidence"]["cue"] == "router"
    )
    offer = got["document_kind_evidence"]["role_suggestion"]
    assert (offer["role"], offer["page"], offer["instead_of"]) == (
        "CONTRACT_DOCUMENT",
        "review",
        "CONTRACTOR_SUBMITTAL",
    )


def test_the_written_suggestion_of_a_contract_part_is_a_contract_document(
    loose, monkeypatch
):
    """Planted fault: the guard removed from `document_kind.suggest_kind_and_role`."""
    from app import document_kind
    from app.config import settings

    monkeypatch.setattr(settings, "upload_role_suggestion_enabled", True)
    monkeypatch.setattr(
        document_kind, "upload_context", lambda _d: "review"
    )  # uploaded on the review page: "submittal" by page
    assert (
        document_kind.suggest_kind_and_role("doc_ca_sched")["role"]
        == "CONTRACT_DOCUMENT"
    )
    assert (
        document_kind.suggest_kind_and_role("doc_ca_proc")["role"]
        == "CONTRACTOR_SUBMITTAL"
    )


def test_a_persons_choice_is_never_overruled(loose):
    from app import role_suggestion_guard as G

    with loose:
        loose.execute(
            "UPDATE document_kinds SET state = 'confirmed' WHERE document_id = 'doc_ca_sched'"
        )
    offer = {"role": "CONTRACTOR_SUBMITTAL", "basis": "kind", "kind": "procedure"}
    assert (
        G.guarded(loose, "doc_ca_sched", offer) == offer
    )  # an engineer confirmed it is a procedure, not a contract part
    assert G.guarded(loose, "doc_ca_proc", {"role": "COMPANY_STANDARD"}) == {
        "role": "COMPANY_STANDARD"
    }
    db.reset_connection()


def _rows(table):
    return [
        tuple(r) for r in db.connect().execute(f"SELECT * FROM {table} ORDER BY 1, 2")
    ]


def test_the_suggestion_guard_writes_no_role_and_no_document(loose, monkeypatch):
    """Review of #2145 (send gate): every C.5 path is read-only for roles. `document_classification` (every column) and `documents`
    are the same before and after the guard, the one-click groups, the served evidence and the written suggestion, on a contract
    part that holds a stored submittal suggestion. The kind row's evidence is not compared: `suggest_kind_and_role` wrote it before
    this change too. Planted fault: `classification.set_role(...)` called inside `guarded`."""
    from app import doc_router, document_kind
    from app import role_suggestion_guard as G
    from app.api import upload_role_suggestion as U
    from app.config import settings

    class All:
        is_admin = True

        def may_read(self, _d):
            return True

    monkeypatch.setattr(settings, "upload_role_suggestion_enabled", True)
    monkeypatch.setattr(document_kind, "upload_context", lambda _d: "review")
    ids = ["doc_ca_sched", "doc_ca_proc"]
    tables = ("document_classification", "documents")
    before = {t: _rows(t) for t in tables}
    assert {r[0] for r in before["document_classification"]} >= set(
        ids
    )  # role-less rows exist, so a role write would show
    assert G.contract_part_ids(loose, ids).keys() == {
        "doc_ca_sched"
    }  # the fixture holds a contract part ...
    offer = json.loads(
        loose.execute(
            "SELECT evidence FROM document_kinds WHERE document_id = 'doc_ca_sched'"
        ).fetchone()[0]
    )["role_suggestion"]
    assert (
        offer["role"] == "CONTRACTOR_SUBMITTAL"
    )  # ... with a stored submittal suggestion
    for d in ids:
        G.guarded(loose, d, dict(offer))
    U.pending_groups(loose, All())
    doc_router.of_documents(ids)
    for d in ids:
        document_kind.suggest_kind_and_role(d)
    assert {t: _rows(t) for t in tables} == before
    db.reset_connection()
