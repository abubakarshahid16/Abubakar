# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""THE CRS EDITOR PASS (owner's acceptance targets, 7 Dec 2026): the review's own editor proposes joins, splits and concise requests
for the draft client rows; code checks every proposal; the accepted ones are applied by card rule; counts and completeness hold; a
failed call, a Local only run and a signed review change nothing. A scripted fake model only (no network, no money); invented papers,
fields, numbers and words only."""

from __future__ import annotations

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
from app import aim_review_sheet as S
from app import aim_review_store, aim_review_view, db
from app.aim_review import crs_editor as E
from app.aim_review.fake import FakeModel
from app.aim_review_store import FAIL_BY_CODE
from app.config import settings
from app.crs_export import HEADERS
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client

BASE = f"/api/reviews/papers/{PAPER}/general"
ASK = "concern"

#: Rated power and motor power asked in two rows (one decision); head and flow asked in one row (two decisions); a value compared by
#: code; a blank speed.
LINES = [
    _line(1, "Question", "Question", field="Invented rated power", page=3, ask=ASK,
          comment="Please confirm the invented rated power of 250 kW per STD-X clause 4.1."),
    _line(2, "Question", "Question", field="Invented motor power", page=3, ask=ASK,
          comment="Please confirm the invented motor power of 250 kW."),
    _line(3, "Question", "Question", item_id="C03", field="Invented head", page=5, ask=ASK,
          comment="Please state the invented head at 40 m."),
    _line(4, "Question", "Question", item_id="C03", field="Invented flow", page=6, ask=ASK,
          comment="Please state the invented flow of 120 m3/h."),
    _line(5, "Not met", FAIL_BY_CODE, field="Invented pressure", page=3),
    _line(6, "Question", "Question", field="Invented speed", page=3, quote="TBA", ask="open", deferred=1, quote_unverified="",
          comment="The invented speed is left blank; please state it."),
]  # fmt: skip

JOINED = "Please confirm the invented rated power and the invented motor power of 250 kW per STD-X clause 4.1 (contract applicability to be confirmed)."
HEAD, FLOW = (
    "Please state the invented head at 40 m.",
    "Please state the invented flow of 120 m3/h.",
)
SPEED = "Please state the invented speed."


def _ids(prompt: str) -> dict[str, str]:
    """{first field of the row: its id} from the rows the editor was shown."""
    rows = [
        json.loads(x)
        for x in prompt.split("THE ROWS:\n", 1)[1].splitlines()
        if x.strip()
    ]
    return {r["fields"][0]: r["id"] for r in rows}


def scripted(step, cached, prompt):
    assert step == E.STEP and not cached  # no page of the paper is sent
    i = _ids(prompt)
    return {
        "joins": [
            {
                "rows": [i.get("Invented rated power"), i.get("Invented motor power")],
                "request": JOINED,
            }
        ],
        "splits": [
            {
                "row": i.get("Invented head"),
                "parts": [
                    {"lines": [3], "request": HEAD},
                    {"lines": [4], "request": FLOW},
                ],
            }
        ],
        "rewrites": [{"row": i.get("Invented speed"), "request": SPEED}],
    }


@pytest.fixture
def world(temp_db, monkeypatch):
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    monkeypatch.setattr(settings, "claude_spend_log", settings.data_dir / "spend.jsonl")
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(lines=LINES)


def _pass(answer=scripted, **kw):
    model = FakeModel(answers={E.STEP: answer} if answer else None, **kw)
    with db.connect() as conn:
        rec = EP.run_pass(conn, RUN, model, None)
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


def _shape(view: dict) -> list[tuple]:
    return [tuple(c["lines"]) for c in view["comments"]]


# ------------------------------------------------------------------------------------------------ code checks every proposal


NAMES = {1: "alpha", 2: "beta", 3: "gamma"}


def _row(i: int, **over) -> dict:
    field = f"Invented field {NAMES[i]}"
    base = {"id": f"R{i}", "part": "comment", "key": [i], "class": "Missing information", "compared": False, "contract": False,
            "fields": [field], "pages": [3], "cites": [], "basis": "",
            "request": f"Please state the {field.lower()} of 25 kW.", "lines": [{"n": i, "field": field, "page": 3, "ask": ""}]}  # fmt: skip
    return {**base, **over}


UNIVERSE = {
    "fields": {E.fold(f"Invented field {n}") for n in NAMES.values()},
    "standards": {"std x"},
}


def _checked(answer, rows):
    return E.checked(answer, rows, UNIVERSE)


def test_a_valid_join_is_accepted_as_one_decision():
    rows = [_row(1), _row(2)]
    ok = "Please state the invented field alpha and the invented field beta of 25 kW."
    changes, refused = _checked(
        {"joins": [{"rows": ["R1", "R2"], "request": ok}]}, rows
    )
    assert refused == {} and changes == [
        {
            "kind": "join",
            "part": "comment",
            "from": [[1], [2]],
            "from_parts": ["comment", "comment"],
            "lines": [1, 2],
            "request": ok,
        }
    ]


@pytest.mark.parametrize(
    ("second", "why"),
    [
        ({"class": "Recommendation"}, E.CLASS),  # a missing value never joins advice
        ({"compared": True}, E.CODE),  # never a value compared by code
        ({"pages": [9]}, E.UNLINKED),  # no shared page, field or clause
    ],
)
def test_a_join_across_classes_code_parts_or_unlinked_rows_is_refused(second, why):
    rows = [_row(1), _row(2, **second)]
    ok = "Please state the invented field alpha and the invented field beta of 25 kW."
    assert _checked({"joins": [{"rows": ["R1", "R2"], "request": ok}]}, rows) == (
        [],
        {why: 1},
    )


def test_a_please_confirm_row_joins_the_comment_asking_the_same_thing_and_the_joined_row_is_a_comment():
    ok = "Please state the invented field alpha and the invented field beta of 25 kW."
    rows = [
        _row(1, part="confirmation", **{"class": "Clarification question"}),
        _row(2, **{"class": "Firm finding"}),
    ]
    changes, refused = _checked(
        {"joins": [{"rows": ["R1", "R2"], "request": ok}]}, rows
    )
    assert (
        refused == {}
        and changes[0]["part"] == "comment"
        and changes[0]["from_parts"] == ["confirmation", "comment"]
    )
    # the comments among the rows stay of one class family; a value compared by code never joins
    mixed = [*rows, _row(3, **{"class": "Missing information"})]
    three = "Please state the invented field alpha, the invented field beta and the invented field gamma of 25 kW."
    assert _checked(
        {"joins": [{"rows": ["R1", "R2", "R3"], "request": three}]}, mixed
    ) == ([], {E.CLASS: 1})
    rows[0]["compared"] = True
    assert _checked({"joins": [{"rows": ["R1", "R2"], "request": ok}]}, rows) == (
        [],
        {E.CODE: 1},
    )


def test_a_join_whose_request_drops_a_rows_field_is_refused_and_the_rows_stay():
    rows = [_row(1), _row(2)]
    assert _checked(
        {
            "joins": [
                {
                    "rows": ["R1", "R2"],
                    "request": "Please state the invented field alpha of 25 kW.",
                }
            ]
        },
        rows,
    ) == (
        [],
        {E.FIELD_LOST: 1},
    )


def test_a_split_must_partition_the_rows_points_exactly():
    lines = [
        {
            "n": n,
            "field": f"Invented field {NAMES[n]}",
            "page": 3,
            "ask": f"Please state the invented field {NAMES[n]} of 25 kW.",
        }
        for n in (1, 2)
    ]
    row = _row(1, key=[1, 2], fields=["Invented field alpha", "Invented field beta"], lines=lines,
               request="Please state the invented field alpha and the invented field beta of 25 kW.")  # fmt: skip
    one, two = (
        "Please state the invented field alpha of 25 kW.",
        "Please state the invented field beta of 25 kW.",
    )
    lost = {
        "row": "R1",
        "parts": [{"lines": [1], "request": one}, {"lines": [1], "request": two}],
    }  # point 2 lost, 1 twice
    short = {"row": "R1", "parts": [{"lines": [1], "request": one}]}  # one part only
    assert _checked({"splits": [lost]}, [row]) == ([], {E.LINES: 1})
    assert _checked({"splits": [short]}, [row]) == ([], {E.LINES: 1})
    good = {
        "row": "R1",
        "parts": [{"lines": [1], "request": one}, {"lines": [2], "request": two}],
    }
    changes, refused = _checked({"splits": [good]}, [row])
    assert refused == {} and [p["lines"] for p in changes[0]["parts"]] == [[1], [2]]


@pytest.mark.parametrize(
    ("request_", "why"),
    [
        (
            "Please state the invented field alpha.",
            E.NUMBER_LOST,
        ),  # the number with its unit dropped
        (
            "Please state the invented field alpha of 25 kW per STD-X.",
            E.STANDARD,
        ),  # a standard of the run added
        (
            "Please state the invented field alpha of 25 kW, at least 30 kW.",
            E.NUMBER_ADDED,
        ),
        ("Please state the invented field alpha of 25 MW.", E.UNIT),
        (
            "Please state the invented field alpha and the invented field beta of 25 kW.",
            E.FIELD_ADDED,
        ),
        ("Please state the invented field alpha of 25 kW (page 3).", E.PAGE),
        (
            "Please state the value the paper leaves blank or marks to be confirmed: invented field alpha of 25 kW.",
            E.TEMPLATE,
        ),
        (
            "The AI asks for the invented field alpha of 25 kW.",
            E.INTERNAL_WORDS,
        ),  # the contractor copy's internal-word guard
        (
            "Please state the invented field alpha of 25 kW; it is not held in the library.",
            E.INTERNAL_WORDS,
        ),  # the stricter guard of the one count (INTERNAL_V2)
        (
            "Please state the invented field alpha of 25 kW; the library does not hold its basis.",
            E.LIBRARY,
        ),  # the phrasings of the review's library the contractor guard lets through
        (
            "The review's library does not give the invented field alpha of 25 kW; please state it.",
            E.LIBRARY,
        ),
        (
            "Please state the invented field alpha of 25 kW, not found in the library.",
            E.LIBRARY,
        ),
        (
            "STD-Y requires the invented field alpha of 25 kW.",
            E.OBLIGATION,
        ),  # "requires" with no contract basis
        ("", E.EMPTY),
        ("Please state the invented field alpha of 25 kW. " + "x" * 400, E.LONG),
    ],
)
def test_a_rewrite_that_breaks_a_rule_is_refused(request_, why):
    rows = (
        [_row(1, request="Please state the invented field alpha of 25 kW per STD-Y.")]
        if why == E.OBLIGATION
        else [_row(1)]
    )
    assert _checked({"rewrites": [{"row": "R1", "request": request_}]}, rows) == (
        [],
        {why: 1},
    )


def test_a_rewrite_dropping_a_standard_is_refused():
    rows = [
        _row(
            1,
            request="Please state the invented field alpha of 25 kW per STD-X clause 4.1.",
        )
    ]
    answer = {
        "rewrites": [
            {
                "row": "R1",
                "request": "Please state the invented field alpha of 25 kW, clause 4.1.",
            }
        ]
    }
    assert _checked(answer, rows) == ([], {E.STANDARD: 1})


def test_requires_is_allowed_only_on_a_contract_basis_and_a_fields_own_words_are_no_obligation():
    said = "Contract requires the invented field alpha of 25 kW."
    assert (
        _checked(
            {"rewrites": [{"row": "R1", "request": said}]}, [_row(1, contract=True)]
        )[1]
        == {}
    )
    own = _row(
        1,
        fields=["Invented NPSH required"],
        request="Please state the invented NPSH required of 25 kW.",
    )
    assert (
        _checked(
            {
                "rewrites": [
                    {
                        "row": "R1",
                        "request": "Please provide the invented NPSH required of 25 kW.",
                    }
                ]
            },
            [own],
        )[1]
        == {}
    )


def test_a_row_takes_part_in_one_change_at_most():
    rows = [_row(1), _row(2)]
    ok = "Please state the invented field alpha and the invented field beta of 25 kW."
    answer = {
        "joins": [{"rows": ["R1", "R2"], "request": ok}],
        "rewrites": [
            {
                "row": "R1",
                "request": "Please provide the invented field alpha of 25 kW.",
            }
        ],
    }
    changes, refused = _checked(answer, rows)
    assert [c["kind"] for c in changes] == ["join"] and refused == {E.TWICE: 1}


# ------------------------------------------------------------------------------------------------ applied to the page and the files


def test_the_accepted_changes_are_applied_and_counts_and_completeness_hold(world):
    before = _view()
    rows_before, head_before = _client_rows(_file("crs"))
    rec, model = _pass()
    assert rec["status"] == EP.APPLIED and rec["refused"] == {}
    assert (rec["rows_before"], rec["rows_after"]) == (
        len(rows_before),
        len(rows_before),
    )  # one join, one split
    # the editor saw the rows only: no page of the paper; the documents its words come from are declared to the send gate
    asked = model.asked[0]
    assert (
        asked["cached"] is False
        and asked["carries"] == frozenset({PAPER, BOOK})
        and "invented quote" not in asked["prompt"]
    )
    after = _view()
    assert (
        (1, 2) in _shape(after)
        and (3,) in _shape(after)
        and (4,) in _shape(after)
        and (3, 4) not in _shape(after)
    )
    asks = {tuple(c["lines"]): c["we_ask"] for c in after["comments"]}
    assert (
        asks[(1, 2)] == JOINED
        and asks[(3,)] == HEAD
        and asks[(4,)] == FLOW
        and asks[(6,)] == SPEED
    )
    # every point is still in exactly one row; the page's numbers and the completeness check agree
    assert after["counts"]["points"] == before["counts"]["points"] == len(LINES)
    assert after["completeness"]["ok"] is True
    rows, head = _client_rows(
        _file("crs")
    )  # read back by the builder itself (M + K = N, rows = decisions)
    said, was = C.parse_issued(head[X.POINTS]), C.parse_issued(head_before[X.POINTS])
    assert (said["points"], said["in_file"], said["not_issued"]) == (
        was["points"],
        was["in_file"],
        was["not_issued"],
    )
    assert said["rows"] == len(rows) == rec["rows_after"]
    assert any(JOINED in str(r[3]) for r in rows) and not any(
        "leaves blank" in str(r[3]) for r in rows
    )


def test_the_team_file_keeps_the_drafted_request_and_says_what_the_pass_did(world):
    drafted = {tuple(c["lines"]): c["we_ask"] for c in _view()["comments"]}
    _pass()
    wb = load_workbook(io.BytesIO(_file()))
    ws = wb[S.COMMENTS]
    values = [list(v) for v in ws.iter_rows(values_only=True)]
    top = next(i for i, v in enumerate(values) if v and v[0] == S.FIRST_HEADER)
    note_at = values[top].index("Team note (AI process)")
    notes = [str(r[note_at] or "") for r in values[top + 1 :] if r[0] is not None]
    assert (
        sum(EP.EDITED in n for n in notes) == 4
    )  # the joined row, the two split parts, the rewritten row
    assert any(f'Request before: "{drafted[(6,)]}"' in n for n in notes)
    how = " ".join(
        str(v)
        for row in wb[S.HOW].iter_rows(values_only=True)
        for v in row
        if v is not None
    )
    assert (
        "editor pass applied: 1 joins, 1 splits, 1 rewrites; 0 proposals refused by code"
        in how
    )


def test_a_viewer_who_may_not_open_the_rule_book_keeps_the_drafted_masked_words(world):
    _pass()
    hidden = _view(PAPER)
    assert _shape(hidden) == _shape(
        _view()
    )  # the same rows (one decision each) for every viewer
    joined = next(c for c in hidden["comments"] if c["lines"] == [1, 2])
    assert joined["we_ask"] != JOINED and "STD-X" not in joined["we_ask"]


def test_a_failed_editor_call_leaves_every_row_as_drafted_and_says_so(world):
    before = _view()
    rec, _model = _pass(answer=None, fail={E.STEP: "stop_max_tokens"})
    assert rec["status"] == EP.FAILED
    after = _view()
    assert _shape(after) == _shape(before)
    assert [c["we_ask"] for c in after["comments"]] == [
        c["we_ask"] for c in before["comments"]
    ]
    assert any(s["step"] == E.STEP for s in after["steps_not_applied"])


def test_a_refused_send_changes_nothing(world, monkeypatch):
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    before = _view()
    rec, _model = _pass()
    assert rec["status"] == EP.FAILED and _shape(_view()) == _shape(before)


def test_a_local_only_run_or_the_switch_off_makes_no_call_and_writes_nothing(
    world, monkeypatch
):
    """As main: a Local only review (the review itself says it ran on this computer) and the way-back switch write no record, no
    line in the run's calls and no line in the sheet."""
    with db.connect() as conn:
        before = dict(
            conn.execute(
                f"SELECT editor_json, calls_json FROM {aim_review_store.RUNS} WHERE run_id = ?",
                (RUN,),
            ).fetchone()
        )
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
        after = dict(
            conn.execute(
                f"SELECT editor_json, calls_json FROM {aim_review_store.RUNS} WHERE run_id = ?",
                (RUN,),
            ).fetchone()
        )
    assert rec["status"] == EP.SKIPPED and model.asked == [] and after == before
    assert not [s for s in _view()["steps_not_applied"] if s["step"] == E.STEP]


