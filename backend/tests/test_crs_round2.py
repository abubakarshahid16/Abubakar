"""CRS Round 2 (`aim_round2`, `aim_round2_store`, `aim_review.round2`, `aim_round2_sheet`): a contractor's new revision is reviewed
and every comment of the earlier revision's sheet gets a status. Invented papers, numbers and words only; the method's FAKE model;
nothing is sent and no money is spent."""

from __future__ import annotations

import dataclasses
import io
import json
import re

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import (
    access,
    aim_review_completeness,
    aim_review_jobs,
    aim_review_sheet,
    aim_review_store,
    aim_review_view,
    aim_round2,
    aim_round2_sheet,
    aim_round2_store,
    db,
    job_queue,
    review_engine,
)
from app.aim_review import engine as method_engine
from app.aim_review import round2 as step
from app.aim_review.rule_form import PLAIN_FORM
from app.config import settings
from app.main import app
from tests.test_aim_dry_run import PAPERS, _doc, _library
from tests.test_p3_review_jobs import _user, temp_storage  # noqa: F401 - fixture

OLD, NEW, OTHER = "doc_r2_old01", "doc_r2_new01", "doc_r2_oth01"
NUMBER = "INV-R2-0100"
OLD_PAGES = {
    1: "Invented pump sheet\nDesign pressure: 10 bar\nMaterial: invented grade X1\nNozzle loads: not stated\n"
}
NEW_PAGES = {1: "Invented pump sheet revision B\nDesign pressure: 16 bar\nMaterial: invented grade X1\n"
                "Casing drain: provided with invented plug\n"}  # fmt: skip
#: The earlier review's sent lines (one comment each): field, label, quote, comment, numbers, code's own comparison.
#: The design pressure's limit was read by code from the rule's verified words (`code_numbers.decide_quoted`), with the proven mark
#: (`rule_form.PLAIN_FORM`: a verdict stored without it is never reused, review of #2176 seventh round) and the rule's subject names
#: beside it (eighth round). Nothing writes the mark now (twelfth round); this stored line tests that the mark is carried.
CODE_READ = {"result": "fail", "why": "10 bar >= 15 bar: false", "paper": [10.0, "bar"], "rule": [15.0, "bar"],
             "read_from": "verified quotes", "op": ">=", "plain": PLAIN_FORM, "names": ["design pressure"]}  # fmt: skip
EARLIER = [
    ("Design pressure", "Not met", "Design pressure: 10 bar", "The design pressure is below the invented minimum.",
     {"paper_value": "10", "paper_unit": "bar", "operator": ">=", "rule_value": "15", "rule_unit": "bar"}, CODE_READ),
    ("Casing drain", "Question", "", "State the casing drain arrangement.", None, None),
    ("Material", "Not met", "Material: invented grade X1", "The invented grade X1 is not allowed by the invented rule.", None, None),
    ("Nozzle loads", "AI opinion", "Nozzle loads: not stated", "Nozzle loads are not given.", None, None),
]  # fmt: skip


def _classify(
    conn,
    doc_id: str,
    number: str | None,
    revision: str | None,
    superseded_by: str | None = None,
) -> None:
    conn.execute(
        "UPDATE document_classification SET document_number = ?, revision = ?, superseded_by = ? WHERE document_id = ?",
        (number, revision, superseded_by, doc_id),
    )


def _earlier_run(
    conn, paper: str = OLD, run_id: str = "run_r2_earlier", earlier=None
) -> str:
    aim_review_store.ensure_schema(conn)
    aim_review_store.start_run(conn, run_id, paper, "2026-11-30T00:00:00Z")
    lines = [
        {"item_id": f"C{i}", "label": label, "field": field, "page": 1, "quote": quote, "comment": comment,
         "standard": "INV-STD-7", "clause": f"4.{i}", "source": "held standard", "topic": field.lower(), "numbers": nums,
         "code_compare": cmp}
        for i, (field, label, quote, comment, nums, cmp) in enumerate(EARLIER if earlier is None else earlier, 1)
    ]  # fmt: skip
    aim_review_store.finish_run(
        conn, run_id, {"status": "done", "lines": lines}, "2026-11-30T00:10:00Z"
    )
    return run_id


