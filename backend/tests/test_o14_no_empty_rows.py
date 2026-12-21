# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""AN ISSUED ROW IS NEVER EMPTY, AND COUNTS NEVER CHANGE SILENTLY (real-paper baseline of 22 Dec 2026: 33 issued rows had no words;
two files rebuilt later held other counts than at the end of the review). `aim_review_ai_first._no_words` / `card`,
`aim_review_contractor.REASON_NO_WORDS`, `aim_review_completeness.since_run_end`. Invented papers, items and words only."""

from __future__ import annotations

import json

import pytest

from app import (
    aim_review,
    aim_review_completeness,
    aim_review_signoff,
    aim_review_store,
    db,
)
from app import aim_review_ai_first as AF
from app import aim_review_card as K
from app import aim_review_contractor as C
from app import aim_review_decisions as D
from app import aim_review_to_confirm as TC
from app.aim_review.always import TOPIC as ALWAYS_TOPIC
from app.aim_review.asks import NO_WORDS_REASON
from app.aim_review.steps import NOT_ON_ANY_PAGE_WORDS
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_o14_ai_first import (  # noqa: F401 - fixture
    _cells,
    _complete,
    _mark_per_issue,
    _q,
    _row,
    _view,
    on,
)
from tests.test_o14_company_paper_review import _role

#: The mark the review's last step writes on a line whose comment has no words (`asks.mark`).
NO_WORDS_MARK = f"{aim_review.NO_ASK}: {NO_WORDS_REASON}"
CHECK = "Invented check: the invented relief rate is stated for the invented case"


def _confirm_empty(i: int, **over) -> dict:
    """A Question the AI only asked to confirm (verified quote), whose comment has NO words: the 22 Dec baseline's empty row."""
    return _q(i, comment="", ask="confirm", code_note=NO_WORDS_MARK, **over)


def _checklist(items: list[dict]) -> None:
    """The checklist the run judged (`make_run`: key "invented-key", sha "sha-x")."""
    aim_review_store.ensure_schema()
    with db.connect() as conn:
        conn.execute(
            f"INSERT INTO {aim_review_store.CHECKLISTS} (key, sha256, current, built_from, body_json, items, made_at)"
            " VALUES (?,?,1,?,?,?,?)",
            (
                "invented-key",
                "sha-x",
                "invented",
                json.dumps({"items": items}),
                len(items),
                "2026-11-18T10:00:00Z",
            ),
        )


def _make(lines, items=None) -> None:
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(lines=lines)
    if items is not None:
        _checklist(items)


def _issued(v: dict) -> list[dict]:
    return [*v["comments"], *v["confirmations"]]


def _no_empty_row(v: dict) -> None:
    for c in _issued(v):
        assert str(c.get("we_ask") or "").strip(), (
            f"row {c['n']} is issued with no words"
        )
        assert AF.NO_WORDS not in (c.get("flags") or [])


# ------------------------------------------------------------------------------------------------ the empty to-confirm row


def test_a_confirm_question_with_no_words_carries_its_checklist_item_s_check_page_and_quote(
    temp_db, on
):
    _make(
        [_confirm_empty(1), _q(2)],
        items=[{"id": "C01", "topic": "invented topic", "what_to_check": CHECK}],
    )
    v = _view()
    row = _row(v, 1)
    assert row in v["confirmations"]
    assert row["we_ask"] == f"{AF.ITEM_ASK} {CHECK}"
    assert row["basis"] == K.BASIS_AI and AF.ITEM_WORDS in row["flags"]
    assert (
        AF.FLAGGED[aim_review.NO_ASK] not in row["flags"]
    )  # the row asks the item's check now
    assert (
        row["pages"] == [3] and "Invented field 1 10 barg" in row["paper_says"]
    )  # page and quote kept
    _no_empty_row(v)
    _complete(v)


