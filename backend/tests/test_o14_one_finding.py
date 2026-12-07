# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""ONE COMMENT PER FINDING, every basis kept, and ONE CARD for the values the vendor left blank (builder's comment-by-comment read of a
live datasheet review, 6 Dec 2026: W27, W28; `aim_review_one_finding`). Invented papers, standards, fields, numbers and words only."""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from openpyxl import load_workbook

from app import aim_review_card as K
from app import aim_review_completeness as AC
from app import aim_review_merge as M
from app import aim_review_one_finding as OF
from app import aim_review_store, aim_review_view, db
from app.config import settings
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client

BASE = f"/api/reviews/papers/{PAPER}/general"
KNOWS = "engineering knowledge (book not held)"
FIELD = "Invented casing pressure"
VALUE = "casing rated 41 barg"


def _ln(i: int, label: str, shown: str, **over) -> dict:
    """A stored line whose quote code FOUND on the page (the stored column is text: "" = verified)."""
    return _line(i, label, shown, **{"quote_unverified": "", **over})


def _held(i: int, **over) -> dict:
    """A Question from a HELD rule book (STD-X, clause 4.i)."""
    return _ln(i, "Question", "Question", ask="concern", **over)


def _knows(i: int, label: str = "AI opinion", **over) -> dict:
    """A line from engineering knowledge (no held rule book)."""
    over = {
        "standard": "",
        "clause": "",
        "book_document_id": None,
        "source": KNOWS,
        "ask": "",
        **over,
    }
    return _ln(i, label, label, **over)  # fmt: skip


def _blank(i: int, **over) -> dict:
    """A Question on a value the vendor left blank ("TBA"): the run's own deferred flag, ask "open"."""
    base = {"field": f"Invented blank field {i}", "quote": "TBA", "page": 5, "ask": "open", "deferred": 1,
            "comment": f"The invented value {i} is left blank; please state it."}  # fmt: skip
    if i % 2:
        base |= {
            "standard": "",
            "clause": "",
            "book_document_id": None,
            "source": KNOWS,
        }
    return _ln(i, "Question", "Question", **{**base, **over})


def _make(lines, marker: str | None = None) -> None:
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(lines=lines)
    if marker:
        with db.connect() as conn:
            conn.execute(
                f"UPDATE {aim_review_store.RUNS} SET grouping_version = ? WHERE run_id = ?",
                (marker, RUN),
            )


def _view() -> dict:
    conn = db.connect()
    return aim_review_view.build(conn, aim_review_store.run(conn, RUN))


def _without_new_rules(mp) -> None:
    """The card rules as they were before this change (a review signed then records them)."""
    old = tuple(
        r for r in K.CARD_RULES if r not in (K.RULE_ONE_FINDING, K.RULE_BLANK_CARD)
    )
    mp.setattr(K, "CARD_RULES", old)
    mp.setattr(settings, "crs_ai_first_enabled", False)  # older code: no AI-first output
    mp.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))


MARKERS = [None, M.PER_ISSUE]


@pytest.fixture
def blank_per_page(monkeypatch):
    """The card rules before one row per blank field (`RULE_ONE_FIELD_PER_ROW`, CRS output audit A2): the per-page card of blanks these
    tests pin is what a review signed before that rule keeps (its sign-off recorded these rules)."""
    old = tuple(r for r in K.CARD_RULES if r != K.RULE_ONE_FIELD_PER_ROW)
    monkeypatch.setattr(K, "CARD_RULES", old)
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)  # older code: no AI-first output
    monkeypatch.setattr(K, "RECORDED_RULES", (*old, K.RULE_COMPANY_WORDS))


# ------------------------------------------------------------------------------------------------ W27: one finding, every basis