@pytest.fixture
def r2(temp_storage, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "review_old_engine_enabled", False)
    monkeypatch.setattr(settings, "agent_review_enabled", True)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    monkeypatch.setattr(settings, "claude_spend_log", settings.data_dir / "spend.jsonl")
    real = review_engine.read_facts

    def lane_open(conn, document_id, allowed):
        facts, reading = real(conn, document_id, allowed)
        return dataclasses.replace(facts, agent_enabled=True, provider="per_task", agent_engine_claude=True, lane_open=True,
                                   caps_ok=True), reading  # fmt: skip

    monkeypatch.setattr(review_engine, "read_facts", lane_open)
    ids = _library()
    conn = db.connect()
    with conn:
        _doc(conn, OLD, "CONTRACTOR_SUBMITTAL", OLD_PAGES)
        _doc(conn, NEW, "CONTRACTOR_SUBMITTAL", NEW_PAGES)
        _doc(
            conn,
            OTHER,
            "CONTRACTOR_SUBMITTAL",
            {1: "Invented other sheet\nTag: invented\n"},
        )
        _classify(conn, OLD, NUMBER, "A")
        _classify(conn, NEW, NUMBER, "B")
        _classify(conn, OTHER, "INV-R2-0999", "A")
        for d in (OLD, NEW, OTHER):
            conn.execute(
                "INSERT OR REPLACE INTO document_kinds (document_id, kind, state, routed_at) VALUES (?, 'datasheet', 'confirmed', 'x')",
                (d,),
            )
    _earlier_run(conn)
    every = [*ids, OLD, NEW, OTHER]
    return {
        "admin": _user("adm", every, admin=True),
        "narrow": _user("nar", [i for i in every if i != OLD], admin=True),
        "all": frozenset(every),
    }


def _answer(_step, _cached, prompt):
    """The fake connected model's Round 2 answer: closed with a value, closed, still open, closed on a quote the paper lacks."""
    by_field = {
        "Design pressure": {"status": "closed", "page": 1, "quote": "Design pressure: 16 bar", "new_value": "16", "new_unit": "bar"},
        "Casing drain": {"status": "closed", "page": 1, "quote": "Casing drain: provided with invented plug"},
        "Material": {"status": "open", "page": 1, "quote": "Material: invented grade X1", "reason": "unchanged"},
        "Nozzle loads": {"status": "closed", "page": 1, "quote": "Nozzle loads: 4 kN invented"},
    }  # fmt: skip
    checks = []
    for line in prompt.split("THE EARLIER COMMENTS:")[-1].strip().splitlines():
        row = json.loads(line)
        checks.append({"n": row["n"], **by_field[row["field"]]})
    return {"checks": checks}


def _start_and_run(
    w, paper=NEW, engine="claude", headers="admin", extra=None, answers=None, drop=()
):
    client = TestClient(app)
    params = {"submittal_document_id": paper, "engine": engine, **(extra or {})}
    plan = client.get("/api/reviews/plan", params=params, headers=w[headers])
    assert plan.status_code == 200, plan.text
    plan = plan.json()
    shown = [d["id"] for d in plan["documents"]["leaving"] if d["id"] not in drop]
    body = {
        "submittal_document_id": paper,
        "engine": engine,
        "shown_document_ids": shown,
        **(extra or {}),
    }
    started = client.post("/api/reviews/start", json=body, headers=w[headers])
    assert started.status_code == 200, started.text
    worker = job_queue.worker_id()
    job_id = aim_review_jobs.claim_next(worker)
    model = method_engine.FakeModel(kind="datasheet", subject_key="r2_fake",
                                    answers={"aim_round2": _answer} if answers is None else answers)  # fmt: skip
    assert aim_review_jobs.run(job_id, worker, model=model) == job_queue.DONE
    page = client.get(f"/api/reviews/papers/{paper}/general", headers=w[headers])
    sheet = client.get(f"/api/reviews/papers/{paper}/general/sheet", headers=w[headers])
    return {
        "plan": plan,
        "shown": shown,
        "run_id": started.json()["review_run_id"],
        "page": page,
        "sheet": sheet,
        "model": model,
    }


