"""The signed-in load test's pure parts (scripts/load_test_users.py): the isolation judge.

The run itself builds a corpus and starts a server (too slow for the suite). What is held here is the part that decides
"leak or not": a wrong judge would report a clean run while a user reads a document outside their grants.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("load_test_users_under_test", SCRIPTS / "load_test_users.py")
ltu = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ltu)

WORLD = {
    "users": [
        {"n": 1, "id": "u1", "profile": "admin", "disciplines": [], "admin": True},
        {"n": 2, "id": "u2", "profile": "engineer", "disciplines": ["piping"], "admin": False},
        {"n": 3, "id": "u3", "profile": "no_grants", "disciplines": [], "admin": False},
    ],
    "doc_disc": {"d1": ["piping"], "d2": ["mechanical"]},
    "tq_owner": {"tq1": "u2"}, "sheets": [], "standards": [],
}


def ctx():
    return ltu.Ctx(WORLD, 1, 7)


def test_readable_follows_the_grants_and_admin_reads_all():
    c = ctx()
    u = {x["n"]: x for x in WORLD["users"]}
    assert c.readable(u[2], "d1") is True
    assert c.readable(u[2], "d2") is False
    assert c.readable(u[1], "d2") is True
    assert c.readable(u[3], "d1") is False


def test_an_unregistered_document_is_not_judged_by_guess():
    c = ctx()
    assert c.readable({"n": 2, "disciplines": ["piping"], "admin": False}, "d-new") is None


def test_uploads_are_judged_by_the_discipline_they_were_given_to():
    c = ctx()
    c.uploaded["d-new"] = {"mechanical"}
    piping = {"n": 2, "disciplines": ["piping"], "admin": False}
    assert c.readable(piping, "d-new") is False
    assert "d-new" in c.foreign_docs(piping)


def test_document_ids_are_found_anywhere_in_an_answer():
    out: set[str] = set()
    ltu.collect_document_ids({"a": [{"document_id": "x", "b": {"standard_document_id": "y"}}], "document_id": "z"}, out)
    assert out == {"x", "y", "z"}