@pytest.mark.parametrize("marker", MARKERS)
@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_a_book_line_and_a_knowledge_line_on_one_field_and_value_are_one_comment_with_both_bases(
    temp_db, marker
):
    _make(
        [
            _held(1, field=FIELD, quote=VALUE, page=4),
            _knows(2, field=FIELD, quote=VALUE, page=4),
        ],
        marker,
    )
    v = _view()
    assert len(v["points"]) == 2  # every point stays a point
    assert [c["lines"] for c in v["comments"]] == [[1, 2]]
    c = v["comments"][0]
    assert (
        "STD-X clause 4.1" in c["rule_says"] and K.KNOWLEDGE in c["rule_says"]
    )  # both bases
    assert (
        "invented comment 1" in c["comment"] and "invented comment 2" in c["comment"]
    )  # both lines' own words
    # the line from engineering knowledge says so in the comment's own text, after its words
    also = c["comment"].split(OF.ALSO_BASES)[1]
    assert "invented comment 2" in also and f"[{K.KNOWLEDGE}]" in also
    assert (
        "invented comment 1" in c["we_ask"] and "invented comment 2" in c["we_ask"]
    )  # both asks
    # the strongest label leads; each point keeps its own label (a Question stays a Question, an AI opinion stays one)
    assert c["shown_label"] == "Question" and c["severity"] == K.CHECK
    assert [p["shown_label"] for p in v["points"]] == ["Question", "AI opinion"]


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_two_labels_on_one_field_say_it_once_and_the_question_leads(temp_db):
    _make(
        [
            _knows(1, field=FIELD, quote=VALUE, page=4),
            _held(
                2, field=FIELD.upper() + ":", quote=VALUE, page=4
            ),  # case and punctuation fold
        ]
    )
    v = _view()
    assert [c["lines"] for c in v["comments"]] == [[1, 2]]
    c = v["comments"][0]
    assert c["joined_lead"] == 2 and c["comment"].startswith("invented comment 2")
    assert (
        c["severity"] == K.CHECK and c["basis"] == K.BASIS_QUESTION
    )  # the strongest class of the two, never weaker


@pytest.mark.parametrize("marker", MARKERS)
def test_the_same_field_with_different_values_stays_two_comments(temp_db, marker):
    _make(
        [
            _held(1, field=FIELD, quote=VALUE, page=4),
            _knows(2, field=FIELD, quote="casing rated 45 barg", page=4),
        ],
        marker,
    )
    assert [c["lines"] for c in _view()["comments"]] == [[1], [2]]


def test_a_sign_in_the_field_name_keeps_two_comments_on_the_page(temp_db):
    """Through the view: "(+)" and "(-)" are two fields, never one finding."""
    _make([_held(1, field="Invented head tolerance (+)", quote="tolerance 3 %", page=4),
           _knows(2, field="Invented head tolerance (-)", quote="tolerance 3 %", page=4)])  # fmt: skip
    assert [c["lines"] for c in _view()["comments"]] == [[1], [2]]


def test_different_fields_with_the_same_value_stay_two_comments(temp_db):
    _make([_held(1, field="Invented suction flange", quote="flange class 300 RF", page=4),
           _knows(2, field="Invented discharge flange", quote="flange class 300 RF", page=4)])  # fmt: skip
    assert [c["lines"] for c in _view()["comments"]] == [[1], [2]]


def test_a_code_compared_fail_never_joins_and_keeps_its_class(temp_db):
    fail = _ln(1, "Not met", aim_review_store.FAIL_BY_CODE, field=FIELD, quote=VALUE, page=4,
                 code_compare_json=json.dumps({"result": "fail", "read_from": "verified quotes", "why": "41 barg <= 40 barg: false"}))  # fmt: skip
    _make([fail, _knows(2, field=FIELD, quote=VALUE, page=4)])
    v = _view()
    assert [c["lines"] for c in v["comments"]] == [[1], [2]]
    assert (
        v["comments"][0]["severity"] == K.MUST_FIX
        and v["comments"][0]["shown_label"] == aim_review_store.FAIL_BY_CODE
    )


def test_an_ai_not_met_never_joins_a_question(temp_db):
    _make(
        [
            _ln(1, "Not met", "AI opinion: not met", field=FIELD, quote=VALUE, page=4),
            _held(2, field=FIELD, quote=VALUE, page=4),
        ]
    )
    assert [c["lines"] for c in _view()["comments"]] == [[1], [2]]


# ------------------------------------------------------------------------------------------------ W28: one card for the blanks


@pytest.mark.usefixtures("blank_per_page")
@pytest.mark.parametrize("marker", MARKERS)
def test_thirteen_vendor_blank_questions_are_one_card_listing_every_field_with_its_page(
    temp_db, marker
):
    _make([_blank(i) for i in range(1, 14)], marker)
    v = _view()
    assert len(v["points"]) == 13  # every point stays a point
    assert len(v["comments"]) == 1
    c = v["comments"][0]
    assert c["lines"] == list(range(1, 14))
    assert (
        c["severity"] == K.MISSING and c["basis"] == K.BASIS_QUESTION
    )  # a Question stays a Question
    assert c["title"] == OF.BLANK_TITLE
    assert {p["shown_label"] for p in v["points"]} == {"Question"}
    chips = {a["field"]: a["pages"] for a in c["applies_to"]}
    assert chips == {f"Invented blank field {i}": [5] for i in range(1, 14)}
    for i in range(
        1, 14
    ):  # the ask names each field with its page; the comment keeps each line's own words
        assert f"Invented blank field {i} (page 5)" in c["we_ask"]
        assert f"The invented value {i} is left blank" in c["comment"]
    assert "13 values" in c["comment"]
    assert v["counts"]["comments"] == 1 and v["counts"]["by_severity"][K.MISSING] == 1


