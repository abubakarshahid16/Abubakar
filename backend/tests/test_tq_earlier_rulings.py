"""Earlier rulings for a query's reply (technical_query_rulings; independent scorer, 16 Dec 2026): a query that names, or shares the
subject of, a query already answered finds that earlier record (a library reply, or a query record in this app) within the person's
reach, labelled with its number, date and whether it is a ruling; a draft is never a ruling; what is named but not held is said; a
benchmark holds out what the evidence job holds out, and the held-out queries' own replies. Invented numbers and words only; no model,
no network."""

from __future__ import annotations

import json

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
        and "not a ruling until confirmed" in row["locator"]
    )
    assert REPLY in row["exact_quote"]  # verbatim on its page, from the COMPANY heading
    assert (
        row["authority_words"] == "correspondence, not a signed reply"
    )  # an unsigned reply is never shown as a ruling
    assert row["source_kind"].startswith("earlier COMPANY reply (signing not proven")
    # another found passage ranks above it by score; the earlier reply still comes first among the finds
    passages = auto.draft_passages({**item, "evidence": [{**row, "id": "other", "document_id": "d-other", "locator": "7.1",
                                                          "rank_score": 9.0}, row]}, frozenset({"d-old", "d-other"}), frozenset())  # fmt: skip
    assert [p["document_id"] for p in passages] == ["d-old", "d-other"]
    assert R.marks(found) == [
        f"{R.MARK_START}s: 1 earlier library reply given to the AI as sources."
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
    assert f"{R.MARK_START} referred but not held: {OLD}. Ask for it." in lines
    assert f"{R.MARK_START}s held that you may not read: 1. Not used." in lines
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
        and "only a draft, not a ruling" in text
    )
    assert found.not_held == []
    lines = R.marks(found, records_given=True)
    assert lines == [
        f"{R.MARK_START} {OLD}: COMPANY reply sent by mail, 2026-11-02. Given to the AI."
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
        f"{R.MARK_START}s on the same subject: {PRE}TQ-90004. Check they still apply."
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
        f"{R.MARK_START}s: 1 earlier library reply given to the AI as sources." in marks
    )
    assert (
        f"{R.MARK_START}s: 1 earlier library reply given to the AI as sources."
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
    app = App([[_finish([])], [_finish([])]])
    _out, sent = _route(monkeypatch, item, readable, app)
    assert (
        sent
        and "EARLIER RULINGS IN THIS APP" in app.seen[0]["transcript"]
        and "flush plan 53B" in app.seen[0]["transcript"]
    )
    with db.connect() as conn:
        unresolved = json.loads(conn.execute("SELECT unresolved_json FROM query_drafts WHERE query_id=? ORDER BY version DESC",
                                             (item["id"],)).fetchone()[0])  # fmt: skip
    assert (
        f"{R.MARK_START} {OLD}: COMPANY reply sent by mail, 2026-11-02. Given to the AI."
        in unresolved
    )
