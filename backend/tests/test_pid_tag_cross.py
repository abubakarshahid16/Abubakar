"""P&ID item 4: code gives FACTS of a datasheet or specification against the held drawings that share its equipment tags
(`tag_cross.drawing_facts`: stored structured P&ID readings and typed-text tags); the AI judges them (`test_pid_tag_cross_ai.py`);
facts it did not judge are one disclosed line (`tag_cross.drawing_lines`), never Pass or Fail. An unread drawing page is disclosed,
never "missing"; a drawing the starter may not open is counted, never named. Invented tags, lines and papers only."""

from __future__ import annotations

import json
import time
import uuid

import pytest

from app import aim_review_jobs, db, drawing_tags, submittal_review, tag_cross
from app import pid_reading as R
from app.config import settings
from tests.test_worker_health import temp_storage  # noqa: F401 - fixture


@pytest.fixture
def lib(temp_storage, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "pid_tag_cross_enabled", True)
    submittal_review.ensure_schema()
    submittal_review.migrate_facts_to_per_document()
    return db.connect()


def _doc(
    conn,
    doc_id: str,
    pages: dict[int, str],
    *,
    role: str = "",
    cls: str = "",
    title: str = "",
) -> str:
    sha = uuid.uuid4().hex
    with conn:
        conn.execute(
            "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, page_count, status, uploaded_at)"
            " VALUES (?, ?, ?, 1, ?, ?, 'ready', '2031-01-05T00:00:00Z')",
            (doc_id, f"{doc_id}.pdf", sha, f"/nowhere/{doc_id}", len(pages)),
        )
        conn.execute(
            "INSERT INTO document_classification (document_id, document_role, doc_class, title, suggested_by) VALUES (?, ?, ?, ?, 'test')",
            (doc_id, role or None, cls or None, title or None),
        )
        for n, t in pages.items():
            conn.execute(
                "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, ?, ?, ?, 0)",
                (doc_id, n, t, len(t)),
            )
    return sha


def _fact(
    conn,
    doc_id: str,
    name: str,
    value: str,
    unit: str,
    page: int,
    quote: str,
    tag: str = "",
) -> None:
    with conn:
        conn.execute(
            "INSERT INTO submittal_facts (id, submittal_document_id, field_name, field_value, raw_value, raw_unit, unit, page, source_text,"
            " extraction_method, is_blank, created_at, updated_at, equipment_tag) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'extracted', 0, 'x',"
            " 'x', ?)",
            (
                uuid.uuid4().hex,
                doc_id,
                name,
                value,
                value,
                unit,
                unit,
                page,
                quote,
                tag,
            ),
        )


_SURE = {"box": [0, 0, 1, 1], "confidence": R.READ, "source": R.FROM_PICTURE}


def _structured(
    conn, doc_id: str, sha: str, page: int, *, equipment=(), valves=(), lines=()
) -> None:
    R._put(conn, doc_id, page, sha, R.DONE, "picture", "m", "", {
        "equipment": [{"tag": t, "kind": "pump", "page": page, **_SURE} for t in equipment],
        "valves": [{**v, "page": page, **_SURE} for v in valves],
        "instruments": [],
        "lines": [{**ln, "page": page, **_SURE} for ln in lines],
        "connections": [],
    })  # fmt: skip


def _text_tags(conn, doc_id: str, sha: str, page: int, tags: list[str]) -> None:
    drawing_tags.ensure(conn)
    with conn:
        for t in tags:
            conn.execute(
                "INSERT INTO drawing_tags (document_id, file_sha256, page_no, tag, norm, kind, x0, y0, x1, y1, how)"
                " VALUES (?, ?, ?, ?, ?, 'equipment', 0, 0, 1, 1, ?)",
                (doc_id, sha, page, t, drawing_tags.norm(t), drawing_tags.FROM_TEXT),
            )
        conn.execute(
            "INSERT OR REPLACE INTO drawing_tag_reads (document_id, file_sha256, version, pages_read, pages_no_text, tags, state, read_at,"
            " drawing) VALUES (?, ?, ?, 1, 0, ?, 'read', 'x', 1)",
            (doc_id, sha, drawing_tags.READ_VERSION, len(tags)),
        )


def _pump_sheet(conn, doc_id: str = "ds_1", cls: str = "DATASHEET") -> None:
    _doc(
        conn,
        doc_id,
        {1: "Tag No.: ZQ-P-9001 A/B\nService: invented water\n"},
        role="CONTRACTOR_SUBMITTAL",
        cls=cls,
    )