@pytest.mark.usefixtures("blank_per_page")
def test_the_blank_card_keeps_completeness_all_points_13_rows_and_the_check_passes(
    temp_db,
):
    _make([_blank(i) for i in range(1, 14)])
    conn = db.connect()
    run = aim_review_store.run(conn, RUN)
    v = aim_review_view.build(conn, run)
    data, rep = AC.checked(conn, run, v)
    assert rep["ok"], rep["sentence"]
    assert rep["page"] == rep["database"] == rep["file_rows"] == 13
    assert rep["comments"] == rep["comment_rows"] == 1
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames  # the file as built


@pytest.mark.usefixtures("blank_per_page")
def test_a_blank_question_with_a_concern_or_a_compared_value_is_not_on_the_card(
    temp_db,
):
    lines = [_blank(i) for i in range(1, 4)] + [
        _blank(4, ask="concern"),
        _blank(5, deferred=0, ask=""),
    ]
    _make(lines)
    assert [c["lines"] for c in _view()["comments"]] == [[1, 2, 3], [4], [5]]


def test_one_blank_question_stays_its_own_comment(temp_db):
    _make([_blank(1), _held(2, field=FIELD, quote=VALUE, page=4)])
    v = _view()
    assert [c["lines"] for c in v["comments"]] == [[1], [2]]
    assert v["comments"][0]["title"] != OF.BLANK_TITLE


# ------------------------------------------------------------------------------------------------ decisions and signed reviews


@pytest.mark.usefixtures("blank_per_page")
@pytest.mark.parametrize("marker", MARKERS)
def test_a_decided_card_keeps_its_words_and_its_decision(temp_db, marker):
    """Rebuilt after the decision (and, in a marked run, cut by its asks), each group is made again with the words it was decided with."""
    lines = [_blank(i) for i in range(1, 6)] + [
        _held(6, field=FIELD, quote=VALUE, page=4),
        _knows(7, field=FIELD, quote=VALUE, page=4),
    ]
    _make(lines, marker)
    c = client(PAPER, BOOK)
    before = {x["n"]: x for x in _view()["comments"]}
    assert sorted(len(x["lines"]) for x in before.values()) == [2, 5]
    for n in before:
        r = c.post(
            f"{BASE}/decision", json={"run_id": RUN, "comment": n, "state": "accept"}
        )
        assert r.status_code == 200, r.text
    after = {x["n"]: x for x in _view()["comments"]}
    assert after.keys() == before.keys()
    for n, x in after.items():
        assert x["decision"]["state"] == "accept"
        assert (x["comment"], x["we_ask"], x["lines"]) == (
            before[n]["comment"],
            before[n]["we_ask"],
            before[n]["lines"],
        )


def _cells(data: bytes) -> list[str]:
    return [
        str(x)
        for ws in load_workbook(io.BytesIO(data))
        for row in ws.iter_rows(values_only=True)
        for x in row
        if x
    ]


@pytest.mark.usefixtures("blank_per_page")
@pytest.mark.parametrize("marker", MARKERS)
def test_an_edit_that_leaves_out_listed_fields_is_labelled_on_the_page_and_in_the_team_file(
    temp_db, marker
):
    """A label, never a block: the edit is saved, the card says how many listed fields its text does not name."""
    _make([_blank(i) for i in range(1, 14)], marker)
    c = client(PAPER, BOOK)
    card = _view()["comments"][0]
    assert card["edit_note"] == OF.EDITED_NOTE and "warning" not in (
        card["decision"] or {}
    )
    r = c.post(
        f"{BASE}/decision",
        json={
            "run_id": RUN,
            "comment": card["n"],
            "state": "edit",
            "text": "Please state field 1.",
        },
    )
    assert r.status_code == 200, r.text
    label = OF.EDIT_GAP.format(n=13, m=13)
    assert r.json()["decision"]["warning"] == label  # in the answer to the save itself
    d = _view()["comments"][0]["decision"]
    assert d["state"] == "edit" and d["warning"] == label and label in d["sentence"]
    team = c.get(f"{BASE}/sheet?run_id={RUN}")
    assert team.status_code == 200, team.text
    assert any(label in x for x in _cells(team.content))
    r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text  # a label never blocks the sign-off
    copy = c.get(f"{BASE}/sheet?run_id={RUN}&copy=contractor")
    assert copy.status_code == 200, copy.text
    assert not any(
        label in x for x in _cells(copy.content)
    )  # the contractor copy carries the edited text as written


