# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The points a general review used to hide, now shown and labelled (owner directive "goals first", 6 Dec 2026; restrictions
inventory rows 2 and 3; `aim_review_to_confirm`). Invented papers, standards, numbers and words only."""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from openpyxl import load_workbook

from app import aim_review, aim_review_store, aim_review_view, db, standards_inventory
from app import aim_review_card as K
from app import aim_review_client_crs as X
from app import aim_review_completeness as AC
from app import aim_review_contractor as C
from app import aim_review_to_confirm as TC
from app.aim_review import book_names as BN
from app.aim_review import checklist as CL
from app.aim_review.engine import StepFailed
from app.config import settings
from tests.test_aim_sheet_rule import BOOK, LINES, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client

BASE = f"/api/reviews/papers/{PAPER}/general"
CITED_A, CITED_B = "INV-PUB 1234", "INV-PUB 5678 Part 2"


def _placeholder(i: int, name: str, page: int | None) -> dict:
    """A stored placeholder of a cited book not held, as `book_names.cited_points` writes it."""
    return _line(
        i, "Question", "Question", item_id=f"CNH{i:02d}", field=name, standard=name, page=page, book_document_id=None,
        clause="", source="cited by the paper (book not held)", topic=f"Cited standard {name}", code_note=aim_review.CITED_NOT_HELD,
        comment="Cited by the paper; the book is not held, so its requirements were not checked.",
    )  # fmt: skip


#: LINES (1 Fail by code, 2 AI Met, 3 Question, 4 AI Does not apply, 5 AI opinion, 6 Pass by code) plus: 7 a Question the AI read
#: as met with numbers code could not prove, 8 a knowledge item the AI read as met (shown as does not apply), 9 a Does not apply that
#: code decided (not cited), 10 an AI Met not judged, and two placeholders of cited books not held at the end.
MORE = [
    _line(7, "Question", "Question", code_note=aim_review.AI_MET_UNPROVEN),
    _line(8, "Does not apply", "AI opinion: does not apply", source="engineering knowledge (book not held)", book_document_id=None,
          standard="", clause="", code_note=TC.KNOWLEDGE_READ_AS_MET),
    _line(9, "Does not apply", aim_review_store.NOT_CITED_SHOWN, code_note="not_cited_company_book"),
    _line(10, "Met", "AI opinion: met", code_note=aim_review.NOT_JUDGED),
    _placeholder(11, CITED_A, 3),
    _placeholder(12, CITED_B, None),
]  # fmt: skip
ALL = [*LINES, *MORE]
NOT_HELD = [
    {"name": "Invented Public Standard", "why": "cited, not held"},
    {"name": CITED_A, "why": BN.WHY_CITED_NOT_HELD},
    {"name": CITED_B, "why": BN.WHY_CITED_NOT_HELD},
]


def _run(
    run_id: str = RUN,
    lines=None,
    paper: str = PAPER,
    created: str = "2026-11-18T10:00:00Z",
) -> None:
    make_run(run_id, ALL if lines is None else lines, paper=paper, created=created)
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET not_held_json = ? WHERE run_id = ?",
            (json.dumps(NOT_HELD), run_id),
        )


@pytest.fixture
def world(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _run()
    return client(PAPER, BOOK)


def _view(run_id: str = RUN) -> dict:
    conn = db.connect()
    return aim_review_view.build(conn, aim_review_store.run(conn, run_id))


def _page(c) -> dict:
    r = c.get(f"{BASE}?run_id={RUN}")
    assert r.status_code == 200, r.text
    return r.json()


def _first_sheet(data: bytes, sheet: str) -> list[str]:
    ws = load_workbook(io.BytesIO(data))[sheet]
    return [
        str(v) for row in ws.iter_rows(values_only=True) for v in row if v is not None
    ]


def _decide(c, n, part="confirmation", state="accept", **kw):
    r = c.post(
        f"{BASE}/decision",
        json={"run_id": RUN, "comment": n, "part": part, "state": state, **kw},
    )
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------------------------------------ which point is which


@pytest.mark.parametrize(
    ("over", "want"),
    [
        (
            {"label": "Does not apply", "shown_label": "AI opinion: does not apply"},
            TC.NOT_APPLY,
        ),
        ({"label": "Met", "shown_label": "AI opinion: met"}, TC.MET),
        (
            {
                "label": "Does not apply",
                "shown_label": "AI opinion: does not apply",
                "code_note": TC.KNOWLEDGE_READ_AS_MET,
            },
            TC.MET,
        ),
        (
            {
                "label": "Question",
                "shown_label": "Question",
                "code_note": aim_review.AI_MET_UNPROVEN,
            },
            TC.MET,
        ),
        (
            {"label": "Met", "shown_label": aim_review_store.PASS_BY_CODE},
            None,
        ),  # code compared it: a Pass, never asked
        (
            {
                "label": "Does not apply",
                "shown_label": aim_review_store.NOT_CITED_SHOWN,
            },
            None,
        ),  # code decided it
        (
            {
                "label": "Met",
                "shown_label": "AI opinion: met",
                "code_note": aim_review.NOT_JUDGED,
            },
            None,
        ),
        (
            {
                "label": "Met",
                "shown_label": "AI opinion: met",
                "code_note": "edited: repeats line 3",
            },
            None,
        ),
        (
            {"label": "Met", "shown_label": "AI opinion: met", "deferred": True},
            None,
        ),  # a value left open is a Question
        ({"label": "Question", "shown_label": "Question"}, None),
        ({"label": "AI opinion", "shown_label": "AI opinion"}, None),
        ({"label": "Not met", "shown_label": "AI opinion: not met"}, None),
    ],
)
def test_only_the_ais_own_reading_of_not_applying_or_met_is_to_confirm(over, want):
    assert TC.kind({"code_note": "", "deferred": False, **over}) == want


def test_the_placeholder_is_known_by_its_stored_note_only():
    assert TC.placeholder({"code_note": aim_review.CITED_NOT_HELD})
    assert TC.placeholder(
        {"code_note": f"{aim_review.EDITED}: x; {aim_review.CITED_NOT_HELD}"}
    )
    assert not TC.placeholder(
        {"code_note": "not_cited_company_book", "item_id": "CNH01"}
    )


def test_the_note_of_a_knowledge_item_read_as_met_is_the_judges_own():
    """The words `kind` reads are the ones the judge writes (`steps._decide`): a rewording would silently move these points."""
    import inspect

    from app.aim_review import steps

    assert TC.KNOWLEDGE_READ_AS_MET in inspect.getsource(steps._decide)


# ------------------------------------------------------------------------------------------------ the page


def test_cited_books_not_held_are_listed_not_counted_and_keep_their_numbers(world):
    v = _view()
    assert v["counts"]["points"] == len(ALL) - 2
    assert [p["n"] for p in v["points"]] == list(range(1, len(ALL) - 1))
    assert [(c["n"], c["name"], c["page"]) for c in v["cited_not_held"]] == [
        (11, CITED_A, 3),
        (12, CITED_B, None),
    ]
    assert (
        v["cited_not_held"][0]["words"]
        == f"Cited by the paper, not held, not checked: {CITED_A}"
    )
    assert not any(TC.placeholder(p) for p in v["points"])


def test_each_ai_reading_is_one_confirmation_with_the_ais_reason_and_nothing_else_moves(
    world,
):
    v = _view()
    asked = {c["n"]: c for c in v["confirmations"] if c.get("to_confirm")}
    assert sorted(asked) == [
        2,
        4,
        7,
        8,
    ]  # never 6 (Pass by code), 9 (code's not cited), 10 (not judged)
    assert {n: c["to_confirm"] for n, c in asked.items()} == {
        2: TC.MET,
        4: TC.NOT_APPLY,
        7: TC.MET,
        8: TC.MET,
    }
    for n, c in asked.items():
        assert c["lines"] == [n] and c["severity"] == K.CONFIRM
        asks = TC.ASKS_KNOWLEDGE if n == 8 else TC.ASKS  # 8: engineering knowledge
        assert (
            c["we_ask"] == f"{asks[c['to_confirm']]} {TC.REASON} invented comment {n}"
        )
    assert "meets this requirement" not in asked[8]["we_ask"]
    assert (
        asked[2]["basis"] == K.BASIS_AI
        and asked[8]["basis"] == K.BASIS_ADVICE
        and asked[7]["basis"] == K.BASIS_AI
    )
    sent = sorted(n for c in v["comments"] for n in c["lines"])
    assert sent == sorted(
        p["n"] for p in v["points"] if aim_review.sendable(p)
    )  # the comments are unchanged
    assert v["counts"]["to_confirm"] == {
        TC.NOT_APPLY: 1,
        TC.MET: 3,
        "accepted": 0,
        "rejected": 0,
        "waiting": 4,
    }


def test_the_page_has_the_points_to_confirm_undecided_until_an_engineer_decides(world):
    s = _page(world)["signoff"]
    assert {(u["part"], u["n"]) for u in s["undecided"]} >= {
        ("confirmation", n) for n in (2, 4, 7, 8)
    }
    assert s["can_sign"] is False


# ------------------------------------------------------------------------------------------------ the team file


def test_the_team_files_first_sheet_lists_each_cited_book_and_states_the_counts(world):
    r = world.get(f"{BASE}/sheet?run_id={RUN}")
    assert r.status_code == 200, r.text
    cells = _first_sheet(r.content, "Summary")
    assert f"Cited by the paper, not held, not checked: {CITED_A}" in cells
    assert f"Cited by the paper, not held, not checked: {CITED_B}" in cells
    said = next(c for c in cells if "points the AI read as not applying" in c)
    assert said.startswith(
        "1 points the AI read as not applying and 3 it read as met with no value compared by code"
    )
    assert (
        "4 waiting for the engineer" in said
        and "None goes to the contractor until an engineer accepts it" in said
    )
    know = next(c for c in cells if TC.KNOWLEDGE_LABEL in c)
    assert know == f"1 points: {TC.KNOWLEDGE_LABEL}"
    rep = AC.report_for(db.connect(), aim_review_store.run(db.connect(), RUN), _view())
    assert rep["ok"], rep["sentence"]
    assert (rep["page"], rep["database"], rep["file_rows"], rep["cited_not_held"]) == (
        10,
        10,
        10,
        2,
    )


def test_the_confirmations_sheet_holds_every_point_to_confirm_once(world):
    r = world.get(f"{BASE}/sheet?run_id={RUN}")
    ws = load_workbook(io.BytesIO(r.content))["To confirm"]  # CRS output audit A9: no longer "not sent"
    values = [list(v) for v in ws.iter_rows(values_only=True)]
    top = next(i for i, v in enumerate(values) if v[0] == "No.")
    lines = values[top].index("Lines")
    got = sorted(
        int(x)
        for v in values[top + 1 :]
        if v[0] is not None
        for x in str(v[lines]).split(",")
    )
    assert got == sorted(n for c in _view()["confirmations"] for n in c["lines"])
    assert "AI alone read as not applying" in str(values[2][0])


# ------------------------------------------------------------------------------------------------ planted faults: refused


@pytest.mark.parametrize(
    "drop", [0, -1]
)  # a cited book's line, or the counts to confirm
def test_a_first_sheet_that_drops_a_line_is_refused(world, monkeypatch, drop):
    from types import SimpleNamespace

    from app import aim_review_sheet

    real = TC.first_sheet
    lines = real(_view(), team=True)
    gone = lines[drop][1]
    # only the file's builder loses the line; the check reads the true list
    monkeypatch.setattr(aim_review_sheet, "aim_review_to_confirm",
                        SimpleNamespace(first_sheet=lambda view, team: [x for x in real(view, team=team) if x[1] != gone]))  # fmt: skip
    r = world.get(f"{BASE}/sheet?run_id={RUN}")
    assert r.status_code == 409
    assert (
        f"the first sheet does not say: {gone.split(':', 1)[0]} (1 missing)" in r.text
    )


def test_a_page_that_lists_fewer_cited_books_than_the_database_holds_is_refused(
    world, monkeypatch
):
    real = TC.split
    monkeypatch.setattr(
        TC,
        "split",
        lambda points, rules: (lambda p, c: (p, c[:1]))(*real(points, rules)),
    )
    view = _view()
    rep = AC.report_for(db.connect(), aim_review_store.run(db.connect(), RUN), view)
    assert not rep["ok"]
    assert (
        "the page lists 1 cited books not held, the database holds 2 such lines"
        in rep["sentence"]
    )


def test_a_placeholder_counted_as_a_point_is_refused_when_the_page_lists_it_too(
    world, monkeypatch
):
    real = TC.split
    monkeypatch.setattr(
        TC, "split", lambda points, rules: (points, real(points, rules)[1])
    )
    rep = AC.report_for(db.connect(), aim_review_store.run(db.connect(), RUN), _view())
    assert not rep["ok"] and rep["page"] == len(ALL) and rep["database"] == len(ALL) - 2


def test_a_confirmation_on_a_point_that_is_no_ai_reading_is_refused(world, monkeypatch):
    real = TC.kind
    monkeypatch.setattr(TC, "kind", lambda p: TC.MET if p["n"] == 3 else real(p))
    view = _view()  # line 3, a sent Question, is made a point to confirm
    monkeypatch.setattr(TC, "kind", real)
    rep = AC.report_for(db.connect(), aim_review_store.run(db.connect(), RUN), view)
    assert not rep["ok"]
    assert any(
        "line 3 is to confirm but is no point the AI alone read" in p
        for p in rep["problems"]
    )


def test_a_team_file_that_loses_a_point_to_confirm_is_refused(world, monkeypatch):
    from app import aim_review_sheet

    real = aim_review_sheet.comment_rows
    monkeypatch.setattr(aim_review_sheet, "comment_rows",
                        lambda model, part="comments": real(model, part)[:-1] if part == "confirmations" else real(model, part))  # fmt: skip
    r = world.get(f"{BASE}/sheet?run_id={RUN}")
    assert r.status_code == 409
    assert "on the sheet To confirm" in r.json()["detail"]["message"]


# ------------------------------------------------------------------------------------------------ the client and contractor files


def _client_sheet(c) -> dict:
    r = c.get(f"{BASE}/sheet", params={"run_id": RUN, "copy": "crs"})
    assert r.status_code == 200, r.text
    ws = load_workbook(io.BytesIO(r.content))[X.SHEET]
    values = [list(v) for v in ws.iter_rows(values_only=True)]
    top = next(i for i, v in enumerate(values) if v[0] == "Item No")
    head = list(X._header_said(values, top).items())  # the professional layout (CRS output audit A6): two columns of fields
    return {
        "head": head,
        "rows": [v for v in values[top + 1 :] if any(x is not None for x in v)],
    }


def test_a_draft_client_sheet_holds_no_point_to_confirm_and_says_how_many_wait(world):
    s = _client_sheet(world)
    v = _view()
    covered = [n for c in v["comments"] for n in c["lines"]] + [
        n for c in v["confirmations"] if not c.get("to_confirm") for n in c["lines"]
    ]
    assert len(s["rows"]) == len(v["comments"]) + sum(
        1 for c in v["confirmations"] if not c.get("to_confirm")
    )
    assert not any(
        TC.ASKS[TC.MET] in str(r[3]) or TC.ASKS[TC.NOT_APPLY] in str(r[3])
        for r in s["rows"]
    )
    head = dict(s["head"])
    pts = head[X.POINTS]
    assert pts.startswith(
        f"10 points reviewed, {len(covered)} in this file, {10 - len(covered)} not issued: "
    )
    assert f"4 {TC.REASON_WAITING}" in pts
    # the cited books not held and the counts to confirm are the team file's first sheet now (CRS output audit A6): the client
    # sheet's header is compact and names nothing internal; nothing is lost (the team file lists both, tests above)
    assert not any("Cited by the paper" in str(v) for _lab, v in s["head"])
    assert "To confirm:" not in head and "Not checked:" not in head
    team = _first_sheet(world.get(f"{BASE}/sheet?run_id={RUN}").content, "Summary")
    assert f"Cited by the paper, not held, not checked: {CITED_A}" in team
    assert any(c.startswith("1 points the AI read as not applying and 3 it read as met") for c in team)


def test_counts_add_up_with_points_waiting_accepted_and_rejected(world):
    _decide(world, 2)
    _decide(world, 4, state="reject", reason="Agreed: outside the paper's scope.")
    v = _view()
    cnt = C.counts_of(v)
    assert cnt["points"] == 10 and cnt["in_file"] + cnt["not_issued"] == 10
    assert sum(cnt["reasons"].values()) == cnt["not_issued"]
    assert cnt["reasons"][TC.REASON_WAITING] == 2  # 7 and 8
    assert cnt["reasons"][C.REASON_REJECTED] == 1  # 4
    assert TC.counts(v) == {
        TC.NOT_APPLY: 1,
        TC.MET: 3,
        "accepted": 1,
        "rejected": 1,
        "waiting": 2,
    }
    rows = _client_sheet(world)["rows"]
    assert sum(TC.ASKS[TC.MET] in str(r[3]) for r in rows) == 1  # the accepted one only


def test_signed_off_the_accepted_ones_go_to_the_contractor_and_no_ai_word_or_cited_placeholder_is_a_row(
    world,
):
    _decide(world, 4, state="reject", reason="Agreed: outside the paper's scope.")
    r = world.post(f"{BASE}/accept-rest", json={"run_id": RUN})
    assert r.status_code == 200, r.text
    r = world.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    copy = world.get(f"{BASE}/sheet?run_id={RUN}&copy=contractor")
    assert copy.status_code == 200, copy.text
    wb = load_workbook(io.BytesIO(copy.content))
    first = _first_sheet(copy.content, "Summary")
    assert f"Cited by the paper, not held, not checked: {CITED_A}" in first
    said = next(c for c in first if "read as not applying" in c)
    assert (
        said.startswith("1 points read as not applying and 3 read as met")
        and "3 accepted" in said
        and "1 rejected" in said
    )
    confirm = [list(v) for v in wb["Please confirm"].iter_rows(values_only=True)]
    asks = [str(v[5]) for v in confirm if v[0] is not None and isinstance(v[0], int)]
    assert sum(a.startswith(TC.ASKS[TC.MET]) for a in asks) == 2  # 2 and 7
    assert sum(a.startswith(TC.ASKS_KNOWLEDGE[TC.MET]) for a in asks) == 1  # 8
    assert not any(
        a.startswith(TC.ASKS[TC.NOT_APPLY]) for a in asks
    )  # rejected: never issued
    signed = _page(world)["signoff"]
    assert (
        signed["state"] == "signed"
    )  # the view after the sign-off is the view it was signed with
    v = _view()
    assert sorted(c["n"] for c in v["confirmations"] if c.get("to_confirm")) == [
        2,
        4,
        7,
        8,
    ]


# ------------------------------------------------------------------------------------------------ a signed review is unchanged


def _strip(v: dict) -> dict:
    v = {**v, "counts": {k: x for k, x in v["counts"].items() if k != "to_confirm"}}
    v.pop("cited_not_held", None)
    v.pop("signoff", None)
    return json.loads(json.dumps(v, sort_keys=True, default=str))


def test_a_review_signed_before_this_rule_keeps_every_point_comment_and_count(
    world, monkeypatch
):
    old = tuple(r for r in K.CARD_RULES if r != K.RULE_HIDDEN_CONFIRM)
    with (
        monkeypatch.context() as before_rule
    ):  # signed while this rule did not exist yet
        before_rule.setattr(K, "CARD_RULES", old)
        before_rule.setattr(settings, "crs_ai_first_enabled", False)  # older code: no AI-first output
        before_rule.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))
        assert (
            world.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
        )
        r = world.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
        assert r.status_code == 200, r.text
        before = _view()  # the signed review as the older code showed it
        copy = world.get(f"{BASE}/sheet?run_id={RUN}&copy=contractor").content
        team_before = _first_sheet(
            world.get(f"{BASE}/sheet?run_id={RUN}").content, "Summary"
        )
    assert before["counts"]["points"] == len(ALL) and before["cited_not_held"] is None
    assert not any(c.get("to_confirm") for c in before["confirmations"])
    after = _view()  # today's rules
    assert (
        K.RULE_HIDDEN_CONFIRM not in after["signoff"]["signed"]["counts"]["card_rules"]
    )
    assert after["signoff"]["state"] == "signed"
    assert _strip(after) == _strip(
        before
    )  # every point, comment, confirmation and count as signed
    assert after["cited_not_held"] is None and after["counts"]["to_confirm"] == {}
    assert (
        world.get(f"{BASE}/sheet?run_id={RUN}&copy=contractor").content == copy
    )  # the kept copy, byte for byte
    team = world.get(f"{BASE}/sheet?run_id={RUN}")
    assert team.status_code == 200
    drop = (
        "Signed",
        "General review",
    )  # the time-stamped words aside, the first sheet says the same
    assert [
        c for c in _first_sheet(team.content, "Summary") if not c.startswith(drop)
    ] == [c for c in team_before if not c.startswith(drop)]


#: A small signed run: a Fail by code, an AI Met, and the placeholder of a cited book not held.
SIGNED_LINES = [
    _line(1, "Not met", "Fail, compared by code"),
    _line(2, "Met", "AI opinion: met"),
    _placeholder(3, CITED_A, 3),
]


def _files(c) -> tuple[bytes, bytes]:
    team = c.get(f"{BASE}/sheet?run_id={RUN}")
    copy = c.get(f"{BASE}/sheet?run_id={RUN}&copy=contractor")
    assert team.status_code == 200 and copy.status_code == 200, (team.text, copy.text)
    return _without_download_time(team.content), copy.content


def _without_download_time(data: bytes) -> dict:
    """The team file, every part byte for byte except `docProps/core.xml` (it carries the download time to the second)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}


