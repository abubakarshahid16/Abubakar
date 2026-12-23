# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""A failed quote check LABELS a technical query's draft, never refuses it whole (owner, 6 Dec 2026, permanent: "rules may label a
result, never block it, except privacy, money, data deletion and engineer sign-off"; scorer, 8 Dec 2026: a draft run produced no draft,
the quote check refused it with 409). The one correction retry stays; a draft whose quotes still fail is kept, each point whose quote was
not found says so in plain words, the counts are shown, and the draft cannot be approved while a quote is not in its source. Refusals for
privacy, consent and the engine lane stay exactly as they were. A sentence left holding only a citation mark is dropped; its source
stays in the sources list. Invented values; no model, no network."""

from __future__ import annotations

import json

import pytest
from fastapi import HTTPException

from app import db
from app import technical_queries as tq
from app import technical_query_auto as auto
from app import technical_query_jobs as J
from app import technical_query_reply_checks as RC
from app.api import technical_queries as api
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    draft_ready,
    storage,
)
from tests.test_u16_tq_ready import (  # noqa: F401 - the ready-query fixture
    QUOTE,
    _run,
    query,
)

GOOD = '1. The rating is "the flange rating shall be class 300" [S1].'
BAD = '2. The contract requires "an invented phrase nobody wrote" [S1].'
ALL_BAD = '1. The contract requires "an invented phrase nobody wrote" [S1].'


def _result(text: str) -> dict:
    return {"answer_type": "generated", "answer": text, "cited": [1], "model": "synthetic-local",
            "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": QUOTE}]}  # fmt: skip


def _always(monkeypatch, text: str) -> list:
    calls: list = []
    monkeypatch.setattr("app.answer.answer", lambda q, **k: calls.append(1) or _result(text))
    return calls


def _prepared(item, scope) -> None:
    """The evidence job has run (its own draft is the fixture's clean one)."""
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])


def _stored(query_id: str) -> dict:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT answer, unresolved_json FROM query_drafts WHERE query_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (query_id,),
        ).fetchone()
    return {"answer": row[0], "marks": json.loads(row[1] or "[]")} if row else {}


def test_a_mix_keeps_the_found_quote_as_written_and_labels_only_the_point_whose_quote_is_not_in_its_source():
    labelled, counts = auto.label_false_quotes(f"{GOOD}\n{BAD}", {1: QUOTE})
    good_line, bad_line = labelled.split("\n")
    assert good_line == GOOD
    assert bad_line.startswith(BAD) and bad_line.endswith(auto.QUOTE_LABEL)
    assert counts == {"points": 2, "quotes": 2, "found": 1, "not_found": 1}
    mark = auto.quote_check_mark(counts)
    assert "2 quotes" in mark and "1 found" in mark and "1 not found" in mark
    # the label never reads as "nothing found" to the conclusion check, nor holds a quote of its own
    assert '"' not in auto.QUOTE_LABEL and "not found" not in auto.QUOTE_LABEL


@pytest.mark.parametrize("brk", ["\x0c", "\r", "\x0b", "\x85", "\u2028", "\u2029", "\r\n", "\n"])
def test_the_label_splits_lines_exactly_as_the_quote_check_does(brk):
    # review B of #2231: a quote credited to the wrong source shared a "line" with a later point citing the right one when the label
    # split only on \n, so it passed unlabelled while the count check (splitlines) saw it as false
    wrong = '1. The rating is "the flange rating shall be class 300" [S2].'
    sources = {1: QUOTE, 2: "an unrelated passage about painting"}
    answer = f"{wrong}{brk}2. Agreed [S1]."
    assert auto.unsupported_quotes(answer, sources) == 1
    labelled, counts = auto.label_false_quotes(answer, sources)
    assert counts["not_found"] == 1 and counts["found"] == 0
    first, second = labelled.splitlines(keepends=True)
    assert first == f"{wrong} {auto.QUOTE_LABEL}{brk}" and second == "2. Agreed [S1]."
    assert auto.labelled_quotes_open({"answer": labelled, "model": None})