def test_an_edit_that_names_every_listed_field_carries_no_label(temp_db):
    _make([_blank(i) for i in range(1, 4)])
    c = client(PAPER, BOOK)
    card = _view()["comments"][0]
    text = (
        "Please state "
        + "; ".join(f"INVENTED BLANK FIELD {i}" for i in range(1, 4))
        + "."
    )
    r = c.post(
        f"{BASE}/decision",
        json={"run_id": RUN, "comment": card["n"], "state": "edit", "text": text},
    )
    assert r.status_code == 200, r.text
    assert "warning" not in _view()["comments"][0]["decision"]


@pytest.mark.usefixtures("blank_per_page")
def test_the_edit_label_counts_whole_field_names_field_10_is_not_field_1(temp_db):
    """12 fields; the edit names field 10 and field 3: 10 of the 12 are not named ("field 10" never names "field 1")."""
    _make([_blank(i) for i in range(1, 13)])
    c = client(PAPER, BOOK)
    card = _view()["comments"][0]
    text = "Please state invented blank field 10 and Invented Blank Field 3."
    r = c.post(
        f"{BASE}/decision",
        json={"run_id": RUN, "comment": card["n"], "state": "edit", "text": text},
    )
    assert r.status_code == 200, r.text
    label = OF.EDIT_GAP.format(n=10, m=12)
    assert r.json()["decision"]["warning"] == label
    assert _view()["comments"][0]["decision"]["warning"] == label


def test_the_decision_answer_of_an_accept_or_a_full_edit_carries_no_label(temp_db):
    _make([_blank(i) for i in range(1, 4)])
    c = client(PAPER, BOOK)
    card = _view()["comments"][0]
    r = c.post(
        f"{BASE}/decision",
        json={"run_id": RUN, "comment": card["n"], "state": "accept"},
    )
    assert r.status_code == 200, r.text
    assert "warning" not in r.json()["decision"]


def _files(c) -> tuple[bytes, bytes]:
    team = c.get(f"{BASE}/sheet?run_id={RUN}")
    copy = c.get(f"{BASE}/sheet?run_id={RUN}&copy=contractor")
    assert team.status_code == 200 and copy.status_code == 200, (team.text, copy.text)
    return _without_download_time(team.content), copy.content


