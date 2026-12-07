# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""THE CRS EDITOR PASS (owner's acceptance targets, 7 Dec 2026; redesigned after the second review round of #2174): the review's own
editor only GROUPS the draft client rows; code checks every grouping (identical field sets for a join; a move only out of a
code-composed list of blank values into a row already asking that exact field) and writes every word from the rows' own words. Counts
and completeness hold; a failed call, a Local only run, a review on the Claude API and a signed review change nothing. A scripted fake
model only (no network, no money); invented papers, fields, numbers and words only."""

from __future__ import annotations

import contextvars
import io
import json
import zipfile

import pytest
from openpyxl import load_workbook

from app import aim_review_card as K
from app import aim_review_client_crs as X
from app import aim_review_contractor as C
from app import aim_review_decisions as D
from app import aim_review_editor_pass as EP
from app import aim_review_one_finding as F
from app import aim_review_sheet as S
from app import aim_review_signoff, aim_review_store, aim_review_view, db
from app.aim_review import crs_editor as E
from app.aim_review import host_model
from app.aim_review.fake import FakeModel
from app.aim_review_store import FAIL_BY_CODE
from app.config import settings
from app.crs_export import HEADERS
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client

BASE = f"/api/reviews/papers/{PAPER}/general"
ASK = "concern"
BLANK = {"quote": "TBA", "ask": "open", "deferred": 1, "quote_unverified": ""}

POWER = "Please confirm the invented rated power of 250 kW per STD-X clause 4.1."
POWER_CONFIRM = "Please confirm the invented rated power of 250 kW."
SPEED_AT = "Please state the invented speed at the rated flow."
HEAD = "Please state the invented head of 40 m."
DP = "Please confirm the invented differential pressure of 4 bar."

#: The rated power asked by a comment and by a please-confirm row (one decision, the SAME field); the motor power (another field);
#: a value compared by code and a comment on the same field; a list of two blank speeds (code-composed) and a row already asking the
#: speed; the head and the differential pressure on one page (different fields: never one row).
LINES = [
    _line(1, "Question", "Question", item_id="C01", field="Invented rated power", page=3, ask=ASK, comment=POWER),
    _line(2, "Question", "Question", item_id="C02", field="Invented rated power", page=3, ask="confirm", quote_unverified="",
          comment=POWER_CONFIRM),
    _line(3, "Question", "Question", item_id="C03", field="Invented motor power", page=3, ask=ASK,
          comment="Please confirm the invented motor power of 250 kW."),
    _line(4, "Not met", FAIL_BY_CODE, field="Invented pressure", page=3),
    _line(5, "Question", "Question", item_id="C05", field="Invented pressure", page=5, ask=ASK,
          comment="Please confirm the invented pressure rating."),
    _line(6, "Question", "Question", item_id="C09", field="Invented speed", page=4, comment="The invented speed is left blank.", **BLANK),
    _line(7, "Question", "Question", item_id="C10", field="Invented speed", page=4, comment="The invented speed is still blank.", **BLANK),
    _line(8, "Question", "Question", item_id="C11", field="Invented speed", page=6, ask=ASK, comment=SPEED_AT),
    _line(9, "Question", "Question", item_id="C12", field="Invented head", page=5, ask=ASK, comment=HEAD),
    _line(10, "Question", "Question", item_id="C13", field="Invented differential pressure", page=5, ask="confirm",
          quote_unverified="", comment=DP),
]  # fmt: skip

#: The joined row: the comment's own words, then the please-confirm's, whole (its class words are code's, from the joined points: one
#: of them shows the value's place, so "We could not find this value on the page" is no longer said).
JOINED = f"{POWER}\n{K.ALSO_ASKED} {POWER_CONFIRM}"
REST = f"{F.BLANK_ONE_ASK} Invented speed (page 4)."
PLANTED = "Please confirm the invented rated power, which the editor reworded."


def _shown(prompt: str) -> list[dict]:
    return [
        json.loads(x)
        for x in prompt.split("THE ROWS:\n", 1)[1].splitlines()
        if x.strip()
    ]


def _id(prompt: str, part: str, field: str, blank_list: bool = False) -> list[str]:
    """The ids of the rows shown to the editor in `part` whose fields are exactly [field]."""
    return [
        r["id"]
        for r in _shown(prompt)
        if r["part"] == part and r["fields"] == [field] and r["list"] == blank_list
    ]


def scripted(step, cached, prompt):
    """Joins the rated power rows (accepted), the head with the differential pressure (refused: other fields) and the compared
    pressure with its comment (refused: code compared it); moves one blank speed into the row asking the speed (accepted). Words it
    writes ("request", "rewrites", "splits") are never used."""
    assert step == E.STEP and not cached  # no page of the paper is sent
    power = [
        *_id(prompt, "comment", "Invented rated power"),
        *_id(prompt, "confirmation", "Invented rated power"),
    ]
    blanks, speed = (
        _id(prompt, "comment", "Invented speed", True),
        _id(prompt, "comment", "Invented speed"),
    )
    return {
        "joins": [
            {"rows": power, "request": PLANTED},
            {
                "rows": [
                    *_id(prompt, "comment", "Invented head"),
                    *_id(prompt, "confirmation", "Invented differential pressure"),
                ]
            },
            {"rows": _id(prompt, "comment", "Invented pressure")},
        ],
        "moves": [
            {
                "row": (blanks or ["R0"])[0],
                "into": [
                    {"row": (speed or ["R0"])[0], "lines": [6], "request": PLANTED}
                ],
            }
        ],
        "rewrites": [{"row": (power or ["R0"])[0], "request": PLANTED}],
        "splits": [
            {"row": (power or ["R0"])[0], "parts": [{"lines": [1], "request": PLANTED}]}
        ],
    }


#: The documents the connected app's send gate refuses in a test (none by default).
REFUSED: set[str] = set()


class FakeApp:
    """The connected Claude app as the pass meets it (`host_model.HostModel`): its own send gate first (`host_model.gate_refusal`),
    then the answer, given with the run's API bar lifted for the app's own call only. The scripted fake model answers."""

    engine = host_model.ENGINE

    def __init__(self, fake: FakeModel) -> None:
        self.fake, self.meter = fake, fake.meter

    def ask(self, **kw):
        from app import review_engine

        if host_model.gate_refusal(kw["carries"]) is not None:
            raise E.StepFailed(f"{kw['step']}: gate_closed")

        def lifted():
            review_engine._BARRED.set(False)
            return self.fake.ask(**kw)

        return contextvars.copy_context().run(lifted)


@pytest.fixture
def app_lane(monkeypatch):
    """The review's model is the connected Claude app: the fake model stands in for it, and its send gate answers by `REFUSED`."""
    REFUSED.clear()
    monkeypatch.setattr(
        EP,
        "_model",
        lambda model, cancelled=None: (
            FakeApp(model) if isinstance(model, FakeModel) else model
        ),
    )
    monkeypatch.setattr(
        host_model,
        "gate_refusal",
        lambda carries: ("gate_closed", "invented") if set(carries) & REFUSED else None,
    )
    yield
    REFUSED.clear()


@pytest.fixture
def world(temp_db, monkeypatch, app_lane):
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    monkeypatch.setattr(settings, "claude_spend_log", settings.data_dir / "spend.jsonl")
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(lines=LINES)


def _pass(answer=scripted, scope=None, **kw):
    model = FakeModel(answers={E.STEP: answer} if answer else None, **kw)
    with db.connect() as conn:
        rec = EP.run_pass(conn, RUN, model, scope)
    return rec, model


def _view(*allowed) -> dict:
    r = client(*(allowed or (PAPER, BOOK))).get(f"{BASE}?run_id={RUN}")
    assert r.status_code == 200, r.text
    return r.json()


def _file(copy: str = "", *allowed) -> bytes:
    r = client(*(allowed or (PAPER, BOOK))).get(
        f"{BASE}/sheet", params={"run_id": RUN, **({"copy": copy} if copy else {})}
    )
    assert r.status_code == 200, r.text
    return r.content