# ------------------------------------------------------------------ the link


def test_revision_order_is_code_only_and_never_a_guess():
    assert (
        aim_round2.later("B", "A")
        and aim_round2.later("0", "C")
        and aim_round2.later("C02", "C01")
    )
    assert aim_round2.later("Rev 2", "Rev 1") and aim_round2.later("AA", "Z")
    assert aim_round2.later("A", "B") is False
    assert aim_round2.later("draft?", "A") is None and aim_round2.later("", "A") is None


def test_linked_by_number_and_later_revision(r2):
    conn = db.connect()
    link = aim_round2.find_earlier(conn, NEW, r2["all"])
    assert (link.earlier_id, link.how, link.revision) == (
        OLD,
        aim_round2.HOW_NUMBER,
        "A",
    )
    assert (
        aim_round2.find_earlier(conn, OLD, r2["all"]).earlier_id is None
    )  # the older one has no earlier revision
    assert (
        aim_round2.find_earlier(conn, OTHER, r2["all"]).earlier_id is None
    )  # another number is never linked by itself


def test_linked_by_superseded_by_even_with_another_number(r2):
    conn = db.connect()
    with conn:
        _classify(conn, OTHER, "INV-R2-0999", "A", superseded_by=NEW)
        _classify(conn, OLD, NUMBER, "A")
    link = aim_round2.find_earlier(conn, NEW, r2["all"])
    assert (link.earlier_id, link.how) == (OTHER, aim_round2.HOW_SUPERSEDED)


def test_an_unreadable_earlier_revision_is_counted_never_linked(r2):
    conn = db.connect()
    link = aim_round2.find_earlier(conn, NEW, r2["all"] - {OLD})
    assert link.earlier_id is None and link.hidden == 1
    picked = aim_round2.find_earlier(conn, NEW, r2["all"] - {OLD}, picked=OLD)
    assert (
        picked.earlier_id is None
        and picked.refused_code == aim_round2.NOT_READABLE_CODE
    )
    assert (
        aim_round2.find_earlier(conn, NEW, r2["all"], picked=NEW).refused_code
        == aim_round2.SAME_PAPER_CODE
    )
    other = aim_round2.find_earlier(
        conn, NEW, r2["all"], picked=OTHER
    )  # a pick may name another number
    assert (other.earlier_id, other.how) == (OTHER, aim_round2.HOW_PICKED)


def test_a_pick_the_person_may_not_read_is_refused_at_plan_and_start(r2):
    client = TestClient(app)
    params = {
        "submittal_document_id": NEW,
        "engine": "claude",
        "previous_document_id": OLD,
    }
    plan = client.get("/api/reviews/plan", params=params, headers=r2["narrow"]).json()
    assert plan["round2"][
        "refused_code"
    ] == aim_round2.NOT_READABLE_CODE and OLD not in json.dumps(plan["notes"])
    before = db.connect().execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    r = client.post(
        "/api/reviews/start",
        json={**params, "shown_document_ids": [NEW]},
        headers=r2["narrow"],
    )
    assert (
        r.status_code == 409
        and r.json()["detail"]["code"] == aim_round2.NOT_READABLE_CODE
    )
    assert (
        db.connect().execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == before
    )  # nothing queued


# ------------------------------------------------------------------ plan, run, page, file


