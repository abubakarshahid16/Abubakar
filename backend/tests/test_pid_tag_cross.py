"""P&ID build list item 4 (8 Dec 2026): a datasheet or specification under review checked against the held drawings that share its
equipment tags (`tag_cross.drawing_lines`): the stored structured P&ID readings (`pid_index`) and the drawing's text-layer tags
("text layer only"). Every finding is a Question, never Pass or Fail; an unread drawing page is disclosed, never "missing"; a drawing the
starter may not open is counted, never named. Invented tags, lines and papers only."""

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


def _all(conn, paper: str, readable: set[str]) -> list[dict]:
    return tag_cross.drawing_lines(conn, paper, frozenset(readable), 0)


def _never_pass_or_fail(found: list[dict]) -> None:
    assert found and all(x["label"] == "Question" for x in found)
    assert all(
        "Pass" not in x["comment"].split() and "Fail" not in x["comment"].split()
        for x in found
    )
    assert all(
        x["code_note"].startswith(tag_cross.NOTE) for x in found
    )  # the view hides it from a viewer who may not open the drawing


# ------------------------------------------------------------------ acceptance 1: a missing tag both ways


def test_a_tag_missing_from_the_drawing_and_a_drawing_tag_missing_from_the_paper(lib):
    _pump_sheet(lib)
    sha = _doc(lib, "pid_1", {1: ""}, cls="P&ID", title="Invented P&ID one")
    _structured(lib, "pid_1", sha, 1, equipment=["ZQ-P-9001A", "ZQ-P-9001C"])
    found = _all(lib, "ds_1", {"ds_1", "pid_1"})
    _never_pass_or_fail(found)
    missing = [
        x
        for x in found
        if json.loads(x["code_compare_json"])["result"] == tag_cross.MISSING_ON_DRAWING
    ]
    extra = [
        x
        for x in found
        if json.loads(x["code_compare_json"])["result"] == tag_cross.MISSING_ON_PAPER
    ]
    assert (
        len(missing) == 1
        and "ZQ-P-9001B" in missing[0]["comment"]
        and "Invented P&ID one" in missing[0]["comment"]
    )
    assert len(extra) == 1 and "ZQ-P-9001C" in extra[0]["comment"]
    for x in (missing[0], extra[0]):
        cmp_ = json.loads(x["code_compare_json"])
        assert (
            cmp_["basis"] == tag_cross.LABEL_AI and tag_cross.LABEL_AI in x["comment"]
        )
        assert (
            x["page"] == 1 and "page 1" in x["comment"] and cmp_["drawing_pages"] == [1]
        )  # both pages named
        assert json.loads(x["named_books_json"]) == [
            {"id": "pid_1", "name": "Invented P&ID one"}
        ]
    assert "ZQ-P-9001A" not in " ".join(
        x["comment"] for x in found if "ZQ-P-9001A " in x["comment"]
    )  # the shared tag raises nothing


def test_a_tag_on_the_drawing_text_layer_only_counts_as_found_and_is_labelled(lib):
    _pump_sheet(lib)
    sha = _doc(
        lib,
        "pid_2",
        {1: "ZQ-P-9001A ZQ-P-9001B ZQ-P-9001D"},
        cls="P&ID",
        title="Invented P&ID two",
    )
    _text_tags(lib, "pid_2", sha, 1, ["ZQ-P-9001A", "ZQ-P-9001B", "ZQ-P-9001D"])
    found = _all(lib, "ds_1", {"ds_1", "pid_2"})
    assert [json.loads(x["code_compare_json"])["result"] for x in found] == [
        tag_cross.MISSING_ON_PAPER
    ]
    assert (
        "ZQ-P-9001D" in found[0]["comment"] and "typed text only" in found[0]["comment"]
    )
    assert json.loads(found[0]["code_compare_json"])["text_layer_only"] is True


# ------------------------------------------------------------------ acceptance 2: a size (or line number) that differs