def _client_rows(data: bytes) -> tuple[list[list], dict]:
    ws = load_workbook(io.BytesIO(data))[X.SHEET]
    values = [list(v) for v in ws.iter_rows(values_only=True)]
    top = next(i for i, v in enumerate(values) if v[0] == HEADERS[0])
    return [
        v for v in values[top + 1 :] if any(x is not None for x in v)
    ], X._header_said(values, top)


def _rows(view: dict) -> dict[tuple, dict]:
    return {
        tuple(c["lines"]): c
        for c in [*view["comments"], *(view.get("confirmations") or [])]
    }


def _shape(view: dict) -> dict[str, list[tuple]]:
    return {
        part: sorted(tuple(c["lines"]) for c in view.get(key) or [])
        for part, key in (("c", "comments"), ("f", "confirmations"))
    }


# ------------------------------------------------------------------------------------------------ code checks every grouping


#: The quoted page line the invented rows rest on, unless a test says otherwise.
LINE = "Invented page line of page 3"


def _row(i: int, field: str = "", **over) -> dict:
    field = field or f"Invented field {i}"
    base = {"id": f"R{i}", "part": "comment", "key": [i], "class": "Missing information", "compared": False, "fields": [field],
            "pages": [3], "request": f"Please state the {field.lower()}.", "blank_list": False,
            "lines": [{"n": i, "field": field, "page": 3, "ask": "", "page_row": "", "quote": LINE}]}  # fmt: skip
    return {**base, **over}


def test_a_join_of_rows_with_the_identical_fields_is_accepted_and_carries_no_word_of_the_model():
    rows = [
        _row(1, "Invented rated power"),
        _row(
            2,
            "invented  RATED power:",
            part="confirmation",
            **{"class": "Please confirm"},
        ),
    ]
    changes, refused = E.checked(
        {"joins": [{"rows": ["R2", "R1"], "request": PLANTED}]}, rows
    )
    assert refused == {} and changes == [
        {
            "kind": "join",
            "part": "comment",
            "from": [[1], [2]],
            "from_parts": ["comment", "confirmation"],
            "lines": [1, 2],
        }
    ]  # the comment is kept first; the joined row is a comment; no request is taken
    assert PLANTED not in json.dumps(changes)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (
            ["Invented head"],
            ["Invented differential pressure"],
        ),  # two fields on one page (reviewer A3, M3)
        (
            ["Invented design temperature"],
            ["Invented minimum design temperature"],
        ),  # containment (REVIEW.md)
        (
            ["Invented pressure (barg)"],
            ["Invented pressure (bara)"],
        ),  # a unit is part of the name
        (
            ["Invented pressure (barg)"],
            ["Invented pressure"],
        ),  # a unit is never stripped
        (
            ["Invented alpha", "Invented beta"],
            ["Invented alpha"],
        ),  # a subset is not the same set
        (["Invented alpha"], ["Invented alpha", "Invented beta"]),
        (
            ["Invented flow, rated"],
            ["Invented flow rated"],
        ),  # punctuation inside a name is kept
    ],
)
def test_a_join_of_rows_whose_field_sets_are_not_identical_and_share_no_anchor_is_refused(
    first, second
):
    """Different field sets never join by the same-fields route (the rows' words share no value with its unit and no identifier)."""
    rows = [_row(1, fields=first), _row(2, fields=second)]
    assert E.checked({"joins": [{"rows": ["R1", "R2"]}]}, rows) == (
        [],
        {E.NO_ANCHOR: 1},
    )


@pytest.mark.parametrize(
    ("second", "why"),
    [
        ({"class": "Recommendation"}, E.CLASS),  # a missing value never joins advice
        ({"compared": True}, E.CODE),  # never a value compared by code
        ({"fields": []}, E.FIELDS),  # a row with no field joins nothing
    ],
)
def test_a_join_across_classes_or_with_a_compared_value_is_refused(second, why):
    rows = [_row(1, "Invented alpha"), {**_row(2, "Invented alpha"), **second}]
    assert E.checked({"joins": [{"rows": ["R1", "R2"]}]}, rows) == ([], {why: 1})


def _say(i: int, field: str, request: str, pages=(3,), **over) -> dict:
    return _row(i, field, request=request, pages=list(pages), **over)


def _join(*rows) -> tuple:
    return E.checked({"joins": [{"rows": [r["id"] for r in rows]}]}, list(rows))


def test_rows_of_different_fields_that_share_a_page_and_a_value_with_its_unit_join():
    head = _say(
        1,
        "Invented differential head",
        "Please confirm the invented differential head gives 7.6 bar.",
    )
    dp = _say(
        2,
        "Invented differential pressure",
        "Please state the invented differential pressure of 7.6 bar.",
        pages=(3, 4),
    )
    rated = _say(3, "Invented rated pressure", "Confirm 7.6 bar is the invented rated pressure.", pages=(4,),
                 part="confirmation", **{"class": "Please confirm"})  # fmt: skip
    changes, refused = _join(head, dp, rated)
    assert (
        refused == {}
        and changes[0]["lines"] == [1, 2, 3]
        and changes[0]["part"] == "comment"
    )


@pytest.mark.parametrize(
    ("first", "second", "why"),
    [
        (
            "Please state the invented head of 40 m.",
            "Please state the invented differential pressure of 4 bar.",
            E.NO_ANCHOR,
        ),
        (
            "The invented head gives 7.6 bar.",
            "The invented pressure is 7.6 barg.",
            E.NO_ANCHOR,
        ),  # gauge is not bar
        (
            "The invented head gives 7.6 Bar.",
            "The invented pressure is 7.6 bar.",
            E.NO_ANCHOR,
        ),  # case kept
        (
            "The invented head is 40 here.",
            "The invented pressure is 40 there.",
            E.NO_ANCHOR,
        ),  # a bare number
        (
            "The invented head is high.",
            "The invented pressure is high.",
            E.NO_ANCHOR,
        ),  # words only
        (
            "See page 12A for the invented head.",
            "See page 12A for the invented pressure.",
            E.NO_ANCHOR,
        ),  # a page only
        (
            "The invented head per clause 4.1a.",
            "The invented pressure per clause 4.1a.",
            E.NO_ANCHOR,
        ),  # a clause only
        (
            "The invented head per STD-Q9.",
            "The invented pressure per STD-Q9.",
            E.NO_ANCHOR,
        ),  # the cited book's name
        (
            "The invented head in m3/h.",
            "The invented pressure in m3/h.",
            E.NO_ANCHOR,
        ),  # a unit alone
        (
            "The invented head is single-phase.",
            "The invented pressure is single-phase.",
            E.NO_ANCHOR,
        ),  # a hyphenated plain word names nothing
    ],
)
def test_rows_of_different_fields_without_a_shared_anchor_are_refused(
    first, second, why
):
    refs = {"refs": ["STD-Q9", "4.1a"]}
    a, b = (
        _say(1, "Invented head", first, **refs),
        _say(2, "Invented pressure", second, **refs),
    )
    assert _join(a, b) == ([], {why: 1})


@pytest.mark.parametrize("anchor", ["G1.0", "5A", "P-101A", "150%", "7.6 bar"])
def test_rows_of_different_fields_that_share_an_identifier_or_a_value_with_its_unit_join(
    anchor,
):
    a = _say(1, "Invented head", f"The invented head rests on {anchor} here.")
    b = _say(2, "Invented pressure", f"The invented pressure rests on {anchor} there.")
    changes, refused = _join(a, b)
    assert refused == {} and changes[0]["lines"] == [1, 2]


def test_rows_of_different_fields_join_only_when_every_two_share_an_anchor_and_every_one_a_page():
    a = _say(1, "Invented alpha", "Invented alpha at 7.6 bar.")
    b = _say(2, "Invented beta", "Invented beta at 7.6 bar, tag P-101A.")
    c = _say(
        3, "Invented gamma", "Invented gamma of tag P-101A."
    )  # shares with b, not with a
    assert _join(a, b, c) == ([], {E.NO_ANCHOR: 1})
    far = _say(3, "Invented gamma", "Invented gamma at 7.6 bar.", pages=(9,))
    assert _join(a, b, far) == ([], {E.NO_PAGE: 1})  # never on the anchor alone either
    assert _join(a, b)[1] == {}