def test_the_way_back_switch_stops_the_pass_and_its_rule(world, monkeypatch):
    _pass()
    monkeypatch.setattr(settings, "crs_editor_pass_enabled", False)
    assert K.RULE_EDITOR_PASS not in K.rules_in_force()
    assert (3, 4) in _shape(
        _view()
    )  # an unsigned review shows the rows as drafted again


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


def test_a_group_an_engineer_decided_is_never_regrouped_or_reworded(world):
    view = _view()
    first = next(c for c in view["comments"] if c["lines"] == [1])
    with db.connect() as conn:
        D.record(
            conn,
            RUN,
            PAPER,
            first,
            "comment",
            D.ACCEPT,
            actor="eng",
            text=None,
            reason=None,
        )
        conn.commit()
    rec, model = _pass()
    assert (
        "Invented rated power" not in model.asked[0]["prompt"]
    )  # a decided row is not offered
    assert rec["refused"] == {E.UNKNOWN: 1}  # the join naming it names no offered row
    after = _view()
    kept = next(c for c in after["comments"] if c["lines"] == [1])
    assert kept["we_ask"] == first["we_ask"] and kept["decision"]["state"] == D.ACCEPT
    # a stored change naming a decided group is not applied either
    with db.connect() as conn:
        run = aim_review_store.run(conn, RUN)
        rec = {
            **run["editor"],
            "changes": [
                {
                    "kind": "join",
                    "part": "comment",
                    "from": [[1], [2]],
                    "lines": [1, 2],
                    "request": JOINED,
                }
            ],
        }
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET editor_json = ? WHERE run_id = ?",
            (json.dumps(rec), RUN),
        )
        conn.commit()
    assert (1,) in _shape(_view()) and (1, 2) not in _shape(_view())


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