def test_the_approval_lock_reads_a_retyped_label_and_a_count_line_that_is_not_first():
    for retyped in ("(Quote not in the source \u2013 to be checked)", "( quote  NOT in the source\u2014to be checked )",
                    "(quote not in the source -- to be checked)"):
        assert auto.labelled_quotes_open({"answer": f"{BAD} {retyped}", "model": None}), retyped
    assert auto.labelled_quotes_open({"answer": GOOD, "model": None, "unresolved_json": json.dumps(
        ["Note. " + auto.quote_check_mark({"points": 1, "quotes": 1, "found": 0, "not_found": 1})])})  # fmt: skip
    assert not auto.labelled_quotes_open({"answer": f"{GOOD} (quote checked in the source)", "model": None})


def test_a_draft_whose_quotes_all_fail_is_still_stored_and_shown_labelled_after_its_one_retry(query, monkeypatch):
    item, scope, _asked = query
    _prepared(item, scope)
    calls = _always(monkeypatch, ALL_BAD)
    drafted = api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    assert len(calls) == 2  # the one correction retry is kept
    kept = _stored(item["id"])
    assert kept["answer"].endswith(auto.QUOTE_LABEL) and "an invented phrase nobody wrote" in kept["answer"]
    assert any(m.startswith(auto.QUOTE_CHECK_MARK_HEAD) and "1 not found" in m for m in kept["marks"])
    assert drafted["status"] != "approved"


def test_the_system_draft_also_keeps_a_labelled_draft_instead_of_stopping(query, monkeypatch):
    item, scope, _asked = query
    calls = _always(monkeypatch, f"{GOOD}\n{BAD}")
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    left = tq.get(item["id"], "u1", False, False)
    assert len(calls) == 2 and left["ready"]["draft_note"] is None
    kept = _stored(item["id"])
    good_line, bad_line = kept["answer"].split("\n")
    assert good_line == GOOD and bad_line.endswith(auto.QUOTE_LABEL)
    assert any("1 found" in m and "1 not found" in m for m in kept["marks"])


def test_a_clean_retry_still_wins_over_a_labelled_first_attempt(query, monkeypatch):
    item, scope, _asked = query
    _prepared(item, scope)
    answers = [_result(ALL_BAD), _result(GOOD)]
    monkeypatch.setattr("app.answer.answer", lambda q, **k: answers.pop(0))
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    kept = _stored(item["id"])
    assert kept["answer"] == GOOD and not any(m.startswith(auto.QUOTE_CHECK_MARK_HEAD) for m in kept["marks"])


def test_an_unverified_point_cannot_be_approved(query, monkeypatch):
    item, scope, _asked = query
    _prepared(item, scope)
    _always(monkeypatch, f"{GOOD}\n{BAD}")
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    ready = tq.get(item["id"], "u1", False, False)
    for row in ready["evidence"]:
        tq.update_evidence(item["id"], row["id"], "verified", "current", None, "u1", "u1", False, False, reviewer=True)
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET confirmed_by='u1' WHERE document_id='d1'")
    got = tq.get(item["id"], "u1", False, False)
    with pytest.raises(ValueError, match="not in its source"):
        tq.decide(item["id"], "approve", "u1", None, got["drafts"][-1]["id"], "u1", False, False, reviewer=True)
    assert tq.get(item["id"], "u1", False, False)["status"] != "approved"


