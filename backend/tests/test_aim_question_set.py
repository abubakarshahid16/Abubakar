"""A question set under review is answered, one row per question (`aim_review.question_set`, AIM_QUESTION_SET_ANSWERS_ENABLED).

Invented data only: a technical query form TQ-90012 asks four questions about an invented XW pump ZQ-100; the held specification
ZQ-SPEC-1 answers two of them, two are not answerable from the documents held. A fake model, a fake local search; no socket, no
paid call."""

from __future__ import annotations

import dataclasses
import json
import re

import pytest

from app import aim_review, aim_review_store
from app.aim_review import engine as E
from app.aim_review import question_set as QS
from app.config import settings
from tests.test_aim_method_helpers import (
    BOOK_A,
    BOOK_C,
    PAPER,
    MemoryStore,
    _doc,
    open_aim_db,
)

TQ = "doc_tq90012"
SPEC = "doc_zqspec1"
Q1 = "1. Please confirm the material of the ZQ-100 pump casing."
Q2 = "2. Please confirm the seal arrangement of the ZQ-100 pump mechanical seal."
Q3 = "3. Please confirm the paint colour of the ZQ-100 pump baseplate."
Q4 = "4. Please advise the delivery date for the ZQ-100 spare impeller."
TQ_PAGES = {
    1: "TECHNICAL QUERY TQ-90012\nSubject: XW pump ZQ-100\n"
    + "\n".join((Q1, Q2, Q3, Q4))
    + "\n"
}
A1 = "4.1 The ZQ-100 pump casing shall be duplex stainless steel."
A2 = "4.2 The mechanical seal of the ZQ-100 pump shall be a double seal to Plan 53B."
SPEC_PAGES = {
    1: "ZQ-SPEC-1 SPECIFICATION FOR XW PUMPS\n" + A1 + "\n",
    2: A2 + "\nThe spare impeller is listed in the spares schedule.\n",
}
#: Held, NOT on the run's list, and it would answer question 3: never searched, never sent.
SECRET = "The ZQ-100 pump baseplate paint colour shall be grey."
WORDS = {1: ("casing",), 2: ("seal",), 3: ("paint", "colour"), 4: ("impeller",)}


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    for conn in open_aim_db(tmp_path, monkeypatch):
        with conn:
            _doc(conn, TQ, "TQ-90012.pdf", "CONTRACTOR_SUBMITTAL", TQ_PAGES)
            _doc(conn, SPEC, "ZQ-SPEC-1.pdf", "SPECIFICATION", SPEC_PAGES)
            conn.execute(
                "UPDATE pages SET text = text || ? WHERE document_id = ? AND page_no = 2",
                (SECRET + "\n", BOOK_C),
            )
        yield conn


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(
        settings, "aim_question_set_answers_enabled", True, raising=False
    )


def _fake_search(seen):
    from app import db

    def fake(question, **kw):
        allowed = frozenset(kw.get("allowed_document_ids") or ())
        seen.append(allowed)
        if kw.get("document_id"):
            allowed &= {kw["document_id"]}
        words = [
            w for w in ("casing", "seal", "paint", "impeller") if w in question.lower()
        ]
        hits = []
        conn = db.connect()
        for d in sorted(allowed):
            for r in conn.execute(
                "SELECT page_no, text FROM pages WHERE document_id = ?", (d,)
            ).fetchall():
                for line in str(r[1]).splitlines():
                    if words and any(w in line.lower() for w in words):
                        hits.append(
                            {
                                "document_id": d,
                                "page_start": r[0],
                                "text": line,
                                "section": line[:4],
                                "rerank_score": 5.0,
                            }
                        )
        return {"hits": hits}

    return fake


@pytest.fixture
def searched(monkeypatch):
    """The local search, faked: every line of a document inside `allowed_document_ids` that holds a word of the query's subject is a
    hit (as the real search, it never looks outside that set). Records each call's allowed set."""
    seen: list[frozenset] = []
    monkeypatch.setattr("app.search.search", _fake_search(seen))
    return seen