def _changes() -> list[dict]:
    """The scripted editor's accepted changes on the run's rows as they are now (before any decision)."""
    with db.connect() as conn:
        rows, universe, _carries = EP.rows_for(
            aim_review_view.build(conn, aim_review_store.run(conn, RUN), None)
        )
    changes, refused = E.checked(
        scripted(E.STEP, "", E.TASK % {"rows": E.shown(rows)}), rows, universe
    )
    assert len(changes) == 3 and refused == {}
    return changes


def _store_record(at: str, changes: list[dict]) -> None:
    rec = {
        "version": 1,
        "at": at,
        "status": EP.APPLIED,
        "rows_before": 5,
        "changes": changes,
        "refused": {},
    }
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET editor_json = ? WHERE run_id = ?",
            (json.dumps(rec), RUN),
        )
        conn.commit()


def test_a_review_signed_before_the_rule_keeps_its_files_byte_for_byte(
    world, monkeypatch
):
    with monkeypatch.context() as before:
        old = tuple(r for r in K.CARD_RULES if r != K.RULE_EDITOR_PASS)
        before.setattr(K, "CARD_RULES", old)
        before.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))
        changes = _changes()
        then = _sign()
    _store_record(
        "2000-01-01T00:00:00+00:00", changes
    )  # even a record older than the sign-off: the rule was not recorded
    now = {copy: _parts(_file(copy)) for copy in ("", "crs", "contractor")}
    assert now == then