def test_a_size_that_differs_is_a_code_compared_question_and_an_agreeing_line_raises_nothing(
    lib,
):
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
    found = _all(lib, "ds_v", {"ds_v", "pid_v"})
    _never_pass_or_fail(found)
    assert len(found) == 1, [x["comment"] for x in found]
    x = found[0]
    cmp_ = json.loads(x["code_compare_json"])
    assert (
        cmp_["result"] == tag_cross.DIFFERS
        and cmp_["basis"] == tag_cross.LABEL_CODE
        and x["field"] == "size"
    )
    assert (
        "4 in" in x["comment"]
        and '6"' in x["comment"]
        and "page 1" in x["comment"]
        and "page 2" in x["comment"]
    )


def test_a_line_number_that_differs_is_a_question(lib):
    _doc(
        lib,
        "ds_l",
        {1: 'Tag No.: ZQ-XV-9002\nLine No 6"-ZQ-1001-A1\n'},
        role="SPECIFICATION",
    )
    _fact(lib, "ds_l", "line number", '6"-ZQ-1001-A1', "", 1, 'Line No 6"-ZQ-1001-A1')
    sha = _doc(lib, "pid_l", {1: ""}, cls="P&ID", title="Invented P&ID line")
    _structured(
        lib,
        "pid_l",
        sha,
        1,
        valves=[{"tag": "ZQ-XV-9002", "kind": "gate", "line": '6"-ZQ-1002-A1'}],
    )
    found = _all(lib, "ds_l", {"ds_l", "pid_l"})
    assert [x["field"] for x in found] == ["line number"]
    assert (
        "ZQ-1002" in found[0]["comment"]
        and json.loads(found[0]["code_compare_json"])["result"] == tag_cross.DIFFERS
    )


def test_a_size_in_another_unit_family_is_not_compared(lib):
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
    assert _all(lib, "ds_m", {"ds_m", "pid_m"}) == []


# ------------------------------------------------------------------ acceptance 3: an unread drawing page is disclosed, never "missing"


def test_an_unread_drawing_page_is_disclosed_and_the_tag_is_not_called_missing(lib):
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
    found = _all(lib, "ds_1", {"ds_1", "pid_u"})
    assert len(found) == 1
    x = found[0]
    cmp_ = json.loads(x["code_compare_json"])
    assert cmp_["result"] == tag_cross.MISSING_ON_DRAWING and cmp_[
        "unread_drawing_pages"
    ] == {"pid_u": [3]}
    assert (
        "page 3" in x["comment"]
        and "not read" in x["comment"]
        and "not the contractor's omission" in x["comment"]
    )
    assert " is missing" not in x["comment"]


def test_a_drawing_with_no_tag_reading_at_all_raises_no_missing_tag(lib):
    _pump_sheet(lib)
    _doc(
        lib, "pid_n", {1: "", 2: ""}, cls="P&ID"
    )  # named a P&ID, nothing read: it shares no tag, so nothing is said of it
    assert _all(lib, "ds_1", {"ds_1", "pid_n"}) == []


# ------------------------------------------------------------------ acceptance 4: a drawing the starter may not open is counted, never named


def test_a_drawing_the_user_may_not_open_is_counted_never_named(lib):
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
    found = _all(lib, "ds_1", {"ds_1", "pid_ok"})
    blob = json.dumps(found)
    assert (
        "pid_secret" not in blob
        and "ZQ-DWG-7777" not in blob
        and "ZQ-P-9001E" not in blob
    )
    assert found and all(
        "1 more drawing with these tags is closed to you" in x["comment"] for x in found
    )


