"""Earlier rulings for a query's reply (technical_query_rulings; independent scorer, 16 Dec 2026): a query that names, or shares the
subject of, a query already answered finds that earlier record (a library reply, or a query record in this app) within the person's
reach, labelled with its number, date and whether it is a ruling; a draft is never a ruling; what is named but not held is said; a
benchmark holds out what the evidence job holds out, and the held-out queries' own replies. Invented numbers and words only; no model,
no network."""

from __future__ import annotations

import json

import pytest

from app import correspondence_store, db
from app import technical_queries as tq
from app import technical_query_auto as auto
from app import technical_query_rulings as R
from app.config import settings
from tests.test_technical_queries import envelope
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    on,
    storage,
)

PRE = "ZQP-INVCON-INVCO-"
OLD = f"{PRE}TQ-90007"
REPLY = "Company response: the invented flange rating of class 300 applies to the invented line and shall be kept as shown."
PAGE = f"invented form\ncode: {OLD}\nsubject: invented flange rating\nthe contractor asks which invented rating applies.\n{REPLY}\npage 1 of 1\n"
VIS = ("", [])  # an administrator's view: every query


def _query(message_id: str, subject: str, body: str, owner: str = "u1") -> dict:
    item, _ = tq.import_message({**envelope(message_id), "provider_thread_id": message_id, "subject": subject, "body": body,
                                 "question": body}, owner, False, False)  # fmt: skip
    return tq.get(item["id"], owner, False, False)


def _library_reply(doc: str, reference: str, state: str = "reply_unsigned", page: str = PAGE, reply_date: str | None = None,
                   form_date: str | None = None) -> None:  # fmt: skip
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready','x')",
                     (doc, f"{doc}.pdf", doc.ljust(64, "0"), f"{doc}.pdf"))  # fmt: skip
        conn.execute(
            "INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,0)",
            (doc, page, len(page)),
        )
        correspondence_store.ensure(conn)
        conn.execute(
            "INSERT INTO correspondence_items(document_id,kind,reference,number,state,reply_chars,read_from,recogniser_version,"
            "recognised_at,reply_date,form_date,form_date_latest) VALUES (?,'TQ',?,'7',?,10,'pages',?,'x',?,?,?)",
            (
                doc,
                reference,
                state,
                correspondence_store.RECOGNISER_VERSION,
                reply_date,
                form_date,
                form_date,
            ),
        )


def _sent_reply(query_id: str, body: str, when: str = "2026-11-02T10:00:00Z") -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO query_messages(id,query_id,provider,mailbox_id,provider_message_id,provider_thread_id,from_address,to_addresses,"
            "cc_addresses,subject,body,sent_at,received_at,is_inbound,created_at) VALUES (?,?,'synthetic','test-mailbox',?,?,"
            "'engineering@example.test','[]','[]','Re: x',?,?,?,0,?)",
            (
                f"sent-{query_id}",
                query_id,
                f"sent-{query_id}",
                f"t-{query_id}",
                body,
                when,
                when,
                when,
            ),
        )


def _find(
    item: dict, allowed=frozenset(), *, unrestricted=False, visible=VIS, search=False
) -> R.Found:
    with db.connect() as conn:
        return R.find(
            conn,
            item,
            allowed,
            unrestricted=unrestricted,
            visible=visible,
            search=search,
        )


# ---- (a) a number the request names resolves to the earlier record


def test_a_named_library_reply_becomes_a_labelled_source_and_comes_first_in_the_draft(
    monkeypatch,
):
    on(monkeypatch)
    _library_reply("d-old", OLD)
    new = _query(
        "m-new",
        f"{PRE}TQ-90012 - PIP_Invented rating",
        f"Please confirm the invented rating, as agreed under {OLD}.",
    )
    found = R.prepare(
        new, frozenset({"d-old"}), unrestricted=False, visible=VIS, search=False
    )
    assert [p["document_id"] for p in found.passages] == [
        "d-old"
    ] and found.not_held == []
    item = tq.get(new["id"], "u1", False, False)
    [row] = [e for e in item["evidence"] if e["document_id"] == "d-old"]
    assert (
        row["locator"].startswith(f"Earlier reply to {OLD} (")
        and "to be confirmed as a ruling" in row["locator"]
    )
    assert REPLY in row["exact_quote"]  # verbatim on its page, from the COMPANY heading
    # a place kept from before (the general search's clause, or a signing since read again) is replaced when it is kept again
    with db.connect() as conn:
        conn.execute(
            "UPDATE query_evidence SET locator='7.1 stale' WHERE id=?", (row["id"],)
        )
    R.prepare(new, frozenset({"d-old"}), unrestricted=False, visible=VIS, search=False)
    with db.connect() as conn:
        again = conn.execute(
            "SELECT locator FROM query_evidence WHERE id=?", (row["id"],)
        ).fetchone()[0]
    assert again == row["locator"]
    assert (
        row["authority_words"] == "a letter or message, not a signed reply"
    )  # an unsigned reply is never shown as a ruling
    assert row["source_kind"].startswith("earlier COMPANY reply (signing not proven")
    # another found passage ranks above it by score; the earlier reply still comes first among the finds
    passages = auto.draft_passages({**item, "evidence": [{**row, "id": "other", "document_id": "d-other", "locator": "7.1",
                                                          "rank_score": 9.0}, row]}, frozenset({"d-old", "d-other"}), frozenset())  # fmt: skip
    assert [p["document_id"] for p in passages] == ["d-old", "d-other"]
    assert R.marks(found) == [
        "Earlier reply: 1 from the library given to the AI, to be confirmed as a ruling."
    ]