def test_a_signed_review_is_never_edited_and_a_later_record_is_not_applied(world):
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
    _store_record("2999-01-01T00:00:00+00:00", changes)
    assert {copy: _parts(_file(copy)) for copy in ("", "crs", "contractor")} == then


def test_a_library_word_or_a_phrase_the_contractor_copy_would_reword_is_refused():
    assert E.form_refusal("Please state the invented field alpha.", False, []) is None
    ours = "Please state the invented field alpha; it is not in the review library."
    assert C.for_contractor(ours) != ours  # the contractor copy would reword it ...
    assert E.form_refusal(ours, False, []) in (
        E.LIBRARY,
        E.INTERNAL_WORDS,
    )  # ... so the editor never writes it


def _decide(lines: list[int], **extra) -> None:
    """A decision recorded on a group of `lines` (any shape, even one the page does not show)."""
    view = _view()
    shown = next(c for c in view["comments"] if c["lines"] == [lines[0]])
    with db.connect() as conn:
        D.record(
            conn,
            RUN,
            PAPER,
            {**shown, "lines": lines, **extra},
            "comment",
            D.ACCEPT,
            actor="eng",
            text=None,
            reason=None,
        )
        conn.commit()


def test_a_row_sharing_a_point_with_a_group_decided_in_another_shape_is_never_offered_regrouped_or_reworded(
    world,
):
    _decide(
        [1, 99]
    )  # decided in a shape the page cannot rebuild (a point no longer sent): the page keeps the row of point 1
    before = _view()
    row = next(c for c in before["comments"] if c["lines"] == [1])
    rec, model = _pass()
    assert (
        "Invented rated power" not in model.asked[0]["prompt"]
    )  # it shares point 1 with a decided group
    assert rec["refused"] == {E.UNKNOWN: 1}
    # a stored join and rewrite naming it (a record made before the decision, say) are not applied either
    with db.connect() as conn:
        run = aim_review_store.run(conn, RUN)
        rec = {**run["editor"], "at": "2999-01-01T00:00:00+00:00", "changes": [
            {"kind": "join", "part": "comment", "from": [[1], [2]], "lines": [1, 2], "request": JOINED},
            {"kind": "rewrite", "part": "comment", "lines": [1], "request": "Please confirm the invented rated power of 250 kW per STD-X clause 4.1."},
        ]}  # fmt: skip
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET editor_json = ? WHERE run_id = ?",
            (json.dumps(rec), RUN),
        )
        conn.commit()
    after = _view()
    kept = next(c for c in after["comments"] if c["lines"] == [1])
    assert (1, 2) not in _shape(after) and kept["we_ask"] == row["we_ask"]


