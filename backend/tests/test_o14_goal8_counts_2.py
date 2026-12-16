"""Goal 8, second round: the independent check of the live app found three count faults in Chat. Invented documents, people and
values only; no model, no network.

Acceptance points, written before the code:
  C1 ONE BOUNDARY: "how many documents" in Chat, the Documents page's register (its All button), the coverage's counts by kind,
     the library-count tool and the one total (`document_register_list.total`) say the same number; a merged file kept as the
     original is left out of all of them, and Chat says so ("not counting 1 merged copy"), never "still being read";
  C2 LIST THEM: "how many contractor submittals, list them" names every counted document (the same set that was counted: listed
     number = stated number); past the cap it names the first 50 and says how many more and where all of them are, so listed +
     rest = stated; the named ids go with the answer, so a revoked grant withholds the stored answer;
  C3 DISCIPLINE AND STATUS: a count narrowed by one recorded discipline or issue status ("how many mechanical datasheets", "how
     many documents with status IFR") and a breakdown by either ("documents by discipline", a chart of it, counted by code) are
     answered by code, the breakdown adding up to the total; words that are no recorded value are left to the normal answer;
  C4 ACCESS NARROWS: a narrow person's counts, lists and breakdowns cover only the documents they may open; a document outside
     their grants is never counted and never named (an intersection, never a union).
"""

from __future__ import annotations

import json

import pytest

from app import (
    access,
    chat,
    chat_counts,
    chat_visual_blocks,
    classification,
    claude_approved,
    db,
)
from app import chat_library_counts as LC
from app import document_register_list as L
from app.config import settings

NOW = "2026-12-16T00:00:00Z"

#: invented library: (id, register kind, role, discipline, issue status, granted to the narrow person)
DOCS = (
    *((f"sub{i}", "datasheet", "CONTRACTOR_SUBMITTAL", "Mechanical" if i < 3 else "Piping", "IFR" if i < 2 else "IFA", i < 2)
      for i in range(5)),
    *((f"pr{i}", "procedure", None, "mechanical", None, i < 1) for i in range(60)),
    ("ctr0", "contract", "CONTRACT_DOCUMENT", None, None, True),
    ("hid0", "datasheet", "CONTRACTOR_SUBMITTAL", "Mechanical", "IFR", False),  # outside the narrow person's grants
)
MERGED = "mrg0"  # a merged file kept as the original: its parts are counted, it is not


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "counts2.sqlite")
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    db.reset_connection()
    db.init_db()
    with db.connect() as conn:
        for uid, role_id, kind in (("u-admin", "role-adm", "capability"), ("u-narrow", "role-narrow", "discipline")):
            conn.execute("INSERT INTO users (id,email,display_name,password_hash,created_at) VALUES (?,?,?,?,?)",
                         (uid, f"{uid}@invented.test", uid, "h", NOW))
            conn.execute("INSERT OR IGNORE INTO roles (id,name,description,kind,created_at) VALUES (?,?,?,?,?)",
                         (role_id, "admin" if kind == "capability" else "Invented discipline", "x", kind, NOW))
            conn.execute("INSERT INTO user_roles (user_id,role_id,granted_at) VALUES (?,?,?)", (uid, role_id, NOW))
        rows = [*DOCS, (MERGED, None, None, None, None, True)]
        for doc, kind, role, discipline, status, narrow in rows:
            conn.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at)"
                         " VALUES (?,?,?,1,?,?,1,?)", (doc, f"INV-FILE-{doc}.pdf", f"sha-{doc}", f"{doc}.pdf",
                                                       "split_into_parts" if doc == MERGED else "ready", NOW))
            if kind or role or discipline or status:
                conn.execute("INSERT INTO document_classification (document_id,register_kind,document_role,discipline,issue_status,"
                             "suggested_by) VALUES (?,?,?,?,?,'rules')", (doc, kind, role, discipline, status))
            for role_id in ("role-adm", *(("role-narrow",) if narrow else ())):
                conn.execute("INSERT INTO document_role_access (document_id,role_id,permission,granted_at) VALUES (?,?,'read',?)",
                             (doc, role_id, NOW))
    yield
    db.reset_connection()