def test_a_named_number_with_no_reply_held_is_said_and_one_out_of_reach_is_counted_never_named(
    monkeypatch,
):
    on(monkeypatch)
    _library_reply("d-secret", f"{PRE}TQ-90008")
    new = _query(
        "m-new",
        f"{PRE}TQ-90012 - PIP_Invented",
        f"See {OLD} and TQ-90008 (bare: our own project's).",
    )
    found = _find(new, frozenset())  # the person may read neither
    assert found.passages == [] and found.not_held == [OLD] and found.hidden == 1
    lines = R.marks(found)
    assert f"Earlier reply referred to but not held: {OLD}. Ask for it." in lines
    assert "Earlier reply held that you may not read: 1. Not used." in lines
    assert not any("90008" in line for line in lines)  # rule 5: counted, never named


def test_a_named_query_record_gives_its_sent_reply_and_a_draft_is_never_a_ruling(
    monkeypatch,
):
    on(monkeypatch)
    old = _query(
        "m-old", f"{OLD} - PIP_Invented rating", "Which invented rating applies?"
    )
    _sent_reply(old["id"], "COMPANY confirms the invented class 300 rating applies.")
    draft_only = _query(
        "m-d", f"{PRE}TQ-90009 - PIP_Invented", "Which invented paint applies?"
    )
    tq.add_draft(draft_only["id"], "An invented draft answer.", [], [], None, "u1", False, False, model="invented-local-model",
                 prompt_version=auto.SYSTEM_DRAFT, question="Which invented paint applies?")  # fmt: skip
    new = _query(
        "m-new",
        f"{PRE}TQ-90012 - PIP_Invented",
        f"As agreed under {OLD}; and see {PRE}TQ-90009.",
    )
    found = _find(new, unrestricted=True)
    by = {r["reference"]: r for r in found.records}
    assert by[OLD]["kind"] == "sent" and "class 300" in by[OLD]["text"]
    assert (
        by[f"{PRE}TQ-90009"]["kind"] == "draft" and by[f"{PRE}TQ-90009"]["text"] is None
    )
    text = R.context_text(found)
    assert (
        "class 300" in text
        and "An invented draft answer" not in text
        and "only a draft, not a reply" in text
    )
    assert found.not_held == []
    lines = R.marks(found, records_given=True)
    assert lines == [
        f"Earlier reply {OLD} (mail, 2026-11-02), given to the AI: to be confirmed as a ruling."
    ]


def test_an_approved_reply_citing_a_document_the_person_may_not_read_is_withheld(
    monkeypatch,
):
    on(monkeypatch)
    old = _query("m-old", f"{OLD} - PIP_Invented", "Which invented rating applies?")
    draft = tq.add_draft(old["id"], "COMPANY confirms the invented rating [S1].", [], [], None, "u1", False, False, model="m",
                         prompt_version=auto.SYSTEM_DRAFT, question="Which invented rating applies?")  # fmt: skip
    draft_id = (draft.get("drafts") or [{}])[-1].get("id")
    with db.connect() as conn:
        conn.execute(
            "UPDATE query_drafts SET citations_json=? WHERE id=?",
            (json.dumps([{"document_id": "d-hidden"}]), draft_id),
        )
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,created_at) VALUES "
                     "('dec1',?,?,'u1','approve','2026-11-03T00:00:00Z')", (old["id"], draft_id))  # fmt: skip
    new = _query("m-new", f"{PRE}TQ-90012 - PIP_Invented", f"As agreed under {OLD}.")
    [rec] = _find(new, frozenset({"d-other"})).records
    assert rec["kind"] == "approved" and rec["withheld"] and rec["text"] is None
    assert "invented rating" not in R.context_text(_find(new, frozenset({"d-other"})))
    [rec] = _find(
        new, frozenset({"d-hidden"})
    ).records  # once the person may read what it cites, it is given
    assert rec["text"].startswith("COMPANY confirms")


def test_a_query_the_person_may_not_see_is_counted_never_named(monkeypatch):
    on(monkeypatch)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES ('u2','u2@example.test','V','x','x')"
        )
    other = _query(
        "m-other", f"{OLD} - PIP_Invented", "Which invented rating applies?", owner="u2"
    )
    _sent_reply(other["id"], "COMPANY confirms the invented rating.")
    new = _query("m-new", f"{PRE}TQ-90012 - PIP_Invented", f"As agreed under {OLD}.")
    found = _find(new, visible=tq._visible_where("u1", False, False))
    assert found.records == [] and found.hidden == 1 and found.not_held == []
    assert "invented rating" not in R.context_text(found)