def test_the_same_value_under_two_names_joins_only_when_the_model_groups_it(world):
    """MAWP and design pressure both at 20 barg may be one decision, but only the model says so: code never proposes a join."""
    mawp = _say(1, "Invented MAWP", "Please confirm the invented MAWP of 20 barg.")
    design = _say(
        2,
        "Invented design pressure",
        "Please confirm the invented design pressure of 20 barg.",
    )
    assert _join(mawp, design)[1] == {} and E.checked({}, [mawp, design]) == ([], {})
    rec, _model = _pass({"joins": [], "moves": []})
    assert (
        rec["status"] == EP.APPLIED
        and rec["changes"] == []
        and rec["rows_after"] == rec["rows_before"]
    )
    # the rated power (row of point 1) and the motor power (point 3) share page 3 and "250 kW": still two rows
    assert {(1,), (3,)} <= set(_shape(_view())["c"])


def _list(fields: dict[int, str]) -> dict:
    return _row(1, key=list(fields), fields=list(dict.fromkeys(fields.values())), blank_list=True,
                lines=[{"n": n, "field": f, "page": 3, "ask": ""} for n, f in fields.items()])  # fmt: skip


def test_a_move_takes_points_of_a_list_of_blank_values_into_the_row_asking_that_exact_field():
    rows = [
        _list({1: "Invented alpha", 2: "Invented beta", 3: "Invented gamma"}),
        _row(4, "Invented beta"),
    ]
    changes, refused = E.checked(
        {
            "moves": [
                {"row": "R1", "into": [{"row": "R4", "lines": [2], "request": PLANTED}]}
            ]
        },
        rows,
    )
    assert refused == {} and changes == [
        {"kind": "move", "part": "comment", "from": [[1, 2, 3], [4]], "from_parts": ["comment", "comment"],
         "parts": [{"part": "comment", "lines": [2, 4], "keep": [4]}, {"part": "comment", "lines": [1, 3], "rest": True}]}
    ]  # fmt: skip
    assert PLANTED not in json.dumps(changes)


@pytest.mark.parametrize(
    ("source", "target", "lines", "why"),
    [
        (
            {"blank_list": False},
            {},
            [2],
            E.NOT_A_LIST,
        ),  # an AI-written list of fields gives nothing away
        (
            {},
            {"fields": ["Invented beta (kW)"]},
            [2],
            E.NOT_ITS_FIELD,
        ),  # not the exact field
        (
            {},
            {"fields": ["Invented gamma"]},
            [2],
            E.NOT_ITS_FIELD,
        ),  # a field the target does not ask
        ({}, {"compared": True}, [2], E.CODE),  # never into a value compared by code
        (
            {},
            {"part": "confirmation"},
            [2],
            E.CLASS,
        ),  # a comment's point never becomes a please-confirm
        ({}, {}, [9], E.LINES),  # not the row's point
        ({}, {}, [2, 2], E.LINES),
        ({}, {}, [], E.LINES),
    ],
)
def test_a_move_out_of_anything_but_a_code_composed_list_or_into_another_field_is_refused(
    source, target, lines, why
):
    rows = [
        {**_list({1: "Invented alpha", 2: "Invented beta"}), **source},
        {**_row(4, "Invented beta"), **target},
    ]
    assert E.checked(
        {"moves": [{"row": "R1", "into": [{"row": "R4", "lines": lines}]}]}, rows
    ) == ([], {why: 1})


def test_a_row_takes_part_in_one_grouping_at_most_and_unknown_rows_are_refused():
    rows = [
        _row(1, "Invented alpha"),
        _row(2, "Invented alpha"),
        _row(3, "Invented alpha"),
    ]
    answer = {
        "joins": [
            {"rows": ["R1", "R2"]},
            {"rows": ["R2", "R3"]},
            {"rows": ["R1", "R9"]},
            {"rows": ["R3"]},
            "R1",
        ]
    }
    changes, refused = E.checked(answer, rows)
    assert len(changes) == 1 and refused == {E.TWICE: 1, E.UNKNOWN: 3}


def test_the_model_is_asked_for_groupings_only():
    assert "You do NOT write any words" in E.TASK and '"request"' not in E.TASK
    from app.aim_review import prompts

    assert prompts.ANSWER_KEYS[E.STEP] == frozenset({"joins", "moves"})


# ------------------------------------------------------------------------------------------------ the words code writes


def _words(rows: list[dict]) -> str:
    by_n = {r["n"]: r for r in rows}
    return EP.joined_words(rows, by_n)["we_ask"]


def _c(n: int, comment: str) -> dict:
    return {
        "n": n,
        "lines": [n],
        "comment": comment,
        "field": "Invented alpha",
        "page": 3,
    }


def test_joined_words_are_the_rows_own_whole_words_each_once_word_for_word():
    a, b = (
        "Please state the invented alpha. See cl. 4.1 for the limit.",
        "Please state the invented alpha at 40 m.",
    )
    assert _words([_c(1, a), _c(2, b)]) == f"{a}\n{K.ALSO_ASKED} {b}"
    assert (
        _words(
            [
                _c(1, a),
                _c(
                    2, "  Please  state the invented alpha. See cl. 4.1 for the limit. "
                ),
            ]
        )
        == a
    )  # spaces folded only
    assert (
        _words([_c(1, a), _c(2, a.upper())]) == f"{a}\n{K.ALSO_ASKED} {a.upper()}"
    )  # case is never folded
    # a text sharing one sentence is added WHOLE (never cut after an abbreviation such as "cl.")
    c = "Please state the invented alpha. See cl. 4.2 for the limit."
    assert _words([_c(1, a), _c(2, c)]) == f"{a}\n{K.ALSO_ASKED} {c}"
    # a row already joined ("Also: ...") is not repeated by a member that says one of its lines
    joined = f"{a}\n{K.ALSO_ASKED} {b}"
    assert _words([{**_c(1, a), "card_words": {"we_ask": joined}}, _c(2, b)]) == joined


def test_a_move_keeps_the_targets_own_words_and_composes_what_is_left_of_the_list_by_its_own_code():
    from app.aim_review_view import line_view

    stored = [
        _line(
            1,
            "Question",
            "Question",
            field="Invented alpha",
            page=4,
            comment="Left blank.",
            **BLANK,
        ),
        _line(
            2,
            "Question",
            "Question",
            field="Invented beta",
            page=4,
            comment="Left blank.",
            **BLANK,
        ),
        _line(
            4,
            "Question",
            "Question",
            field="Invented beta",
            page=6,
            ask=ASK,
            comment="Please state the invented beta at 10 kW.",
        ),
    ]
    by_n = {n: line_view(row, n) for n, row in zip((1, 2, 4), stored, strict=True)}
    source = F._blank_card([by_n[1], by_n[2]], K.rules_in_force())
    assert (
        source[F.MARK] == F.BLANKS
        and "Invented alpha (page 4); Invented beta (page 4)"
        in source[K.OWN_WORDS]["we_ask"]
    )
    target = {**by_n[4], "lines": [4]}
    ch = {"kind": "move", "part": "comment", "from": [[1, 2], [4]], "from_parts": ["comment", "comment"],
          "parts": [{"part": "comment", "lines": [2, 4], "keep": [4]}, {"part": "comment", "lines": [1], "rest": True}]}  # fmt: skip
    got = EP.made(
        ch,
        {("comment", (1, 2)): {**source, "lines": [1, 2]}, ("comment", (4,)): target},
        by_n,
        K.rules_in_force(),
    )
    assert [(m["lines"], m["words"]["we_ask"]) for m in got] == [
        (
            [2, 4],
            f"Please state the invented beta at 10 kW.\n{K.ALSO_ASKED} {F.BLANK_ONE_ASK} Invented beta (page 4).",
        ),  # the target's own words first; the moved point's own request always follows
        ([1], f"{F.BLANK_ONE_ASK} Invented alpha (page 4)."),
    ]


# ------------------------------------------------------------------------------------------------ the pass on a review