def test_a_run_signed_before_this_rule_with_a_cited_book_and_an_ai_met_gives_the_same_bytes(
    temp_db, monkeypatch
):
    """Both files of a review signed before this rule, byte for byte, as the older code gave them: the placeholder stays a point
    and the AI Met is no confirmation."""
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _run(lines=SIGNED_LINES)
    c = client(PAPER, BOOK)
    old = tuple(r for r in K.CARD_RULES if r != K.RULE_HIDDEN_CONFIRM)
    with (
        monkeypatch.context() as before_rule
    ):  # signed, and downloaded, while this rule did not exist
        before_rule.setattr(K, "CARD_RULES", old)
        before_rule.setattr(settings, "crs_ai_first_enabled", False)  # older code: no AI-first output
        before_rule.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))
        assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
        r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
        assert r.status_code == 200, r.text
        before = _files(c)
        seen = _view()
    assert seen["counts"]["points"] == 3 and seen["cited_not_held"] is None
    assert not any(x.get("to_confirm") for x in seen["confirmations"])
    assert (
        _files(c) == before
    )  # today's code: the team file and the contractor copy, byte for byte


def test_a_run_signed_under_this_rule_gives_the_same_bytes_at_every_download(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _run(lines=SIGNED_LINES)
    c = client(PAPER, BOOK)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    first = _files(c)
    v = _view()
    assert [x["n"] for x in v["cited_not_held"]] == [3]
    assert [x["n"] for x in v["confirmations"] if x.get("to_confirm")] == [2]
    assert _files(c) == first


# ------------------------------------------------------------------------------------------------ never twice, no reason, knowledge


def _ai_met(n: int, **over) -> dict:
    return {"n": n, "page": 4, "label": "Met", "shown_label": "AI opinion: met", "code_note": "", "comment": f"why {n}", **over}  # fmt: skip


@pytest.mark.parametrize(
    "already",
    [
        {"n": 5, "lines": [2, 5]},  # in a group of several lines
        {"n": 2},  # a group with no lines list: its own number
        {"n": 2, "lines": [2], "to_confirm": TC.MET},  # added before
    ],
)
def test_add_never_lists_a_point_already_in_a_confirmation(already):
    points = [_ai_met(2), _ai_met(3)]
    out = TC.add(points, [already], (TC.RULE,))
    listed = [n for c in out for n in (c.get("lines") or [c["n"]])]
    assert listed.count(2) == 1 and listed.count(3) == 1
    again = TC.add(points, out, (TC.RULE,))  # adding twice adds nothing more
    assert [n for c in again for n in (c.get("lines") or [c["n"]])] == [
        n for c in out for n in (c.get("lines") or [c["n"]])
    ]


def test_a_point_with_no_reason_says_so_and_comes_last(world):
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.LINES} SET comment = '' WHERE run_id = ? AND line_no = 2",
            (RUN,),
        )
    v = _view()
    order = [x["n"] for x in v["confirmations"]]
    assert order[-1] == 2 and order[:-1] == sorted(order[:-1])
    two = v["confirmations"][-1]
    assert two["we_ask"] == f"{TC.ASKS[TC.MET]} {TC.REASON} {TC.NO_REASON}"
    assert TC.ask(TC.MET, "  ") == f"{TC.ASKS[TC.MET]} {TC.REASON} {TC.NO_REASON}"
    rep = AC.report_for(db.connect(), aim_review_store.run(db.connect(), RUN), v)
    assert rep["ok"], rep["sentence"]