def test_only_closed_drawings_share_the_tags_one_count_line_names_nothing(lib):
    _pump_sheet(lib)
    sha2 = _doc(
        lib,
        "pid_secret",
        {1: ""},
        cls="P&ID",
        title="Invented closed drawing ZQ-DWG-7777",
    )
    _structured(lib, "pid_secret", sha2, 1, equipment=["ZQ-P-9001A", "ZQ-P-9001E"])
    found = _all(lib, "ds_1", {"ds_1"})
    assert (
        len(found) == 1
        and found[0]["label"] == "Question"
        and "1 held drawing shows" in found[0]["comment"]
    )
    blob = json.dumps(found)
    assert (
        "pid_secret" not in blob
        and "ZQ-DWG-7777" not in blob
        and "ZQ-P-9001E" not in blob
    )
    assert json.loads(found[0]["named_books_json"]) == []


# ------------------------------------------------------------------ the paper's kind, and the way-back switch


def test_a_paper_that_is_not_a_datasheet_or_specification_is_not_checked(lib):
    _doc(lib, "ct_1", {1: "Tag No.: ZQ-P-9001 A/B\n"}, role="CONTRACT_DOCUMENT")
    sha = _doc(lib, "pid_1", {1: ""}, cls="P&ID")
    _structured(lib, "pid_1", sha, 1, equipment=["ZQ-P-9001A", "ZQ-P-9001C"])
    assert _all(lib, "ct_1", {"ct_1", "pid_1"}) == []


def test_with_the_switch_off_the_review_output_is_identical(lib, monkeypatch):
    _pump_sheet(lib)
    sha = _doc(lib, "pid_1", {1: ""}, cls="P&ID")
    _structured(lib, "pid_1", sha, 1, equipment=["ZQ-P-9001A", "ZQ-P-9001C"])
    scope = frozenset({"ds_1", "pid_1"})
    on = aim_review_jobs._cross_document(lib, "ds_1", scope, 0, [])
    monkeypatch.setattr(settings, "pid_tag_cross_enabled", False)
    assert tag_cross.drawing_lines(lib, "ds_1", scope, 0) == []
    off = aim_review_jobs._cross_document(lib, "ds_1", scope, 0, [])
    assert off == tag_cross.lines(
        lib, "ds_1", scope, 0
    )  # exactly the check by tag of before
    assert len(on) == len(off) + 2  # on: the two drawing Questions join the lines


def test_document_text_patterns_stay_linear():
    """The patterns this check runs on stored strings (a tag token, a field name, a size) on 50,000 spaces and an 'x'."""
    junk = " " * 50_000 + "x"
    t0 = time.perf_counter()
    tag_cross._expand(junk)
    tag_cross._category(junk)
    tag_cross._inches(junk, "")
    tag_cross._inches("6", junk)
    assert time.perf_counter() - t0 < 0.1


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


# ------------------------------------------------------------------ review of 29360ea9: revisions, repeats, trains, own item


def test_an_older_revision_of_a_drawing_is_never_compared(lib):
    _doc(
        lib,
        "ds_r",
        {1: "Tag No.: ZQ-XV-9301\nSize 4 in\n"},
        role="CONTRACTOR_SUBMITTAL",
        cls="DATASHEET",
    )
    _fact(lib, "ds_r", "size", "4", "in", 1, "Size 4 in")
    sha_old = _doc(lib, "pid_r0", {1: ""}, cls="P&ID", title="ZQ-PID-100 rev A")
    _structured(
        lib,
        "pid_r0",
        sha_old,
        1,
        valves=[{"tag": "ZQ-XV-9301", "kind": "ball", "size": '6"'}],
    )
    sha_new = _doc(lib, "pid_r1", {1: ""}, cls="P&ID", title="ZQ-PID-100 rev B")
    _structured(
        lib,
        "pid_r1",
        sha_new,
        1,
        valves=[{"tag": "ZQ-XV-9301", "kind": "ball", "size": '4"'}],
    )
    readable = {"ds_r", "pid_r0", "pid_r1"}
    assert [
        json.loads(x["code_compare_json"])["result"]
        for x in _all(lib, "ds_r", readable)
    ] == [tag_cross.DIFFERS]
    with lib:
        lib.execute(
            "UPDATE document_classification SET superseded_by = 'pid_r1' WHERE document_id = 'pid_r0'"
        )
    assert _all(lib, "ds_r", readable) == []  # rev A is replaced by rev B, which agrees