def test_with_no_stored_checklist_the_item_s_own_topic_stands_in(temp_db, on):
    _make([_confirm_empty(1, topic="Invented relief topic")])
    row = _row(_view(), 1)
    assert (
        row["we_ask"] == f"{AF.ITEM_ASK} Invented relief topic"
        and AF.ITEM_WORDS in row["flags"]
    )


def test_with_no_words_of_the_item_either_the_point_is_not_issued_and_counted(
    temp_db, on
):
    """The always-on topic is no item's own words: nothing to ask, so not a row; M + K = N with its own reason."""
    _make([_confirm_empty(1, topic=ALWAYS_TOPIC), _q(2)])
    v = _view()
    assert all(1 not in c["lines"] for c in _issued(v))
    assert 1 in {p["n"] for p in v["points"]}  # kept on All points
    counts = C.counts_of(v)
    assert counts["reasons"][C.REASON_NO_WORDS] == 1
    assert counts["in_file"] + counts["not_issued"] == counts["points"] == 2
    assert (
        C.outward(counts["reasons"]).get(C.REASON_INTERNAL_CHECKS) == 1
    )  # no process words outward
    _no_empty_row(v)
    _complete(v)


def test_a_comment_of_only_code_s_absence_filler_carries_its_item_s_check(temp_db, on):
    """The 22 Dec baseline's comment with no page, no quote and only "the paper does not show this on any page"."""
    filler = _q(
        1,
        comment=NOT_ON_ANY_PAGE_WORDS,
        field="",
        page=None,
        quote="",
        code_note=NO_WORDS_MARK,
    )
    _make([filler, _q(2)], items=[{"id": "C01", "what_to_check": CHECK}])
    v = _view()
    row = _row(v, 1)
    assert row["we_ask"] == f"{AF.ITEM_ASK} {CHECK} ({NOT_ON_ANY_PAGE_WORDS})"
    assert AF.ITEM_WORDS in row["flags"]
    _no_empty_row(v)
    _complete(v)


def test_a_company_heading_alone_is_no_request(temp_db, on):
    """A paper COMPANY issued: the heading was put before an empty ask, so the row read as written (16 of 18 on the contract part)."""
    from app import paper_issuer

    _doc(PAPER, "invented-terms.pdf")
    _doc(BOOK, "invented-book.pdf")
    _role(PAPER, "CONTRACT_DOCUMENT")
    make_run(lines=[_confirm_empty(1), _confirm_empty(2, topic=ALWAYS_TOPIC), _q(3)])
    _mark_per_issue()
    _checklist([{"id": "C01", "what_to_check": CHECK}])
    v = _view()
    row = _row(v, 1)
    assert (
        row["we_ask"].startswith(paper_issuer.contract_gap()) and CHECK in row["we_ask"]
    )
    assert all(2 not in c["lines"] for c in _issued(v))
    _no_empty_row(v)
    _complete(v)


class _NoBook:
    """A viewer who may open the paper and every book but `BOOK`."""

    is_admin = False

    def may_read(self, doc_id):
        return doc_id != BOOK


OTHER = "doc_inv_other_book"
#: Pieces of a hidden book an item's words may carry: a revision suffix, a clause and a value (reviewer A of #2322, F1).
LEAKS = ("Rev3", "7.4.2", "42 kPa", "Std Secret 55")