def _drafted(view: dict) -> set[str]:
    """Every request the draft rows said (each line, "Also:" and the class words off): the only words a changed row may hold."""
    out = set()
    for c in _rows(view).values():
        for line in str(c["we_ask"]).replace(K.VALUE_NOT_SHOWN, "").splitlines():
            out.add(" ".join(line.removeprefix(K.ALSO_ASKED).split()))
    return out


def test_the_accepted_groupings_are_applied_with_the_rows_own_words_and_every_count_holds(
    world,
):
    before = _view()
    rows_before, head_before = _client_rows(_file("crs"))
    rec, model = _pass()
    assert (
        rec["status"] == EP.APPLIED
        and rec["refused"]
        == {
            E.NO_LINE: 1,  # the head and the differential pressure rest on two lines of the page
            E.CODE: 1,
            E.NO_PAGE: 1,
        }
    ), (
        rec.get("why"),
        rec,
    )  # the blank speed (page 4) never goes to the row asking the speed on page 6
    assert rec["rows_after"] == rec["rows_before"] - 1  # one join (2 -> 1)
    # the editor saw the rows only; the documents its words come from are declared to the send gate
    asked = model.asked[0]
    assert (
        asked["cached"] is False
        and asked["carries"] == frozenset({PAPER, BOOK})
        and "invented quote" not in asked["prompt"]
    )
    after = _view()
    assert _shape(after) == {
        "c": [(1, 2), (3,), (4,), (5,), (6, 7), (8,), (9,)],
        "f": [(10,)],
    }
    rows = _rows(after)
    assert (
        rows[(1, 2)]["we_ask"] == JOINED
    )  # the comment's words, then the please-confirm's, whole
    # the move refused (no shared page): the list and the row asking the speed as drafted
    assert rows[(6, 7)]["we_ask"] == _rows(before)[(6, 7)]["we_ask"]
    assert rows[(8,)]["we_ask"] == _rows(before)[(8,)]["we_ask"]
    assert (
        rows[(9,)]["we_ask"] == _rows(before)[(9,)]["we_ask"]
        and rows[(10,)]["we_ask"] == DP
    )  # refused: as drafted
    # no word reaches a row that a draft row did not say
    for c in rows.values():
        if c.get("editor") and c["lines"] != [7]:
            assert _drafted({"comments": [c]}) <= _drafted(before), c["we_ask"]
    assert PLANTED not in json.dumps(after)
    # every point is still in exactly one row; the page's numbers, the completeness check and the client file agree
    assert after["counts"]["points"] == before["counts"]["points"] == len(LINES)
    assert after["completeness"]["ok"] is True
    got, head = _client_rows(_file("crs"))
    said, was = C.parse_issued(head[X.POINTS]), C.parse_issued(head_before[X.POINTS])
    assert (said["points"], said["in_file"], said["not_issued"]) == (
        was["points"],
        was["in_file"],
        was["not_issued"],
    )
    assert said["rows"] == len(got) == len(rows_before) - 1


def test_the_team_file_says_what_the_pass_did_and_the_run_says_its_counts(world):
    _pass()
    wb = load_workbook(io.BytesIO(_file()))
    values = [list(v) for v in wb[S.COMMENTS].iter_rows(values_only=True)]
    top = next(i for i, v in enumerate(values) if v and v[0] == S.FIRST_HEADER)
    note_at = values[top].index("Team note (AI process)")
    notes = [str(r[note_at] or "") for r in values[top + 1 :] if r[0] is not None]
    assert sum(EP.EDITED in n for n in notes) == 1  # the joined row
    assert not any("Request before" in n for n in notes)
    how = " ".join(
        str(v)
        for row in wb[S.HOW].iter_rows(values_only=True)
        for v in row
        if v is not None
    )
    assert (
        "editor pass applied: 1 joins, 0 moves; 3 rows or proposals refused by code"
        in how
    )


def test_a_failed_editor_call_leaves_every_row_as_drafted_and_says_so(world):
    before = _view()
    rec, _model = _pass(answer=None, fail={E.STEP: "stop_max_tokens"})
    assert rec["status"] == EP.FAILED
    after = _view()
    assert _shape(after) == _shape(before) and [
        c["we_ask"] for c in after["comments"]
    ] == [c["we_ask"] for c in before["comments"]]
    assert any(s["step"] == E.STEP for s in after["steps_not_applied"])


def test_a_paper_the_send_gate_refuses_changes_nothing(world):
    REFUSED.add(PAPER)
    before = _view()
    rec, model = _pass()
    assert (
        rec["status"] == EP.FAILED
        and rec["why"] == EP.PAPER_REFUSED
        and model.asked == []
    )
    assert _shape(_view()) == _shape(before)


def _stored() -> dict:
    with db.connect() as conn:
        return dict(
            conn.execute(
                f"SELECT editor_json, calls_json FROM {aim_review_store.RUNS} WHERE run_id = ?",
                (RUN,),
            ).fetchone()
        )


def test_a_local_only_run_or_the_switch_off_makes_no_call_and_writes_nothing(
    world, monkeypatch
):
    before = _stored()
    model = FakeModel(answers={E.STEP: scripted})
    with db.connect() as conn:
        rec = EP.run_pass(conn, RUN, model, None, local=True)
    assert (
        rec["status"] == EP.SKIPPED
        and rec["why"] == EP.LOCAL_WORDS
        and model.asked == []
    )
    monkeypatch.setattr(settings, "crs_editor_pass_enabled", False)
    with db.connect() as conn:
        rec = EP.run_pass(conn, RUN, model, None)
    assert rec["status"] == EP.SKIPPED and model.asked == [] and _stored() == before
    assert not [s for s in _view()["steps_not_applied"] if s["step"] == E.STEP]


def test_a_review_on_the_claude_api_makes_no_call_and_says_so(temp_db, monkeypatch):
    """S5 (reviewer A3): the pass runs only on the connected Claude app (USD 0); a review on the API is not edited."""
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(lines=LINES)
    model = FakeModel(answers={E.STEP: scripted})
    assert EP._model(model) is None and EP._model(None) is None
    with db.connect() as conn:
        rec = EP.run_pass(conn, RUN, model, None)
    assert (
        rec["status"] == EP.SKIPPED and rec["why"] == EP.API_WORDS and model.asked == []
    )
    assert any(EP.API_WORDS in s["sentence"] for s in _view()["steps_not_applied"])


def test_the_way_back_switch_stops_the_pass_and_its_rule(world, monkeypatch):
    _pass()
    monkeypatch.setattr(settings, "crs_editor_pass_enabled", False)
    assert K.RULE_EDITOR_PASS not in K.rules_in_force()
    assert (1,) in _shape(_view())[
        "c"
    ]  # an unsigned review shows the rows as drafted again


def test_a_fault_of_the_pass_never_changes_the_reviews_end(world, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("invented fault")

    monkeypatch.setattr(EP, "run_pass", boom)
    with db.connect() as conn:
        EP.at_end(conn, RUN, FakeModel(), False, None)
    assert any(
        "fault: RuntimeError" in s["sentence"] for s in _view()["steps_not_applied"]
    )


# ------------------------------------------------------------------------------------------------ engineer decisions and sign-off


def _decide(c: dict, part: str = "comment") -> None:
    with db.connect() as conn:
        D.record(
            conn, RUN, PAPER, c, part, D.ACCEPT, actor="eng", text=None, reason=None
        )
        conn.commit()


def _age_record() -> None:
    """The engineer reads the edited rows in a later second than the record was stored in."""
    with db.connect() as conn:
        rec = {
            **aim_review_store.run(conn, RUN)["editor"],
            "at": "2000-01-01T00:00:00+00:00",
        }
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET editor_json = ? WHERE run_id = ?",
            (json.dumps(rec), RUN),
        )
        conn.commit()


def test_a_group_an_engineer_decided_is_never_offered_or_regrouped(world):
    _decide(_rows(_view())[(1,)])
    rec, model = _pass()
    assert POWER not in model.asked[0]["prompt"]  # a decided row is not offered
    assert rec["refused"] == {
        E.UNKNOWN: 1,
        E.NO_LINE: 1,
        E.CODE: 1,
        E.NO_PAGE: 1,
    }  # the join naming it names one row only
    assert (1,) in _shape(_view())["c"] and (2,) in _shape(_view())["f"]