def _facts(conn, paper: str, readable: set[str]) -> tag_cross.DrawingFacts:
    return tag_cross.drawing_facts(conn, paper, frozenset(readable))


def _kinds(got: tag_cross.DrawingFacts) -> list[tuple[str, str]]:
    return [(f["kind"], f["tag"]) for f in got.facts]


def _line(conn, paper: str, readable: set[str], calls=None) -> list[dict]:
    return tag_cross.drawing_lines(
        conn, paper, frozenset(readable), 0, calls if calls is not None else []
    )


def _rev(conn, doc_id: str, number: str, revision: str, date: str = "") -> None:
    with conn:
        conn.execute(
            "UPDATE document_classification SET document_number = ?, revision = ?, document_date = ? WHERE document_id = ?",
            (number, revision, date or None, doc_id),
        )


# ------------------------------------------------------------------ code gives FACTS only


def test_facts_a_tag_missing_both_ways_with_both_pages(lib):
    _pump_sheet(lib)
    sha = _doc(lib, "pid_1", {1: ""}, cls="P&ID", title="Invented P&ID one")
    _structured(lib, "pid_1", sha, 1, equipment=["ZQ-P-9001A", "ZQ-P-9001C"])
    got = _facts(lib, "ds_1", {"ds_1", "pid_1"})
    assert _kinds(got) == [
        (tag_cross.MISSING_ON_DRAWING, "ZQ-P-9001B"),
        (tag_cross.MISSING_ON_PAPER, "ZQ-P-9001C"),
    ]
    assert [f["id"] for f in got.facts] == ["F1", "F2"]
    assert (
        "page 1 of this document" in got.facts[0]["words"]
        and "Invented P&ID one (page 1 read)" in got.facts[0]["words"]
    )
    assert got.facts[1]["drawing_pages"] == [1] and got.facts[1]["paper_page"] == 1


def test_facts_a_typed_text_tag_is_said_plainly(lib):
    _pump_sheet(lib)
    sha = _doc(
        lib,
        "pid_2",
        {1: "ZQ-P-9001A ZQ-P-9001B ZQ-P-9001D"},
        cls="P&ID",
        title="Invented P&ID two",
    )
    _text_tags(lib, "pid_2", sha, 1, ["ZQ-P-9001A", "ZQ-P-9001B", "ZQ-P-9001D"])
    got = _facts(lib, "ds_1", {"ds_1", "pid_2"})
    assert _kinds(got) == [(tag_cross.MISSING_ON_PAPER, "ZQ-P-9001D")]
    assert "read from typed text only" in got.facts[0]["words"]
    assert (
        "page 1 was read from typed text only; a tag drawn as a picture is not seen there"
        in got.drawings["pid_2"]["words"]
    )


def test_facts_a_size_that_differs_and_a_line_that_agrees(lib):
    _doc(
        lib,
        "ds_v",
        {1: 'Tag No.: ZQ-XV-9001\nSize 4 in\nLine No 6"-ZQ-1001-A1\n'},
        role="CONTRACTOR_SUBMITTAL",
        cls="DATASHEET",
    )
    _fact(lib, "ds_v", "size", "4", "in", 1, "Size 4 in")
    _fact(lib, "ds_v", "line no", '6"-ZQ-1001-A1', "", 1, 'Line No 6"-ZQ-1001-A1')
    sha = _doc(lib, "pid_v", {1: "", 2: ""}, cls="P&ID", title="Invented P&ID valve")
    _structured(
        lib,
        "pid_v",
        sha,
        2,
        valves=[
            {"tag": "ZQ-XV-9001", "kind": "ball", "size": '6"', "line": '6"-ZQ-1001-A1'}
        ],
    )
    _structured(lib, "pid_v", sha, 1, lines=[{"tag": '6"-ZQ-1001-A1', "size": '6"'}])
    got = _facts(lib, "ds_v", {"ds_v", "pid_v"})
    assert len(got.facts) == 1, got.facts
    f = got.facts[0]
    assert (
        f["kind"],
        f["field"],
        f["paper_value"],
        f["drawing_values"],
        f["drawing_pages"],
    ) == (tag_cross.DIFFERS, "size", "4 in", ['6"'], [2])
    assert (
        "page 1 of this document" in f["words"]
        and "page 2 of Invented P&ID valve" in f["words"]
    )