def scope(uid: str) -> access.AccessScope:
    return access.scope_for_user(uid)


def said(question: str, uid: str = "u-admin") -> dict:
    out = chat_counts.answer(question, allowed_document_ids=scope(uid).allowed_document_ids)
    assert out is not None, question
    return out


def listed_names(text: str) -> list[str]:
    return [line.split(". ", 1)[1] for line in text.splitlines() if line[:1].isdigit() and ". " in line]


# ------------------------------------------------------------------------------------------------ C1


def test_c1_every_total_says_the_documents_pages_number_and_says_what_it_leaves_out():
    s = scope("u-admin")
    assert MERGED in s.allowed_document_ids
    one = L.total(s.allowed_document_ids)
    register_all = next(b["count"] for b in L.listing(s)["buttons"] if b["id"] == "all")
    coverage = sum(r["count"] for r in classification.coverage(s)["by_kind"])
    tool = LC.counts(s.allowed_document_ids)["documents"]
    text = said("how many documents do we hold")["answer"]
    assert one["documents"] == register_all == coverage == tool == len(DOCS)
    assert text.startswith(f"{len(DOCS)} documents you may open, not counting 1 merged copy kept as the original")
    assert "still being read" not in text  # the merged file is not "being read": it is left out, and said so
    assert "not counting 1 merged copy" in LC.counts(s.allowed_document_ids)["boundary"]


def test_c1_planted_fault_a_count_over_the_raw_grants_is_caught():
    """The old count (every document of the grants) is one more than the one total: the test above would fail on it."""
    s = scope("u-admin")
    with db.connect() as conn:
        raw = conn.execute(f"SELECT COUNT(*) FROM documents WHERE id IN ({','.join('?' * len(s.allowed_document_ids))})",
                           sorted(s.allowed_document_ids)).fetchone()[0]
    assert raw == L.total(s.allowed_document_ids)["documents"] + 1


# ------------------------------------------------------------------------------------------------ C2


def test_c2_list_them_names_every_counted_document_and_the_count_matches():
    out = said("How many contractor submittals, list them")
    text = out["answer"]
    assert text.startswith("6 contractor submittals you may open")
    names = listed_names(text)
    assert "All 6, by name:" in text and len(names) == 6
    assert sorted(names) == sorted(f"INV-FILE-{d}.pdf" for d in ("sub0", "sub1", "sub2", "sub3", "sub4", "hid0"))
    assert out["derived_document_ids"] == sorted(["sub0", "sub1", "sub2", "sub3", "sub4", "hid0"])
    assert chat_counts.asked("list the contractor submittals") is None  # no count word: the records and library list answers


def test_c2_past_the_cap_the_rest_is_counted_and_pointed_to():
    text = said("how many procedures? list them all")["answer"]
    assert text.startswith("60 documents you may open are recorded as procedures.")
    names = listed_names(text)
    assert len(names) == chat_counts.LIST_CAP == 50
    assert "50 of the 60, by name:" in text
    assert "... and 10 more, not listed here: all 60 are on the Documents page: press the \"Procedure\" button." in text
    assert len(names) + 10 == 60


def test_c2_a_stored_list_is_withheld_when_a_grant_is_revoked():
    allowed = scope("u-narrow").allowed_document_ids
    conv = chat.create_conversation("counts")
    out = chat.ask(conv["id"], "how many contractor submittals, list them", allowed_document_ids=allowed, model="local")
    assert out["answer"].startswith("2 contractor submittals you may open") and len(listed_names(out["answer"])) == 2
    kept = [m for m in chat.get_messages(conv["id"], allowed_document_ids=allowed) if m["role"] == "assistant"][-1]
    assert "INV-FILE-sub0.pdf" in kept["text"]
    gone = [m for m in chat.get_messages(conv["id"], allowed_document_ids=allowed - {"sub0"}) if m["role"] == "assistant"][-1]
    assert gone["text"] == chat.WITHHELD_TEXT and "INV-FILE" not in json.dumps(gone)