# ---- (b) the same subject


def test_earlier_replies_on_the_same_subject_are_found_by_search_and_by_key_words(
    monkeypatch,
):
    on(monkeypatch)
    _library_reply("d-same", f"{PRE}TQ-90003")
    monkeypatch.setattr(
        R,
        "_search",
        lambda q, within: [
            {"document_id": d, "rerank_score": 1.0} for d in sorted(within)
        ],
    )
    old = _query(
        "m-old",
        f"{PRE}TQ-90004 - PIP_Invented flange rating",
        "Which invented flange rating applies to the invented line?",
    )
    _sent_reply(old["id"], "COMPANY confirms the invented class 300 rating.")
    new = _query(
        "m-new",
        f"{PRE}TQ-90012 - PIP_Invented flange rating",
        "Which invented flange rating applies to the invented line?",
    )
    new = {
        **new,
        "proposed_question": "Which invented flange rating applies to the invented line?",
    }  # as the evidence job gives it
    found = _find(new, frozenset({"d-same"}), search=True)
    assert [(p["document_id"], p["via"]) for p in found.passages] == [
        ("d-same", "same subject")
    ]
    assert [(r["reference"], r["via"]) for r in found.records] == [
        (f"{PRE}TQ-90004", "same subject")
    ]
    assert (
        f"Earlier reply on the same subject: {PRE}TQ-90004. Check it still applies."
        in R.marks(found)
    )


# ---- benchmark integrity: the held-out queries' own replies are out too


def test_a_benchmark_holds_out_the_held_out_queries_own_replies_and_any_reply_not_dated_before(
    monkeypatch,
):
    on(monkeypatch)
    held = _query("m-held", f"{OLD} - PIP_Invented", "Which invented rating applies?")
    _sent_reply(
        held["id"], "COMPANY confirms the invented rating.", when="2026-10-01T00:00:00Z"
    )
    later = _query(
        "m-later", f"{PRE}TQ-90008 - PIP_Invented", "Which invented paint applies?"
    )
    _sent_reply(
        later["id"], "COMPANY confirms the invented paint.", when="2026-12-01T00:00:00Z"
    )
    early = _query(
        "m-early", f"{PRE}TQ-90006 - PIP_Invented", "Which invented bolt applies?"
    )
    _sent_reply(
        early["id"], "COMPANY confirms the invented bolt.", when="2026-10-02T00:00:00Z"
    )
    _library_reply(
        "d-own-form", f"{PRE}TQ-90012", state="unanswered", form_date="2026-11-01"
    )  # the tested query's own form: its date
    new = _query(
        "m-new",
        f"{PRE}TQ-90012 - PIP_Invented",
        f"See {OLD}, {PRE}TQ-90008 and {PRE}TQ-90006.",
    )
    normal = _find(new, unrestricted=True)
    assert {r["reference"] for r in normal.records} == {
        OLD,
        f"{PRE}TQ-90008",
        f"{PRE}TQ-90006",
    }  # normal use: all of them
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO search_holdout(reference,reason,added_at) VALUES (?,'invented benchmark','x')",
            (OLD,),
        )
    monkeypatch.setattr(settings, "search_holdout_policy", "strict")
    strict = _find(new, unrestricted=True)
    assert [r["reference"] for r in strict.records] == [
        f"{PRE}TQ-90006"
    ]  # held out, and one dated after the query, are out
    assert strict.benchmark_out == 2 and "invented rating" not in R.context_text(strict)
    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    assert {r["reference"] for r in _find(new, unrestricted=True).records} == {
        OLD,
        f"{PRE}TQ-90006",
    }
    with (
        db.connect() as conn
    ):  # the tested query's own date unknown: every record is out (fails closed)
        conn.execute("UPDATE correspondence_items SET form_date=NULL")
    assert _find(new, unrestricted=True).records == []


def test_a_benchmark_never_gives_a_held_out_library_reply_or_one_not_dated_before(
    monkeypatch,
):
    on(monkeypatch)
    _library_reply(
        "d-old", OLD
    )  # an unsigned reply: its date is never known, so a benchmark always holds it out
    _library_reply(
        "d-own-form", f"{PRE}TQ-90012", state="unanswered", form_date="2026-11-01"
    )
    new = _query("m-new", f"{PRE}TQ-90012 - PIP_Invented", f"As agreed under {OLD}.")
    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    found = _find(new, unrestricted=True)
    assert (
        found.passages == []
        and found.benchmark_out == 1
        and found.hidden == 0
        and found.not_held == []
    )