def test_many_tags_missing_from_the_drawing_make_one_question_naming_every_tag(lib):
    tags = [f"ZQ-P-91{n:02d}" for n in range(1, 31)]
    _doc(
        lib,
        "ds_30",
        {1: "\n".join(f"Tag No.: {t}" for t in tags) + "\n"},
        role="SPECIFICATION",
    )
    sha = _doc(lib, "pid_30", {1: ""}, cls="P&ID", title="Invented P&ID thirty")
    _structured(lib, "pid_30", sha, 1, equipment=tags[:2])
    found = _all(lib, "ds_30", {"ds_30", "pid_30"})
    assert (
        len(found) == 1
        and json.loads(found[0]["code_compare_json"])["tags"] == tags[2:]
    )
    assert (
        all(t in found[0]["comment"] for t in tags[2:])
        and "…" not in found[0]["comment"]
    )


def test_value_differences_are_capped_per_drawing_and_the_rest_listed_in_one_line(lib):
    tags = [f"ZQ-XV-94{n:02d}" for n in range(1, 8)]
    _doc(
        lib,
        "ds_7",
        {1: "\n".join(f"Tag No.: {t}\nSize 4 in" for t in tags) + "\n"},
        role="CONTRACTOR_SUBMITTAL",
        cls="DATASHEET",
    )
    for t in tags:
        _fact(lib, "ds_7", "size", "4", "in", 1, "Size 4 in", tag=t)
    sha = _doc(lib, "pid_7", {1: ""}, cls="P&ID")
    _structured(
        lib,
        "pid_7",
        sha,
        1,
        valves=[{"tag": t, "kind": "ball", "size": '6"'} for t in tags],
    )
    found = _all(lib, "ds_7", {"ds_7", "pid_7"})
    assert len(found) == tag_cross.MOST_DIFFERENCES + 1
    last = found[-1]
    assert (
        json.loads(last["code_compare_json"])["tags"]
        == tags[tag_cross.MOST_DIFFERENCES :]
    )
    assert (
        all(t in last["comment"] for t in tags[tag_cross.MOST_DIFFERENCES :])
        and "2 more values" in last["comment"]
    )


def test_a_per_train_sheet_raises_nothing_for_the_other_trains(lib):
    _doc(
        lib,
        "ds_t",
        {1: "Tag No.: ZQ-P-9002A\n"},
        role="CONTRACTOR_SUBMITTAL",
        cls="DATASHEET",
    )
    sha = _doc(lib, "pid_t", {1: ""}, cls="P&ID")
    _structured(lib, "pid_t", sha, 1, equipment=["ZQ-P-9002A", "ZQ-P-9002B"])
    assert _all(lib, "ds_t", {"ds_t", "pid_t"}) == []


def test_drawing_lines_have_their_own_item_and_plain_words(lib):
    _pump_sheet(lib)
    sha = _doc(
        lib, "pid_w", {1: "", 2: "ZQ-P-9001A"}, cls="P&ID", title="Invented P&ID words"
    )
    _structured(lib, "pid_w", sha, 1, equipment=["ZQ-P-9001C"])
    _text_tags(lib, "pid_w", sha, 2, ["ZQ-P-9001A"])
    found = _all(lib, "ds_1", {"ds_1", "pid_w"})
    assert found and all(
        x["item_id"] == tag_cross.ITEM_ID_DRAWING != tag_cross.ITEM_ID for x in found
    )
    blob = " ".join(x["comment"] for x in found)
    assert (
        "page 2 was read from typed text only; a tag drawn as a picture is not seen there"
        in blob
    )
    for gone in ("text layer only (text layer only)", "checksum", "two stored values"):
        assert gone not in blob
