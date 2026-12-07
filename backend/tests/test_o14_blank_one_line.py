# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""ONE BLANK OF THE PAPER, ONE ROW (`aim_review_card.RULE_ONE_BLANK_LINE`, `aim_review_one_finding.one_line`): values left blank that rest
on the SAME code-verified quoted line of one page are one row even when the AI named the field two ways, but only when that line holds
ONE label and ONE blank. A missed join is a weak row, a false join a wrong one. Invented papers, fields, numbers and words only."""

from __future__ import annotations

import io
import zipfile

import pytest

from app import aim_review_card as K
from app import aim_review_one_finding as OF
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client

BASE = f"/api/reviews/papers/{PAPER}/general"
RULES = tuple(K.CARD_RULES)
#: The rules a review signed before this one recorded.
OLD_RULES = tuple(r for r in K.CARD_RULES if r != K.RULE_ONE_BLANK_LINE)
LINE = "INVENTED SOLIDS CONTENT (ppm)        ______________"


def _bl(n: int, field: str, quote: str = LINE, page: int = 2, **over) -> dict:
    """An invented point: a value the vendor left blank (ask "open", the run's deferred flag), its quote verified."""
    base = {"n": n, "field": field, "page": page, "label": "Question", "shown_label": "Question", "ask": "open", "deferred": True,
            "comment": f"Invented ask {n}.", "quote": quote, "code_note": "", "compare_kind": "", "compared": "", "compare_result": "",
            "source": "held standard", "standard": "STD-X", "clause": f"{n}.1", "same_point_as": None, "quote_unverified": ""}  # fmt: skip
    return {**base, **over}


def _rows(pts: list[dict], rules=RULES, **kw) -> list[list[int]]:
    by_n = {p["n"]: p for p in pts}
    out = OF.apply(
        [{**p, "lines": [p["n"]], "pages": [p["page"]]} for p in pts], by_n, rules, **kw
    )
    lines = sorted(n for c in out for n in c["lines"])
    assert lines == sorted(by_n)  # lossless: every line in exactly one row
    return sorted(c["lines"] for c in out)


@pytest.mark.parametrize(
    "quote",
    [
        LINE,
        "INVENTED FLOW : LOW ______*______ m3/h",
        "INVENTED RATED POWER _______*_______  kW",
        "INVENTED SPACER LENGTH ____ mm",
        "INVENTED BALANCE TO STD 1234 Q2.5  _____",
        "INVENTED GAS CONTENT (ppm) : (1.2.3.4) _____",
    ],
)
def test_one_label_and_one_blank_is_a_one_value_line(quote):
    assert OF.one_value_line(quote)


@pytest.mark.parametrize(
    "quote",
    [
        "INVENTED RATING ____ bar g @ ____ C",  # two blanks
        "INVENTED RATING ____ bar g @ 40 C",  # a stated value after the blank
        "INVENTED FLOW A / FLOW B ______ m3/h",  # a "/" list
        "INVENTED OIL/GAS ____",  # a "/" outside a unit
        "INVENTED HEAD, FLOW ____",  # a comma list
        "INVENTED HEAD and FLOW ____",
        "INVENTED HEAD or FLOW ____",
        "INVENTED HEAD; FLOW ____",
        "INVENTED HEAD & FLOW ____",
        "INVENTED HEAD + FLOW ____",
        "| INVENTED HEAD | FLOW ____",
        "INVENTED CAPACITY 940 kg/h ____",  # a stated measurement before the blank
        "INVENTED SIZE 12 20 ____",  # two standalone numbers
        "INVENTED LABEL ........ ____",  # a dotted run beside the drawn blank
        "INVENTED LABEL ____ [Note 3]",
        "INVENTED REGION ___*___ to ___*___ m3/h",
        "_________",  # only the blank: no label
        "____ m3/h",
        "MIN ____ m3/h",  # a unit word is no label
        "INVENTED LABEL",  # no drawn blank: no positive evidence
        "The vendor shall state ____ for each invented pump.",
        "",
        None,
    ],
)
def test_any_other_line_is_refused(quote):
    assert not OF.one_value_line(quote)


def test_two_field_names_on_one_blank_line_are_one_row_with_every_basis():
    """The AI named one blank two ways: one row, one missing value, the held rule book's line leads, every line's own words kept."""
    pts = [
        _bl(1, "Invented solids content", source="engineering knowledge (book not held)", standard="", clause=""),
        _bl(2, "INVENTED SOLIDS CONTENT (ppm)"),
        _bl(3, "Invented other value", quote="INVENTED OTHER VALUE ______"),
    ]  # fmt: skip
    by_n = {p["n"]: p for p in pts}
    out = OF.apply(
        [{**p, "lines": [p["n"]], "pages": [p["page"]]} for p in pts], by_n, RULES
    )
    assert sorted(c["lines"] for c in out) == [[1, 2], [3]]
    row = next(c for c in out if c["lines"] == [1, 2])
    assert row[OF.MARK] == OF.MISSING_MARK and row["joined_lead"] == 2
    assert (
        row["comment"].startswith("Invented ask 2.")
        and OF.ALSO_MISSING in row["comment"]
        and "Invented ask 1." in row["comment"]
    )


def test_the_same_line_with_a_differently_spaced_quote_is_the_same_line_but_case_is_kept():
    pts = [
        _bl(1, "Invented solids content"),
        _bl(2, "Invented solids (ppm)", quote=" ".join(LINE.split()) + ":"),
    ]
    assert _rows(pts) == [[1, 2]]
    assert _rows(
        [
            _bl(1, "Invented solids content"),
            _bl(2, "Invented solids (ppm)", quote=LINE.lower()),
        ]
    ) == [[1], [2]]


def test_a_two_blank_line_never_joins():
    q = "INVENTED RATING ____ bar g @ ____ C"
    assert _rows(
        [
            _bl(1, "Invented rating", quote=q),
            _bl(2, "Invented rating temperature", quote=q),
        ]
    ) == [[1], [2]]


def test_a_slash_list_line_never_joins():
    q = "INVENTED SPEED / INVENTED POWER ____"
    assert _rows(
        [_bl(1, "Invented speed", quote=q), _bl(2, "Invented power", quote=q)]
    ) == [[1], [2]]


def test_different_pages_never_join():
    two = [
        _bl(1, "Invented solids content", page=2),
        _bl(2, "Invented solids (ppm)", page=3),
    ]
    assert _rows(two) == [[1], [2]]
    assert not OF.one_line(two) and OF.one_line([two[0], {**two[1], "page": 2}])
    assert not OF.one_line(
        [{**p, "page": None} for p in two]
    )  # no page: no place on the paper
    # one editor group over the two pages is never worded as ONE missing value
    by_n = {p["n"]: p for p in two}
    group = {**two[0], "lines": [1, 2], "pages": [2, 3]}
    out = OF.apply([group], by_n, RULES)
    assert [c["lines"] for c in out] == [[1, 2]] and out[0].get(
        OF.MARK
    ) != OF.MISSING_MARK


@pytest.mark.parametrize(
    "name",
    [
        "Invented solids, flow and head",
        "Invented coupling / spacer length",
        "Invented solids; flow",
        "Invented solids & flow",
    ],
)
def test_an_item_naming_several_values_is_never_another_name_of_the_blank(name):
    """An item that asks several values ("min flow, power") asks more than the one blank it quotes: never one missing value with it."""
    assert _rows([_bl(1, "Invented solids content"), _bl(2, name)]) == [[1], [2]]
    assert _rows(
        [_bl(1, "Invented solids content"), _bl(2, "Invented solids (m3/h)")]
    ) == [[1, 2]]  # a unit's "/" is no list


def test_only_verified_blanks_join():
    """A quote code did not find on its page, or a Question on a stated value (not a blank), stays its own row."""
    assert _rows(
        [
            _bl(1, "Invented solids content"),
            _bl(2, "Invented solids (ppm)", quote_unverified="x"),
        ]
    ) == [[1], [2]]
    assert _rows(
        [
            _bl(1, "Invented solids content"),
            _bl(2, "Invented solids (ppm)", ask="concern", deferred=False),
        ]
    ) == [[1], [2]]


def test_no_chain_every_line_of_the_row_rests_on_the_one_line():
    """A blank of field X on the line joins another name of it; a request for field X with no quote joins X by field; the three are
    never one row through a chain (the request does not rest on the line)."""
    pts = [
        _bl(1, "Invented solids content"),
        _bl(2, "Invented solids (ppm)"),
        _bl(3, "Invented solids content", deferred=False, quote="", comment="Provide the invented solids content."),
    ]  # fmt: skip
    rows = _rows(pts)
    assert len(rows) == 2 and [1, 2, 3] not in rows


def test_a_review_without_the_rule_keeps_its_rows():
    pts = [_bl(1, "Invented solids content"), _bl(2, "Invented solids (ppm)")]
    assert _rows(pts, OLD_RULES) == [[1], [2]]
    assert _rows(pts) == [[1, 2]]


def test_a_decided_group_keeps_its_shape():
    """A row an engineer decided alone is never joined; a decided pair is made one missing value only when it was SHOWN so (else it
    keeps the card of blanks it had before this rule)."""
    pts = [_bl(1, "Invented solids content"), _bl(2, "Invented solids (ppm)")]
    assert _rows(pts, decided=[[1]]) == [[1], [2]]
    assert _rows(pts, decided=[[2]]) == [[1], [2]]
    by_n = {p["n"]: p for p in pts}
    row = {
        **pts[0],
        "lines": [1, 2],
        "pages": [2],
        "comment": "Words it was decided with.",
    }
    kept = OF.apply([row], by_n, RULES, decided=[[1, 2]])
    assert [c["lines"] for c in kept] == [[1, 2]] and kept[0][OF.MARK] == OF.BLANKS
    assert kept == OF.apply(
        [row], by_n, OLD_RULES, decided=[[1, 2]]
    )  # as before this rule
    shown = OF.apply(
        [row], by_n, RULES, decided=[[1, 2]], shown=frozenset({frozenset({1, 2})})
    )
    assert [c["lines"] for c in shown] == [[1, 2]] and shown[0][
        OF.MARK
    ] == OF.MISSING_MARK


# ------------------------------------------------------------------------------------------------ the page and the files


BLANK = {"ask": "open", "deferred": 1, "quote": LINE, "quote_unverified": ""}


def _make(lines) -> None:
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(lines=lines, created="2026-11-19T00:00:00Z")


def _lines() -> list[dict]:
    return [_line(1, "Question", "Question", item_id="G1", field="Invented solids content", page=2, comment="Left blank a.", **BLANK),
            _line(2, "Question", "Question", item_id="G2", field="INVENTED SOLIDS CONTENT (ppm)", page=2, comment="Left blank b.",
                  **BLANK),
            _line(3, "Question", "Question", item_id="G3", field="Invented other value", page=2, comment="Left blank c.",
                  **{**BLANK, "quote": "INVENTED OTHER VALUE ______"})]  # fmt: skip


def _page(c) -> dict:
    r = c.get(f"{BASE}?run_id={RUN}")
    assert r.status_code == 200, r.text
    return r.json()


def _parts(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}


def test_the_page_shows_one_row_and_every_file_counts_agree(temp_db):
    """Page = database = rows: the team file and the client sheet download (the completeness check answers 409 on any difference)."""
    _make(_lines())
    c = client(PAPER, BOOK)
    page = _page(c)
    assert sorted(cm["lines"] for cm in page["comments"]) == [[1, 2], [3]]
    for copy in ("", "crs"):
        r = c.get(
            f"{BASE}/sheet", params={"run_id": RUN, **({"copy": copy} if copy else {})}
        )
        assert r.status_code == 200, r.text


def test_deciding_the_joined_row_keeps_its_lines_and_words(temp_db):
    _make(_lines())
    c = client(PAPER, BOOK)
    before = {tuple(cm["lines"]): cm for cm in _page(c)["comments"]}
    r = c.post(
        f"{BASE}/decision",
        json={"run_id": RUN, "comment": before[(1, 2)]["n"], "state": "accept"},
    )
    assert r.status_code == 200, r.text
    after = {tuple(cm["lines"]): cm for cm in _page(c)["comments"]}
    assert (
        sorted(after) == [(1, 2), (3,)]
        and after[(1, 2)]["decision"]["state"] == "accept"
    )
    assert after[(1, 2)]["comment"] == before[(1, 2)]["comment"]


def test_a_review_signed_before_this_rule_keeps_its_rows_and_bytes(
    temp_db, monkeypatch
):
    _make(_lines())
    c = client(PAPER, BOOK)
    with (
        monkeypatch.context() as mp
    ):  # signed, and downloaded, while this rule did not exist
        mp.setattr(K, "CARD_RULES", OLD_RULES)
        mp.setattr(K, "RECORDED_RULES", (*OLD_RULES, K.RULE_COMPANY_WORDS))
        assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
        assert (
            c.post(
                f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE}
            ).status_code
            == 200
        )
        rows = sorted(cm["lines"] for cm in _page(c)["comments"])
        then = {copy: _parts(c.get(f"{BASE}/sheet", params={"run_id": RUN, **({"copy": copy} if copy else {})}).content)
                for copy in ("", "crs", "contractor")}  # fmt: skip
    page = _page(c)
    assert K.RULE_ONE_BLANK_LINE not in page["card_rules"]
    assert sorted(cm["lines"] for cm in page["comments"]) == rows and [1, 2] not in rows
    now = {copy: _parts(c.get(f"{BASE}/sheet", params={"run_id": RUN, **({"copy": copy} if copy else {})}).content)
           for copy in ("", "crs", "contractor")}  # fmt: skip
    assert now == then