def test_a_later_email_naming_a_number_is_not_read_for_numbers_in_a_benchmark(
    monkeypatch,
):
    on(monkeypatch)
    new = _query(
        "m-new", f"{PRE}TQ-90012 - PIP_Invented", "Which invented rating applies?"
    )
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO query_messages(id,query_id,provider,mailbox_id,provider_message_id,provider_thread_id,from_address,to_addresses,"
            "cc_addresses,subject,body,sent_at,received_at,is_inbound,created_at) VALUES ('later',?,'synthetic','test-mailbox','later',"
            "'t','c@example.test','[]','[]','Re: x',?,'2099-01-01','2099-01-01',1,'2099-01-01')",
            (new["id"], f"Answered in {OLD}."),
        )
    item = tq.get(new["id"], "u1", False, False)
    with db.connect() as conn:
        assert R.named_numbers(conn, item) == [OLD]
        monkeypatch.setattr(settings, "search_holdout_policy", "operational")
        assert R.named_numbers(conn, item) == []


# ---- code never writes a COMPANY position: the AI is given the earlier record; the lines beside the reply only point at it


def test_the_marks_and_the_context_never_carry_a_position_of_their_own(monkeypatch):
    on(monkeypatch)
    found = R.Found(records=[{"query_id": "q", "reference": OLD, "kind": "approved", "date": "2026-11-03", "via": "named",
                              "text": None, "withheld": True, "cites": []}], not_held=["X-TQ-1"], hidden=2)  # fmt: skip
    for line in [*R.marks(found), R.context_text(found)]:
        for word in (
            "accept",
            "reject",
            "comply",
            "complies",
            "no cost",
            "no schedule",
        ):
            assert word not in line.lower(), line
    for line in R.marks(found):
        assert len(line.replace(OLD, "N").replace("X-TQ-1", "N").split()) <= 15, line


def test_the_look_through_may_cite_a_numbered_unsigned_reply(monkeypatch):
    on(monkeypatch)
    _library_reply("d-old", OLD)
    _library_reply("d-nonum", f"{PRE}TQ-90001", state="unanswered")
    with db.connect() as conn:
        assert R.numbered_reply_ids(frozenset({"d-old", "d-nonum"}), conn) == frozenset(
            {"d-old"}
        )
        assert R.numbered_reply_ids(frozenset({"d-nonum"}), conn) == frozenset()


def test_a_number_the_attached_form_cites_is_read_too(monkeypatch):
    on(monkeypatch)
    new = _query(
        "m-new", f"{PRE}TQ-90012 - PIP_Invented", "Please see the attached form."
    )
    item = {
        **new,
        "attachment_context": [
            {
                "filename": "form.pdf",
                "page": 1,
                "text": f"Reference: earlier reply {OLD}.",
            }
        ],
    }
    with db.connect() as conn:
        assert R.named_numbers(conn, item) == [OLD]


# ---- the evidence job keeps the earlier reply, and the system draft is written from it first, with its line beside it


def test_the_evidence_job_keeps_the_named_earlier_reply_and_the_local_draft_reads_it_first(
    monkeypatch,
):
    on(monkeypatch)
    _library_reply("d-old", OLD)
    new = _query(
        "m-new",
        f"{PRE}TQ-90012 - PIP_Invented rating",
        f"Please confirm the invented rating, as agreed under {OLD}.",
    )
    monkeypatch.setattr("app.search.search", lambda q, **k: {"hits": []})
    got = tq.prepare_evidence(new["id"], frozenset({"d-old"}), "u1", True, False, "u1")
    assert got["evidence_coverage"]["rulings"] == {
        "library_replies": 1,
        "records": 0,
        "not_held": 0,
    }
    assert [e["document_id"] for e in got["evidence"] if R.is_ruling_row(e)] == [
        "d-old"
    ]
    seen: dict = {}

    def answer(question, *, evidence, **kwargs):
        seen["docs"] = [e["document_id"] for e in evidence]
        quote = next(e["exact_quote"] for e in evidence if e["document_id"] == "d-old")
        return {"answer_type": "generated", "answer": f"1. COMPANY's earlier reply to {OLD} applies [S1].", "cited": [1], "model": "m",
                "passages": [{"document_id": "d-old", "page_start": 1, "page_end": 1, "text": quote}]}  # fmt: skip

    monkeypatch.setattr("app.verified_passages.answer", answer)
    assert auto.write_draft(new["id"], frozenset({"d-old"}), "u1", True, False) is None
    assert seen["docs"][0] == "d-old"
    latest = tq.get(new["id"], "u1", True, False)["drafts"][-1]
    marks = json.loads(latest["unresolved_json"])
    assert (
        "Earlier reply: 1 from the library given to the AI, to be confirmed as a ruling."
        in marks
    )
    assert (
        "Earlier reply: 1 from the library given to the AI, to be confirmed as a ruling."
        in auto.stored_reply_marks(latest)
    )


# ---- the Claude-app route: the earlier record reaches the look-through and the reply as context, said beside the reply