def test_facts_a_line_number_that_differs_and_a_unit_family_not_compared(lib):
    _doc(
        lib,
        "ds_l",
        {1: 'Tag No.: ZQ-XV-9002\nLine No 6"-ZQ-1001-A1\n'},
        role="SPECIFICATION",
    )
    _fact(lib, "ds_l", "line number", '6"-ZQ-1001-A1', "", 1, 'Line No 6"-ZQ-1001-A1')
    sha = _doc(lib, "pid_l", {1: ""}, cls="P&ID")
    _structured(
        lib,
        "pid_l",
        sha,
        1,
        valves=[{"tag": "ZQ-XV-9002", "kind": "gate", "line": '6"-ZQ-1002-A1'}],
    )
    assert [f.get("field") for f in _facts(lib, "ds_l", {"ds_l", "pid_l"}).facts] == [
        "line number"
    ]
    _doc(
        lib,
        "ds_m",
        {1: "Tag No.: ZQ-XV-9003\nSize 150 mm\n"},
        role="CONTRACTOR_SUBMITTAL",
        cls="DATASHEET",
    )
    _fact(lib, "ds_m", "size", "150", "mm", 1, "Size 150 mm")
    sha = _doc(lib, "pid_m", {1: ""}, cls="P&ID")
    _structured(
        lib,
        "pid_m",
        sha,
        1,
        valves=[{"tag": "ZQ-XV-9003", "kind": "ball", "size": '6"'}],
    )
    assert _facts(lib, "ds_m", {"ds_m", "pid_m"}).facts == []


def test_facts_an_unread_drawing_page_is_disclosed_never_missing(lib):
    _pump_sheet(lib)
    sha = _doc(
        lib,
        "pid_u",
        {1: "", 2: "ZQ-P-9001A", 3: ""},
        cls="P&ID",
        title="Invented P&ID three",
    )
    _structured(lib, "pid_u", sha, 1, equipment=["ZQ-P-9001A"])
    _text_tags(lib, "pid_u", sha, 2, ["ZQ-P-9001A"])
    got = _facts(lib, "ds_1", {"ds_1", "pid_u"})
    assert got.drawings["pid_u"]["unread"] == [3]
    assert (
        "page 3 is not read yet" in got.drawings["pid_u"]["words"]
        and "not the contractor's omission" in got.drawings["pid_u"]["words"]
    )
    line = _line(lib, "ds_1", {"ds_1", "pid_u"})[0]
    assert (
        "page 3 is not read yet" in line["comment"]
        and " is missing" not in line["comment"]
    )


def test_facts_a_drawing_the_user_may_not_open_is_counted_never_named(lib):
    _pump_sheet(lib)
    sha = _doc(lib, "pid_ok", {1: ""}, cls="P&ID", title="Invented P&ID open")
    _structured(lib, "pid_ok", sha, 1, equipment=["ZQ-P-9001A"])
    sha2 = _doc(
        lib,
        "pid_secret",
        {1: ""},
        cls="P&ID",
        title="Invented closed drawing ZQ-DWG-7777",
    )
    _structured(
        lib, "pid_secret", sha2, 1, equipment=["ZQ-P-9001A", "ZQ-P-9001B", "ZQ-P-9001E"]
    )
    got = _facts(lib, "ds_1", {"ds_1", "pid_ok"})
    lines = _line(lib, "ds_1", {"ds_1", "pid_ok"})
    blob = json.dumps([got.facts, got.drawings, lines])
    assert (
        got.not_compared == 1
        and "pid_secret" not in blob
        and "ZQ-DWG-7777" not in blob
        and "ZQ-P-9001E" not in blob
    )
    assert "1 more drawing with these tags is closed to you" in lines[0]["comment"]
    only = _line(
        lib, "ds_1", {"ds_1"}
    )  # only the closed drawing shares the tags: counted, nothing named
    assert (
        len(only) == 1
        and "closed to you" in only[0]["comment"]
        and "ZQ-DWG-7777" not in json.dumps(only)
    )


def test_facts_a_per_train_sheet_gives_nothing_for_the_other_trains(lib):
    _doc(
        lib,
        "ds_t",
        {1: "Tag No.: ZQ-P-9002A\n"},
        role="CONTRACTOR_SUBMITTAL",
        cls="DATASHEET",
    )
    sha = _doc(lib, "pid_t", {1: ""}, cls="P&ID")
    _structured(lib, "pid_t", sha, 1, equipment=["ZQ-P-9002A", "ZQ-P-9002B"])
    assert (
        _facts(lib, "ds_t", {"ds_t", "pid_t"}).facts == []
        and _line(lib, "ds_t", {"ds_t", "pid_t"}) == []
    )