def test_a_group_decided_in_another_shape_is_never_offered(world):
    _decide(
        {**_rows(_view())[(1,)], "lines": [1, 99]}
    )  # a shape the page cannot rebuild: the row of point 1 stays
    _rec, model = _pass()
    assert POWER not in model.asked[0]["prompt"] and (1,) in _shape(_view())["c"]


def test_a_row_decided_after_the_pass_keeps_the_shape_and_words_it_was_decided_with_whatever_the_switch(
    world, monkeypatch
):
    _pass()
    _age_record()
    rows = _rows(_view())
    _decide(rows[(1, 2)])
    monkeypatch.setattr(settings, "crs_editor_pass_enabled", False)
    now = _rows(_view())
    assert (
        now[(1, 2)]["we_ask"] == JOINED and now[(1, 2)]["decision"]["state"] == D.ACCEPT
    )
    assert (8,) in now and (6, 7) in now  # undecided: as drafted


def test_a_viewer_who_may_not_open_the_rule_book_never_gets_its_words_through_a_joined_row(
    world,
):
    _pass()
    assert "STD-X" in _rows(_view())[(1, 2)]["we_ask"]
    assert "STD-X" not in str(
        _rows(_view(PAPER))
    )  # undecided: written from this viewer's own (masked) rows
    _age_record()
    _decide(_rows(_view())[(1, 2)])
    hidden = _rows(_view(PAPER))[(1, 2)]
    assert (
        "STD-X" not in json.dumps(hidden) and hidden["editor"]["kept"] == EP.KEPT_HIDDEN
    )  # decided: the stored words never


def test_a_row_decided_while_the_editor_is_asked_is_left_as_drafted_and_counted(world):
    def deciding(step, cached, prompt):
        _decide(
            {"lines": [1]}
        )  # the engineer decides the rated power row while the editor is working
        return scripted(step, cached, prompt)

    rec, _model = _pass(deciding)
    assert rec["changes"] == [] and rec["refused"][EP.DECIDED] == 1
    assert (1,) in _shape(_view())["c"] and (2,) in _shape(_view())["f"]


def test_a_review_signed_while_the_editor_is_asked_takes_nothing(world):
    """S4 (reviewer A3): a sign-off that lands while the editor is working: the record says so and nothing is applied."""

    def signing(step, cached, prompt):
        _sign()
        return scripted(step, cached, prompt)

    rec, _model = _pass(signing)
    assert (
        rec["status"] == EP.SKIPPED
        and rec["why"] == EP.SIGNED_WORDS
        and rec["changes"] == []
    )


def _parts(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}


def _sign() -> dict:
    c = client(PAPER, BOOK)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    assert (
        c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE}).status_code
        == 200
    )
    return {copy: _parts(_file(copy)) for copy in ("", "crs", "contractor")}


def _store_record(at: str, changes: list[dict]) -> None:
    rec = {
        "version": EP.VERSION,
        "at": at,
        "status": EP.APPLIED,
        "rows_before": 9,
        "changes": changes,
        "refused": {},
    }
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET editor_json = ? WHERE run_id = ?",
            (json.dumps(rec), RUN),
        )
        conn.commit()


def _changes() -> list[dict]:
    rec, _model = _pass()
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET editor_json = NULL WHERE run_id = ?",
            (RUN,),
        )
        conn.commit()
    return rec["changes"]


def test_a_review_signed_before_the_rule_keeps_its_files_byte_for_byte(
    world, monkeypatch
):
    changes = _changes()
    with monkeypatch.context() as before:
        old = tuple(r for r in K.CARD_RULES if r != K.RULE_EDITOR_PASS)
        before.setattr(K, "CARD_RULES", old)
        before.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))
        then = _sign()
    _store_record(
        "2000-01-01T00:00:00+00:00", changes
    )  # even a record older than the sign-off: the rule was not recorded
    assert {copy: _parts(_file(copy)) for copy in ("", "crs", "contractor")} == then


def test_a_signed_review_is_never_edited_and_a_record_of_the_same_second_or_later_is_not_applied(
    world,
):
    changes = _changes()
    then = _sign()
    with db.connect() as conn:
        assert (
            EP.run_pass(conn, RUN, FakeModel(answers={E.STEP: scripted}), None)[
                "status"
            ]
            == EP.SKIPPED
        )
        assert aim_review_store.run(conn, RUN)["editor"] is None  # nothing written
        signed_at = aim_review_signoff.latest(conn, RUN)["signed_at"]
    for at in (
        signed_at,
        "2999-01-01T00:00:00+00:00",
    ):  # S4: the same second counts as after the sign-off
        _store_record(at, changes)
        assert {copy: _parts(_file(copy)) for copy in ("", "crs", "contractor")} == then


def test_a_record_of_the_sign_off_second_or_later_is_never_applied_and_an_earlier_one_is(
    world,
):
    """S4 at the record itself (the files test above also has every row decided, which keeps a stored grouping off anyway)."""
    _sign()
    with db.connect() as conn:
        run = aim_review_store.run(conn, RUN)
        signed_at = aim_review_signoff.latest(conn, RUN)["signed_at"]
        rec = {
            "version": EP.VERSION,
            "status": EP.APPLIED,
            "changes": [],
            "refused": {},
        }
        for at, applies in (
            (signed_at, False),
            ("2999-01-01T00:00:00+00:00", False),
            ("2000-01-01T00:00:00+00:00", True),
        ):
            got = EP.record_of(conn, {**run, "editor": {**rec, "at": at}}, K.CARD_RULES)
            assert (got is not None) is applies, at


def test_a_stored_grouping_naming_a_row_decided_in_its_own_shape_is_not_applied(world):
    changes = _changes()
    _decide(
        _rows(_view())[(1,)]
    )  # decided as drafted, in the very shape the stored join takes
    _store_record("2000-01-01T00:00:00+00:00", changes)
    shape = _shape(_view())
    assert (1,) in shape["c"] and (2,) in shape["f"] and (1, 2) not in shape["c"]


def test_a_decided_row_is_never_offered_even_when_no_decided_groups_are_given(world):
    _decide(_rows(_view())[(1,)])
    with db.connect() as conn:
        view = aim_review_view.build(conn, aim_review_store.run(conn, RUN), None)
        rows, _hidden = EP.rows_for(view, None, EP._named(conn, RUN))
    assert [1] not in [r["key"] for r in rows] and [8] in [r["key"] for r in rows]


def test_a_document_the_starter_may_not_read_is_not_sent_even_if_the_page_shows_the_row():
    from app.access import AccessScope

    rows = [
        {"id": "R1", "docs": {PAPER, "doc-invented-other"}},
        {"id": "R2", "docs": {PAPER}},
        {"id": "R3", "docs": None},
    ]
    scope = AccessScope(user_id=None, allowed_document_ids=frozenset({PAPER}))
    kept, left = EP._sendable(rows, PAPER, scope)
    assert [r["id"] for r in kept] == ["R2"] and left == 2


# ------------------------------------------------------------------ reviewer B of 998426f6: anchors held by one group only


def _said(i: int, field: str, request: str, **over) -> dict:
    """A row whose point rests on a page row of its own that states a value."""
    row = _say(i, field, request, **over)
    return {
        **row,
        "lines": [{**ln, "page_row": f"{field}: {request}"} for ln in row["lines"]],
    }


def test_an_anchor_another_row_of_the_sheet_also_holds_never_joins():
    """The paper's own tag on every row: no two of them join on it (counted over the whole sheet, the group's rows apart)."""
    rows = [
        _on(
            _say(
                i,
                f"Invented field {i}",
                f"Please state the invented field {i} of P-101A.",
            ),
            LINE if i < 3 else "Invented other line",
        )
        for i in (1, 2, 3)
    ]  # the third row on a line of its own: only the tag is shared
    assert E.checked({"joins": [{"rows": ["R1", "R2"]}]}, rows) == (
        [],
        {E.NO_ANCHOR: 1},
    )
    same_line = [_on(r, LINE) for r in rows]
    assert E.checked({"joins": [{"rows": ["R1", "R2", "R3"]}]}, same_line)[1] == {}