def test_round2_review_gives_every_earlier_comment_a_status_and_its_sheet(r2):
    got = _start_and_run(r2)
    plan, run_id = got["plan"], got["run_id"]
    assert (
        plan["round2"]["active"]
        and plan["round2"]["comments"] == 4
        and plan["round2"]["earlier_document_id"] == OLD
    )
    assert any(
        n.startswith("Round 2 of revision A: 4 earlier comment(s) will be checked")
        for n in plan["notes"]
    )
    assert (
        OLD in got["shown"]
    )  # the earlier paper is listed before the start (its comments go with the step)
    asked = [a for a in got["model"].asked if a["step"] == step.STEP]
    assert (
        asked
        and all(a["carries"] == {NEW, OLD} for a in asked)
        and set().union(*(a["carries"] for a in asked)) <= set(got["shown"])
    )
    conn = db.connect()
    assert OLD not in (
        aim_review_store.run(conn, run_id)["books"] or []
    )  # never a rule book of the run
    page = got["page"].json()
    rows = {r["field"]: r for r in page["round2"]["rows"]}
    # review of #2176, twelfth round: with numeric checks on, Round 2 never compares a figure read from page text by code
    assert rows["Design pressure"]["status_words"] == "Closed (AI, to be checked)"
    assert "16 bar >= 15 bar" not in (rows["Design pressure"]["compared"] or "")
    assert (
        rows["Casing drain"]["status_words"] == "Closed (AI, to be checked)"
        and rows["Casing drain"]["page"] == 1
    )
    assert (
        rows["Material"]["status_words"] == "Still open (AI, to be checked)"
        and rows["Material"]["quote"]
    )
    assert (
        rows["Nozzle loads"]["status_words"] == "Not checked"
        and rows["Nozzle loads"]["reason"] == step.QUOTE_NOT_FOUND
    )
    assert (
        page["round2"]["sentence"]
        == "4 earlier comments: 2 closed, 1 still open, 1 not checked"
    )
    assert page["completeness"]["ok"] is True and page["completeness"]["round2"] == {
        "page": 4,
        "database": 4,
        "file_rows": 4,
        "recorded": 4,
    }
    assert got["sheet"].status_code == 200
    wb = load_workbook(io.BytesIO(got["sheet"].content))
    assert aim_round2_sheet.SHEET in wb.sheetnames and wb.sheetnames.index(
        aim_round2_sheet.SHEET
    ) < wb.sheetnames.index("All points")
    first = [
        str(c)
        for row in wb[wb.sheetnames[0]].iter_rows(values_only=True)
        for c in row
        if c
    ]
    assert any(
        "4 earlier comments: 2 closed, 1 still open, 1 not checked" in c for c in first
    )
    data = aim_round2_sheet._table(wb)
    assert len(data) == 4 and all(r[-1] == "AI, to be checked" for r in data)


def test_an_unanswered_step_leaves_every_earlier_comment_not_checked(r2):
    got = _start_and_run(
        r2, answers={}
    )  # the fake answers {} for the step: no check for any comment
    page = got["page"].json()
    assert page["round2"]["counts"]["not_checked"] == 4 and all(
        r["reason"] == step.NO_ANSWER for r in page["round2"]["rows"]
    )
    assert page["completeness"]["ok"] is True


def test_an_earlier_paper_not_on_the_list_shown_is_never_sent_and_says_why(r2):
    got = _start_and_run(r2, drop=(OLD,))
    asked = [a for a in got["model"].asked if a["step"] == step.STEP]
    assert (
        len(asked) == 1
    )  # asked once: the send gate refused it (nothing sent), the run asked no more
    rows = got["page"].json()["round2"]["rows"]
    assert len(rows) == 4 and all(
        r["status"] == aim_round2_store.NOT_CHECKED and "did not run" in r["reason"]
        for r in rows
    )