def test_facts_a_superseded_drawing_is_a_fact_and_never_compared(lib):
    _doc(
        lib,
        "ds_r",
        {1: "Tag No.: ZQ-XV-9301\nSize 4 in\n"},
        role="CONTRACTOR_SUBMITTAL",
        cls="DATASHEET",
    )
    _fact(lib, "ds_r", "size", "4", "in", 1, "Size 4 in")
    sha_old = _doc(lib, "pid_r0", {1: ""}, cls="P&ID")
    _rev(lib, "pid_r0", "ZQ-PID-100", "A")
    _structured(
        lib,
        "pid_r0",
        sha_old,
        1,
        valves=[{"tag": "ZQ-XV-9301", "kind": "ball", "size": '6"'}],
    )
    sha_new = _doc(lib, "pid_r1", {1: ""}, cls="P&ID")
    _rev(lib, "pid_r1", "ZQ-PID-100", "B")
    _structured(
        lib,
        "pid_r1",
        sha_new,
        1,
        valves=[{"tag": "ZQ-XV-9301", "kind": "ball", "size": '4"'}],
    )
    readable = {"ds_r", "pid_r0", "pid_r1"}
    assert [f["kind"] for f in _facts(lib, "ds_r", readable).facts] == [
        tag_cross.DIFFERS
    ]  # no link yet: rev A is compared
    with lib:
        lib.execute(
            "UPDATE document_classification SET superseded_by = 'pid_r1' WHERE document_id = 'pid_r0'"
        )
    got = _facts(lib, "ds_r", readable)
    assert [f["kind"] for f in got.facts] == [tag_cross.SUPERSEDED]
    assert "ZQ-PID-100 rev A is superseded by ZQ-PID-100 rev B" in got.facts[0]["words"]


def test_facts_two_revisions_without_a_link_both_name_their_revision_and_each_other(
    lib,
):
    _doc(
        lib,
        "ds_r",
        {1: "Tag No.: ZQ-XV-9301\nSize 4 in\n"},
        role="CONTRACTOR_SUBMITTAL",
        cls="DATASHEET",
    )
    _fact(lib, "ds_r", "size", "4", "in", 1, "Size 4 in")
    for d, rev, size in (("pid_r0", "A", '6"'), ("pid_r1", "B", '4"')):
        sha = _doc(lib, d, {1: ""}, cls="P&ID")
        _rev(lib, d, "ZQ-PID-100", rev, "2031-0%s-01" % ("1" if rev == "A" else "2"))
        _structured(
            lib, d, sha, 1, valves=[{"tag": "ZQ-XV-9301", "kind": "ball", "size": size}]
        )
    got = _facts(lib, "ds_r", {"ds_r", "pid_r0", "pid_r1"})
    assert got.drawings["pid_r0"][
        "label"
    ] == "ZQ-PID-100 rev A (2031-01-01)" and got.drawings["pid_r0"]["also_held"] == [
        "rev B"
    ]
    assert got.drawings["pid_r1"]["also_held"] == ["rev A"]
    assert "ZQ-PID-100 rev A (2031-01-01)" in got.facts[0]["words"]
    line = _line(lib, "ds_r", {"ds_r", "pid_r0", "pid_r1"})[0]
    assert (
        "ZQ-PID-100 rev A (2031-01-01). Also held of the same number: rev B."
        in line["comment"]
    )
    block = tag_cross.facts_block(got, {"pid_r0": "O1", "pid_r1": "O2"})
    assert (
        "O1 = ZQ-PID-100 rev A (2031-01-01). Also held of the same number: rev B."
        in block
        and "which revision" in block
    )


def test_facts_a_paper_that_is_not_a_datasheet_or_specification_gives_none(lib):
    _doc(lib, "ct_1", {1: "Tag No.: ZQ-P-9001 A/B\n"}, role="CONTRACT_DOCUMENT")
    sha = _doc(lib, "pid_1", {1: ""}, cls="P&ID")
    _structured(lib, "pid_1", sha, 1, equipment=["ZQ-P-9001A", "ZQ-P-9001C"])
    assert (
        _facts(lib, "ct_1", {"ct_1", "pid_1"}).facts == []
        and _line(lib, "ct_1", {"ct_1", "pid_1"}) == []
    )