def test_the_app_route_gives_the_named_earlier_reply_as_context_and_says_so(
    monkeypatch,
):
    from tests.test_wp009_tq_agent import App, _finish, _route
    from tests.test_wp009_tq_agent import (
        library as _library,
    )

    item, readable = _library.__wrapped__(monkeypatch)
    old = _query(
        "m-old",
        f"{OLD} - PIP_Invented flush plan",
        "Which invented flush plan applies?",
    )
    _sent_reply(old["id"], "COMPANY confirms the invented flush plan 53B applies.")
    with db.connect() as conn:  # the contractor's mail names the earlier query
        conn.execute(
            "UPDATE query_messages SET body = body || ? WHERE query_id=? AND is_inbound=1",
            (f"\nAs agreed under {OLD}.", item["id"]),
        )
    # a second earlier query, its reply approved here citing a library paper ("note"): that paper is declared and recorded as a cited
    # paper, never as this query's own attachment (review A of #2268)
    other = _query(
        "m-oth", f"{PRE}TQ-90005 - PIP_Invented", "Which invented drum store applies?"
    )
    approved = tq.add_draft(other["id"], "COMPANY confirms the invented shed [S1].", [], [], None, "u1", False, False, model="m",
                            prompt_version=auto.SYSTEM_DRAFT, question="Which invented drum store applies?")  # fmt: skip
    with db.connect() as conn:
        did = approved["drafts"][-1]["id"]
        conn.execute(
            "UPDATE query_drafts SET citations_json=? WHERE id=?",
            (json.dumps([{"document_id": "note"}]), did),
        )
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,created_at) VALUES "
                     "('dec9',?,?,'u1','approve','2026-11-03T00:00:00Z')", (other["id"], did))  # fmt: skip
        conn.execute("UPDATE query_messages SET body = body || ? WHERE query_id=? AND is_inbound=1",
                     (f"\nSee also {PRE}TQ-90005.", item["id"]))  # fmt: skip
    from app import claude_approved

    lanes: list = []
    real_lane = claude_approved.technical_query_lane

    def lane(ids, own_attachments=()):
        lanes.append((frozenset(ids), frozenset(own_attachments)))
        return real_lane(ids, own_attachments=own_attachments)

    monkeypatch.setattr(claude_approved, "technical_query_lane", lane)
    app = App([[_finish([])], [_finish([])]])
    _out, sent = _route(monkeypatch, item, readable, app)
    # the reply's own request declares "note" as a cited paper: carried and consented, never among the query's own attachments
    assert any("note" in ids and "note" not in own for ids, own in lanes)
    from app import technical_query_claude

    with db.connect() as conn:
        recorded = set()
        for (ids,) in conn.execute(
            f"SELECT document_ids_json FROM {technical_query_claude.TABLE} WHERE query_id=?",
            (item["id"],),
        ):
            recorded |= set(json.loads(ids))
    assert "note" in recorded
    assert (
        sent
        and "EARLIER REPLIES IN THIS APP" in app.seen[0]["transcript"]
        and "flush plan 53B" in app.seen[0]["transcript"]
    )
    with db.connect() as conn:
        unresolved = json.loads(conn.execute("SELECT unresolved_json FROM query_drafts WHERE query_id=? ORDER BY version DESC",
                                             (item["id"],)).fetchone()[0])  # fmt: skip
    assert (
        f"Earlier reply {OLD} (mail, 2026-11-02), given to the AI: to be confirmed as a ruling."
        in unresolved
    )


# ---- review A of #2268: a second viewer who may not see the earlier query is shown neither the draft nor its lines


def _written_with_earlier_query(monkeypatch) -> tuple[dict, dict]:
    """A query (owner u1, assignee u2) whose system draft rests on an earlier query only u1 may see (an approved reply citing d-cite)."""
    on(monkeypatch)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES ('u2','u2@example.test','V','x','x')"
        )
    _library_reply("d-old", f"{PRE}TQ-90003")
    old = _query(
        "m-old", f"{OLD} - PIP_Invented rating", "Which invented rating applies?"
    )
    draft = tq.add_draft(old["id"], "COMPANY confirms the invented rating [S1].", [], [], None, "u1", False, False, model="m",
                         prompt_version=auto.SYSTEM_DRAFT, question="Which invented rating applies?")  # fmt: skip
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET citations_json=? WHERE id=?",
                     (json.dumps([{"document_id": "d-cite"}]), draft["drafts"][-1]["id"]))  # fmt: skip
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,created_at) VALUES "
                     "('dec1',?,?,'u1','approve','2026-11-03T00:00:00Z')", (old["id"], draft["drafts"][-1]["id"]))  # fmt: skip
    new = _query(
        "m-new",
        f"{PRE}TQ-90012 - PIP_Invented rating",
        f"As agreed under {OLD} and {PRE}TQ-90003.",
    )
    with db.connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET assignee_user_id='u2' WHERE id=?",
            (new["id"],),
        )
    monkeypatch.setattr("app.search.search", lambda q, **k: {"hits": []})
    tq.prepare_evidence(
        new["id"], frozenset({"d-old", "d-cite"}), "u1", False, False, "u1"
    )

    def answer(question, *, evidence, **kwargs):
        first = evidence[0]
        return {"answer_type": "generated", "answer": "1. The earlier reply applies [S1].", "cited": [1], "model": "m",
                "passages": [{"document_id": first["document_id"], "page_start": 1, "page_end": 1, "text": first["exact_quote"]}]}  # fmt: skip

    monkeypatch.setattr("app.verified_passages.answer", answer)
    assert (
        auto.write_draft(new["id"], frozenset({"d-old", "d-cite"}), "u1", False, False)
        is None
    )
    return new, old