def test_completeness_refuses_the_file_when_a_round2_row_is_missing(r2):
    got = _start_and_run(r2)
    conn = db.connect()
    with conn:  # a forged loss: one stored row gone
        conn.execute(
            f"DELETE FROM {aim_round2_store.ROWS} WHERE run_id = ? AND n = 2",
            (got["run_id"],),
        )
    rep = aim_review_completeness.verify(got["run_id"], access.unrestricted_scope())
    assert (
        rep["ok"] is False
        and rep["round2"]["database"] == 3
        and rep["round2"]["recorded"] == 4
    )
    assert "the start recorded 4" in rep["sentence"]
    with pytest.raises(aim_review_completeness.Incomplete):
        aim_review_completeness.file_or_refuse(
            got["run_id"], access.unrestricted_scope()
        )


def test_a_viewer_who_may_not_open_the_earlier_paper_sees_counts_not_words(r2):
    got = _start_and_run(r2)
    conn = db.connect()
    run = aim_review_store.run(conn, got["run_id"])
    narrow = access.AccessScope(user_id="nar", allowed_document_ids=r2["all"] - {OLD})
    view = aim_review_view.build(conn, run, narrow)
    assert (
        len(view["round2"]["rows"]) == 4
        and view["round2"]["earlier"]["document_id"] is None
    )
    assert all(
        r["earlier_comment"] == aim_round2_sheet.HIDDEN_EARLIER
        for r in view["round2"]["rows"]
    )
    assert "invented minimum" not in json.dumps(view["round2"])


def test_a_finding_that_repeats_an_earlier_comment_is_marked_a_repeat():
    row = {"field": "Material; Grade", "standard": "INV-STD-7", "clause": "4.3"}
    loose = {"field": "Material", "standard": "", "clause": ""}
    points = [
        {
            "n": 1,
            "label": "Not met",
            "code_note": "",
            "field": "material",
            "standard": "INV-STD-7",
            "clause": "4.3",
        },
        {
            "n": 2,
            "label": "Not met",
            "code_note": "",
            "field": "Material",
            "standard": "INV-STD-7",
            "clause": "9.9",
        },
        {
            "n": 3,
            "label": "Met",
            "code_note": "",
            "field": "Material",
            "standard": "",
            "clause": "",
        },
        {
            "n": 4,
            "label": "Question",
            "code_note": "",
            "field": "Grade",
            "standard": "",
            "clause": "",
        },
        {
            "n": 5,
            "label": "Question",
            "code_note": "",
            "field": "Casing",
            "standard": "",
            "clause": "",
        },
    ]
    # n1 names the same rule and clause: a repeat; n4 shares a field but names no rule: only a POSSIBLE repeat;
    # another clause, a Met, another field: not repeats
    assert aim_round2_sheet._repeats(row, points) == ([1], [4])
    # an earlier comment that names no rule: a field match alone is never more than a possible repeat
    assert aim_round2_sheet._repeats(loose, points) == ([], [1, 2])


def test_status_by_code_never_closes_on_an_unfound_quote(monkeypatch):
    from app.aim_review.paper import Paper

    paper = Paper(paper_id=NEW, pages=NEW_PAGES)
    r = {
        "n": 1,
        "field": "Design pressure",
        "numbers": {"operator": ">=", "rule_value": "15", "rule_unit": "bar"},
        # read by code from the rule's verified words, with the rule's subject names
        "code_limit": {
            "op": ">=",
            "value": "15",
            "unit": "bar",
            "names": ["design pressure"],
        },
    }
    assert step.decide(r, {"status": "closed", "page": 1, "quote": "Design pressure: 12 bar", "new_value": "12", "new_unit": "bar"}, paper)["status"] == aim_round2_store.NOT_CHECKED  # fmt: skip
    low = Paper(paper_id=NEW, pages={1: "Design pressure: 12 bar now stated\n"})
    closed = {
        "status": "closed",
        "page": 1,
        "quote": "Design pressure: 12 bar",
        "new_value": "12",
        "new_unit": "bar",
    }
    # numeric checks on (live): a figure read from page text is never compared by code in Round 2 (#2176, twelfth round)
    assert step.decide(r, dict(closed), low)["status"] == aim_round2_store.CLOSED_AI
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", False, raising=False)
    assert (
        step.decide(r, dict(closed), low)["status"] == aim_round2_store.OPEN_CODE
    )  # as main
    assert (
        step.decide(r, {"status": "cannot tell"}, paper)["status"]
        == aim_round2_store.NOT_CHECKED
    )
    assert step.decide(r, None, paper)["reason"] == step.NO_ANSWER