@pytest.mark.parametrize(
    "check, own_book",
    [
        # the point's own book is hidden; the name carries a revision suffix the name swap missed
        (
            "Check per STD-SECRET-55Rev3 clause 7.4.2 that the invented rate is at most 42 kPa",
            BOOK,
        ),
        # the same book spelled another way
        (
            "Check per Std Secret 55 (the referenced standard) that the invented rate is at most 42 kPa",
            BOOK,
        ),
        # the point's own book is readable; the item rests on ANOTHER book of the run the viewer may not open
        (
            "Check per Std Secret 55 clause 7.4.2 that the invented rate is at most 42 kPa",
            OTHER,
        ),
    ],
)
def test_a_viewer_who_may_not_open_every_book_gets_a_fixed_sentence_same_row_same_counts(
    temp_db, on, check, own_book
):
    _doc(OTHER, "invented-other-book.pdf")
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(
        lines=[
            _confirm_empty(1, standard="STD-INV-OWN", book_document_id=own_book),
            _q(2),
        ],
        books=[BOOK, OTHER],
    )
    _checklist([{"id": "C01", "what_to_check": check}])
    hidden, reader = _view(_NoBook()), _view()
    row = _row(hidden, 1)
    assert row["we_ask"] == AF.WITHHELD_ASK and AF.ITEM_WORDS in row["flags"]
    served = json.dumps(hidden, default=str)
    assert check not in served and not any(
        x in served for x in LEAKS
    )  # withheld whole, never by swapping names
    assert (
        _row(reader, 1)["we_ask"] == f"{AF.ITEM_ASK} {check}"
    )  # a reader of every book sees the item's words
    assert (len(hidden["comments"]), len(hidden["confirmations"])) == (
        len(reader["comments"]),
        len(reader["confirmations"]),
    )
    assert C.counts_of(hidden) == C.counts_of(reader)


def _accept(row: dict) -> None:
    conn = db.connect()
    D.record(
        conn,
        RUN,
        PAPER,
        row,
        "confirmation",
        D.ACCEPT,
        actor="u_inv",
        text=None,
        reason="invented reason",
    )
    conn.commit()


def test_a_row_an_engineer_decided_keeps_the_words_it_was_decided_on(temp_db, on):
    _make([_confirm_empty(1), _q(2)])
    before = {**_row(_view(), 1)}
    assert before["we_ask"] == f"{AF.ITEM_ASK} invented topic"
    _accept(before)
    after = _row(_view(), 1)
    assert after["we_ask"] == before["we_ask"] and after.get("decision")


def test_a_row_decided_before_the_fix_with_no_item_words_is_never_taken_off_its_row(
    temp_db, on, monkeypatch
):
    """Decided when the empty row was still issued (the code before the fix): the decision stays on its row."""
    _make([_confirm_empty(1, topic=ALWAYS_TOPIC), _q(2)])
    fixed = AF._no_words
    monkeypatch.setattr(AF, "_no_words", lambda *a: None)  # the code before the fix
    before = {**_row(_view(), 1)}
    _accept(before)
    monkeypatch.setattr(AF, "_no_words", fixed)
    after = _row(_view(), 1)
    assert (
        after.get("decision")
        and C.REASON_NO_WORDS not in C.counts_of(_view())["reasons"]
    )


def test_a_line_with_words_is_untouched(temp_db, on):
    _make(
        [_q(1, ask="confirm", comment="Invented: please confirm the invented rate.")],
        items=[{"id": "C01", "what_to_check": CHECK}],
    )
    row = _row(_view(), 1)
    assert (
        row["we_ask"].endswith("please confirm the invented rate.")
        and AF.ITEM_WORDS not in row["flags"]
    )


def test_the_way_back_switch_off_keeps_the_line_held_as_before(temp_db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
    _make([_confirm_empty(1), _q(2)], items=[{"id": "C01", "what_to_check": CHECK}])
    v = _view()
    assert all(1 not in c["lines"] for c in _issued(v))
    assert C.REASON_NO_WORDS not in C.counts_of(v)["reasons"]


# ------------------------------------------------------------------------------------------------ counts since the review ended


def _stored(**rec) -> None:
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET completeness_json = ? WHERE run_id = ?",
            (json.dumps(rec), RUN),
        )


def _checked() -> tuple[dict, dict, list[str]]:
    conn = db.connect()
    run = aim_review_store.run(conn, RUN)
    v = _view()
    data, rep = aim_review_completeness.checked(conn, run, v)
    return v, rep, _cells(data)