@pytest.mark.parametrize("kind", TC.KINDS)
def test_an_engineering_knowledge_item_is_never_asked_to_meet_a_requirement(kind):
    for source in K.ADVICE_SOURCES:
        said = TC.ask(kind, "invented reason", advice=TC.knowledge({"source": source}))
        assert said.startswith(TC.ASKS_KNOWLEDGE[kind]) and "requirement" not in said
    said = TC.ask(
        kind, "", advice=TC.knowledge({"code_note": TC.KNOWLEDGE_READ_AS_MET})
    )
    assert "requirement" not in said and said.endswith(TC.NO_REASON)
    assert TC.ASKS_KNOWLEDGE[TC.MET] == (
        "Please confirm that engineering advice finds no problem here (no held rule book; nothing compared by calculation)."
    )
    assert not TC.knowledge({"source": K.HELD})


# ------------------------------------------------------------------------------------------------ names cited with no number


def test_a_name_with_no_number_is_said_once_on_one_line_and_full_stops_are_dropped(
    temp_db,
):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    _run(lines=[*LINES, _placeholder(7, "INVA", 2), _placeholder(8, f"{CITED_A}.", 3),
                _placeholder(9, "INVB.", None), _placeholder(10, "INVA", 5)])  # fmt: skip
    c = client(PAPER, BOOK)
    v = _view()
    assert [x["n"] for x in v["cited_not_held"]] == [
        7,
        8,
        9,
        10,
    ]  # every stored line stays counted apart
    assert [x["name"] for x in v["cited_not_held"]] == ["INVA", CITED_A, "INVB", "INVA"]
    said = [w for lab, w in TC.first_sheet(v, team=True) if lab == "Not checked"]
    assert said == [
        f"Cited by the paper, not held, not checked: {CITED_A}",
        "Named without a number: INVA, INVB",
    ]
    team = c.get(f"{BASE}/sheet?run_id={RUN}")
    assert team.status_code == 200, team.text
    cells = _first_sheet(team.content, "Summary")
    assert all(w in cells for w in said)
    assert not any(
        x.startswith("Cited by the paper") and not any(d.isdigit() for d in x)
        for x in cells
    )
    rep = AC.report_for(db.connect(), aim_review_store.run(db.connect(), RUN), v)
    assert rep["ok"] and rep["cited_not_held"] == 4, rep["sentence"]
    head = dict(_client_sheet(c)["head"])
    # the client sheet's compact header no longer lists them (CRS output audit A6); the team file does (above)
    assert "Named without a number: INVA, INVB" not in head.values()