def test_code_compares_only_a_quote_about_the_same_quantity(monkeypatch):
    from app.aim_review.paper import Paper

    r = {
        "n": 1,
        "field": "Design pressure",
        "numbers": {"operator": ">=", "rule_value": "15", "rule_unit": "bar"},
        # read by code from the rule's verified words, with the rule's subject names
        "code_limit": {
            "op": ">=",
            "value": "15",
            "unit": "bar",
            "names": ["design pressure"],
        },
    }
    other = Paper(paper_id=NEW, pages={1: "Test pressure: 16 bar invented\n"})
    got = step.decide(r, {"status": "closed", "page": 1, "quote": "Test pressure: 16 bar", "new_value": "16", "new_unit": "bar"}, other)  # fmt: skip
    assert (
        got["status"] == aim_round2_store.CLOSED_AI and not got["compared"]
    )  # the AI's word, to be checked
    label_above = Paper(paper_id=NEW, pages={1: "Design pressure: 16 bar (invented)\n"})
    got = step.decide(r, {"status": "closed", "page": 1, "quote": "16 bar (invented)", "new_value": "16", "new_unit": "bar"}, label_above)  # fmt: skip
    # numeric checks on (live): never compared by code from page text (#2176, twelfth round), the AI's word stands
    assert got["status"] == aim_round2_store.CLOSED_AI and not got["compared"]
    # numeric checks off: the field words on the quote's line, as before
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", False, raising=False)
    got = step.decide(r, {"status": "closed", "page": 1, "quote": "16 bar (invented)", "new_value": "16", "new_unit": "bar"}, label_above)  # fmt: skip
    assert got["status"] == aim_round2_store.CLOSED_CODE


def test_issue_codes_and_three_letter_marks_are_never_ordered(r2):
    for new, old in (
        ("IFC", "IFR"),
        ("IFR", "IFC"),
        ("AFC", "IFA"),
        ("NEW", "C"),
        ("C", "NEW"),
        ("ABC", "AB"),
    ):
        assert aim_round2.later(new, old) is None, (new, old)
    conn = db.connect()
    with conn:
        _classify(conn, OLD, NUMBER, "IFR")
        _classify(conn, NEW, NUMBER, "IFC")
    assert (
        aim_round2.find_earlier(conn, NEW, r2["all"]).earlier_id is None
    )  # never linked by number
    picked = aim_round2.find_earlier(
        conn, NEW, r2["all"], picked=OLD
    )  # a pick still works
    assert (picked.earlier_id, picked.how) == (OLD, aim_round2.HOW_PICKED)


def test_a_comment_whose_rule_book_is_not_on_the_list_is_never_sent(r2):
    conn = db.connect()
    book = "doc_dry_bookP1"  # held, readable, but never on this paper's list
    with conn:
        conn.execute(
            "UPDATE aim_lines SET book_document_id = ? WHERE run_id = 'run_r2_earlier' AND field = 'Casing drain'",
            (book,),
        )
    got = _start_and_run(r2)
    assert book not in got["shown"]
    asked = [a for a in got["model"].asked if a["step"] == step.STEP]
    assert asked and all(book not in a["carries"] for a in asked)
    assert all("Casing drain" not in a["prompt"] for a in asked)  # its words never went
    rows = {r["field"]: r for r in got["page"].json()["round2"]["rows"]}
    assert rows["Casing drain"]["status"] == aim_round2_store.NOT_CHECKED
    assert rows["Casing drain"]["reason"].startswith(
        "not checked: its rule book is not on the list of documents sent"
    )
    assert (
        rows["Design pressure"]["status_words"] == "Closed (AI, to be checked)"
    )  # the others are still checked (never by code from page text, #2176 twelfth round)