# ------------------------------------------------------------------ the disclosed line when the AI did not judge them


def test_not_judged_one_disclosed_line_grouped_never_pass_or_fail_every_tag_kept(lib):
    tags = [f"ZQ-P-91{n:02d}" for n in range(1, 31)]
    _doc(
        lib,
        "ds_30",
        {1: "\n".join(f"Tag No.: {t}" for t in tags) + "\n"},
        role="SPECIFICATION",
    )
    sha = _doc(lib, "pid_30", {1: ""}, cls="P&ID", title="Invented P&ID thirty")
    _structured(lib, "pid_30", sha, 1, equipment=tags[:2])
    (x,) = _line(lib, "ds_30", {"ds_30", "pid_30"})
    assert (
        x["label"] == "Question"
        and x["item_id"] == tag_cross.ITEM_ID_DRAWING != tag_cross.ITEM_ID
    )
    assert x["comment"].startswith(
        "Please check them against the drawings. Drawing check: 28 differences found by code, not judged by the AI."
    )
    assert (
        "Tags not found on the drawings: " in x["comment"]
        and "and 18 more." in x["comment"]
    )
    assert all(t in x["comment"] for t in tags[2:12]) and tags[12] not in x["comment"]
    cmp_ = json.loads(x["code_compare_json"])
    assert (
        cmp_["facts_by_kind"][tag_cross.MISSING_ON_DRAWING] == tags[2:]
    )  # nothing lost: every tag kept with the line
    assert "Pass" not in x["comment"].split() and "Fail" not in x["comment"].split()
    assert x["code_note"].startswith(tag_cross.NOTE)
    assert json.loads(x["named_books_json"]) == [
        {"id": "pid_30", "name": "Invented P&ID thirty"}
    ]


def test_two_hundred_train_pairs_stay_bounded_in_the_request_and_in_every_cell(lib):
    """Review probe: 200 train pairs against a P&ID showing 2 gave 403 facts, a 43,615-character block and a 40,692-character
    cell. Now: at most MOST_FACTS_PER_DRAWING facts and MOST_BLOCK_CHARS in the block, the rest counted; every field of the line
    under a spreadsheet cell (32,767 characters); the full list kept in the line's stored data."""
    groups = [f"ZQ-P-{n}" for n in range(9001, 9201)]
    _doc(
        lib,
        "ds_200",
        {1: "\n".join(f"Tag No.: {g} A/B" for g in groups) + "\n"},
        role="SPECIFICATION",
    )
    sha = _doc(lib, "pid_200", {1: ""}, cls="P&ID", title="Invented P&ID big")
    _structured(lib, "pid_200", sha, 1, equipment=["ZQ-P-9001A", "ZQ-P-9001C"])
    got = _facts(lib, "ds_200", {"ds_200", "pid_200"})
    total = len(got.facts)
    assert total > 300
    shown = tag_cross.facts_shown(got, {"pid_200": "O1"})
    assert (
        len(shown) == tag_cross.MOST_FACTS_PER_DRAWING
        and shown[0]["kind"] == tag_cross.MISSING_ON_PAPER
    )  # ranked
    block = tag_cross.facts_block(got, {"pid_200": "O1"})
    assert len(block) < tag_cross.MOST_BLOCK_CHARS + 2_000
    assert (
        f"{total - tag_cross.MOST_FACTS_PER_DRAWING} more fact(s) not shown here"
        in block
    )
    (x,) = _line(lib, "ds_200", {"ds_200", "pid_200"})
    for key, value in x.items():
        assert not isinstance(value, str) or len(value) <= 32_767, key
    assert len(x["comment"]) < 5_000 and x["comment"].count("ZQ-P-") < 40
    assert (
        sum(
            len(v) for v in json.loads(x["code_compare_json"])["facts_by_kind"].values()
        )
        == total
    )