def test_c2_a_blocked_file_is_counted_never_named_and_the_numbers_still_add_up():
    with db.connect() as conn:
        conn.execute("UPDATE documents SET sha256 = ? WHERE id = 'sub3'", ("ab" * 32,))
    claude_approved.block_file_path().write_text(json.dumps({"blocked_sha256": ["ab" * 32]}), encoding="utf-8")
    out = said("how many contractor submittals, list them")
    text = out["answer"]
    assert text.startswith("6 contractor submittals you may open") and "5 of the 6, by name:" in text
    assert "1 more is counted but not named here: withheld by the block list." in text
    assert len(listed_names(text)) == 5 and "INV-FILE-sub3" not in text and "sub3" not in out["derived_document_ids"]


# ------------------------------------------------------------------------------------------------ C3


def test_c3_a_count_narrowed_by_a_recorded_discipline_or_status():
    mech = said("how many mechanical datasheets")["answer"]
    # sub0..sub2 and hid0 are Mechanical datasheets; the 60 procedures are "mechanical" too but not datasheets
    assert mech.startswith('4 documents you may open whose discipline is recorded as "mechanical" are recorded as datasheets.')
    assert said("how many documents with status IFR")["answer"].startswith(
        '3 documents you may open whose status is recorded as "IFR"')
    assert said("how many mechanical documents")["answer"].startswith(
        '64 documents you may open whose discipline is recorded as "mechanical"')  # one value, whatever its letter case
    listed = said("how many piping submittals, list them")["answer"]
    assert listed_names(listed) == ["INV-FILE-sub3.pdf", "INV-FILE-sub4.pdf"]


@pytest.mark.parametrize("question", [
    "how many documents with one figure",  # no recorded value: content, for the documents
    "how many electrical documents",  # a discipline nobody recorded
    "how many mechanical piping documents",  # two values: not one narrowing
])  # fmt: skip
def test_c3_words_that_are_no_recorded_value_are_left_to_the_normal_answer(question):
    assert chat_counts.answer(question, allowed_document_ids=scope("u-admin").allowed_document_ids) is None


@pytest.mark.parametrize("question, field", [
    ("how many documents by discipline", "discipline"),
    ("bar chart of the documents by issue status", "status"),
])
def test_c3_a_breakdown_by_discipline_or_status_is_counted_by_code_and_adds_up(question, field):
    allowed = scope("u-admin").allowed_document_ids
    result = LC.answer(question, allowed_document_ids=allowed)
    assert result is not None and "cannot" not in result["answer"].lower()
    rows = LC.counts(allowed)[f"by_{field}"]
    assert sum(r["count"] for r in rows) == len(DOCS)
    if field == "discipline":
        assert {r["label"]: r["count"] for r in rows} == {"mechanical": 64, "Piping": 2, "no discipline recorded": 1}
    else:
        assert {r["label"]: r["count"] for r in rows} == {"IFR": 3, "IFA": 3, "no status recorded": 61}
    chat_visual_blocks.finalize_result(result, [])
    assert [c["state"] for c in result["visual_checks"] if c.get("hash")] == ["counted"]
    tool = LC.tool_text(LC.counts(allowed))
    assert "By discipline (as the register records it): mechanical 64" in tool and "By issue status" in tool


# ------------------------------------------------------------------------------------------------ C4


def test_c4_a_narrow_person_gets_only_their_documents_in_counts_lists_and_breakdowns():
    s = scope("u-narrow")
    assert "hid0" not in s.allowed_document_ids
    total = said("how many documents", "u-narrow")["answer"]
    assert total.startswith("4 documents you may open, not counting 1 merged copy")  # sub0, sub1, pr0, ctr0
    listed = said("how many contractor submittals, list them", "u-narrow")
    assert listed_names(listed["answer"]) == ["INV-FILE-sub0.pdf", "INV-FILE-sub1.pdf"]
    assert said("how many documents with status IFR", "u-narrow")["answer"].startswith('2 documents you may open whose status')
    rows = {r["label"]: r["count"] for r in LC.counts(s.allowed_document_ids)["by_discipline"]}
    assert rows == {"Mechanical": 3, "no discipline recorded": 1}  # one value whatever its letter case; the hidden one not counted
    everything = json.dumps([said(q, "u-narrow") for q in ("how many documents, list them", "how many mechanical documents")])
    assert "hid0" not in everything