def _without_download_time(data: bytes) -> dict:
    """The team file, every part byte for byte except `docProps/core.xml` (it carries the download time to the second)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}


#: Two lines on one field and value from different books, the pair the older passes already joined (6, 7: worded anew by these
#: rules), and three blanks.
IMPELLER = {
    "field": "Invented impeller diameter",
    "quote": "impeller trimmed to 250 mm",
    "page": 5,
}
SIGNED = [_held(1, field=FIELD, quote=VALUE, page=4), _knows(2, field=FIELD, quote=VALUE, page=4), _blank(3), _blank(4), _blank(5),
          _held(6, **IMPELLER), _held(7, **IMPELLER, standard="STD-Y")]  # fmt: skip


@pytest.mark.parametrize("marker", MARKERS)
def test_a_review_signed_before_these_rules_keeps_its_comments_and_both_files_byte_for_byte(
    temp_db, monkeypatch, marker
):
    _make(SIGNED, marker)
    c = client(PAPER, BOOK)
    with (
        monkeypatch.context() as before_rule
    ):  # signed, and downloaded, while these rules did not exist
        _without_new_rules(before_rule)
        assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
        r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
        assert r.status_code == 200, r.text
        before = _files(c)
        seen = [_said(x) for x in _view()["comments"]]
    assert [x[0] for x in seen] == [
        [1],
        [2],
        [3],
        [4],
        [5],
        [6, 7],
    ]  # the older grouping
    after = _view()
    assert K.RULE_ONE_FINDING not in after["signoff"]["signed"]["counts"]["card_rules"]
    assert [
        _said(x) for x in after["comments"]
    ] == seen  # every comment's lines, words, ask and title as signed
    assert (
        _files(c) == before
    )  # today's code: the team file and the contractor copy, byte for byte


def _said(c: dict) -> tuple:
    return c["lines"], c["comment"], c["we_ask"], c["title"], c["severity"]


@pytest.mark.usefixtures("blank_per_page")
def test_a_review_signed_under_these_rules_gives_the_same_bytes_at_every_download(
    temp_db,
):
    _make(SIGNED, M.PER_ISSUE)
    c = client(PAPER, BOOK)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    first = _files(c)
    assert [x["lines"] for x in _view()["comments"]] == [[1, 2], [3, 4, 5], [6, 7]]
    assert _files(c) == first


# ------------------------------------------------------------------------------------------------ the pure pass


def _p(n: int, **over) -> dict:
    base = {"n": n, "field": FIELD, "page": 4, "label": "Question", "shown_label": "Question", "comment": f"c{n}", "quote": VALUE,
            "quote_unverified": False, "standard": "STD-X", "clause": f"4.{n}", "source": "held standard", "code_note": "",
            "compare_kind": "", "compared": "", "compare_result": "", "ask": "concern", "deferred": False, "item_id": f"I{n}"}  # fmt: skip
    return {**base, **over}


def _c(p: dict) -> dict:
    return {**p, "lines": [p["n"]], "pages": [p["page"]]}


def test_nothing_changes_without_the_rules():
    points = [_p(1), _p(2, label="AI opinion", shown_label="AI opinion", source=KNOWS)]
    comments = [_c(p) for p in points]
    assert OF.apply(comments, {p["n"]: p for p in points}, ()) == comments


def test_a_newer_decided_group_wins_over_an_older_one_that_shares_its_lines():
    """Decided [5, 6] (newer) and [5, 6, 7] (older), comments {5, 6} and {7}: the older group never takes 7 back (as
    `aim_review_signed_groups._groups`: the latest first, a group sharing a line with one already kept is passed over)."""
    points = [
        _p(5),
        _p(6, label="AI opinion", shown_label="AI opinion", source=KNOWS),
        _p(7),
    ]
    by_n = {p["n"]: p for p in points}
    comments = [{**_c(points[0]), "lines": [5, 6]}, _c(points[2])]
    out = OF.apply(
        comments,
        by_n,
        (K.RULE_ONE_FINDING, K.RULE_BLANK_CARD),
        decided=[[5, 6], [5, 6, 7]],
    )
    assert [c["lines"] for c in out] == [[5, 6], [7]]


def test_a_decided_comment_never_joins_another():
    points = [_p(1), _p(2, label="AI opinion", shown_label="AI opinion", source=KNOWS)]
    by_n = {p["n"]: p for p in points}
    rules = (K.RULE_ONE_FINDING, K.RULE_BLANK_CARD)
    assert [c["lines"] for c in OF.apply([_c(p) for p in points], by_n, rules)] == [
        [1, 2]
    ]
    assert [
        c["lines"]
        for c in OF.apply([_c(p) for p in points], by_n, rules, decided=[[1]])
    ] == [[1], [2]]


def test_the_editor_s_different_points_never_join():
    points = [
        _p(1, same_point_as=1),
        _p(
            2,
            label="AI opinion",
            shown_label="AI opinion",
            source=KNOWS,
            same_point_as=2,
        ),
    ]
    by_n = {p["n"]: p for p in points}
    out = OF.apply([_c(p) for p in points], by_n, (K.RULE_ONE_FINDING,))
    assert [c["lines"] for c in out] == [[1], [2]]


def _joined(a: dict, b: dict) -> bool:
    points = [
        _p(1, **a),
        _p(2, label="AI opinion", shown_label="AI opinion", source=KNOWS, **b),
    ]
    out = OF.apply(
        [_c(p) for p in points], {p["n"]: p for p in points}, (K.RULE_ONE_FINDING,)
    )
    return [c["lines"] for c in out] == [[1, 2]]


@pytest.mark.parametrize(
    ("first", "second", "value", "pages"),
    [
        ("Invented design temperature", "Invented minimum design temperature", "see note 4", (3, 6)),
        ("Invented design temperature", "Invented minimum design temperature", "see note 4", (3, 3)),
        ("Invented rated flow", "Invented minimum rated flow", "TBA", (4, 4)),
        ("Invented rated flow", "Invented minimum continuous rated flow", "TBA", (4, 4)),
        ("Invented rated power", "Invented driver rated power", "250 kW", (4, 4)),
        ("Invented rated power", "Invented pump rated power", "250 kW", (4, 4)),
        ("Invented flange rating", "Invented suction flange rating", "Class 300", (4, 4)),
        ("Invented flange rating", "Invented discharge flange rating", "Class 300", (4, 4)),
        ("Invented max allowable working pressure", "Invented max allowable working pressure at 38 C", "Later", (4, 4)),
        ("Invented suction pressure", "Invented discharge pressure", "2.5 barg", (4, 4)),
        ("Invented design temperature", "Invented design temperature", "see note 4", (3, 6)),  # a generic cell on two pages
        ("Invented design temperature", "Invented design temperature", "TBA", (3, None)),
        ("Invented design pressure (P-101A)", "Invented design pressure (P-101B)", "41 barg max", (4, 4)),  # two items
        ("Invented design pressure", "Invented design pressure (sheet 2)", "41 barg max", (4, 4)),
        # nothing is set aside, not even a unit: a missed join is weak, a false join wrong
        ("Invented pressure (barg)", "Invented pressure (bara)", "41 max", (4, 4)),
        ("Invented flow [m3/h]", "Invented flow [kg/h]", "120 max", (4, 4)),
        ("Invented temperature (C)", "Invented temperature (F)", "90 max", (4, 4)),
        ("Invented capacity (%)", "Invented capacity (m3/h)", "110 max", (4, 4)),
        ("Invented capacity (%)", "Invented capacity", "110 max", (4, 4)),
        ("Invented design pressure barg", "Invented design pressure psig", "41 max", (4, 4)),
        ("Invented pump type A", "Invented pump type", "TBA", (4, 4)),
        ("Invented speed (rpm)", "Invented speed", "2980 rpm", (4, 4)),
        ("Invented design pressure", "Invented design pressure (barg)", "41 barg max", (4, 4)),
        ("Invented design pressure", "Invented design pressure barg", "41 barg max", (4, 4)),
        ("Invented rated flow", "Invented rated flow [m3/h]", "120 m3/h max", (4, 4)),
        # signs, comparison marks, non-English letters and punctuation inside a name are kept
        ("Invented head tolerance (+)", "Invented head tolerance (-)", "3 %", (4, 4)),
        ("Invented nozzle load +Fx", "Invented nozzle load -Fx", "1200 N", (4, 4)),
        ("Invented flow > 100", "Invented flow < 100", "TBA", (4, 4)),
        ("Invented load ≤ limit", "Invented load ≥ limit", "TBA", (4, 4)),
        ("Invented ΔP", "Invented P", "1.5 bar", (4, 4)),
        ("Invented roughness (μm)", "Invented roughness (m)", "TBA", (4, 4)),
        ("Invented flow m³/h", "Invented flow m²/h", "TBA", (4, 4)),
        ("Invented Ø impeller", "Invented impeller", "250 mm", (4, 4)),
        ("Invented ratio 2.5", "Invented ratio 2-5", "TBA", (4, 4)),
        ("Invented size 1/2", "Invented size 1-2", "TBA", (4, 4)),
        ("Invented item 1.2", "Invented item 1-2", "TBA", (4, 4)),
        ("Invented class 150", "Invented class-150", "TBA", (4, 4)),  # accepted: a missed join is weak
        ("Invented max. temp", "Invented max temp", "TBA", (4, 4)),
    ],
)  # fmt: skip
def test_a_qualifier_another_field_or_a_generic_cell_on_two_pages_never_joins(
    first, second, value, pages
):
    assert not _joined(
        {"field": first, "quote": value, "page": pages[0]},
        {"field": second, "quote": value, "page": pages[1]},
    )


@pytest.mark.parametrize(
    ("first", "second", "value", "pages"),
    [
        ("Invented design pressure", "INVENTED DESIGN PRESSURE:", "41 barg", (4, 9)),  # a value with a number, two pages
        ("Invented design temperature", "Invented design temperature", "see note 4", (3, 3)),  # a generic cell, one page
        ("Invented rated flow [m3/h]", "invented  rated flow [M3/H]", "120 m3/h max", (4, 4)),  # case and spaces only
        ("Invented seal type", "INVENTED SEAL TYPE:", "TBA", (4, 4)),  # one trailing colon
        ("Invented seal type.", "  invented   seal type ", "TBA", (4, 4)),  # one trailing full stop, spaces
    ],
)  # fmt: skip
def test_one_field_name_with_one_value_joins(first, second, value, pages):
    assert _joined(
        {"field": first, "quote": value, "page": pages[0]},
        {"field": second, "quote": value, "page": pages[1]},
    )


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("+3 %", "-3 %"),
        ("> 100 m", "< 100 m"),
        ("2.5 bar", "2-5 bar"),
        ("5 MW", "5 mW"),
        ("1 MPa", "1 mPa"),
    ],
)
def test_one_field_with_another_sign_or_mark_in_its_value_never_joins(a, b):
    assert not _joined({"quote": a}, {"quote": b})


@pytest.mark.parametrize(
    ("a", "b"), [("5 MW", "5  MW"), ("5 MW", "5 MW."), ("1 MPa", " 1 MPa:")]
)
def test_one_value_with_only_its_spaces_or_one_trailing_mark_apart_joins(a, b):
    """The value keeps its case; only runs of spaces and one trailing ":" or "." are folded."""
    assert _joined({"quote": a}, {"quote": b})


@pytest.mark.parametrize(("a", "b"), [(None, 7), (7, None), (7, 8)])
def test_lines_join_only_with_the_editor_s_same_mark_no_mark_included(a, b):
    assert not _joined({"same_point_as": a}, {"same_point_as": b})
    assert _joined({"same_point_as": 7}, {"same_point_as": 7})


def _on_pages(n: int) -> list[dict]:
    """n blanks on pages 2, 3 and 4 in turn."""
    return [_blank(i, page=2 + i % 3) for i in range(1, n + 1)]


@pytest.mark.usefixtures("blank_per_page")
@pytest.mark.parametrize("count", [6, 18])  # two a page, and many
def test_blank_cards_are_one_per_page_whatever_the_count_and_completeness_holds(
    temp_db, count
):
    _make(_on_pages(count))
    conn = db.connect()
    run = aim_review_store.run(conn, RUN)
    v = aim_review_view.build(conn, run)
    cards = v["comments"]
    assert sorted(
        sorted({p for a in c["applies_to"] for p in a["pages"]}) for c in cards
    ) == [[2], [3], [4]]
    assert sorted(n for c in cards for n in c["lines"]) == list(range(1, count + 1))
    assert all(
        c["title"] == OF.BLANK_TITLE and OF.EDITED_NOTE in c["comment"] for c in cards
    )
    rep = AC.checked(conn, run, v)[1]
    assert rep["ok"], rep["sentence"]
    assert (
        rep["page"] == rep["database"] == rep["file_rows"] == count
        and rep["comment_rows"] == 3
    )


@pytest.mark.usefixtures("blank_per_page")
@pytest.mark.parametrize("marker", MARKERS)
def test_deciding_one_page_s_card_never_reshapes_the_other_pages_cards(temp_db, marker):
    """20 blanks on pages 2 to 4: accept the page-4 card; the page-2 and page-3 cards keep their lines and comment numbers, and a
    decision on each still finds its card (no 404)."""
    _make(_on_pages(20), marker)
    c = client(PAPER, BOOK)

    def by_page() -> dict:
        got = {}
        for x in _view()["comments"]:
            pages = {p for a in x["applies_to"] for p in a["pages"]}
            assert len(pages) == 1, pages
            got[pages.pop()] = (x["n"], x["lines"])
        return got

    before = by_page()
    assert sorted(before) == [2, 3, 4]
    r = c.post(f"{BASE}/decision", json={"run_id": RUN, "comment": before[4][0], "state": "accept"})  # fmt: skip
    assert r.status_code == 200, r.text
    assert by_page() == before  # every card as it was: lines and comment numbers
    for page in (2, 3):
        r = c.post(f"{BASE}/decision", json={"run_id": RUN, "comment": before[page][0], "state": "accept"})  # fmt: skip
        assert r.status_code == 200, r.text
    assert by_page() == before
    assert {x["decision"]["state"] for x in _view()["comments"]} == {"accept"}


# ------------------------------------------------------------------------------------------------ the second reviewer's cut stands


def _part(p: dict, index: int, of: int) -> dict:
    return {**_c(p), "issue_group": {"n": 1, "index": index, "of": of}}


def test_the_parts_of_a_cut_group_never_join_as_one_finding():
    """One issue the second reviewer's cut set apart (one decision per distinct ask) stays apart, whatever its field and value."""
    points = [_p(1), _p(2, label="AI opinion", shown_label="AI opinion")]
    by_n = {p["n"]: p for p in points}
    out = OF.apply(
        [_part(points[0], 1, 2), _part(points[1], 2, 2)],
        by_n,
        (K.RULE_ONE_FINDING, K.RULE_BLANK_CARD),
    )
    assert [(c["lines"], c["issue_group"]) for c in out] == [
        ([1], {"n": 1, "index": 1, "of": 2}),
        ([2], {"n": 1, "index": 2, "of": 2}),
    ]