def test_counts_that_changed_since_the_review_ended_are_said_on_the_first_sheet_and_the_page(
    temp_db, on
):
    _make(
        [_q(1), _q(2), _confirm_empty(3)], items=[{"id": "C03", "what_to_check": CHECK}]
    )
    rules = list(aim_review_signoff.card_rules(db.connect(), RUN))
    _stored(
        page=3,
        comments=2,
        confirmations=0,
        checked_at="2026-12-06T20:51:25+00:00",
        rules=[r for r in rules if r != K.RULE_AI_FIRST],
    )
    v, rep, cells = _checked()
    since = rep["since_run_end"]
    assert since["was"] == {"points": 3, "comments": 2, "confirmations": 0}
    assert since["now"] == {"points": 3, "comments": 2, "confirmations": 1}
    assert since["at"] == "2026-12-06" and "(1 added)" in since["sentence"]
    assert since["rules_added"] == [K.RULE_AI_FIRST] and since["rules_removed"] == []
    assert (
        K.RULE_AI_FIRST not in since["sentence"]
    )  # no internal rule name in the words
    assert "the rows of this file" not in since["sentence"]
    assert since["sentence"] in cells and TC.SINCE_LABEL in cells  # the file says it
    assert v["since_run_end"] == since  # the page's answer says it
    assert rep["ok"]  # a label, not a refusal; page = database = file still holds


def test_a_run_end_record_without_its_rules_says_they_were_not_recorded(temp_db, on):
    _make([_q(1), _confirm_empty(2)], items=[{"id": "C02", "what_to_check": CHECK}])
    _stored(page=2, comments=1, confirmations=0, checked_at="2026-12-06T21:56:27+00:00")
    _v, rep, cells = _checked()
    assert aim_review_completeness.WHY_NOT_RECORDED in rep["since_run_end"]["sentence"]
    assert rep["since_run_end"]["sentence"] in cells


def test_a_count_the_run_end_record_does_not_hold_is_not_recorded_never_zero(
    temp_db, on
):
    _make([_q(1), _confirm_empty(2)], items=[{"id": "C02", "what_to_check": CHECK}])
    rules = list(aim_review_signoff.card_rules(db.connect(), RUN))
    _stored(page=2, comments=1, checked_at="2026-12-06T21:56:27+00:00", rules=rules)
    _v, rep, _cells_now = _checked()
    assert rep.get("since_run_end") is None  # a missing count is not a difference
    _stored(page=2, comments=0, checked_at="2026-12-06T21:56:27+00:00", rules=rules)
    _v, rep, cells = _checked()
    since = rep["since_run_end"]
    assert since["was"]["confirmations"] is None  # null, never 0
    assert (
        aim_review_completeness.NOT_RECORDED in since["sentence"]
        and "and 0 to confirm;" not in since["sentence"]
    )
    assert since["sentence"] in cells


def test_same_counts_or_no_record_say_nothing(temp_db, on):
    _make([_q(1), _q(2)])
    _v, rep, cells = _checked()
    assert rep.get("since_run_end") is None and TC.SINCE_LABEL not in cells
    _stored(
        page=2,
        comments=2,
        confirmations=0,
        checked_at="2026-12-06T00:00:00+00:00",
        rules=[],
    )
    _v, rep, cells = _checked()
    assert rep.get("since_run_end") is None and TC.SINCE_LABEL not in cells


def test_the_run_end_record_keeps_the_rules_it_was_counted_under(temp_db, on):
    _make([_q(1), _q(2)])
    rep = aim_review_completeness.record_after_run(RUN)
    assert rep is not None and rep["ok"]
    stored = aim_review_store.run(db.connect(), RUN)["completeness"]
    assert stored["rules"] == list(aim_review_signoff.card_rules(db.connect(), RUN))
    _v, again, _ = _checked()
    assert (
        again.get("since_run_end") is None
    )  # rebuilt with the same code and rules: the same counts


@pytest.mark.parametrize("comment", ["", "   ", NOT_ON_ANY_PAGE_WORDS])
def test_wordless_reads_the_line_s_own_comment(comment):
    assert AF.wordless({"comment": comment, "field": "", "page": None, "quote": ""})
    assert not AF.wordless(
        {
            "comment": "Invented: please state it.",
            "field": "",
            "page": None,
            "quote": "",
        }
    )