def _listed(_step, _cached, _prompt, qs=(Q1, Q2, Q3, Q4)):
    return {
        "question_set": True,
        "questions": [
            {"no": str(n), "page": 1, "quote": q} for n, q in enumerate(qs, 1)
        ],
    }


def _material(prompt: str) -> list[dict]:
    return json.loads(prompt.split("THE QUESTIONS AND THEIR SOURCES:\n", 1)[1])


def _answering(quote_for=None, source_for=None):
    """The AI's answers: questions 1 and 2 from the source that holds their subject (its whole line quoted); 3 and 4 not found."""

    def answer(_step, _cached, prompt):
        rows = []
        for q in _material(prompt):
            n = int(q["q"][1:])
            src = next(
                (
                    s
                    for s in q["sources"]
                    if any(w in s["text"].lower() for w in WORDS.get(n, ()))
                ),
                None,
            )
            if n in (1, 2) and src:
                quote = (quote_for or {}).get(n, src["text"])
                sid = (source_for or {}).get(n, src["id"])
                rows.append(
                    {
                        "q": q["q"],
                        "found": True,
                        "answer": f"Invented answer {n}.",
                        "source": sid,
                        "quote": quote,
                    }
                )
            else:
                rows.append(
                    {
                        "q": q["q"],
                        "found": False,
                        "answer": "",
                        "source": "",
                        "quote": "",
                    }
                )
        return {"answers": rows}

    return answer


def _model(answers=None, **kw):
    base = {"aim_question_list": _listed, "aim_question_answers": _answering()}
    return E.FakeModel(
        kind="other",
        subject_key="technical_query",
        answers={**base, **(answers or {})},
        **kw,
    )


def _run(
    conn,
    model,
    allowed=frozenset({SPEC, BOOK_A}),
    run_id="run_qs_1",
    paper=TQ,
    shown=None,
):
    """The run, with the list the screen showed stored for it (`review_shown`: the paper and `shown`, by default the allowed set)."""
    from app import review_shown

    review_shown.ensure_schema(conn)
    with conn:
        review_shown.record_in(
            conn,
            run_id,
            [paper, *sorted(allowed if shown is None else shown)],
            "2026-12-07T00:00:00Z",
        )
    return aim_review.run(
        conn,
        run_id=run_id,
        paper_id=paper,
        allowed_books=allowed,
        store=MemoryStore(),
        max_usd=5.0,
        model=model,
    )


def _qs(r):
    return [ln for ln in r.lines if re.match(r"^QS\d{2}$", ln["item_id"])]


def _body(ln):
    """The comment after the AI mark and the question."""
    return ln["comment"].split('" ', 1)[1]


# ------------------------------------------------------------------ answered, not found, misquoted


def test_each_question_is_one_row_answered_from_the_held_spec_with_a_checked_quote(
    aim_db, on, searched
):
    r = _run(aim_db, _model())
    rows = _qs(r)
    assert [ln["item_id"] for ln in rows] == ["QS01", "QS02", "QS03", "QS04"]
    assert [ln["quote"] for ln in rows] == [
        Q1,
        Q2,
        Q3,
        Q4,
    ]  # the question's own words, found on its page
    assert all(ln["page"] == 1 and not ln["quote_unverified"] for ln in rows)
    for ln, words in ((rows[0], A1), (rows[1], A2)):
        assert ln["label"] == "AI opinion" and ln["book_document_id"] == SPEC
        assert (
            "Evidence: ZQ-SPEC-1" in ln["comment"]
            and words in ln["comment"]
            and "Answer: Invented answer" in ln["comment"]
        )
        assert ln["source"] == aim_review.CONTRACT_REQUIREMENT and ln["clause"] in (
            "4.1",
            "4.2",
        )
    assert "page 1:" in rows[0]["comment"] and "page 2:" in rows[1]["comment"]
    assert all(
        ln["comment"].startswith("AI, to be checked. Question ") for ln in rows
    )  # every row carries the AI mark and the question
    assert all(QS.NOTE in ln["code_note"] for ln in rows)
    assert r.identity["question_set"] == {
        "questions": 4,
        "answered": 2,
        "engineer_to_answer": 2,
    }
    assert len(r.lines) > len(rows)  # the review's ordinary comments stay
    assert r.status == "done"