def test_blank_parts_join_the_card_and_the_part_left_is_counted_again():
    blank = {"ask": "open", "deferred": True, "quote": "TBA"}
    points = [_p(1, **blank, field="Invented blank field 1"), _p(2, **blank, field="Invented blank field 2"),
              _p(3, field="Invented other field"), _p(4, **blank, field="Invented blank field 4")]  # fmt: skip
    by_n = {p["n"]: p for p in points}
    cut = [
        _part(points[0], 1, 3),
        _part(points[1], 2, 3),
        _part(points[2], 3, 3),
        _c(points[3]),
    ]
    out = OF.apply(cut, by_n, (K.RULE_ONE_FINDING, K.RULE_BLANK_CARD))
    assert [c["lines"] for c in out] == [[1, 2, 4], [3]]
    assert (
        out[0][OF.MARK] == OF.BLANKS and "issue_group" not in out[1]
    )  # a part left alone is a plain comment


@pytest.mark.usefixtures("blank_per_page")
@pytest.mark.parametrize("marker", MARKERS)
def test_completeness_holds_with_one_finding_and_one_card_together(temp_db, marker):
    _make([_held(1, field=FIELD, quote=VALUE, page=4), _knows(2, field=FIELD, quote=VALUE, page=4)]
          + [_blank(i) for i in range(3, 8)], marker)  # fmt: skip
    conn = db.connect()
    run = aim_review_store.run(conn, RUN)
    v = aim_review_view.build(conn, run)
    assert [c["lines"] for c in v["comments"]] == [[1, 2], [3, 4, 5, 6, 7]]
    rep = AC.checked(conn, run, v)[1]
    assert rep["ok"], rep["sentence"]
    assert (
        rep["page"] == rep["database"] == rep["file_rows"] == 7
        and rep["comment_rows"] == 2
    )