def test_a_decided_row_of_the_sheet_counts_too(world):
    a = _say(1, "Invented alpha", "Invented alpha at 7.6 bar.")
    b = _say(2, "Invented beta", "Invented beta at 7.6 bar.")
    decided = (
        "comment:(9,)",
        frozenset({"7.6 bar"}),
    )  # a row an engineer decided, not offered
    assert E.checked({"joins": [{"rows": ["R1", "R2"]}]}, [a, b])[1] == {}
    assert E.checked(
        {"joins": [{"rows": ["R1", "R2"]}]}, [a, b], [*E.sheet_of([a, b]), decided]
    ) == ([], {E.NO_ANCHOR: 1})
    _decide(_rows(_view())[(1,)])
    sheet = dict(EP.sheet_for(_view(), []))
    assert (
        "250 kW" in sheet["comment:(1,)"]
    )  # the sheet the pass counts over holds the decided row


@pytest.mark.parametrize(
    ("first", "second", "identity"),
    [
        (
            "Datasheet ABC-DS-0001 leaves the invented alpha blank.",
            "Datasheet ABC-DS-0001 leaves the invented beta blank.",
            ("ABC-DS-0001_Rev2.pdf",),
        ),  # the paper's own number, from its file name
        (
            "The invented alpha of PX-77Q is blank.",
            "The invented beta of PX-77Q is blank.",
            ("Invented data sheet for pump PX-77Q",),
        ),  # a token of the paper's title
        (
            "The invented alpha is dated 07-Dec-2026.",
            "The invented beta is dated 07-Dec-2026.",
            (),
        ),  # a date with a month's name
        (
            "The invented alpha is dated 2026-12-07.",
            "The invented beta is dated 2026-12-07.",
            (),
        ),  # a date in figures
        (
            "The invented alpha runout is ±0.5 mm.",
            "The invented beta flatness is 0.5 mm.",
            (),
        ),  # a tolerance
        (
            "The invented alpha is 20 +/- 2 barg.",
            "The invented beta is 2 barg.",
            (),
        ),
        (
            "The invented alpha shall not exceed 20 barg.",
            "The invented beta is 20 barg.",
            (),
        ),  # a bound
        (
            "The invented alpha is max. 20 barg.",
            "The invented beta is 20 barg.",
            (),
        ),
        (
            "The invented alpha is 20 barg max.",
            "The invented beta is 20 barg.",
            (),
        ),
        (
            "The invented alpha is at least 20 barg.",
            "The invented beta is 20 barg.",
            (),
        ),
        (
            "The invented alpha is 10 to 20 barg.",
            "The invented beta is 20 barg.",
            (),
        ),  # the end of a range
        (
            "The invented alpha is 10-20 barg.",
            "The invented beta is 20 barg.",
            (),
        ),
        (
            "The invented alpha is to ISO 15156-2.",
            "The invented beta is to ISO 15156-2.",
            (),
        ),  # a rule book's number in the words
        (
            "The invented alpha per SAES-Q-001.",
            "The invented beta per SAES-Q-001.",
            (),
        ),
        (
            "The invented alpha gives 6 bar.",
            "The invented beta gives 16 bar.",
            (),
        ),  # never inside a longer number
    ],
)
def test_an_anchor_of_the_papers_identity_a_date_a_bound_or_a_book_never_joins(
    first, second, identity
):
    a, b = _say(1, "Invented alpha", first), _say(2, "Invented beta", second)
    assert E.checked({"joins": [{"rows": ["R1", "R2"]}]}, [a, b], None, identity) == (
        [],
        {E.NO_ANCHOR: 1},
    )


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (
            ("Invented MAWP", "The invented MAWP of 20 barg is below the design."),
            (
                "Invented hydrotest pressure",
                "The invented hydrotest pressure of 20 barg is low.",
            ),
        ),
        (
            (
                "Invented design temperature",
                "Invented design temperature 80 °C gives no margin.",
            ),
            (
                "Invented operating temperature",
                "Invented operating temperature 80 °C exceeds the limit.",
            ),
        ),
    ],
)
def test_two_page_rows_each_with_its_own_value_never_join_on_the_shared_value(
    first, second
):
    a, b = _said(1, *first), _said(2, *second)
    assert _join(a, b) == ([], {E.TWO_VALUES: 1})
    blank = _say(
        2, *second
    )  # one of them a value the paper leaves blank: the same value may be one decision
    assert _join(a, blank)[1] == {}


def test_rows_of_the_same_fields_join_only_when_they_share_a_page():
    a = _say(1, "Invented alpha", "Please state the invented alpha.")
    b = _say(2, "Invented alpha", "Please state the invented alpha.", pages=(5,))
    assert _join(a, b) == ([], {E.NO_PAGE: 1})
    assert _join(a, {**b, "pages": [3, 5]})[1] == {}


@pytest.mark.parametrize(
    ("target", "why"),
    [
        ({"class": "Recommendation"}, E.CLASS),  # never into advice
        ({"class": "Non-conformance"}, E.CLASS),  # never into a firm finding
        ({"class": "Clarification question"}, None),  # a question asks too
        ({"class": "Missing information"}, None),
    ],
)
def test_a_blank_value_moves_only_into_a_row_that_asks(target, why):
    source = _row(
        1, "Invented beta", key=[1, 2], blank_list=True,
        lines=[{"n": 1, "field": "Invented alpha", "page": 3}, {"n": 2, "field": "Invented beta", "page": 3}],
    )  # fmt: skip
    into = {**_row(4, "Invented beta"), **target}
    changes, refused = E.checked(
        {"moves": [{"row": "R1", "into": [{"row": "R4", "lines": [2]}]}]},
        [source, into],
    )
    assert refused == ({why: 1} if why else {}) and len(changes) == (0 if why else 1)


def test_a_moved_point_keeps_its_own_request_when_the_target_does_not_name_its_field():
    from app.aim_review_view import line_view

    stored = [
        _line(1, "Question", "Question", field="Invented alpha", page=4, comment="Left blank.", **BLANK),
        _line(2, "Question", "Question", field="Invented beta", page=4, comment="Left blank.", **BLANK),
        _line(4, "Question", "Question", field="Invented beta", page=4, ask=ASK, comment="Please confirm the duty point."),
    ]  # fmt: skip
    by_n = {n: line_view(row, n) for n, row in zip((1, 2, 4), stored, strict=True)}
    source = {**F._blank_card([by_n[1], by_n[2]], K.rules_in_force()), "lines": [1, 2]}
    target = {**by_n[4], "lines": [4]}
    ch = {"kind": "move", "part": "comment", "from": [[1, 2], [4]], "from_parts": ["comment", "comment"],
          "parts": [{"part": "comment", "lines": [2, 4], "keep": [4]}, {"part": "comment", "lines": [1], "rest": True}]}  # fmt: skip
    present = {("comment", (1, 2)): source, ("comment", (4,)): target}
    made = EP.made(ch, present, by_n, K.rules_in_force())
    assert made[0]["words"]["we_ask"] == (
        f"Please confirm the duty point.\n{K.ALSO_ASKED} {F.BLANK_ONE_ASK} Invented beta (page 4)."
    )


def test_a_join_of_different_fields_is_titled_by_code_from_every_rows_field_names():
    from app.aim_review_view import line_view

    stored = [
        _line(1, "Question", "Question", field="Invented head", page=3, ask=ASK, comment="Invented head at 7.6 bar."),
        _line(2, "Question", "Question", field="Invented differential pressure", page=3, ask=ASK,
              comment="Invented differential pressure 7.6 bar."),
        _line(3, "Question", "Question", field="Invented head", page=3, ask=ASK, comment="Invented head again."),
    ]  # fmt: skip
    by_n = {n: line_view(row, n) for n, row in zip((1, 2, 3), stored, strict=True)}
    rows = [{**by_n[1], "lines": [1, 3]}, {**by_n[2], "lines": [2]}]
    words = EP.joined_words(rows, by_n, K.rules_in_force())
    assert words["title"] == "Invented head / Invented differential pressure"
    same = EP.joined_words([{**by_n[1], "lines": [1]}, {**by_n[3], "lines": [3]}], by_n)
    assert same["title"] == K.title(
        by_n[1]
    )  # the same fields: the kept row's own title