# ------------------------------------------------------------------------------------------------ the missing-documents list


def test_a_cited_book_not_held_feeds_the_missing_list_of_who_may_read_the_paper(world):
    rows = standards_inventory.cited_but_not_held(
        allowed_document_ids=frozenset({PAPER, BOOK})
    )
    mine = [
        r
        for r in rows
        if any(c.get("source_type") == "general review" for c in r["cited_by"])
    ]
    assert sorted(r["identifier"] for r in mine) == sorted([CITED_A, CITED_B])
    assert all(
        c["document_id"] == PAPER
        for r in mine
        for c in r["cited_by"]
        if c["source_type"] == "general review"
    )
    assert (
        standards_inventory._review_citations(allowed_document_ids=frozenset({BOOK}))
        == []
    )  # the paper is not readable


def test_only_the_latest_finished_review_of_a_paper_feeds_the_list(world):
    _run("gen_run_2", lines=LINES, created="2026-11-19T10:00:00Z")
    with db.connect() as conn:
        conn.execute(f"UPDATE {aim_review_store.RUNS} SET not_held_json = ? WHERE run_id = ?",
                     (json.dumps([{"name": CITED_B, "why": BN.WHY_CITED_NOT_HELD}]), "gen_run_2"))  # fmt: skip
    got = standards_inventory._review_citations(allowed_document_ids=frozenset({PAPER}))
    assert [g["identifier"] for g in got] == [CITED_B]