def test_earlier_comments_past_the_limit_are_not_checked_and_the_plan_says_so(
    r2, monkeypatch
):
    monkeypatch.setattr(aim_round2, "MAX_CHECKED", 2)
    got = _start_and_run(r2)
    assert any(
        "Only the first 2 are checked; the other 2 will be marked not checked" in n
        for n in got["plan"]["notes"]
    )
    rows = got["page"].json()["round2"]["rows"]
    assert [r["status"] == aim_round2_store.NOT_CHECKED for r in rows[2:]] == [
        True,
        True,
    ]
    assert all(r["reason"] == step.OVER_LIMIT.format(n=2) for r in rows[2:])
    assert got["page"].json()["completeness"]["ok"] is True


# ------------------------------------------------------------------ a review that is no Round 2 is unchanged


def _cells(xlsx: bytes) -> dict:
    wb = load_workbook(io.BytesIO(xlsx))
    stamp = re.compile(r"\d{4}-\d{2}-\d{2}T[\d:.+Z-]+")
    return {ws.title: [[stamp.sub("T", str(c)) if c is not None else None for c in row] for row in ws.iter_rows(values_only=True)]
            for ws in wb.worksheets}  # fmt: skip


def test_a_review_that_is_no_round2_is_unchanged(r2, monkeypatch):
    paper = PAPERS["datasheet"][0]
    got = _start_and_run(r2, paper=paper)
    assert "round2" not in got["plan"] and "round2" not in got["page"].json()
    conn = db.connect()
    assert aim_round2_store.run_record(conn, got["run_id"]) is None
    run = aim_review_store.run(conn, got["run_id"])
    with_hooks = aim_review_sheet.build(aim_review_view.build(conn, run, None))
    monkeypatch.setattr(
        aim_round2_sheet, "attach", lambda conn, run, view, scope=None: view
    )
    monkeypatch.setattr(aim_round2_sheet, "add", lambda wb, model: None)
    without = aim_review_sheet.build(aim_review_view.build(conn, run, None))
    assert _cells(with_hooks) == _cells(without)


def test_switched_off_no_link_no_step_no_sheet(r2, monkeypatch):
    monkeypatch.setattr(settings, "crs_round2_enabled", False)
    got = _start_and_run(r2)
    assert "round2" not in got["plan"] and OLD not in got["shown"]
    assert not [a for a in got["model"].asked if a["step"] == step.STEP]
    assert (
        aim_round2_store.run_record(db.connect(), got["run_id"]) is None
        and "round2" not in got["page"].json()
    )


def test_a_limit_only_the_judge_gave_is_never_compared_by_code(r2):
    """The earlier design-pressure comment carries the judge's numbers only (no comparison by code from the rule's verified words):
    Round 2 gives the AI's status with the new value shown as its reading, never "compared by code"."""
    conn = db.connect()
    with conn:
        conn.execute("DELETE FROM aim_runs WHERE run_id = 'run_r2_earlier'")
        conn.execute("DELETE FROM aim_lines WHERE run_id = 'run_r2_earlier'")
    _earlier_run(conn, earlier=[(*EARLIER[0][:5], None), *EARLIER[1:]])
    got = _start_and_run(r2)
    rows = {r["field"]: r for r in got["page"].json()["round2"]["rows"]}
    design = rows["Design pressure"]
    assert (
        design["status_words"] == "Closed (AI, to be checked)"
        and design["compared"] == ""
    )
    assert (
        step.NEW_VALUE.format(value="16 bar") in design["reason"]
        and step.NOT_CODE_LIMIT in design["reason"]
    )
    stored = aim_round2_store.rows(db.connect(), got["run_id"])
    assert stored[0]["code_limit"] is None