def test_a_row_decided_after_the_pass_keeps_the_editors_shape_and_words_it_was_decided_with(
    world,
):
    rec, _model = _pass()
    assert rec["status"] == EP.APPLIED
    joined = next(c for c in _view()["comments"] if c["lines"] == [1, 2])
    assert joined["we_ask"] == JOINED
    with (
        db.connect() as conn
    ):  # the engineer reads the edited rows later than the second the record was stored in
        rec = {
            **aim_review_store.run(conn, RUN)["editor"],
            "at": "2000-01-01T00:00:00+00:00",
        }
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET editor_json = ? WHERE run_id = ?",
            (json.dumps(rec), RUN),
        )
        D.record(
            conn,
            RUN,
            PAPER,
            joined,
            "comment",
            D.ACCEPT,
            actor="eng",
            text=None,
            reason=None,
        )
        conn.commit()
    now = next(c for c in _view()["comments"] if c["lines"] == [1, 2])
    assert now["we_ask"] == JOINED and now["decision"]["state"] == D.ACCEPT


def test_a_row_decided_while_the_editor_is_asked_is_left_as_drafted_and_counted(world):
    def deciding(step, cached, prompt):
        with (
            db.connect() as conn
        ):  # the engineer decides the drafted speed row while the editor is working
            D.record(
                conn,
                RUN,
                PAPER,
                {"lines": [6]},
                "comment",
                D.ACCEPT,
                actor="eng",
                text=None,
                reason=None,
            )
            conn.commit()
        return scripted(step, cached, prompt)

    drafted = next(c for c in _view()["comments"] if c["lines"] == [6])["we_ask"]
    rec, _model = _pass(deciding)
    assert [ch["kind"] for ch in rec["changes"]] == ["join", "split"]
    assert rec["refused"] == {EP.DECIDED: 1}
    assert (
        next(c for c in _view()["comments"] if c["lines"] == [6])["we_ask"] == drafted
    )
