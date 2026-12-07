# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""Milestone 2, duplicate comments, under the owner's direction of 2 Dec 2026: the same book, clause and page do NOT by themselves make
two findings one. A Question and an AI opinion join only when they raise the SAME issue: one checklist item, one field, one quoted
place, the same compare kind, the judge's same numbers and the same tags, values, units and asked action. Every other pair, every
Not met / Fail and anything code compared stays its own comment. The merged comment, its card and the contractor copy carry the
lead finding's words AND the other line's own ask. Only a run that recorded the marker when it started is merged (never by a date);
a signed run rebuilds the identical sheet. Invented values only."""

from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from app import aim_review_card as K
from app import aim_review_merge as M
from app import aim_review_signed_groups, aim_review_store, aim_review_view, db
from app.config import settings
from tests.test_aim_sheet_rule import BOOK, PAPER, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_asks import point
from tests.test_g_signoff import CODE, client

V = aim_review_view
QUOTE = "Invented design pressure : 19 bar per the invented table"
OPINION = "The invented design pressure of 19 bar is above the invented limit; please confirm the basis."
QUESTION = "Please confirm the invented design pressure of 19 bar."


def _lines(comments):
    return sorted(c["lines"] for c in comments)


def _pair(first="AI opinion", **over):
    """One issue raised twice: an AI opinion and a Question of one item, clause, page, field and quote (`first` takes line 1)."""
    words = {"AI opinion": OPINION, "Question": QUESTION}
    second = "Question" if first == "AI opinion" else "AI opinion"
    return [
        point(1, label=first, item="C7", standard="ZQ-STD-1", clause="4.2", quote=QUOTE, comment=words[first], **over),
        point(2, label=second, item="C7", standard="ZQ-STD-1", clause="4.2", quote=QUOTE, comment=words[second]),
    ]  # fmt: skip


def _merged(points):
    comments, _ = V.comments_and_confirmations(points, by_clause=True)
    K.add(comments, [], points)
    return comments


@pytest.mark.parametrize("first", ["AI opinion", "Question"])
def test_one_issue_raised_twice_is_one_comment_and_its_ask_keeps_both(first):
    comments = _merged(_pair(first))
    assert _lines(comments) == [[1, 2]]
    c = comments[0]
    assert (
        c["shown_label"] == "AI opinion"
    )  # the finding leads, whichever line comes first
    assert c["comment"].startswith(OPINION) and QUESTION in c["comment"]
    # the card and so the contractor copy carry the lead's words AND the Question's own ask (reviewer's point a)
    assert c["we_ask"] == f"{OPINION}\n{K.ALSO_ASKED} {QUESTION}"


def test_the_same_ask_said_twice_is_said_once():
    pts = _pair()
    pts[1]["comment"] = OPINION
    assert _merged(pts)[0]["we_ask"] == OPINION


def _apart(points) -> bool:
    return _lines(V.comments_and_confirmations(points, by_clause=True)[0]) == [[1], [2]]


@pytest.mark.parametrize(
    "change",
    [
        {"item_id": "C8"},  # another requirement (reviewer's point b)
        {"compare_kind": "two paper values"},  # another compare kind (reviewer's point b)
        {"field": "Invented hydrotest pressure"},  # another observation
        {"comment": "Please confirm the invented design pressure of 19 bar for P-4410B."},  # another equipment tag
        {"comment": "Please confirm the invented design pressure of 21 bar."},  # another value
        {"comment": "Please confirm the invented design pressure of 19 psi."},  # another unit
        {"comment": "Please revise the invented design pressure of 19 bar."},  # another action asked of the contractor
        {"page": 9},
        {"clause": "4.3"},
        {"quote": "Invented design pressure : 21 bar per the invented table"},
        {"label": "Not met", "shown_label": "Fail, compared by code"},  # a verified numerical failure
        {"compare_result": "fail"},  # code compared it: its own comment
        {"numbers": {"paper_value": "19", "paper_unit": "bar", "operator": "<=", "rule_value": "25", "rule_unit": "bar"}},
    ],
)  # fmt: skip
def test_a_different_issue_never_joins(change):
    pts = _pair()
    pts[1].update(change)
    assert _apart(pts)


def test_two_lines_naming_the_same_tag_value_unit_and_action_join():
    pts = _pair()
    for p in pts:
        p["comment"] = p["comment"].replace("19 bar", "19 bar for P-4410A")
    assert _lines(V.comments_and_confirmations(pts, by_clause=True)[0]) == [[1, 2]]


def test_only_the_marker_a_run_recorded_at_its_start_merges_never_a_date():
    assert _apart(_pair()) is False
    assert _lines(V.comments_and_confirmations(_pair())[0]) == [[1], [2]]
    assert not M.clause_merge_for({"created_at": "2027-06-01T08:00:00Z"})
    assert not M.clause_merge_for(
        {"created_at": "2027-06-01T08:00:00Z", "grouping_version": None}
    )
    assert M.clause_merge_for(
        {"created_at": "2026-11-01T08:00:00Z", "grouping_version": M.SAME_ISSUE}
    )


def test_a_new_run_records_the_marker_when_it_starts(temp_db):
    with db.connect() as conn:
        aim_review_store.start_run(
            conn, "run-invented-new", PAPER, "2026-12-02T08:00:00Z"
        )
        run = aim_review_store.run(conn, "run-invented-new")
    # 2 Dec 2026 (second reviewer's faults 2 and 4): a new run records the later marker, which keeps the same-issue merge and adds one
    # accept/reject line per issue; a run that recorded SAME_ISSUE keeps its grouping (the tests below)
    assert run["grouping_version"] == M.PER_ISSUE and M.clause_merge_for(run)


# ---- a stored run: the page, the file, completeness and the signed rebuild -------------------------------------------------------

MARKED, OLD = "run-invented-marked", "run-invented-old"
BASE = f"/api/reviews/papers/{PAPER}/general"


def _stored_pair():
    over = {
        "item_id": "C07",
        "page": 4,
        "quote": QUOTE,
        "quote_unverified": None,
        "standard": "ZQ-STD-1",
        "clause": "4.2",
        "field": "Invented design pressure",
    }
    return [
        _line(1, "Question", "Question", comment=QUESTION, ask="concern", **over),
        _line(2, "AI opinion", "AI opinion", comment=OPINION, **over),
        _line(3, "Question", "Question", comment="Please state the invented corrosion allowance.", ask="open"),
    ]  # fmt: skip


@pytest.fixture
def stored(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(MARKED, _stored_pair())
    make_run(
        OLD, _stored_pair(), created="2026-12-05T10:00:00Z"
    )  # made after any date, but with no marker
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET grouping_version = ? WHERE run_id = ?",
            (M.SAME_ISSUE, MARKED),
        )
    return client(PAPER, BOOK)


def _page(c, run):
    r = c.get(f"{BASE}?run_id={run}")
    assert r.status_code == 200, r.text
    return r.json()


def _shown(page):
    return [
        (c["lines"], c["shown_label"], c["comment"], c["we_ask"])
        for c in page["comments"]
    ]


def _rows(c, run, copy=None):
    r = c.get(
        f"{BASE}/sheet", params={"run_id": run, **({"copy": copy} if copy else {})}
    )
    assert r.status_code == 200, r.text
    return r.content, {ws.title: [list(row) for row in ws.iter_rows(values_only=True)] for ws in load_workbook(io.BytesIO(r.content))}  # fmt: skip


def _without_one_finding(mp) -> None:
    """The card rules without `aim_review_one_finding`'s (6 Dec 2026), which join one field and value on any unsigned run."""
    old = tuple(
        r for r in K.CARD_RULES if r not in (K.RULE_ONE_FINDING, K.RULE_BLANK_CARD)
    )
    mp.setattr(K, "CARD_RULES", old)
    mp.setattr(settings, "crs_ai_first_enabled", False)  # older code: no AI-first output


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_a_marked_run_merges_and_page_database_and_file_agree(stored, monkeypatch):
    page = _page(stored, MARKED)
    assert [cm["lines"] for cm in page["comments"]] == [[1, 2], [3]]
    assert (
        page["completeness"]["ok"] is True
    )  # page = database = rows: every line in exactly one comment
    # a run without the marker: the same-issue pass does not run; the card rule of one finding (one field, one value) joins the pair
    old = _page(stored, OLD)
    assert [cm["lines"] for cm in old["comments"]] == [[1, 2], [3]]
    assert old["completeness"]["ok"] is True
    with monkeypatch.context() as before:
        _without_one_finding(before)
        old = _page(stored, OLD)
    assert [cm["lines"] for cm in old["comments"]] == [
        [1],
        [2],
        [3],
    ]  # without that card rule: exactly as before