def test_a_viewer_who_may_not_see_the_earlier_query_sees_neither_the_draft_nor_its_lines(
    monkeypatch,
):
    from app.access import AccessScope
    from app.api import technical_queries as api

    new, old = _written_with_earlier_query(monkeypatch)
    latest = tq.get(new["id"], "u1", False, False)["drafts"][-1]
    assert json.loads(latest["earlier_rulings_json"]) == {
        "queries": [old["id"]],
        "documents": ["d-cite"],
    }  # ids only
    caps = frozenset({tq.REVIEWER_CAPABILITY})
    mine = api._safe_item(
        tq.get(new["id"], "u1", False, False),
        AccessScope("u1", frozenset({"d-old", "d-cite"}), capabilities=caps),
    )
    assert mine["drafts"] and not mine.get("earlier_rulings_hidden")
    assert any(m.startswith(R.MARK_START) and OLD in m for m in mine["ready"]["marks"])
    theirs = api._safe_item(
        tq.get(new["id"], "u2", False, False),
        AccessScope("u2", frozenset({"d-old", "d-cite"}), capabilities=caps),
    )
    assert (
        theirs["drafts"] == []
        and theirs["earlier_rulings_hidden"] == 1
        and theirs["source_access_revoked"]
    )
    assert not any(str(m).startswith(R.MARK_START) for m in theirs["ready"]["marks"])
    assert not any(
        "2026-11-03" in str(m) for m in theirs["ready"]["marks"]
    )  # the earlier reply's kind and date: not shown
    # one who may see the earlier query but may not read the paper its reply cites: hidden too, counted
    with db.connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET assignee_user_id='u2' WHERE id=?",
            (old["id"],),
        )
    cited = api._safe_item(
        tq.get(new["id"], "u2", False, False),
        AccessScope("u2", frozenset({"d-old"}), capabilities=caps),
    )
    assert cited["drafts"] == [] and cited["earlier_rulings_hidden"] == 1
    import pytest
    from fastapi import HTTPException

    with pytest.raises(
        HTTPException
    ) as refused:  # the Word export is refused the same way
        api.query_response_docx(
            new["id"], AccessScope("u2", frozenset({"d-old"}), capabilities=caps)
        )
    assert refused.value.status_code == 403


# ---- review B of #2268


def test_a_test_send_read_back_into_the_thread_is_never_an_earlier_reply(monkeypatch):
    on(monkeypatch)
    old = _query("m-old", f"{OLD} - PIP_Invented", "Which invented rating applies?")
    _sent_reply(old["id"], "COMPANY confirms the invented rating.")
    with db.connect() as conn:
        conn.execute(
            "UPDATE query_messages SET subject='[TEST] Re: invented' WHERE is_inbound=0"
        )
    new = _query("m-new", f"{PRE}TQ-90012 - PIP_Invented", f"As agreed under {OLD}.")
    [rec] = _find(new, unrestricted=True).records
    assert rec["kind"] == "open" and rec["text"] is None
    with (
        db.connect() as conn
    ):  # a mail to the very address it came from (the owner's own mailbox)
        conn.execute("UPDATE query_messages SET subject='Re: invented', to_addresses=? WHERE is_inbound=0",
                     (json.dumps(["Engineering@example.test"]),))  # fmt: skip
    assert _find(new, unrestricted=True).records[0]["kind"] == "open"
    with db.connect() as conn:
        conn.execute(
            "UPDATE query_messages SET to_addresses='[\"contractor@example.test\"]' WHERE is_inbound=0"
        )
    assert (
        _find(new, unrestricted=True).records[0]["kind"] == "sent"
    )  # a real reply counts


def test_the_query_own_attached_form_is_never_counted_as_out_of_reach_in_the_draft_lines(
    monkeypatch,
):
    on(monkeypatch)
    _library_reply("d-att", OLD)  # the earlier form, attached to this query's own mail
    new = _query("m-new", f"{PRE}TQ-90012 - PIP_Invented", f"As agreed under {OLD}.")
    with db.connect() as conn:
        message = conn.execute(
            "SELECT id FROM query_messages WHERE query_id=?", (new["id"],)
        ).fetchone()[0]
        conn.execute(
            "UPDATE query_attachments SET document_id='d-att' WHERE message_id=?",
            (message,),
        )
    lines, _refs = auto.ruling_marks(new, frozenset(), False, [], "u1", False)
    assert not any("may not read" in line for line in lines)


def _row(eid: str, doc: str, quote: str, locator: str | None = None) -> dict:
    return {"id": eid, "document_id": doc, "page_start": 1, "page_end": 1, "exact_quote": quote, "evidence_state": "proposed",
            "supersession_state": "current", "found_for": None, "rank_score": None, "locator": locator}  # fmt: skip