def test_the_code_read_limit_is_stored_with_the_earlier_comment(r2):
    got = _start_and_run(r2)
    stored = aim_round2_store.rows(db.connect(), got["run_id"])
    # in its own column, never inside the judge's numbers
    assert stored[0]["code_limit"] == {
        "op": ">=",
        "value": "15",
        "unit": "bar",
        "names": ["design pressure"],
    }
    assert "code_limit" not in stored[0]["numbers"]
    assert all(r["code_limit"] is None for r in stored[1:])


def test_a_judges_numbers_carrying_a_code_limit_key_never_pass_for_codes(r2):
    """Reviewer A's probe of #2177: the judge's own numbers hold a "code_limit" (<= 999 bar) on a line code never compared. It is
    dropped at intake (`steps.CODE_RESERVED`) and when the comment is recorded; Round 2 gives the AI's status."""
    from app.aim_review import steps

    forged = {
        **EARLIER[0][4],
        "operator": "<=",
        "rule_value": "999",
        "code_limit": {"op": "<=", "value": "999", "unit": "bar"},
    }
    comment = {"n": 1, "lines": [1], "numbers": forged}
    assert aim_round2._numbers(comment) == {
        k: v for k, v in forged.items() if k != "code_limit"
    }
    assert (
        aim_round2._code_limit(
            comment, {1: {"n": 1, "compared": ""}}, [{"code_compare": None}]
        )
        is None
    )
    assert "code_limit" in steps.CODE_RESERVED
    conn = db.connect()
    with conn:
        conn.execute("DELETE FROM aim_runs WHERE run_id = 'run_r2_earlier'")
        conn.execute("DELETE FROM aim_lines WHERE run_id = 'run_r2_earlier'")
    _earlier_run(conn, earlier=[(*EARLIER[0][:4], forged, None), *EARLIER[1:]])
    got = _start_and_run(r2)
    design = {r["field"]: r for r in got["page"].json()["round2"]["rows"]}[
        "Design pressure"
    ]
    assert design["status_words"] == "Closed (AI, to be checked)"
    assert "999" not in design["compared"]
    stored = aim_round2_store.rows(db.connect(), got["run_id"])
    assert stored[0]["code_limit"] is None and "code_limit" not in stored[0]["numbers"]


def test_a_line_whose_rule_book_the_starter_may_not_open_gives_no_limit(r2):
    """Rule 5: code's comparison of a line whose book the starter may not open is not shown to them, so it gives Round 2 no limit;
    the app's own counting (no viewer) still sees it."""
    conn = db.connect()
    with conn:
        conn.execute("DELETE FROM aim_runs WHERE run_id = 'run_r2_earlier'")
        conn.execute("DELETE FROM aim_lines WHERE run_id = 'run_r2_earlier'")
    run_id = _earlier_run(conn)
    with conn:  # the design-pressure line rests on a rule book that is not in the library (hidden from every viewer)
        conn.execute(
            "UPDATE aim_lines SET book_document_id = 'doc_r2_book_gone' WHERE run_id = ? AND item_id = 'C1'",
            (run_id,),
        )
    run = aim_review_store.run(conn, run_id)
    viewer = access.AccessScope(user_id="adm", allowed_document_ids=r2["all"])
    seen, _ = aim_round2.earlier_comments(conn, run, viewer)
    assert seen[0]["field"] == "Design pressure" and seen[0]["code_limit"] is None
    counted, _ = aim_round2.earlier_comments(conn, run, None)
    assert counted[0]["code_limit"] == {
        "op": ">=",
        "value": "15",
        "unit": "bar",
        "names": ["design pressure"],
    }