def test_privacy_and_lane_refusals_still_refuse_whole_and_keep_nothing(monkeypatch):
    item, scope = draft_ready(monkeypatch, docs=("d1",))
    monkeypatch.setattr("app.answer.answer", lambda *a, **k: pytest.fail("nothing is asked"))
    with pytest.raises(HTTPException) as lane_off:  # the Claude lane is not open on this server
        api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d1"]))
    assert lane_off.value.status_code == 409 and "not enabled on this server" in str(lane_off.value.detail)
    from app.config import settings

    monkeypatch.setattr(settings, "technical_query_draft_engine", "claude")
    with pytest.raises(HTTPException) as unreadable:  # a document the caller may not read is never sent
        api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d-hidden"]))
    assert unreadable.value.status_code == 409 and "you may read" in str(unreadable.value.detail)

    def refused(*_a, **_k):  # the consent / block gate refuses inside the request
        raise PermissionError("blocked")

    monkeypatch.setattr("app.answer.answer", refused)
    with pytest.raises(HTTPException) as blocked:
        api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d1"]))
    assert blocked.value.status_code == 503
    assert _stored(item["id"]) == {}


def test_a_sentence_holding_only_a_citation_mark_is_dropped_and_its_source_stays_listed():
    assert RC.drop_hollow_citations("1. Class 300 applies. [S1]") == "1. Class 300 applies. [S1]"  # joined: it has words
    assert RC.drop_hollow_citations("1. Class 300 applies [S1].\n[S2].") == "1. Class 300 applies [S1]."
    assert RC.drop_hollow_citations("1. Class 300 applies [S1].\n2. [S2]") == "1. Class 300 applies [S1]."
    assert RC.drop_hollow_citations("[S2]. Class 300 applies [S1].") == "Class 300 applies [S1]."
    two = {**_result("1. Class 300 applies [S1].\n[S2]"), "cited": [1, 2],
           "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": QUOTE},
                        {"document_id": "d2", "page_start": 4, "page_end": 4, "text": "Invented clause 8: paint system B."}]}  # fmt: skip
    evidence = [{"id": "e1", "document_id": "d1", "page_start": 3, "page_end": 3, "exact_quote": QUOTE},
                {"id": "e2", "document_id": "d2", "page_start": 4, "page_end": 4, "exact_quote": "Invented clause 8: paint system B."}]  # fmt: skip
    result, citations, _advice, fault = auto.checked_reply(two, evidence, "1. Rating?")
    assert fault is None and result["answer"] == "1. Class 300 applies [S1]."
    assert [c["evidence_id"] for c in citations] == ["e1", "e2"]  # the source stays in the sources list


def test_a_sourced_cost_sentence_is_found_whole_with_its_citation():
    """A cost position is a person's to confirm, whatever is cited beside it (owner, 23 Dec 2026)."""
    reply, moved = RC.split_unsourced_cost("1. Additional cost is not reimbursable under the contract. [S1]")
    assert moved == "Additional cost is not reimbursable under the contract. [S1]" and "Additional" not in reply


def _verify_all(item) -> dict:
    ready = tq.get(item["id"], "u1", False, False)
    for row in ready["evidence"]:
        if row["evidence_state"] != "verified":
            tq.update_evidence(item["id"], row["id"], "verified", "current", None, "u1", "u1", False, False, reviewer=True)
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET confirmed_by='u1' WHERE document_id='d1'")
    return tq.get(item["id"], "u1", False, False)


def _approve(item) -> None:
    got = _verify_all(item)
    tq.decide(item["id"], "approve", "u1", None, got["drafts"][-1]["id"], "u1", False, False, reviewer=True)


def test_the_approval_lock_reads_the_label_and_the_open_count_whoever_is_named_as_the_writer():
    assert auto.labelled_quotes_open({"answer": f"{BAD} {auto.QUOTE_LABEL}", "model": None})
    assert auto.labelled_quotes_open({"answer": GOOD, "model": None, "unresolved_json": json.dumps(
        [auto.quote_check_mark({"points": 3, "quotes": 12, "found": 2, "not_found": 10})])})  # fmt: skip
    assert not auto.labelled_quotes_open({"answer": GOOD, "model": None, "unresolved_json": json.dumps(
        ["Quote check: 2 points in this reply, 2 quotes: 2 quotes found in its source, 0 not found."])})  # fmt: skip
    assert not auto.labelled_quotes_open({"answer": GOOD, "model": "synthetic-local", "unresolved_json": "[]"})
    assert not auto.labelled_quotes_open(None)