def test_each_earlier_reply_takes_one_place_and_its_place_is_read_now(monkeypatch):
    on(monkeypatch)
    for n in (1, 2, 3, 4):
        _library_reply(f"d-r{n}", f"{PRE}TQ-9000{n}")
    item = {"id": "q", "evidence": [_row("a", "d-r1", "first passage", f"Earlier reply to {PRE}TQ-90001 (signed on its form)"),
                                    _row("b", "d-r1", "second passage"), _row("c", "d-r2", "x", "7.1"), _row("d", "d-r3", "y"),
                                    _row("e", "d-other", "z", "4.2")],
            "proposed_question": ""}  # fmt: skip
    docs = [
        e["document_id"]
        for e in auto.draft_passages(item, frozenset(), frozenset(), unrestricted=True)
    ]
    assert (
        docs[:3] == ["d-r1", "d-r2", "d-r3"] and docs.count("d-r1") == 2
    )  # the second passage of d-r1 is among the rest
    placed = auto.draft_passages(item, frozenset(), frozenset(), unrestricted=True)
    first = next(p for p in placed if p["id"] == "a")
    # the stale "signed" place is read again from the record (unsigned now); a reply found by the general search is placed too
    assert (
        "signing not proven" in first["locator"]
        and "to be confirmed as a ruling" in first["locator"]
    )
    assert next(p for p in placed if p["id"] == "c")["locator"].startswith(
        f"Earlier reply to {PRE}TQ-90002"
    )
    assert next(p for p in placed if p["id"] == "e")["locator"] == "4.2"


# ---- review A of #2268, round 2: a draft hidden for ANY reason takes every line derived from it along


def _with_stored_sentence(new: dict) -> str:
    """A stored line of the latest draft that quotes one of its own sentences (as the conclusion check stores it)."""
    from app import technical_query_reply_checks as RC

    secret = "the invented earlier ruling decides the flange class"
    with db.connect() as conn:
        did, stored = conn.execute("SELECT id, unresolved_json FROM query_drafts WHERE query_id=? ORDER BY version DESC",
                                   (new["id"],)).fetchone()  # fmt: skip
        conn.execute(
            "UPDATE query_drafts SET unresolved_json=? WHERE id=?",
            (json.dumps([*json.loads(stored), RC.CONCLUSION_MARK + secret]), did),
        )
    return secret


def test_a_hidden_draft_leaves_no_line_of_its_own_whatever_hid_it(monkeypatch):
    from app.access import AccessScope
    from app.api import technical_queries as api

    new, old = _written_with_earlier_query(monkeypatch)
    secret = _with_stored_sentence(new)
    caps = frozenset({tq.REVIEWER_CAPABILITY})
    mine = api._safe_item(
        tq.get(new["id"], "u1", False, False),
        AccessScope("u1", frozenset({"d-old", "d-cite"}), capabilities=caps),
    )
    assert secret in json.dumps(mine["ready"])  # the writer sees the draft's own lines
    # (1) a viewer who may not see the earlier query; (2) one who may see it but may not read an evidence document of this query
    theirs = api._safe_item(
        tq.get(new["id"], "u2", False, False),
        AccessScope("u2", frozenset({"d-old", "d-cite"}), capabilities=caps),
    )
    with db.connect() as conn:
        conn.execute(
            "UPDATE technical_queries SET assignee_user_id='u2' WHERE id=?",
            (old["id"],),
        )
    no_source = api._safe_item(
        tq.get(new["id"], "u2", False, False),
        AccessScope("u2", frozenset({"d-cite"}), capabilities=caps),
    )
    for hidden in (theirs, no_source):
        assert hidden["drafts"] == [] and hidden["source_access_revoked"]
        text = json.dumps(hidden["ready"])
        assert secret not in text and "1. The earlier reply applies" not in text
        assert not any(
            str(m).startswith(R.MARK_START) for m in hidden["ready"]["marks"]
        )
        assert api.DRAFTS_HIDDEN_MARK.format(n=1) in hidden["ready"]["marks"]
        assert (
            hidden["ready"]["draft"] != "ready"
            and hidden["ready"]["approval_hold"] is None
        )
    assert theirs["earlier_rulings_hidden"] == 1


def test_the_look_through_carries_an_earlier_replys_cited_papers_as_cited_never_as_own_attachments(
    monkeypatch,
):
    from app import claude_approved
    from app import technical_query_agent as TA
    from tests.test_wp009_tq_agent import library as _library

    item, readable = _library.__wrapped__(monkeypatch)
    seen: list = []
    real = claude_approved.technical_query_lane

    def lane(ids, own_attachments=()):
        seen.append((frozenset(ids), frozenset(own_attachments)))
        return real(ids, own_attachments=own_attachments)

    monkeypatch.setattr(claude_approved, "technical_query_lane", lane)
    question, _ = auto.working(item)
    run = TA.Investigation(item["id"], question, allowed=readable, attachment_documents=frozenset(), user_id="u1", provider=None,
                           cited=frozenset({"note"}))  # fmt: skip
    assert "note" in run.own  # carried with every request
    with run.declared(frozenset({"note", "spec"})):
        pass
    assert seen == [(frozenset({"note", "spec"}), frozenset({"spec"}))]