# ------------------------------------------------------------------------------------------------ signed reviews (reviewer B of #2322)

from tests.test_g_signoff import CODE, client  # noqa: E402
from tests.test_o14_ai_first import _files  # noqa: E402

BASE = f"/api/reviews/papers/{PAPER}/general"
ASK = f"{AF.ITEM_ASK} {CHECK}"


def _sign(c) -> None:
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text


def test_signed_after_the_fix_the_row_keeps_the_item_s_words_in_the_team_file_and_the_contractor_copy(
    temp_db, on
):
    _make([_q(1), _confirm_empty(2)], items=[{"id": "C02", "what_to_check": CHECK}])
    c = client(PAPER, BOOK)
    _sign(c)
    row = _row(_view(), 2)
    assert row["we_ask"] == ASK and row.get("decision")
    team, _crs, copy = _files(c)
    assert ASK in team and ASK in copy
    _no_empty_row(_view())
    _complete(_view())
    rep = aim_review_completeness.checked(
        db.connect(), aim_review_store.run(db.connect(), RUN), _view()
    )[1]
    assert "signed_without_words" not in rep


def test_decided_then_signed_the_row_keeps_the_words_it_was_decided_on(temp_db, on):
    _make([_q(1), _confirm_empty(2)], items=[{"id": "C02", "what_to_check": CHECK}])
    _accept(_row(_view(), 2))
    c = client(PAPER, BOOK)
    _sign(c)
    assert _row(_view(), 2)["we_ask"] == ASK
    assert ASK in _files(c)[2]


def _bytes(c) -> dict[str, str]:
    """Each downloaded file's bytes, hashed without its creation date (docProps/core.xml)."""
    import hashlib
    import io
    import zipfile

    got = {}
    for name, path, params in (
        ("team", f"{BASE}/sheet", {"run_id": RUN}),
        ("crs", f"{BASE}/sheet", {"run_id": RUN, "copy": "crs"}),
        ("copy", f"{BASE}/sheet", {"run_id": RUN, "copy": "contractor"}),
    ):
        r = c.get(path, params=params)
        if r.status_code != 200:
            got[name] = f"status {r.status_code}"
            continue
        z, h = zipfile.ZipFile(io.BytesIO(r.content)), hashlib.sha256()
        for n in sorted(x for x in z.namelist() if x != "docProps/core.xml"):
            h.update(n.encode() + z.read(n))
        got[name] = h.hexdigest()
    return got


@pytest.mark.parametrize("company", [False, True])
def test_signed_before_the_fix_every_file_keeps_its_bytes_and_the_page_says_the_row_had_no_words(
    temp_db, on, monkeypatch, company
):
    _make([_q(1), _confirm_empty(2)], items=[{"id": "C02", "what_to_check": CHECK}])
    if company:
        _role(PAPER, "CONTRACT_DOCUMENT")
        _mark_per_issue()
    fixed = K.rules_in_force
    before = lambda ai_first=None: tuple(  # noqa: E731 - the rules in force before the fix
        r for r in fixed(ai_first) if r != K.RULE_NO_EMPTY_ROWS
    )
    monkeypatch.setattr(K, "rules_in_force", before)
    c = client(PAPER, BOOK)
    _sign(c)
    signed = _bytes(c)
    monkeypatch.setattr(K, "rules_in_force", fixed)
    assert (
        _bytes(c) == signed
    )  # team file, comment sheet and contractor copy: byte for byte as signed
    v = _view()
    row = _row(v, 2)
    assert AF.ITEM_WORDS not in row["flags"] and CHECK not in str(row["we_ask"])
    rep = aim_review_completeness.checked(
        db.connect(), aim_review_store.run(db.connect(), RUN), v
    )[1]
    assert rep["ok"] and rep["signed_without_words"]["rows"] == [
        row["n"]
    ]  # said on the page, not in the sealed file