def test_a_question_no_held_document_answers_says_not_found_only_when_all_was_searched(
    aim_db, on, searched
):
    rows = _qs(_run(aim_db, _model()))
    for ln in rows[2:]:
        assert ln["label"] == "Question" and _body(ln) == QS.NOT_FOUND
        assert ln["book_document_id"] == "" and ln["standard"] == ""
    assert aim_review.sendable(rows[2]) and aim_review.sendable(
        rows[0]
    )  # every question is on the comment sheet


def test_a_misquoted_answer_is_flagged_never_shown_as_answered(aim_db, on, searched):
    model = _model(
        {
            "aim_question_answers": _answering(
                quote_for={2: "The seal shall be a single seal of any make."}
            )
        }
    )
    rows = _qs(_run(aim_db, model))
    assert rows[0]["label"] == "AI opinion"
    bad = rows[1]
    assert bad["label"] == "Question" and QS.QUOTE_NOT_IN_SOURCE in bad["code_note"]
    assert (
        "were not found in ZQ-SPEC-1" in bad["comment"]
        and "Its draft: Invented answer 2." in bad["comment"]
    )
    assert QS.NOT_FOUND not in bad["comment"]


def test_a_one_word_quote_never_verifies(aim_db, on, searched):
    rows = _qs(
        _run(
            aim_db, _model({"aim_question_answers": _answering(quote_for={1: "shall"})})
        )
    )
    assert rows[0]["label"] == "Question" and "too short to check" in rows[0]["comment"]


def test_an_answer_resting_on_another_questions_source_is_not_evidence(
    aim_db, on, searched
):
    def other(_s, _c, prompt):
        rows = _answering()(_s, _c, prompt)
        src1 = next(
            s["id"]
            for q in _material(prompt)
            if q["q"] == "Q1"
            for s in q["sources"]
            if "casing" in s["text"].lower()
        )
        for r in rows["answers"]:
            if r["q"] == "Q2":
                r.update(source=src1, quote=A1)  # Q1's source, quoted word for word
        return rows

    rows = _qs(_run(aim_db, _model({"aim_question_answers": other})))
    assert (
        rows[1]["label"] == "Question"
        and QS.QUOTE_NOT_IN_SOURCE in rows[1]["code_note"]
    )
    assert "named no source" in rows[1]["comment"]


def test_a_question_not_on_its_page_is_kept_and_flagged(aim_db, on, searched):
    def listed(*a):
        out = _listed(*a)
        out["questions"][3]["quote"] = (
            "4. Please advise the invented words that stand nowhere."
        )
        return out

    rows = _qs(_run(aim_db, _model({"aim_question_list": listed})))
    assert len(rows) == 4 and rows[3]["quote"] == "" and rows[3]["page"] is None
    assert (
        rows[3]["quote_unverified"].startswith("4. Please advise")
        and QS.QUESTION_NOT_ON_PAGE in rows[3]["code_note"]
    )