def test_an_engineer_who_pastes_the_labelled_reply_back_as_their_own_cannot_approve_it(query, monkeypatch):
    item, scope, _asked = query
    _prepared(item, scope)
    _always(monkeypatch, f"{GOOD}\n{BAD}")
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    labelled = _stored(item["id"])["answer"]
    api.create_query_draft(item["id"], api.DraftIn(answer=labelled), scope)  # the engineer's own draft: no model named
    assert tq.get(item["id"], "u1", False, False)["drafts"][-1]["model"] is None
    with pytest.raises(ValueError, match="not in its source"):
        _approve(item)
    assert tq.get(item["id"], "u1", False, False)["status"] != "approved"


def test_an_open_quote_check_count_holds_approval_even_with_no_model_named_and_a_clean_text(query, monkeypatch):
    item, scope, _asked = query
    _prepared(item, scope)
    _always(monkeypatch, f"{GOOD}\n{BAD}")
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    with db.connect() as conn:  # the label taken out of the text and the writer's name cleared: the open count still holds it
        conn.execute("UPDATE query_drafts SET answer=?, model=NULL WHERE query_id=? AND answer LIKE ?",
                     (GOOD, item["id"], f"%{auto.QUOTE_LABEL}"))  # fmt: skip
    with pytest.raises(ValueError, match="not in its source"):
        _approve(item)


def test_an_engineers_own_clean_reply_is_still_approved(query, monkeypatch):
    item, scope, _asked = query
    _prepared(item, scope)
    api.create_query_draft(item["id"], api.DraftIn(answer="1. Class 300 applies [S1]."), scope)
    _approve(item)
    assert tq.get(item["id"], "u1", False, False)["status"] == "approved"


def test_a_retry_that_fails_for_the_first_person_keeps_the_labelled_first_attempt(query, monkeypatch):
    item, scope, _asked = query
    _prepared(item, scope)
    first_person = "1. I would accept class 300 [S1]."
    answers = [_result(f"{GOOD}\n{BAD}"), _result(first_person)]
    monkeypatch.setattr("app.answer.answer", lambda q, **k: answers.pop(0))
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    kept = _stored(item["id"])
    assert answers == [] and kept["answer"].split("\n")[1].endswith(auto.QUOTE_LABEL) and "I would" not in kept["answer"]
    # the system draft does the same
    answers[:] = [_result(f"{GOOD}\n{BAD}"), _result(first_person)]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (item["id"],))
    assert auto.write_draft(item["id"], frozenset({"d1"}), "u1", False, False) is None and answers == []
    assert _stored(item["id"])["answer"].endswith(auto.QUOTE_LABEL)
    # the retry has a false quote AND speaks as "I": the earlier attempt, a false quote alone, is the one kept (route and system draft)
    both = f'{first_person}\n2. The contract requires "another invented phrase" [S1].'
    for write in ("route", "system"):
        answers[:] = [_result(f"{GOOD}\n{BAD}"), _result(both)]
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (item["id"],))
        if write == "route":
            api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
        else:
            assert auto.write_draft(item["id"], frozenset({"d1"}), "u1", False, False) is None
        kept = _stored(item["id"])["answer"]
        assert answers == [] and kept.startswith(GOOD) and "I would" not in kept, write
    # neither attempt is a false quote alone: kept and labelled as speaking as "I" (owner, 6 Dec 2026), held at approval
    answers[:] = [_result(first_person), _result(first_person)]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (item["id"],))
    out = api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    assert answers == [] and "I would" in out["drafts"][-1]["answer"]
    import json

    from app.technical_query_reply_checks import FIRST_PERSON_MARK, stored_first_person

    assert FIRST_PERSON_MARK in json.loads(out["drafts"][-1]["unresolved_json"]) and stored_first_person(out["drafts"][-1])