@pytest.mark.parametrize(
    ("texts", "said"),
    [
        (["Head is 17.6 bar.", "6 bar."], ["Head is 17.6 bar.", "6 bar."]),  # never containment
        (["Please state the alpha.", "Please  state the alpha"], ["Please state the alpha."]),  # spaces, one stop
        (["Please state the alpha.", "please state the alpha."], ["Please state the alpha.", "please state the alpha."]),  # case kept
    ],
)  # fmt: skip
def test_the_one_exact_repeat_rule_of_the_card(texts, said):
    out = EP._with_also(texts)
    assert out == "\n".join([said[0], *(f"{K.ALSO_ASKED} {t}" for t in said[1:])])


def test_the_cards_own_repeat_rule_still_holds_on_a_card():
    """#2178: under the one count a part said again (spaces, a trailing stop) is said once, on the card and in the editor's words."""
    lead = {"n": 1, "comment": "Please state the invented alpha."}
    again = {"n": 2, "comment": "Please  state the invented alpha"}
    other = {"n": 3, "comment": "Please state the invented beta."}
    members = [lead, again, other]
    comment = {"joined_lead": 1, "lines": [1, 2, 3]}
    assert K.own_ask(comment, members, True) == (
        f"Please state the invented alpha.\n{K.ALSO_ASKED} Please state the invented beta."
    )
    assert (
        K.own_ask(comment, members).count("alpha") == 2
    )  # a review signed before the one count keeps its words
    by_n = {m["n"]: m for m in members}
    rows = [{"n": 1, "lines": [1]}, {"n": 2, "lines": [2]}, {"n": 3, "lines": [3]}]
    rules = (K.RULE_ISSUED_ONE_COUNT,)
    assert EP.joined_words(rows, by_n, rules)["we_ask"] == K.own_ask(
        comment, members, True
    )


def test_a_comparator_the_apps_reader_finds_makes_a_bound():
    a = _say(1, "Invented alpha", "The invented alpha is ⩾ 20 barg.")
    b = _say(2, "Invented beta", "The invented beta is 20 barg.")
    assert _join(a, b) == ([], {E.NO_ANCHOR: 1})


def test_a_blank_value_moves_only_to_a_row_asking_on_its_own_page():
    source = _row(
        1, "Invented beta", key=[1, 2], blank_list=True, pages=[5],
        lines=[{"n": 1, "field": "Invented alpha", "page": 5}, {"n": 2, "field": "Invented beta", "page": 5}],
    )  # fmt: skip
    into = _row(4, "Invented beta")  # page 3
    move = {"moves": [{"row": "R1", "into": [{"row": "R4", "lines": [2]}]}]}
    assert E.checked(move, [source, into]) == ([], {E.NO_PAGE: 1})
    assert E.checked(move, [source, {**into, "pages": [3, 5]}])[1] == {}


def test_a_rows_own_words_keep_the_one_count_rule_in_the_editor_and_on_the_card():
    """A row that is itself one issue raised twice: under the one count its repeated part is said once in the words the editor
    pass writes (`own_words`) and on its card (`card`)."""
    from app.aim_review_view import line_view

    stored = [
        _line(1, "Question", "Question", field="Invented alpha", page=3, ask=ASK, comment="Please state the invented alpha."),
        _line(2, "Question", "Question", field="Invented alpha", page=3, ask=ASK, comment="Please  state the invented alpha"),
    ]  # fmt: skip
    by_n = {n: line_view(row, n) for n, row in zip((1, 2), stored, strict=True)}
    row = {**by_n[1], "lines": [1, 2], "joined_lead": 1}
    once = (*K.rules_in_force(),)
    assert K.RULE_ISSUED_ONE_COUNT in once
    assert EP.own_words(row, by_n, once)["we_ask"] == "Please state the invented alpha."
    before = tuple(r for r in once if r != K.RULE_ISSUED_ONE_COUNT)
    assert K.ALSO_ASKED in EP.own_words(row, by_n, before)["we_ask"]
    card = K.card(row, [by_n[1], by_n[2]], rules=once)
    assert (
        K.ALSO_ASKED not in card["we_ask"]
        and card["we_ask"].count("invented alpha") == 1
    )
    assert K.ALSO_ASKED in K.card(row, [by_n[1], by_n[2]], rules=before)["we_ask"]


@pytest.mark.parametrize(
    ("field", "target_field", "words"),
    [
        ("Invented design pressure", "Invented design pressure",
         "Please confirm the invented design pressure of 10 barg applies to the shell side."),
        ("Type", "Type", "Please confirm the seal type stated for the drive end."),
    ],
)  # fmt: skip
def test_a_moved_point_always_brings_its_own_request_even_when_the_target_names_its_field(
    field, target_field, words
):
    """Reviewer A of e445d2b6: a target that merely names the field does not ask for the blank value; the moved point's own request
    is always added (a whole-text repeat is the only one left out)."""
    from app.aim_review_view import line_view

    stored = [
        _line(1, "Question", "Question", field="Invented alpha", page=2, comment="Left blank.", **BLANK),
        _line(2, "Question", "Question", field=field, page=2, comment="Left blank.", **BLANK),
        _line(4, "Question", "Question", field=target_field, page=2, ask=ASK, comment=words),
    ]  # fmt: skip
    by_n = {n: line_view(row, n) for n, row in zip((1, 2, 4), stored, strict=True)}
    source = {**F._blank_card([by_n[1], by_n[2]], K.rules_in_force()), "lines": [1, 2]}
    ch = {"kind": "move", "part": "comment", "from": [[1, 2], [4]], "from_parts": ["comment", "comment"],
          "parts": [{"part": "comment", "lines": [2, 4], "keep": [4]}, {"part": "comment", "lines": [1], "rest": True}]}  # fmt: skip
    got = EP.made(
        ch,
        {("comment", (1, 2)): source, ("comment", (4,)): {**by_n[4], "lines": [4]}},
        by_n,
        K.rules_in_force(),
    )
    assert (
        got[0]["words"]["we_ask"]
        == f"{words}\n{K.ALSO_ASKED} {F.BLANK_ONE_ASK} {field} (page 2)."
    )


def test_a_blank_value_never_moves_into_a_field_whose_name_differs_only_in_case():
    """ "Power (mW)" is not "Power (MW)": a move compares the field's name as written, case kept."""
    source = _row(
        1, "Invented alpha", key=[1, 2], blank_list=True, fields=["Invented alpha", "Power (mW)"],
        lines=[{"n": 1, "field": "Invented alpha", "page": 3}, {"n": 2, "field": "Power (mW)", "page": 3}],
    )  # fmt: skip
    move = {"moves": [{"row": "R1", "into": [{"row": "R4", "lines": [2]}]}]}
    assert E.checked(move, [source, _row(4, "Power (MW)")]) == (
        [],
        {E.NOT_ITS_FIELD: 1},
    )
    assert (
        E.checked(move, [source, _row(4, "Power (mW):")])[1] == {}
    )  # one trailing colon is not part of the name


# ------------------------------------------------------------------ reviewer B of e445d2b6: one quoted line, words that name nothing