def test_more_than_thirty_questions_are_thirty_rows_and_one_counted_row(
    aim_db, on, searched
):
    many = [
        f"{n}. Please confirm the invented value number {n} of the ZQ-100 pump casing."
        for n in range(1, 33)
    ]
    with aim_db:
        aim_db.execute(
            "UPDATE pages SET text = ? WHERE document_id = ?",
            ("TECHNICAL QUERY\n" + "\n".join(many) + "\n", TQ),
        )
    rows = _qs(
        _run(aim_db, _model({"aim_question_list": lambda *a: _listed(*a, qs=many)}))
    )
    assert len(rows) == QS.MAX_QUESTIONS + 1
    last = rows[-1]
    assert (
        last["item_id"] == "QS31"
        and "2 more question(s)" in last["comment"]
        and not aim_review.sendable(last)
    )


def test_the_quote_shows_the_page_it_stands_on_when_the_passage_spans_pages(aim_db):
    src = {"doc": SPEC, "name": "ZQ-SPEC-1", "page": 1, "page_end": 2}
    assert QS._where(aim_db, src, "double seal to Plan 53B") == "ZQ-SPEC-1, page 2"
    assert (
        QS._where(aim_db, src, "words on no page of the span")
        == "ZQ-SPEC-1, page 1 onward"
    )
    assert (
        QS._where(aim_db, {**src, "page_end": None}, "anything") == "ZQ-SPEC-1, page 1"
    )


# ------------------------------------------------------------------ privacy: only the run's list, every request through the gate


def test_only_documents_on_the_runs_list_are_searched_or_sent(aim_db, on, searched):
    model = _model()
    rows = _qs(_run(aim_db, model))
    assert searched and all(
        s <= {SPEC, BOOK_A} for s in searched
    )  # BOOK_C (held, not listed) is never searched
    asks = [c for c in model.asked if c["step"] == QS.STEP_ANSWER]
    assert asks and all(c["carries"] <= {TQ, SPEC, BOOK_A} for c in asks)
    assert all(SECRET not in c["prompt"] for c in model.asked)
    assert (
        _body(rows[2]) == QS.NOT_FOUND
    )  # the unlisted book would have answered it: it was not used


def test_every_request_declares_every_document_whose_passage_it_carries(
    aim_db, on, searched
):
    model = _model()
    _run(aim_db, model)
    asks = [c for c in model.asked if c["step"] == QS.STEP_ANSWER]
    assert asks
    for c in asks:
        named = {s["document"] for q in _material(c["prompt"]) for s in q["sources"]}
        assert named == {"ZQ-SPEC-1"} and c["carries"] == {TQ, SPEC}


def test_a_document_the_send_gate_refuses_is_never_in_a_request_and_is_said_so(
    aim_db, on, searched, monkeypatch
):
    monkeypatch.setattr(
        E, "gate_checker", lambda: lambda d: "blocked" if d == SPEC else None
    )
    model = _model()
    r = _run(aim_db, model)
    assert all(
        SPEC not in c["carries"] for c in model.asked if c["step"] == QS.STEP_ANSWER
    )
    rows = _qs(r)
    # 3: no listed document holds its subject, truly not found; 1, 2 and 4: a passage held back by the gate
    assert [_body(ln) for ln in rows] == [
        QS.NOT_SENDABLE,
        QS.NOT_SENDABLE,
        QS.NOT_FOUND,
        QS.NOT_SENDABLE,
    ]
    assert any(
        c["step"] == QS.STEP_EVIDENCE and "not sent" in c["code"] for c in r.calls
    )


def test_a_specification_not_on_the_list_shown_is_refused_by_the_real_gate(
    aim_db, on, searched
):
    model = _model()
    r = _run(aim_db, model, shown={BOOK_A})
    assert all(SPEC not in c["carries"] for c in model.asked)
    assert [ln["label"] for ln in _qs(r)] == ["Question"] * 4
    assert [_body(ln) for ln in _qs(r)] == [
        QS.NOT_SENDABLE,
        QS.NOT_SENDABLE,
        QS.NOT_FOUND,
        QS.NOT_SENDABLE,
    ]


def test_nothing_on_the_list_is_said_so_never_not_found(aim_db, on, searched):
    rows = _qs(_run(aim_db, _model(), allowed=frozenset()))
    assert len(rows) == 4 and all(_body(ln) == QS.NOTHING_LISTED for ln in rows)
    assert not searched