def test_the_test_subject_pattern_is_linear_on_long_layout_text():
    import time

    for text in (
        " " * 50_000 + "x",
        "re:" * 20_000 + "x",
        "[" + " " * 50_000 + "x",
        "(" * 50_000 + "x",
    ):
        start = time.perf_counter()
        R._TEST_SUBJECT.search(text)
        assert time.perf_counter() - start < 0.1
    assert R._TEST_SUBJECT.search("Re: [Test] invented") and R._TEST_SUBJECT.search(
        "TEST: invented"
    )
    assert not R._TEST_SUBJECT.search(
        "Test pressure clarification"
    )  # a subject that only starts with the word is a real reply


def test_the_earlier_reply_lines_are_whole_sentences_for_one_and_for_many():
    one = R.Found(
        passages=[{}], records=[], not_held=["ZQ-TQ-90011"], hidden=1, benchmark_out=1
    )
    many = R.Found(
        passages=[{}, {}],
        records=[],
        not_held=["ZQ-TQ-90011", "ZQ-TQ-90012"],
        hidden=2,
        benchmark_out=2,
    )
    assert R.marks(one) == [
        "Earlier reply: 1 from the library given to the AI, to be confirmed as a ruling.",
        "Earlier reply referred to but not held: ZQ-TQ-90011. Ask for it.",
        "Earlier reply held that you may not read: 1. Not used.",
        "Earlier reply held out by the benchmark: 1.",
    ]
    assert R.marks(many) == [
        "Earlier replies: 2 from the library given to the AI, each to be confirmed as a ruling.",
        "Earlier replies referred to but not held: ZQ-TQ-90011, ZQ-TQ-90012. Ask for them.",
        "Earlier replies held that you may not read: 2. Not used.",
        "Earlier replies held out by the benchmark: 2.",
    ]
    assert all(m.startswith(R.MARK_START) for m in R.marks(one) + R.marks(many))


FIRST = "The rating is 150 [S1]. The cost is not decided by this reply. Send the sheet."
THEN = "The rating is 150. It applies at no additional cost to COMPANY."


def _corrected(first=FIRST, then=THEN, *, first_model="m", second_model=None, second_prompt=None, first_cites="d-other") -> dict:
    """An earlier query whose AI reply was changed and then approved."""
    old = _query("m-old", f"{OLD} - PIP_Invented", "Which invented rating applies?")
    for text, model in ((first, first_model), (then, None)):
        got = tq.add_draft(old["id"], text, [], [], None, "u1", False, False, model=model, question="Which invented rating applies?")
    ids = [d["id"] for d in got["drafts"]]
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET citations_json=? WHERE id=?", (json.dumps([{"document_id": first_cites}]), ids[0]))
        conn.execute("UPDATE query_drafts SET model=?, prompt_version=? WHERE id=?", (second_model, second_prompt, ids[1]))
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,created_at) VALUES ('dec1',?,?,'u1','approve','2026-11-03T00:00:00Z')", (old["id"], ids[1]))
    return _query("m-new", f"{PRE}TQ-90012 - PIP_Invented", f"As agreed under {OLD}.")


@pytest.mark.parametrize("how", [{}, {"second_model": "m", "second_prompt": "word-import-1"}, {"first_cites": "d-hidden"}])
def test_the_sentences_an_engineer_wrote_are_pointed_at_and_the_ai_s_old_words_never_go(monkeypatch, how):
    on(monkeypatch)
    found = _find(_corrected(**how), frozenset({"d-other"}))
    [rec] = found.records
    assert rec["own"] == ["It applies at no additional cost to COMPANY."] and "d-hidden" not in rec["cites"]
    said = R.context_text(found)
    assert R.OWN_START in said and "not decided by this reply" not in said and "Send the sheet" not in said


@pytest.mark.parametrize("how", [{"second_model": "m"}, {"first_model": None}, {"then": "Send the sheet. The rating is 150."}])
def test_a_second_ai_reply_a_person_s_own_first_reply_and_moved_sentences_point_at_nothing(monkeypatch, how):
    on(monkeypatch)
    found = _find(_corrected(**how), frozenset({"d-other"}))
    assert found.records[0]["own"] == [] and R.OWN_START not in R.context_text(found)


def test_a_changed_sign_is_the_engineer_s_own_and_the_notes_never_go(monkeypatch):
    on(monkeypatch)
    then = "The lid is \u2264 20 mm thick.\n\n**Notes for the engineer (not sent)**\n- An invented private remark for the team."
    found = _find(_corrected("The lid is \u2265 20 mm thick.", then), frozenset({"d-other"}))
    assert found.records[0]["own"] == ["The lid is \u2264 20 mm thick."] and "private remark" not in R.context_text(found)


def test_a_minus_sign_is_kept_and_seen(monkeypatch):
    on(monkeypatch)
    found = _find(_corrected("The least temperature is 29 C here.\n- 5 C applies to the lid.", "The least temperature is -29 C here.\n- -5 C applies to the lid."), frozenset({"d-other"}))
    assert found.records[0]["own"] == ["The least temperature is -29 C here.", "-5 C applies to the lid."]