def _on(row: dict, quote: str) -> dict:
    """The row's points rest on this quoted page line."""
    return {**row, "lines": [{**ln, "quote": quote} for ln in row["lines"]]}


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (("Invented MAWP", "The invented MAWP of 20 barg is low."), ("Invented hydrotest", "The invented hydrotest of 20 barg is low.")),
        (("Invented design temperature", "Invented design temperature 80 °C."), ("Invented operating temperature", "Invented operating temperature 80 °C.")),
        (("Invented insulation", "Invented insulation is not required at 60 °C."), ("Invented tracing", "Invented tracing is required to keep 60 °C.")),
        (("Invented motor enclosure", "Invented motor enclosure IP66 is asked."), ("Invented box enclosure", "Invented box enclosure IP66 is not stated.")),
        (("Invented efficiency", "Invented efficiency 75 % is low."), ("Invented duty", "Invented duty at 75 % is not shown.")),
    ],
)  # fmt: skip
def test_rows_of_different_fields_on_two_different_page_lines_never_join(first, second):
    a = _on(_say(1, *first), f"{first[0]}: invented value")
    b = _on(_say(2, *second), f"{second[0]}: invented value")
    assert _join(a, b) == ([], {E.NO_LINE: 1})
    line = "Invented line holding both"
    assert (
        _join(_on(a, line), _on(b, line))[1] == {}
    )  # one line that only they rest on: the anchor decides


def test_the_shared_line_is_compared_case_kept_and_must_be_theirs_alone():
    a = _say(1, "Invented alpha", "The invented alpha is ZQ-41.")
    b = _say(2, "Invented beta", "The invented beta is ZQ-41.")
    assert _join(_on(a, "Invented Line A"), _on(b, "invented line a")) == (
        [],
        {E.NO_LINE: 1},
    )
    assert (
        _join(_on(a, "Invented  line A"), _on(b, "Invented line A"))[1] == {}
    )  # spaces folded only
    third = _on(
        _say(3, "Invented gamma", "The invented gamma is blank."), "Invented line A"
    )
    rows = [_on(a, "Invented line A"), _on(b, "Invented line A"), third]
    assert E.checked({"joins": [{"rows": ["R1", "R2"]}]}, rows) == ([], {E.NO_LINE: 1})
    assert _join(_on(a, ""), _on(b, ""))[1] == {E.NO_LINE: 1}  # never an empty line


@pytest.mark.parametrize(
    "word",
    [
        "Single-phase",
        "Dual-service",
        "Built-up",
        "Joule-Thomson",
        "single-phase",
        "dual-Service",
    ],
)
def test_a_hyphenated_word_names_nothing(word):
    a = _say(1, "Invented alpha", f"{word} invented alpha is blank.")
    b = _say(2, "Invented beta", f"The invented beta is {word} too.")
    assert word not in E.anchors(a) | E.anchors(b)
    assert _join(a, b) == ([], {E.NO_ANCHOR: 1})


def test_a_hyphenated_code_with_an_inner_capital_is_an_anchor():
    a = _say(1, "Invented alpha", "The invented alpha of PSV-AB is blank.")
    b = _say(2, "Invented beta", "The invented beta of PSV-AB is blank.")
    assert "PSV-AB" in E.anchors(a)
    assert _join(a, b)[1] == {}


def test_a_rule_books_number_in_rows_that_do_not_cite_it_is_no_anchor():
    a = _say(
        1,
        "Invented flange rating",
        "Invented flanges to ASME B16.5 Class 300 are asked.",
    )
    b = _say(2, "Invented gasket", "Invented gasket to suit ASME B16.5 flanges.")
    assert not (E.anchors(a) & E.anchors(b))
    assert _join(a, b) == ([], {E.NO_ANCHOR: 1})


@pytest.mark.parametrize("bound", ["or greater", "and higher", "and lower", "or less"])
def test_a_value_with_a_bound_after_it_is_no_anchor(bound):
    a = _say(1, "Invented alpha", f"The invented alpha is 20 barg {bound}.")
    b = _say(2, "Invented beta", "The invented beta is 20 barg.")
    assert "20 barg" not in E.anchors(a)
    assert _join(a, b) == ([], {E.NO_ANCHOR: 1})


def test_a_value_followed_by_a_slash_and_a_figure_is_no_measurement():
    a = _say(1, "Invented alpha", "The invented alpha class is 5A/6A.")
    assert "5 A" not in E.anchors(a)


@pytest.mark.parametrize(
    ("cls", "why"), [("Recommendation", E.CLASS), ("Clarification question", None)]
)
def test_a_please_confirm_row_never_joins_into_advice(cls, why):
    comment = _say(
        1, "Invented alpha", "Invented alpha shall be stated.", **{"class": cls}
    )
    confirm = _say(2, "Invented alpha", "Please confirm the invented alpha shall be 10 kW.", part="confirmation",
                   **{"class": "Clarification question"})  # fmt: skip
    changes, refused = _join(comment, confirm)
    assert refused == ({why: 1} if why else {}) and len(changes) == (0 if why else 1)


@pytest.mark.parametrize(
    ("line", "first", "second"),
    [
        ("Design / operating pressure 20 / 15 barg", ("Invented design pressure", "The invented design pressure of 20 barg is low."),
         ("Invented operating pressure", "The invented operating pressure of 20 barg is not shown.")),
        ("Body / trim A216 WCB / SS316", ("Invented body material", "The invented body material A216 is not accepted."),
         ("Invented trim material", "The invented trim beside the A216 body is not stated.")),
        ("N12 2 in 150 lb RF", ("Invented nozzle rating", "The invented rating of N12 is low."),
         ("Invented nozzle size", "The invented size of N12 is small.")),
        ("Motor 55 kW 440 V 50 Hz", ("Invented motor power", "The invented motor power of 55 kW is low."),
         ("Invented motor duty", "The invented motor duty at 55 kW is not shown.")),
    ],
)  # fmt: skip
def test_a_line_holding_several_values_never_joins_two_rows_of_different_fields(
    line, first, second
):
    """A table line with several values (a "/" list, or two or more values with their units) may carry two decisions."""
    a, b = _on(_say(1, *first), line), _on(_say(2, *second), line)
    assert _join(a, b) == ([], {E.NO_LINE: 1})
    single = "Invented line with one entry"
    assert (
        _join(_on(a, single), _on(b, single))[1] == {}
    )  # the same rows on a line of one entry: the anchor decides


@pytest.mark.parametrize(
    "line",
    [
        "Design, operating pressure 20, 15 barg",
        "Body/Trim material A216 WCB/CF8M",
        "Rating CL150/CL300",
        "20 and 15 barg",
        "Shell 20; tube 15 barg",
        "single/double",
        "2 x 3 in",
        "20/15 barg",
        "Grades A216 CF8M",  # two numbers inside code words, no mark: still not proven one value
        "Seal type single or double",  # a list of names joined by a word
        "Seal cartridge and bellows",
    ],
)
def test_a_line_not_proven_to_hold_one_value_never_joins_two_rows_of_different_fields(
    line,
):
    """Route 2 rests only on a line PROVEN to hold one value: at most one number outside a unit, no list mark, at most one value with
    its unit. Anything else is refused (a missed join is WEAK, a false one WRONG)."""
    a = _on(_say(1, "Invented alpha", "The invented alpha of ZQ-41 is low."), line)
    b = _on(_say(2, "Invented beta", "The invented beta of ZQ-41 is not shown."), line)
    assert _join(a, b) == ([], {E.NO_LINE: 1})


@pytest.mark.parametrize(
    "line", ["Flow 50 m3/h", "Density 850 kg/m3", "Seal type cartridge"]
)
def test_a_line_of_one_value_is_a_line_two_rows_may_share(line):
    """A unit's own "/" and figures ("m3/h", "kg/m3") are no list and no number."""
    a = _on(_say(1, "Invented alpha", "The invented alpha of ZQ-41 is low."), line)
    b = _on(_say(2, "Invented beta", "The invented beta of ZQ-41 is not shown."), line)
    assert _join(a, b)[1] == {}


def test_the_model_is_shown_exactly_these_keys_of_a_row():
    """Nothing else of a row (its quoted lines, its documents, its compared mark) reaches the model."""
    one = _row(1)
    many = _list({2: "Invented alpha", 3: "Invented beta"})
    shown = [json.loads(x) for x in E.shown([one, many]).splitlines()]
    keys = {"id", "part", "class", "fields", "pages", "request", "list"}
    assert set(shown[0]) == keys and set(shown[1]) == keys | {"points"}
    assert all(set(p) == {"n", "field", "page", "words"} for p in shown[1]["points"])