def test_facts_the_ai_judged_are_never_repeated_by_code(lib):
    _pump_sheet(lib)
    sha = _doc(lib, "pid_1", {1: ""}, cls="P&ID")
    _structured(lib, "pid_1", sha, 1, equipment=["ZQ-P-9001A", "ZQ-P-9001C"])
    keys = [f["key"] for f in _facts(lib, "ds_1", {"ds_1", "pid_1"}).facts]
    judged = [{"step": tag_cross.FACTS_STEP, "ok": True, "note": ",".join(keys)}]
    assert _line(lib, "ds_1", {"ds_1", "pid_1"}, judged) == []
    one = [
        {"step": tag_cross.FACTS_STEP, "ok": True, "note": keys[0]}
    ]  # one fact judged: the other is still disclosed
    (x,) = _line(lib, "ds_1", {"ds_1", "pid_1"}, one)
    assert (
        "Drawing check: 1 difference found by code" in x["comment"]
        and "ZQ-P-9001C" in x["comment"]
    )


def test_with_the_switch_off_the_review_output_is_identical(lib, monkeypatch):
    _pump_sheet(lib)
    sha = _doc(lib, "pid_1", {1: ""}, cls="P&ID")
    _structured(lib, "pid_1", sha, 1, equipment=["ZQ-P-9001A", "ZQ-P-9001C"])
    scope = frozenset({"ds_1", "pid_1"})
    on = aim_review_jobs._cross_document(lib, "ds_1", scope, 0, [])
    monkeypatch.setattr(settings, "pid_tag_cross_enabled", False)
    assert (
        tag_cross.drawing_lines(lib, "ds_1", scope, 0) == []
        and _facts(lib, "ds_1", set(scope)).facts == []
    )
    off = aim_review_jobs._cross_document(lib, "ds_1", scope, 0, [])
    assert off == tag_cross.lines(lib, "ds_1", scope, 0)
    assert len(on) == len(off) + 1


def test_a_fault_of_the_drawing_check_keeps_the_tag_lines_and_is_recorded(
    lib, monkeypatch
):
    row = {"line_no": 1, "item_id": tag_cross.ITEM_ID, "label": "Question", "comment": "For ZQ-TAG-1, this paper states 5 bar.",
           "code_note": f"{tag_cross.NOTE}: ZQ-TAG-1"}  # fmt: skip
    monkeypatch.setattr(tag_cross, "lines", lambda *a: [dict(row)])

    def broken(*_a, **_k):
        raise RuntimeError("invented")

    monkeypatch.setattr(tag_cross, "_drawing_lines", broken)
    calls: list = []
    got = aim_review_jobs._cross_document(lib, "ds_1", frozenset({"ds_1"}), 0, calls)
    assert [x["comment"] for x in got] == [row["comment"]]
    assert (
        len(calls) == 1
        and not calls[0].ok
        and "held drawings not applied: RuntimeError" in calls[0].code
    )


# ------------------------------------------------------------------ code checks what the AI wrote, and only flags


def test_check_fact_flags_a_value_that_is_not_codes_and_a_missing_revision():
    fact = {"id": "F1", "kind": tag_cross.DIFFERS, "drawings": ["pid_v"], "tag": "ZQ-XV-9001", "paper_value": "4 in",
            "drawing_values": ['6"'], "drawing_pages": [2]}  # fmt: skip
    ok = tag_cross.check_fact(
        fact, "pid_v", 2, 'ZQ-XV-9001 is 4 in here but 6" on ZQ-PID-100 rev B.'
    )
    assert ok == [
        f"{tag_cross.NOTE_DRAWING} F1 values checked by code against its fact"
    ]
    bad = tag_cross.check_fact(
        fact, "pid_v", 3, 'ZQ-XV-9001 is 4 in here but 8" on the drawing.'
    )
    assert any("drawing value stated is not code's fact" in n for n in bad) and any(
        "page cited" in n for n in bad
    )
    assert tag_cross.check_fact(None, "pid_v", 2, "x")[0].endswith(
        "fact named that is not one this review was given, to be checked"
    )
    assert (
        tag_cross.revision_note(
            {"revision": "B"}, "On ZQ-PID-100 rev B the size is 6 in."
        )
        == ""
    )
    assert "does not name the drawing's revision" in tag_cross.revision_note(
        {"revision": "B"}, "On ZQ-PID-100 the size is 6 in."
    )


def test_document_text_patterns_stay_linear():
    """The patterns this check runs on stored strings (a tag token, a field name, a size, a comment) on 50,000 spaces and an 'x'."""
    junk = " " * 50_000 + "x"
    t0 = time.perf_counter()
    tag_cross._expand(junk)
    tag_cross._category(junk)
    tag_cross._inches(junk, "")
    tag_cross._inches("6", junk)
    tag_cross.revision_note({"revision": "B"}, junk)
    assert time.perf_counter() - t0 < 0.1