# ------------------------------------------------------------------------------------------------ the engine: engineering knowledge


class _Model:
    """A stand-in model: answers the knowledge step with the given items (or fails), and records what it was asked."""

    def __init__(self, items=None, fail: bool = False):
        self.items, self.fail, self.asked = items or [], fail, []
        self.meter = None

    def ask(self, **kw):
        self.asked.append(kw)
        if self.fail:
            raise StepFailed("aim_checklist_knowledge: invented failure")
        return {"items": self.items}


def _item(topic: str, stands: str) -> dict:
    return {"topic": topic, "what_to_check": "an invented check", "applies_when": "always", "paper_fields": ["F"],
            "kind": "presence", "source": "engineering knowledge", "stands_in_for": stands, "carried_by": "HERE"}  # fmt: skip


CHECKLIST = {
    "items": [
        {"id": "C001", "topic": "t1", "source": "held standard"},
        {"id": "C007", "topic": "t7", "source": "held standard"},
    ]
}


def test_each_cited_book_not_held_is_checked_with_engineering_knowledge_labelled(
    temp_db, monkeypatch
):
    monkeypatch.setattr(CL, "NoPaper", lambda model, conn, paper_id: model)
    m = _Model([_item("Invented topic A", CITED_A), _item("Invented topic B", CITED_B)])
    out = BN.with_cited_knowledge(
        m, None, PAPER, {"kind": "datasheet"}, CHECKLIST, NOT_HELD, "lead"
    )
    added = out["items"][2:]
    assert [it["id"] for it in added] == [
        "C008",
        "C009",
    ]  # after the highest id: never one already used
    assert all(
        it["source"] == CL.KNOWLEDGE_NOT_HELD
        and not it["clause"]
        and not it["rule_quote"]
        for it in added
    )
    assert CITED_A in m.asked[0]["prompt"] and CITED_B in m.asked[0]["prompt"]
    assert (
        "Invented Public Standard" not in m.asked[0]["prompt"]
    )  # only the paper's own cited books not held
    assert CHECKLIST["items"] == [
        {"id": "C001", "topic": "t1", "source": "held standard"},
        {"id": "C007", "topic": "t7", "source": "held standard"},
    ]