def _sign(c, run):
    assert c.post(f"{BASE}/accept-rest", json={"run_id": run}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": run, "review_code": CODE})
    assert r.status_code == 200, r.text


def _split_everything(monkeypatch):
    """A later update that groups nothing: every sent line its own comment."""
    real = V.comments_and_confirmations

    def split(points, **kw):
        comments, confirmations = real(points, **kw)
        by_n = {p["n"]: p for p in points}
        return [{**by_n[n], "lines": [n], "pages": [by_n[n]["page"]]} for c in comments for n in c["lines"]], confirmations  # fmt: skip

    monkeypatch.setattr(V, "comments_and_confirmations", split)


@pytest.mark.parametrize("run", [MARKED, OLD])
def test_a_signed_run_rebuilds_the_identical_sheet_with_its_label(
    stored, monkeypatch, run
):
    before = _shown(_page(stored, run))
    _sign(stored, run)
    signed = _page(stored, run)
    assert (
        _shown(signed) == before
    )  # the lead, the label and the words it was signed with
    team = _rows(stored, run)[1]["Comments"]
    issued = _rows(stored, run, "contractor")[0]
    _split_everything(
        monkeypatch
    )  # a later update regroups: the signed run keeps its sheet
    assert _shown(_page(stored, run)) == before
    assert _rows(stored, run)[1]["Comments"] == team
    assert (
        _rows(stored, run, "contractor")[0] == issued
    )  # the contractor copy, byte for byte


def test_without_a_sign_off_a_marked_run_is_grouped_exactly_as_the_view(stored):
    with db.connect() as conn:
        run = aim_review_store.run(conn, MARKED)
        rows = aim_review_store.lines(conn, MARKED)
        points = [V.line_view(r, i, False) for i, r in enumerate(rows, 1)]
        # the card rules of `aim_review_one_finding` aside (they word one field and value their own way, on any unsigned run)
        rules = tuple(
            r for r in K.CARD_RULES if r not in (K.RULE_ONE_FINDING, K.RULE_BLANK_CARD)
        )
        assert aim_review_signed_groups.groups(
            conn, run, points, rules
        ) == V.comments_and_confirmations(points, by_clause=True)


# ---- the repeat pass (2 Dec 2026): a comment that adds nothing joins its lead; one that adds a value stays apart
def test_a_repeat_that_adds_nothing_joins_and_one_with_a_new_value_stays_apart():
    from app import aim_review_merge as M

    lead = {"fields": frozenset({"set pressure"}), "pages": frozenset({1}), "family": frozenset({"question"}),
            "tags": {"PSV-901A"}, "values": {"10", "12"}, "units": {"barg"},
        "acts": {"change"},
            "text": "Set pressure 10 barg is below the required 12 barg; revise the set pressure of PSV-901A."}  # fmt: skip
    same = dict(
        lead,
        tags={"PSV-901A"},
        values={"10"},
        text="Revise the set pressure of PSV-901A, now 10 barg, below required.",
    )
    assert M.adds_nothing(lead, same)
    assert not M.adds_nothing(
        lead, dict(same, values={"10", "14"})
    )  # a new value: a distinct finding
    assert not M.adds_nothing(lead, dict(same, tags={"PSV-902B"}))  # another tag
    assert not M.adds_nothing(
        lead, dict(same, family=frozenset({"finding"}))
    )  # a Question never joins an opinion here
    assert not M.adds_nothing(lead, dict(same, pages=frozenset({4})))  # another page
    assert not M.adds_nothing(
        lead,
        dict(same, text="Provide the noise datasheet for the invented valve body."),
    )  # another ask


def test_comments_on_one_field_become_one_card_with_every_sub_point_kept():
    from app import aim_review_merge as M

    def line(n, field, comment, label="Question", page=1):
        return {"n": n, "field": field, "comment": comment, "shown_label": label, "label": label, "page": page, "quote": f"q{n}",
                "standard": f"STD-{n}", "clause": f"{n}.1", "code_note": "", "quote_unverified": False, "ask": "concern"}  # fmt: skip

    by_n = {1: line(1, "Set pressure", "State the set pressure."), 2: line(2, "Set pressure", "Confirm 10 barg.", page=2),
            3: line(3, "Body material", "State the body material."), 4: line(4, "Set pressure", "Fail by code", "Fail by code")}  # fmt: skip
    comments = [{"n": n, "lines": [n]} for n in by_n]
    out = M.same_field(comments, by_n)
    card = next(c for c in out if c.get("field_card"))
    assert card["lines"] == [1, 2] and card["field_card"] == 2
    assert (
        "State the set pressure." in card["comment"]
        and "Confirm 10 barg." in card["comment"]
    )
    assert "STD-1" in card["comment"] and "STD-2" in card["comment"]  # each rule kept
    assert sorted(n for c in out for n in c["lines"]) == [1, 2, 3, 4]  # nothing removed
    assert any(c["lines"] == [4] for c in out)  # a verified Fail keeps its own row


def test_a_decided_field_card_keeps_every_ask_and_rule_when_rebuilt_as_signed():
    from app import aim_review_card as K
    from app import aim_review_merge as M
    from app import aim_review_signed_groups as G

    def line(n, comment):
        return {"n": n, "field": "Set pressure", "comment": comment, "shown_label": "Question", "label": "Question", "page": n,
                "quote": f"q{n}", "standard": f"STD-{n}", "clause": f"{n}.1", "code_note": "", "quote_unverified": False,
                "ask": "concern", "item_id": f"I{n}", "topic": f"topic {n}", "source": "held standard"}  # fmt: skip

    members = [
        line(1, "State the set pressure."),
        line(2, "Confirm the set pressure is 10 barg."),
        line(3, "Give the set pressure basis."),
    ]
    by_n = {m["n"]: m for m in members}
    live = M.same_field([{"n": m["n"], "lines": [m["n"]]} for m in members], by_n)
    assert len(live) == 1 and live[0].get("field_card") == 3
    rebuilt = G._rebuilt(members, True)
    assert rebuilt.get("field_card") == 3 and rebuilt["lines"] == [1, 2, 3]
    shown = K.card(rebuilt, members)
    for m in members:
        assert m["standard"] in shown["rule_says"]


def test_two_asks_on_the_same_field_and_page_both_reach_the_card_in_a_marked_run_only():
    from app import aim_review_card as K
    from app import aim_review_merge as M

    def line(n, ask_words):
        return {"n": n, "field": "Set pressure", "comment": ask_words, "shown_label": "Question", "label": "Question",
                "page": 2, "quote": f"q{n}", "standard": f"STD-{n}", "clause": f"{n}.1", "code_note": "",
                "quote_unverified": False, "ask": "concern", "source": "held standard", "topic": f"topic {n}"}  # fmt: skip

    members = [
        line(1, "State the set pressure."),
        line(2, "Give the set pressure basis."),
    ]
    by_n = {m["n"]: m for m in members}
    comments = [{"n": 1, "lines": [1]}, {"n": 2, "lines": [2]}]
    marked = M.same_place(comments, by_n, keep_asks=True)
    assert len(marked) == 1 and marked[0]["joined_lead"] == 1
    assert (
        "joined_lead" not in M.same_place(comments, by_n)[0]
    )  # an older run: exactly as before
    shown = K.card(marked[0], members)
    assert "STD-1" in shown["rule_says"] and "STD-2" in shown["rule_says"]