# ------------------------------------------------------------------ failures are said, never "not found"


def test_a_failed_search_of_a_list_holding_only_a_standard_is_said_on_every_row(
    aim_db, on, monkeypatch
):
    """`search_all` catches its own failures: its coverage says so, and the rows say the search did not complete."""

    def broken(*_a, **_k):
        raise RuntimeError("index unreadable")

    monkeypatch.setattr("app.search.search", broken)
    rows = _qs(_run(aim_db, _model(), allowed=frozenset({BOOK_A})))
    assert len(rows) == 4
    assert all(
        "did not complete" in ln["comment"] and QS.NOT_FOUND not in ln["comment"]
        for ln in rows
    )


def test_a_failed_specification_search_is_said_on_the_row(aim_db, on, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("index unreadable")

    monkeypatch.setattr("app.search.search", broken)
    rows = _qs(_run(aim_db, _model(), allowed=frozenset({SPEC})))
    assert all("did not complete" in ln["comment"] for ln in rows)


def test_a_failed_answer_step_is_said_on_each_row_and_in_the_run(aim_db, on, searched):
    r = _run(aim_db, _model(fail={QS.STEP_ANSWER: "bad_answer"}))
    rows = _qs(r)
    assert all(ln["label"] == "Question" for ln in rows)
    assert all("did not answer this question" in ln["comment"] for ln in rows[:2])
    assert any(c["step"] == QS.STEP_ANSWER and c["ok"] is False for c in r.calls)


def test_a_failed_list_writes_no_invented_row_and_is_said_in_the_run(
    aim_db, on, searched
):
    r = _run(aim_db, _model(fail={QS.STEP_LIST: "bad_answer"}))
    assert not _qs(r) and any(
        c["step"] == QS.STEP_LIST and c["ok"] is False for c in r.calls
    )


def test_a_failed_check_for_numbered_questions_never_stops_an_ordinary_review(
    aim_db, on, searched
):
    from app.aim_review_view import steps_not_applied

    plain = _run(
        aim_db, _model(answers={QS.STEP_LIST: {"question_set": False, "questions": []}})
    )
    for code in ("run_cap reached", "gate_closed", "stop not_approved", "bad_answer"):
        r = _run(aim_db, _model(fail={QS.STEP_LIST: code}))
        assert r.status == "done" and not r.stop_reason and not _qs(r), code
        assert [ln["comment"] for ln in r.lines] == [
            ln["comment"] for ln in plain.lines
        ], code
        said = [s["sentence"] for s in steps_not_applied(r.calls)
                if s["sentence"].startswith("The check for numbered questions could not run")]  # fmt: skip
        assert said and "question set" not in said[0].split("could not run")[0], code


def test_the_steps_own_time_limit_marks_only_its_rows_and_keeps_the_run(
    aim_db, on, searched, monkeypatch
):
    from app import aim_review_child

    assert aim_review_child.LIMIT_FIELDS[QS.LABEL_STEP] == "aim_step_minutes_questions"
    monkeypatch.setattr(settings, "aim_step_minutes_questions", 1e-9)
    r = _run(aim_db, _model())
    rows = _qs(r)
    assert r.status == "done" and len(rows) == 4 and len(r.lines) > 4
    assert all(
        "time limit" in ln["comment"] and ln["label"] == "Question" for ln in rows
    )
    assert not any(c["step"] == QS.STEP_ANSWER and c["code"] == "fake" for c in r.calls)


# ------------------------------------------------------------------ S1 unchanged; the way back; other papers


def test_s1_is_byte_identical_with_the_switch_on_and_off(aim_db, searched, monkeypatch):
    prompts = []
    for state in (True, False):
        monkeypatch.setattr(settings, "aim_question_set_answers_enabled", state)
        model = _model()
        _run(aim_db, model, run_id=f"run_s1_{state}")
        prompts.append(
            [
                (c["prompt"], c["cached_text"])
                for c in model.asked
                if c["step"] == "aim_identify"
            ]
        )
    assert prompts[0] == prompts[1] and prompts[0]


def test_a_paper_with_no_request_lines_is_never_asked_and_is_reviewed_exactly_as_before(
    aim_db, on, searched, monkeypatch
):
    assert not QS.candidate(
        {1: "Design pressure 12 bar\nNoise level: to be advised by the vendor later\n"}
    )
    on_model = E.FakeModel(kind="datasheet", subject_key="test_item")
    r_on = _run(
        aim_db, on_model, run_id="run_dat_on", paper=PAPER, allowed=frozenset({BOOK_A})
    )
    monkeypatch.setattr(settings, "aim_question_set_answers_enabled", False)
    off_model = E.FakeModel(kind="datasheet", subject_key="test_item")
    r_off = _run(
        aim_db,
        off_model,
        run_id="run_dat_off",
        paper=PAPER,
        allowed=frozenset({BOOK_A}),
    )
    assert (
        not _qs(r_on)
        and r_on.lines == r_off.lines
        and "question_set" not in r_on.identity
    )
    assert [c["prompt"] for c in on_model.asked] == [
        c["prompt"] for c in off_model.asked
    ]


#: Invented query forms whose requests are written as "Company to confirm / to advise": they must reach the question step.
DUTY_FORMS = {
    "doc_tq90014": {1: "TQ-90014\n1. Contractor proposes duplex casing; Company to confirm acceptance.\n"
                       "2. Company to advise the paint colour.\n"},
    "doc_tq90015": {1: "TECHNICAL QUERY\nThe contractor proposes a double seal for the ZQ-100 pump. COMPANY to confirm.\n"},
}  # fmt: skip


@pytest.mark.parametrize("paper", sorted(DUTY_FORMS))
def test_a_query_form_written_as_company_to_confirm_reaches_the_question_step(
    aim_db, on, searched, paper
):
    with aim_db:
        _doc(aim_db, paper, f"{paper}.pdf", "CONTRACTOR_SUBMITTAL", DUTY_FORMS[paper])
    assert QS.candidate(DUTY_FORMS[paper])
    model = _model({"aim_question_list": {"question_set": False, "questions": []}})
    _run(aim_db, model, paper=paper, run_id=f"run_{paper}")
    assert any(c["step"] == QS.STEP_LIST for c in model.asked)


def test_vendor_notes_on_a_datasheet_may_ask_once_but_give_no_row_when_the_ai_says_no(
    aim_db, on, searched, monkeypatch
):
    pages = {
        1: "PUMP DATASHEET\n1) Vendor to confirm the weight.\n2) Vendor to confirm the rating.\n"
    }
    with aim_db:
        _doc(aim_db, "doc_ds_notes", "ds.pdf", "CONTRACTOR_SUBMITTAL", pages)
    assert QS.candidate(pages)  # a false look: one call
    model = _model({"aim_question_list": {"question_set": False, "questions": []}})
    r = _run(aim_db, model, paper="doc_ds_notes", run_id="run_ds_on")
    assert not _qs(r) and "question_set" not in (r.identity or {})
    assert [c["step"] for c in model.asked].count(QS.STEP_LIST) == 1
    assert not any(c["step"] == QS.STEP_ANSWER for c in model.asked) and not searched
    monkeypatch.setattr(settings, "aim_question_set_answers_enabled", False)
    off = _run(aim_db, _model(), paper="doc_ds_notes", run_id="run_ds_off")
    assert [ln["comment"] for ln in r.lines] == [ln["comment"] for ln in off.lines]


def test_a_paper_the_ai_says_is_not_a_question_set_gets_no_row(aim_db, on, searched):
    model = _model({"aim_question_list": {"question_set": False, "questions": []}})
    r = _run(aim_db, model)
    assert not _qs(r) and "question_set" not in r.identity
    assert not any(c["step"] == QS.STEP_ANSWER for c in model.asked) and not searched


def test_switch_off_asks_nothing_and_answers_nothing(aim_db, searched, monkeypatch):
    monkeypatch.setattr(settings, "aim_question_set_answers_enabled", False)
    model = _model()
    r = _run(aim_db, model)
    assert not _qs(r) and "question_set" not in r.identity
    assert not any(c["step"].startswith("aim_question") for c in model.asked)
    assert not searched


def test_code_sees_request_lines_on_a_query_form():
    assert QS.candidate(TQ_PAGES)
    assert QS.candidate({1: "Is the casing duplex?\nIs the seal double?\n"})
    assert QS.candidate({1: "CLARIFICATION\n1. Please confirm the casing material.\n"})
    assert not QS.candidate(
        {1: "1. Please confirm the casing material.\n"}
    )  # one request, no form word
    assert QS.candidate(
        {
            1: "1) Vendor requests COMPANY to approve the alternative seal.\n2) Kindly advise the rating.\n"
        }
    )
    assert QS.candidate({1: "TQ\n1) Confirm the casing material is acceptable.\n"})


def test_the_question_step_is_shown_at_the_judgings_place_on_the_job_row_and_the_live_page():
    from app import aim_review_child, aim_review_jobs, aim_review_live

    assert (
        aim_review_jobs.SUB_STEPS
        == aim_review_live.SUB_STEPS
        == {QS.LABEL_STEP: "judge"}
    )
    assert (
        QS.LABEL_STEP in aim_review_child.LIMIT_FIELDS
        and QS.LABEL_STEP not in aim_review_jobs.STEPS
    )
    steps = aim_review_live._steps({"label": QS.LABEL_STEP}, "running")
    assert [s["state"] for s in steps] == ["completed"] * 3 + ["active", "pending"]


# ------------------------------------------------------------------ the store, the CRS files and completeness


def test_completeness_holds_and_the_team_file_shows_every_question_and_answer(
    aim_db, on, searched
):
    import io

    from openpyxl import load_workbook

    from app import access, aim_review_completeness
    from app.main import app
    from tests.test_g_signoff import client

    r = _run(aim_db, _model(), run_id="run_qs_crs")
    now = "2026-12-07T10:00:00Z"
    aim_db.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                   ("run_qs_crs", TQ, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(aim_db, "run_qs_crs", TQ, now)
    aim_review_store.finish_run(aim_db, "run_qs_crs", dataclasses.asdict(r), now)
    rep = aim_review_completeness.verify("run_qs_crs", access.unrestricted_scope())
    assert rep["ok"], rep
    n = aim_db.execute(
        f"SELECT COUNT(*) FROM {aim_review_store.LINES} WHERE run_id = ?",
        ("run_qs_crs",),
    ).fetchone()[0]
    assert n == len(r.lines)
    for copy in ("team", "crs"):  # the team file and the client comment sheet
        try:
            got = client(TQ, SPEC, BOOK_A).get(
                f"/api/reviews/papers/{TQ}/general/sheet",
                params={"run_id": "run_qs_crs", "copy": copy},
            )
        finally:
            app.dependency_overrides.clear()
        assert got.status_code == 200, (copy, got.text)
        cells = [str(v) for ws in load_workbook(io.BytesIO(got.content)).worksheets for row in ws.iter_rows(values_only=True)
                 for v in row if v]  # fmt: skip
        for q in (
            "material of the ZQ-100 pump casing",
            "seal arrangement",
            "paint colour",
            "spare impeller",
        ):
            assert any(q in c for c in cells), (copy, q)
        assert any("Invented answer 1." in c for c in cells) and any(
            QS.NOT_FOUND in c for c in cells
        ), copy