def test_a_project_number_or_cut_fragment_gets_no_knowledge_item(temp_db, monkeypatch):
    monkeypatch.setattr(CL, "NoPaper", lambda model, conn, paper_id: model)
    nh = [
        {"name": "99-AB-4567", "why": BN.WHY_CITED_NOT_HELD},
        {"name": "99-AB-", "why": BN.WHY_CITED_NOT_HELD},
    ]
    m = _Model([_item("x", "99-AB-4567")])
    # nothing but project references: the checklist is returned as it is and the model is never asked
    assert BN.with_cited_knowledge(m, None, PAPER, {}, CHECKLIST, nh, "lead") is CHECKLIST and not m.asked
    # a paper citing no project numbers: the same books asked as before (identical checklist input)
    m2 = _Model([_item("a", CITED_A), _item("b", CITED_B)])
    BN.with_cited_knowledge(m2, None, PAPER, {}, CHECKLIST, NOT_HELD, "lead")
    mixed = _Model([_item("a", CITED_A), _item("b", CITED_B)])
    BN.with_cited_knowledge(mixed, None, PAPER, {}, CHECKLIST, [*NOT_HELD, *nh], "lead")
    assert mixed.asked[0]["prompt"] == m2.asked[0]["prompt"]


def test_a_book_already_stood_in_for_or_a_failed_call_adds_nothing(
    temp_db, monkeypatch
):
    monkeypatch.setattr(CL, "NoPaper", lambda model, conn, paper_id: model)
    covered = {"items": [*CHECKLIST["items"], {"id": "C002", "source": CL.KNOWLEDGE_NOT_HELD, "stands_in_for": CITED_A},
                         {"id": "C003", "source": CL.KNOWLEDGE_NOT_HELD, "stands_in_for": CITED_B}]}  # fmt: skip
    m = _Model([_item("x", CITED_A)])
    assert (
        BN.with_cited_knowledge(m, None, PAPER, {}, covered, NOT_HELD, "lead")
        is covered
        and not m.asked
    )
    failed = _Model(fail=True)
    assert (
        BN.with_cited_knowledge(failed, None, PAPER, {}, CHECKLIST, NOT_HELD, "lead")
        is CHECKLIST
    )
    assert (
        BN.with_cited_knowledge(
            _Model(), None, PAPER, {}, CHECKLIST, NOT_HELD[:1], "lead"
        )
        is CHECKLIST
    )


def test_the_knowledge_step_never_carries_the_paper(temp_db):
    class _Cached(_Model):
        def ask(self, **kw):
            return super().ask(**{**kw, "cached": "a paper block"})

    guard = CL.NoPaper(_Cached([_item("x", CITED_A)]), db.connect(), PAPER)
    with pytest.raises(StepFailed):
        guard.ask(
            step="aim_checklist_knowledge",
            cached="a paper block",
            prompt="",
            model="m",
            system="",
            carries=set(),
        )


def test_the_engine_calls_the_knowledge_step_for_cited_books_after_naming_them():
    import inspect

    from app.aim_review import engine

    src = inspect.getsource(engine)
    named = src.index("BN.with_cited_not_held(")
    asked = src.index("BN.with_cited_knowledge(")
    judged = src.index("_judge(\n")
    assert (
        named < asked < judged
    )  # named first, then checked with knowledge, then judged with the rest