def _edit_card(fields, text):
    from app.aim_review_decisions import EDIT

    c = {
        OF.MARK: OF.BLANKS,
        "applies_to": [{"field": f} for f in fields],
        "decision": {"state": EDIT, "text": text},
    }
    OF.edit_marks([c])
    return c["decision"].get("warning")


def test_a_short_name_inside_a_longer_listed_name_is_not_named_by_it():
    fields = ["Design pressure", "Minimum design pressure"]
    assert _edit_card(fields, "State the minimum design pressure.") == OF.EDIT_GAP.format(n=1, m=2)


def test_both_names_named_carries_no_label_even_when_one_is_inside_the_other():
    fields = ["Design pressure", "Minimum design pressure"]
    text = "State the minimum design pressure and the design pressure."
    assert _edit_card(fields, text) is None


def test_a_field_listed_twice_in_other_case_or_with_a_colon_counts_once():
    fields = ["Seal type", "SEAL TYPE:", "Field 1"]
    assert _edit_card(fields, "Field 1 only") == OF.EDIT_GAP.format(n=1, m=2)


def test_an_empty_field_name_is_dropped_from_the_count():
    fields = ["Field 1", "", "  :", None]
    assert _edit_card(fields, "Field 1") is None
    assert _edit_card(["Field 1", "", "Field 2"], "Field 1") == OF.EDIT_GAP.format(n=1, m=2)


