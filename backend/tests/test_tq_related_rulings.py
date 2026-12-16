"""An earlier COMPANY reply reaches a RELATED item (independent score of seven real clean letters, 16 Dec 2026: two items of a query set
were drafted without the COMPANY ruling another item of the same set already had):

  * another query's returned reply form is an earlier reply for EVERY caller of `technical_query_rulings.find` (the evidence job, the
    local draft's lines, a draft with documents ticked), not only the app's own selection, once it is filed into the library (an
    unfiled one stays out of search and the draft says the number is not held); a lane that does not give it to the draft says so
    beside it; this query's own attachment never is;
  * a request of several numbered items is matched ITEM BY ITEM (each item with its lead line), both for the library replies and for
    the earlier query records: held to the whole list's key words, an earlier query on one item's subject never matched.
Readability and the benchmark hold-out are unchanged. Invented numbers and words only; no model, no network."""

from __future__ import annotations

from app import db
from app import technical_queries as tq
from app import technical_query_rulings as R
from tests.test_tq_earlier_rulings import (
    OLD,
    PRE,
    VIS,
    _library_reply,
    _query,
    _sent_reply,
)
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    on,
    storage,
)


def _attach(query_id: str, document_id: str) -> None:
    with db.connect() as conn:
        message = conn.execute("SELECT id FROM query_messages WHERE query_id=?", (query_id,)).fetchone()[0]
        conn.execute("UPDATE query_attachments SET document_id=? WHERE message_id=?", (document_id, message))


def test_another_querys_returned_reply_form_is_an_earlier_reply_for_every_caller_and_the_own_attachment_never(monkeypatch):
    on(monkeypatch)
    _library_reply("d-returned", OLD)
    earlier = _query("m-old", f"{PRE}TQ-90001 - PIP_Invented rating", "Which invented rating applies?")
    _attach(earlier["id"], "d-returned")  # another query's mail carried the earlier form, returned with COMPANY's reply filled in
    new = _query("m-new", f"{PRE}TQ-90012 - PIP_Invented rating", f"Please confirm the invented rating, as agreed under {OLD}.")

    def find(allowed=frozenset({"d-returned"})) -> R.Found:
        with db.connect() as conn:
            every_attachment = tq.query_attachment_document_ids(conn)  # as the evidence job and the local draft pass it
            assert "d-returned" in every_attachment
            return R.find(conn, new, allowed, unrestricted=False, visible=VIS, search=False, attachment_documents=every_attachment)

    # nobody filed it into the library: it stays out of search until filed, and the draft says it is not held (review B of #2303)
    unfiled = find()
    assert unfiled.passages == [] and unfiled.not_held == [OLD]
    assert any("referred to but not held" in line for line in R.marks(unfiled))
    with db.connect() as conn:
        tq.mark_filed(conn, "d-returned", "u1")
    found = find()
    assert [p["document_id"] for p in found.passages] == ["d-returned"] and found.not_held == [] and found.forms == [OLD]
    # a lane that does not give query attachments to the draft says it beside the draft; the connected Claude app is given it
    line = f"Earlier reply held only as another query's returned form: {OLD}. Read it first, to be confirmed as a ruling."
    assert line in R.marks(found, given=0) and line not in R.marks(found, records_given=True)
    # not readable by this person: never given
    with db.connect() as conn:
        hidden = R.find(conn, new, frozenset(), unrestricted=False, visible=VIS, search=False,
                        attachment_documents=tq.query_attachment_document_ids(conn))  # fmt: skip
    assert hidden.passages == []
    # the same form attached to THIS query's own mail: its own attachment, never an earlier reply
    _attach(new["id"], "d-returned")
    with db.connect() as conn:
        own = R.find(conn, new, frozenset({"d-returned"}), unrestricted=False, visible=VIS, search=False,
                     attachment_documents=tq.query_attachment_document_ids(conn))  # fmt: skip
    assert own.passages == []


REQUEST = ("Please confirm the following for the invented utility building:\n"
           "1. The invented fire damper rating for the battery room ventilation duct.\n"
           "2. The invented cable tray spacing along the north corridor wall.\n"
           "3. The invented lighting level in the control room ceiling.\n"
           "4. The invented paint colour for the external stair handrail.")  # fmt: skip


def test_an_earlier_query_on_one_items_subject_is_found_item_by_item(monkeypatch):
    on(monkeypatch)
    old = _query("m-old", f"{PRE}TQ-90004 - PIP_Invented tray", "What invented cable tray spacing applies along the north corridor wall?")
    _sent_reply(old["id"], "COMPANY confirms the invented tray spacing.")
    new = _query("m-new", f"{PRE}TQ-90012 - PIP_Invented building", REQUEST)
    new = {**new, "proposed_question": REQUEST}  # as the evidence job gives it
    with db.connect() as conn:
        found = R.find(conn, new, frozenset(), unrestricted=False, visible=VIS, search=False)
    assert [(r["reference"], r["via"]) for r in found.records] == [(f"{PRE}TQ-90004", "same subject")]
    # held to the whole list's key words alone (as before), it did not match
    from app import technical_query_match as M

    terms = M.key_terms(REQUEST)
    whole = M.score(terms, "What invented cable tray spacing applies along the north corridor wall?")
    assert whole["count"] < max(M.required(len(terms)), 2)


def test_library_replies_are_searched_for_each_item_in_turn(monkeypatch):
    on(monkeypatch)
    _library_reply("d-tray", f"{PRE}TQ-90003")
    _library_reply("d-paint", f"{PRE}TQ-90005")
    asked: list[str] = []

    def fake(question, within):
        asked.append(question)
        if "cable tray" in question and "paint" not in question:
            return [{"document_id": "d-tray", "rerank_score": 1.0}]
        if "paint colour" in question and "tray" not in question:
            return [{"document_id": "d-paint", "rerank_score": 1.0}]
        return []  # the whole list: nothing above the floor

    monkeypatch.setattr(R, "_search", fake)
    new = {**_query("m-new", f"{PRE}TQ-90012 - PIP_Invented building", REQUEST), "proposed_question": REQUEST}
    with db.connect() as conn:
        found = R.find(conn, new, frozenset({"d-tray", "d-paint"}), unrestricted=False, visible=VIS, search=True)
    assert sorted(p["document_id"] for p in found.passages) == ["d-paint", "d-tray"]
    assert asked[0] == REQUEST and len(asked) == 5  # the whole request, then each of its 4 items with the lead line
    assert all(a.startswith("Please confirm the following for the invented utility building:") for a in asked[1:])