def test_field_10_does_not_name_field_1():
    assert _edit_card(["Field 1", "Field 10"], "Field 10 please") == OF.EDIT_GAP.format(n=1, m=2)


def test_field_10_in_the_text_alone_does_not_name_a_listed_field_1():
    assert _edit_card(["Field 1"], "Field 10 please") == OF.EDIT_GAP.format(n=1, m=1)


def test_names_of_one_length_that_overlap_in_the_text_all_count_whatever_the_order():
    # review of #2164: a length-only sort followed set order, so this count changed with the hash seed (a restart)
    fields = ["Inlet size", "Size class", "Class type"]
    for order in (fields, fields[::-1], [fields[1], fields[2], fields[0]]):
        assert _edit_card(order, "Give the inlet size class type.") is None


def test_a_short_name_also_written_on_its_own_counts_beside_the_longer_one():
    fields = ["Design pressure", "Minimum design pressure"]
    assert _edit_card(fields, "Minimum design pressure, and design pressure itself.") is None


# ------------------------------------------------------------------------------------------------ the same properties, today's rules


def _shared_fields(n: int) -> list[dict]:
    """n blanks on pages 2, 3 and 4 in turn; blank i and i + 6 name the same field on the same page (one row of two lines)."""
    return [_blank(i, page=2 + i % 3, field=f"Invented blank field {i % 6}") for i in range(1, n + 1)]


@pytest.mark.parametrize("marker", MARKERS)
@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_under_today_s_rules_deciding_one_blank_row_never_reshapes_another(temp_db, marker):
    """One blank value, one row (`RULE_ONE_FIELD_PER_ROW`): 18 blanks on 6 fields give 6 rows of 3 lines; deciding one row leaves
    every other row's lines and comment number as they were, and a decision on each still finds its row."""
    _make(_shared_fields(18), marker)
    c = client(PAPER, BOOK)

    def rows() -> list[tuple[int, list[int]]]:
        return sorted((x["n"], x["lines"]) for x in _view()["comments"])

    before = rows()
    assert sorted(len(lines) for _n, lines in before) == [3] * 6
    for n, _lines in before:
        r = c.post(f"{BASE}/decision", json={"run_id": RUN, "comment": n, "state": "accept"})
        assert r.status_code == 200, r.text
        assert rows() == before
    assert {x["decision"]["state"] for x in _view()["comments"]} == {"accept"}


def test_a_review_signed_under_today_s_rules_gives_the_same_bytes_at_every_download(temp_db):
    _make([*_shared_fields(8), *SIGNED[:2], *SIGNED[5:]], M.PER_ISSUE)
    c = client(PAPER, BOOK)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    lines, first = [x["lines"] for x in _view()["comments"]], _files(c)
    assert _files(c) == first and [x["lines"] for x in _view()["comments"]] == lines
