"""A P&ID page read as structured items with where each stands (`app.pid_reading`; owner acceptance item 1, 7 Dec 2026, gap W16).

Every drawing here is INVENTED: a vector sheet drawn with PyMuPDF (from `test_pid_graph.pid`) and a picture-only sheet drawn with PIL
(a pump, two valves, an instrument bubble, a line label). A thread plays the connected Claude app as a FAKE VISION MODEL: for each
part of the page it answers the invented items that stand inside that part, with their boxes on the part's picture (0-1000). No
network, no Claude API, USD 0.

Acceptance points:
  R1 tiling: overlapping parts cover the sheet, bounded in number; a box on a part is turned into page points;
  R2 merge by tag: one tag seen in two overlapping parts is ONE item with one box; far apart it is one item with `also_at`;
  R3 code checks: a tag in the page's text layer is "confirmed in text" (the text layer's box taken); a picture tag missing from a
     page that HAS a text layer is "unsure"; with no text layer it says so, and the recognised text (OCR) confirms without a box;
  R4 a connection whose ends are not both read items (or whose reader was not sure) is "unsure", with why; flow only from an arrow;
  R5 end to end: consent first, one request a part through the app (never the API), each with one picture; stored per page and file
     (a new file is not served the old reading); the page API returns items with page and box and answers line / upstream / loop;
  R6 access: a caller who may not read the document gets the SAME 404 as a missing one; chat's tool says "not found" alike;
  R7 the way back (switch off): nothing read, stored, served, offered to chat or given to a review; Local only (a run barred to this
     computer) and no app connected: nothing is sent, code's part alone is kept and says why;
  R8 the review gets a stored reading as a labelled READING of its page (page and box), never the paper's text, never a verdict.
"""

from __future__ import annotations

import io
import json
import threading
import time
from types import SimpleNamespace

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import access, chat_tools, claude_host, review_engine
from app import drawing_pictures as DPIC
from app import pid_reading as R
from app.aim_review import host_queue
from app.aim_review import parts as AP
from app.aim_review import pid_pages as PP
from app.config import settings
from tests.test_aim_method_helpers import _doc, open_aim_db
from tests.test_pid_graph import pid as vector_pid

A3 = (0.0, 0.0, 1191.0, 842.0)
#: The invented items of the picture sheet, in page points (as drawn on the A3 sheet below).
ITEMS = {
    "equipment": [{"tag": "P-901", "kind": "pump", "at": (150, 400, 230, 420)}],
    "valves": [{"tag": "XV-911", "kind": "gate", "size": '4"', "line": '4"-P-9001-B2', "at": (420, 360, 500, 380)},
               {"tag": "XV-912", "kind": "globe", "size": '4"', "line": '4"-P-9001-B2', "at": (820, 360, 900, 380)}],
    "instruments": [{"tag": "FT-951", "function": "flow transmitter", "loop": "951", "at": (620, 200, 690, 220)}],
    "lines": [{"tag": '4"-P-9001-B2', "size": '4"', "spec": "B2", "service": "process", "at": (560, 395, 760, 415)}],
}  # fmt: skip
CONNECTIONS = [
    {
        "from": "P-901",
        "to": "XV-911",
        "line": '4"-P-9001-B2',
        "flow_shown": True,
        "sure": True,
    },
    {
        "from": "XV-911",
        "to": "XV-912",
        "line": '4"-P-9001-B2',
        "flow_shown": True,
        "sure": True,
    },
    {
        "from": "XV-912",
        "to": "TK-999",
        "line": '4"-P-9001-B2',
        "flow_shown": False,
        "sure": True,
    },  # TK-999 is read nowhere
]


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.fixture
def lane(tmp_path, monkeypatch):
    root = tmp_path / "mcp_lane"
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "library_pictures_enabled", True)
    monkeypatch.setattr(settings, "pid_vision_reading_enabled", True)
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: root)
    host_queue.touch_alive(root)
    return root


def _picture_sheet() -> bytes:
    """An invented P&ID drawn with PIL as a picture: pump, two valves, an instrument bubble, a line label."""
    from PIL import Image, ImageDraw

    scale = 2
    im = Image.new("RGB", (int(A3[2]) * scale, int(A3[3]) * scale), "white")
    d = ImageDraw.Draw(im)
    s = lambda *v: [x * scale for x in v]  # noqa: E731
    d.ellipse(s(160, 330, 220, 390), outline="black", width=3)
    d.line(s(220, 360, 440, 360), fill="black", width=3)
    d.polygon(s(440, 350, 480, 370, 480, 350, 440, 370), outline="black")
    d.line(s(480, 360, 840, 360), fill="black", width=3)
    d.polygon(s(840, 350, 880, 370, 880, 350, 840, 370), outline="black")
    d.ellipse(s(630, 150, 680, 200), outline="black", width=3)
    d.line(s(655, 200, 655, 360), fill="black", width=2)
    for item in [i for name in ITEMS for i in ITEMS[name]]:
        d.text(s(item["at"][0], item["at"][1]), item["tag"], fill="black")
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def _picture_paper(conn, tmp_path, doc="doc_pr1"):
    path = tmp_path / f"{doc}.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page(width=A3[2], height=A3[3])
    page.insert_image(page.rect, stream=_picture_sheet())
    pdf.save(str(path))
    with conn:
        _doc(conn, doc, f"{doc}.pdf", "CONTRACTOR_SUBMITTAL", {1: ""})
        conn.execute(
            "UPDATE documents SET stored_path = ? WHERE id = ?", (str(path), doc)
        )
    return doc


def _vector_paper(conn, tmp_path, doc="doc_pr2"):
    path = tmp_path / f"{doc}.pdf"
    pdf = pymupdf.open()
    vector_pid(pdf.new_page(width=A3[2], height=A3[3]))
    pdf.save(str(path))
    with pymupdf.open(str(path)) as opened:
        text = opened[0].get_text()
    with conn:
        _doc(conn, doc, f"{doc}.pdf", "CONTRACTOR_SUBMITTAL", {1: text})
        conn.execute(
            "UPDATE documents SET stored_path = ? WHERE id = ?", (str(path), doc)
        )
    return doc


def _fake_vision(root, seen, *, sure=True):
    """A thread playing the connected Claude app as a vision model: for part k it answers the invented items inside that part."""
    stop = threading.Event()
    boxes = R.tile_boxes(A3)

    def answer(req) -> dict:
        k = int(str(req["material"]).split("part ", 1)[1].split(" ", 1)[0])
        tx0, ty0, tx1, ty1 = boxes[k - 1]
        out = {name: [] for name in R.LISTS}
        for name, items in ITEMS.items():
            for item in items:
                x0, y0, x1, y1 = item["at"]
                if x0 >= tx0 and x1 <= tx1 and y0 >= ty0 and y1 <= ty1:
                    box = [(x0 - tx0) / (tx1 - tx0) * 1000, (y0 - ty0) / (ty1 - ty0) * 1000,
                           (x1 - tx0) / (tx1 - tx0) * 1000, (y1 - ty0) / (ty1 - ty0) * 1000]  # fmt: skip
                    out[name].append(
                        {
                            **{k2: v for k2, v in item.items() if k2 != "at"},
                            "box": box,
                            "sure": sure,
                        }
                    )
        out["connections"] = CONNECTIONS if k == 1 else []
        out["flow_summary"] = (
            "Invented: the pump sends the fluid through two valves." if k == 1 else ""
        )
        return out

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            seen.append({**req, "_images": host_queue.images_of(root, req)})
            host_queue.submit_answer(
                root, req["id"], json.dumps(answer(req)), "invented-model"
            )

    threading.Thread(target=loop, daemon=True).start()
    return stop


def _consents(conn, doc):
    DPIC.ensure(conn)
    return [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM picture_reading_consent WHERE document_id = ?", (doc,)
        )
    ]


# ------------------------------------------------------------------ R1, R2: tiling and merge


def test_r1_parts_cover_the_sheet_overlap_and_are_bounded():
    for rect in (A3, (0, 0, 2384, 1684), (0, 0, 842, 595), (0, 0, 9000, 6000)):
        boxes = R.tile_boxes(rect)
        assert 1 <= len(boxes) <= R.MAX_TILES
        assert (
            min(b[0] for b in boxes) == rect[0] and max(b[2] for b in boxes) == rect[2]
        )
        assert (
            min(b[1] for b in boxes) == rect[1] and max(b[3] for b in boxes) == rect[3]
        )
        if len(boxes) > 1:
            assert (
                boxes[0][2] > boxes[1][0]
            )  # neighbours overlap: a tag cut at one edge is whole in the next
    assert R.to_page([500, 500, 1000, 1000], (100, 200, 300, 400)) == [
        200.0,
        300.0,
        300.0,
        400.0,
    ]
    assert (
        R.to_page([1, 2, 3], (0, 0, 10, 10)) is None
        and R.to_page([0, 0, 5000, 10], (0, 0, 10, 10)) is None
    )


def test_r2_one_tag_in_two_overlapping_parts_is_one_item_and_far_apart_it_is_also_at():
    left, right = (0.0, 0.0, 600.0, 842.0), (540.0, 0.0, 1191.0, 842.0)
    # the same tag stands in the overlap (page x 560-590): each part gives it on its own picture
    a = {
        "valves": [
            {
                "tag": "XV-1",
                "box": [933.3, 100, 983.3, 120],
                "sure": True,
                "kind": "gate",
            }
        ]
    }
    b = {"valves": [{"tag": "xv 1", "box": [30.7, 100, 76.8, 120], "sure": True, "size": '2"'}],
         "equipment": [{"tag": "P-1", "box": [900, 900, 950, 950], "sure": True}]}  # fmt: skip
    c = {"equipment": [{"tag": "P-1", "box": [10, 10, 50, 50], "sure": True}]}
    got = R.merge([(left, a), (right, b), (left, c)], A3, 4)
    assert len(got["valves"]) == 1
    v = got["valves"][0]
    assert (
        v["tag"] == "XV-1"
        and v["kind"] == "gate"
        and v["size"] == '2"'
        and v["also_at"] == []
    )
    assert (
        555 <= v["box"][0] <= 565 and 585 <= v["box"][2] <= 595
    )  # page points, joined across the parts
    p = got["equipment"][0]
    assert (
        len(got["equipment"]) == 1 and len(p["also_at"]) == 1
    )  # the same tag far apart on the sheet: one item, two places


# ------------------------------------------------------------------ R3, R4: what code checks


def _tag(tag, rect, kind="equipment"):
    return SimpleNamespace(tag=tag, rect=rect, kind=kind)


def test_r3_text_layer_confirms_and_gives_its_box_a_missing_tag_is_unsure_and_ocr_confirms_without_a_box():
    picture = {"equipment": [{"tag": "P-901", "box": [1, 1, 2, 2], "also_at": [], "sure": True, "source": R.FROM_PICTURE},
                             {"tag": "P-902", "box": [5, 5, 6, 6], "also_at": [], "sure": True, "source": R.FROM_PICTURE}],
               "valves": [{"tag": "FV-7", "box": [9, 9, 10, 10], "also_at": [], "sure": True, "source": R.FROM_PICTURE}],
               "connections": [], "flow_summary": ""}  # fmt: skip
    checked = R.check(
        R.combine(R.code_items([], None), picture),
        3,
        [_tag("P-901", (10, 20, 30, 40))],
        ["P-901", "FV", "7"],
        True,
    )
    by = {i["tag"]: i for name in R.LISTS for i in checked[name]}
    assert (
        by["P-901"]["text_check"] == R.CONFIRMED
        and by["P-901"]["box"] == [10, 20, 30, 40]
        and by["P-901"]["confidence"] == R.READ
    )
    assert by["P-901"]["picture_box"] == [1, 1, 2, 2] and by["P-901"]["page"] == 3
    assert (
        by["FV-7"]["text_check"] == R.CONFIRMED
    )  # printed as two words in a bubble: joined neighbours count
    assert (
        by["P-902"]["text_check"] == R.NOT_IN_TEXT
        and by["P-902"]["confidence"] == R.UNSURE
    )
    scan = {
        "equipment": [
            {"tag": "P-902", "box": None, "also_at": [], "sure": True},
            {"tag": "P-903", "box": None, "also_at": [], "sure": True},
        ]
    }
    checked = R.check(
        R.combine(R.code_items([], None), scan),
        1,
        [],
        [],
        False,
        ocr_text="pump P-902 suction",
    )
    by = {i["tag"]: i for i in checked["equipment"]}
    assert (
        by["P-902"]["text_check"] == R.CONFIRMED_OCR
        and by["P-903"]["text_check"] == R.NO_TEXT_LAYER
    )
    assert (
        by["P-903"]["confidence"] == R.READ
    )  # no text layer to contradict it: the reader's own confidence stands


def test_r4_a_connection_whose_ends_are_not_both_read_items_is_unsure_and_flow_only_from_an_arrow():
    picture = {"equipment": [{"tag": "P-1", "box": [0, 0, 1, 1], "also_at": [], "sure": True}],
               "valves": [{"tag": "XV-2", "box": [5, 0, 6, 1], "also_at": [], "sure": True},
                          {"tag": "XV-3", "box": [9, 0, 10, 1], "also_at": [], "sure": False}],
               "connections": [{"from": "P-1", "to": "XV-2", "line": "L", "flow_shown": True, "sure": True},
                               {"from": "XV-2", "to": "XV-3", "line": "L", "flow_shown": False, "sure": True},
                               {"from": "XV-2", "to": "XV-404", "line": "L", "flow_shown": False, "sure": True},
                               {"from": "P-1", "to": "XV-2", "line": "M", "flow_shown": False, "sure": False}],
               "flow_summary": ""}  # fmt: skip
    got = R.check(R.combine(R.code_items([], None), picture), 2, [], [], False)
    c = got["connections"]
    assert (c[0]["confidence"], c[0]["flow"]) == (R.READ, "P-1 -> XV-2") and c[0][
        "box"
    ] == [0, 0, 6, 1]
    assert (
        c[1]["confidence"] == R.UNSURE and "not a read item" in c[1]["why"]
    )  # XV-3 itself is unsure
    assert (
        c[2]["confidence"] == R.UNSURE and c[2]["flow"] == R.FLOW_NOT_SHOWN
    )  # XV-404 is read nowhere
    assert (
        c[3]["confidence"] == R.UNSURE
        and c[3]["why"] == "the reader was not sure of it"
    )


def test_r3_code_reads_a_vector_drawing_alone_tags_confirmed_in_text_connections_along_lines(
    aim_db, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "pid_vision_reading_enabled", True)
    doc = _vector_paper(aim_db, tmp_path)
    got = R.read_page(doc, 1)  # no app connected: code's part alone
    assert got["state"] == R.CODE_ONLY
    reading = R.stored(aim_db, doc, 1)["reading"]
    tags = {i["tag"]: (name, i) for name in R.LISTS for i in reading[name]}
    assert {"P-101", "XV-201", "V-301", "PSV-9401", "PT-101", '2"-P-0001-A1'} <= set(
        tags
    )
    assert (
        tags["XV-201"][0] == "valves"
        and tags["PSV-9401"][0] == "valves"
        and tags["PT-101"][0] == "instruments"
    )
    assert (
        tags["PT-101"][1]["loop"] == "101"
        and "pressure transmitter" in tags["PT-101"][1]["function"]
    )
    assert tags['2"-P-0001-A1'][1]["size"] == '2"'
    assert all(
        i["text_check"] == R.CONFIRMED and len(i["box"]) == 4 and i["page"] == 1
        for _n, i in tags.values()
    )
    joins = {(c["from"], c["to"]) for c in reading["connections"]}
    assert ("P-101", "XV-201") in joins or ("XV-201", "P-101") in joins
    assert all(c["flow"] == R.FLOW_NOT_READ_BY_CODE for c in reading["connections"])
    # code alone made it: its own label, never "AI reading of the picture" (reviewer A, #2195)
    assert reading["label"] == "read from the drawing's text by code, to be checked"
    said = R.as_text(reading)
    assert said.startswith(
        "STRUCTURED READING OF THE DRAWING, page 1, read from the drawing's text by code, to be checked"
    )
    assert "AI reading" not in said
    paper = SimpleNamespace(readings={}, read_spans=[], pages={1: ""})
    PP.add_items(aim_db, doc, paper)
    assert paper.read_spans[0][2] == PP.FROM_DRAWING_TEXT


# ------------------------------------------------------------------ R5: end to end through the app


def test_r5_consent_first_one_request_a_part_merged_checked_stored_and_served(
    aim_db, tmp_path, lane
):
    doc = _picture_paper(aim_db, tmp_path)
    seen = []
    stop = _fake_vision(lane, seen)
    try:
        got = R.read_page(doc, 1)
    finally:
        stop.set()
    boxes = R.tile_boxes(A3)
    assert got["state"] == R.DONE, got
    assert len(seen) == len(boxes) and all(len(r["_images"]) == 1 for r in seen)
    assert all(
        r["feature"] == claude_host.LIBRARY and r["lane"] == host_queue.TASK_LANE
        for r in seen
    )
    assert R.NOTE in seen[0]["instructions"] and sorted(
        seen[0]["answer_keys"]
    ) == sorted(R.SCHEMA["required"])
    assert [(c["who"], c["why"]) for c in _consents(aim_db, doc)] == [
        ("sign-in off", R.WHY_PID)
    ]
    reading = R.stored(aim_db, doc, 1)["reading"]
    tags = {i["tag"]: i for name in R.LISTS for i in reading[name]}
    assert set(tags) == {"P-901", "XV-911", "XV-912", "FT-951", '4"-P-9001-B2'}
    for (
        name,
        items,
    ) in ITEMS.items():  # each item where it was drawn, in page points, within a point
        for item in items:
            assert all(
                abs(a - b) <= 1.0
                for a, b in zip(tags[item["tag"]]["box"], item["at"], strict=True)
            ), item["tag"]
            assert (
                tags[item["tag"]]["text_check"] == R.NO_TEXT_LAYER
                and tags[item["tag"]]["source"] == R.FROM_PICTURE
            )
    assert tags["XV-911"]["size"] == '4"' and tags["FT-951"]["loop"] == "951"
    assert R.counts(reading)["connections"] == 3 and R.counts(reading)["unsure"] == 1
    assert reading["picture"].startswith(
        f"picture read in {len(boxes)} of {len(boxes)}"
    )

    from app.main import app

    client = TestClient(app)
    body = client.get(f"/api/documents/{doc}/pages/1/pid").json()
    assert body["label"] == R.LABEL and body["counts"]["valves"] == 2
    on_line = client.get(
        f"/api/documents/{doc}/pages/1/pid", params={"line": '4"-P-9001-B2'}
    ).json()["answer"]
    assert {i["tag"] for i in on_line["items"]} >= {
        "XV-911",
        "XV-912",
        "P-901",
    } and all(i["box"] for i in on_line["items"])
    up = client.get(
        f"/api/documents/{doc}/pages/1/pid", params={"upstream": "XV-912"}
    ).json()["answer"]
    assert [i["tag"] for i in up["upstream"]] == [
        "XV-911",
        "P-901",
    ]  # along the read arrows only
    assert [(c["from"], c["to"]) for c in up["joined_direction_not_read"]] == [
        ("XV-912", "TK-999")
    ]
    loop = client.get(
        f"/api/documents/{doc}/pages/1/pid", params={"loop": "951"}
    ).json()["answer"]
    assert [i["tag"] for i in loop["instruments"]] == ["FT-951"] and loop[
        "instruments"
    ][0]["page"] == 1
    assert (
        client.get(
            f"/api/documents/{doc}/pages/1/pid", params={"bogus": "1"}
        ).status_code
        == 422
    )
    with aim_db:  # a new file of the document: the old reading is never served
        aim_db.execute("UPDATE documents SET sha256 = 'another' WHERE id = ?", (doc,))
    assert R.stored(aim_db, doc, 1) is None
    assert (
        client.get(f"/api/documents/{doc}/pages/1/pid").json()["state"]
        == "not read yet"
    )


def test_r5_an_unsure_reader_makes_every_item_and_connection_unsure(
    aim_db, tmp_path, lane
):
    doc = _picture_paper(aim_db, tmp_path)
    seen = []
    stop = _fake_vision(lane, seen, sure=False)
    try:
        R.read_page(doc, 1)
    finally:
        stop.set()
    reading = R.stored(aim_db, doc, 1)["reading"]
    assert all(i["confidence"] == R.UNSURE for name in R.LISTS for i in reading[name])
    assert all(c["confidence"] == R.UNSURE for c in reading["connections"])


def test_r5_the_drawing_tool_is_offered_on_the_app_lane_only(monkeypatch):
    from app import chat_claude_first

    monkeypatch.setattr(settings, "pid_vision_reading_enabled", True)

    def names(parts):
        return {
            t["name"]
            for t in chat_claude_first._available_tools(web_enabled=False, parts=parts)
        }

    assert "query_drawing" in names(True) and "query_drawing" not in names(
        False
    )  # the Claude API request keeps its shape


def test_r5_the_chat_tool_answers_from_the_stored_reading_as_context_with_page_and_box(
    aim_db, tmp_path, lane
):
    doc = _picture_paper(aim_db, tmp_path)
    seen = []
    stop = _fake_vision(lane, seen)
    try:
        R.read_page(doc, 1)
    finally:
        stop.set()
    run, image = chat_tools.dispatch("query_drawing", {"document_id": doc, "page": 1, "line": '4"-P-9001-B2'},
                                     allowed_document_ids=frozenset({doc}), pages_used=[], parts_allowed=True)  # fmt: skip
    assert (
        image is None
        and run.ok
        and run.sources_added == []
        and run.context_documents == [doc]
    )
    assert (
        R.LABEL in run.context[0]
        and "XV-911" in run.context[0]
        and '"box"' in run.context[0]
    )
    whole, _ = chat_tools.dispatch("query_drawing", {"document_id": doc, "page": 1}, allowed_document_ids=frozenset({doc}),
                                   pages_used=[], parts_allowed=True)  # fmt: skip
    assert "valve XV-911" in whole.context[0] and "box" in whole.context[0]


# ------------------------------------------------------------------ R6: access


def test_r6_a_caller_who_may_not_read_the_document_gets_the_same_404_as_a_missing_one(
    aim_db, tmp_path, lane
):
    doc = _picture_paper(aim_db, tmp_path)
    seen = []
    stop = _fake_vision(lane, seen)
    try:
        R.read_page(doc, 1)
    finally:
        stop.set()
    from app.main import app

    outsider = SimpleNamespace(
        may_read=lambda d: False, is_admin=False, user_id="someone-else"
    )
    app.dependency_overrides[access.current_scope] = lambda: outsider
    try:
        client = TestClient(app)
        hidden = client.get(f"/api/documents/{doc}/pages/1/pid")
        missing = client.get("/api/documents/doc_nowhere/pages/1/pid")
        assert hidden.status_code == missing.status_code == 404
        assert hidden.json()["detail"]["message"] == missing.json()["detail"]["message"]
        assert client.post(f"/api/documents/{doc}/pages/1/pid/read").status_code == 404
    finally:
        app.dependency_overrides.pop(access.current_scope, None)
    run, _ = chat_tools.dispatch("query_drawing", {"document_id": doc, "page": 1}, allowed_document_ids=frozenset({"doc_other"}),
                                 pages_used=[], parts_allowed=True)  # fmt: skip
    assert not run.ok and run.note == chat_tools.NOT_FOUND and not run.context


# ------------------------------------------------------------------ R7: the way back, Local only, no app


def test_r7_switch_off_nothing_is_read_stored_served_offered_or_given_to_a_review(
    aim_db, tmp_path, lane, monkeypatch
):
    doc = _picture_paper(aim_db, tmp_path)
    monkeypatch.setattr(settings, "pid_vision_reading_enabled", False)
    seen = []
    stop = _fake_vision(lane, seen)
    try:
        assert "skipped" in R.read_page(doc, 1)
    finally:
        stop.set()
    assert (
        seen == [] and _consents(aim_db, doc) == [] and R.stored(aim_db, doc, 1) is None
    )
    from app import chat_claude_first
    from app.main import app

    assert TestClient(app).get(f"/api/documents/{doc}/pages/1/pid").status_code == 404
    assert "query_drawing" not in {
        t["name"]
        for t in chat_claude_first._available_tools(web_enabled=False, parts=True)
    }
    run, _ = chat_tools.dispatch(
        "query_drawing",
        {"document_id": doc, "page": 1},
        allowed_document_ids=frozenset({doc}),
        pages_used=[],
        parts_allowed=True,
    )
    assert not run.ok
    paper = SimpleNamespace(readings={}, read_spans=[], pages={1: ""})
    PP.add_items(aim_db, doc, paper)
    assert paper.readings == {} and paper.read_spans == []


def test_r7_local_only_and_no_app_send_nothing_and_keep_codes_part_saying_why(
    aim_db, tmp_path, lane, monkeypatch
):
    doc = _vector_paper(aim_db, tmp_path)
    seen = []
    stop = _fake_vision(lane, seen)
    try:
        with review_engine.barring():
            got = R.read_page(doc, 1)
    finally:
        stop.set()
    assert (
        seen == []
        and got["state"] == R.CODE_ONLY
        and got["picture"] == review_engine.BARRED_WORDS
    )
    assert (
        _consents(aim_db, doc) == []
    )  # nothing was going to be handed over: no consent record either
    assert R.stored(aim_db, doc, 1)["method"] == "code"
    monkeypatch.setattr(
        claude_host, "queue_dir", lambda data_dir=None: tmp_path / "no_app_here"
    )
    got = R.read_page(doc, 1)
    assert got["state"] == R.CODE_ONLY and "connected" in got["picture"]


# ------------------------------------------------------------------ R8: the review


def test_r8_the_review_gets_the_stored_items_as_a_labelled_reading_with_page_and_box_never_a_verdict(
    aim_db, tmp_path, lane
):
    doc = _picture_paper(aim_db, tmp_path)
    seen = []
    stop = _fake_vision(lane, seen)
    try:
        R.read_page(doc, 1)
    finally:
        stop.set()
    paper = SimpleNamespace(readings={}, read_spans=[], pages={1: ""}, unread=[])
    PP.add_items(aim_db, doc, paper)
    said = paper.readings[1]
    assert said.startswith(
        "STRUCTURED READING OF THE DRAWING, page 1, AI reading of the drawing, to be checked"
    )
    assert "valve XV-911" in said and "box 420,360,500,380" in said
    assert paper.read_spans == [(1, said, PP.FROM_DRAWING)] and paper.pages == {
        1: ""
    }  # never the paper's own text
    line = {"label": "Met", "quote_unverified": "valve XV-911", "page": 1, "code": ""}
    out = AP.qualify(line, paper)
    assert (
        out["label"] == "Question"
        and out["page"] == 1
        and PP.FROM_DRAWING in out["code"]
    )


# ------------------------------------------------------------------ reviewer A of #2195: plants no test caught


def test_a1_a_blocked_file_is_never_read_or_sent_by_the_picture_part(
    aim_db, tmp_path, lane
):
    from tests.test_wp007_tq_material import _mark

    doc = _picture_paper(aim_db, tmp_path, doc="doc_pid_marked")
    _mark("doc_pid_marked")
    seen = []
    stop = _fake_vision(lane, seen)
    try:
        got = R.read_page(doc, 1)
    finally:
        stop.set()
    assert (
        seen == [] and _consents(aim_db, doc) == []
    )  # nothing handed over, no consent written for it
    assert got["state"] == R.CODE_ONLY and got["picture"].startswith("blocked")


def test_a2_read_now_by_a_reader_who_is_not_an_administrator_is_refused(
    aim_db, tmp_path, lane, monkeypatch
):
    from app.main import app

    doc = _picture_paper(aim_db, tmp_path)
    started = []
    monkeypatch.setattr(R, "read_later", lambda *a, **k: started.append(a) or True)
    reader = SimpleNamespace(
        may_read=lambda d: True, is_admin=False, user_id="a-reader"
    )
    app.dependency_overrides[access.current_scope] = lambda: reader
    try:
        assert (
            TestClient(app).post(f"/api/documents/{doc}/pages/1/pid/read").status_code
            == 403
        )
    finally:
        app.dependency_overrides.pop(access.current_scope, None)
    assert started == []
    admin = SimpleNamespace(may_read=lambda d: True, is_admin=True, user_id="an-admin")
    app.dependency_overrides[access.current_scope] = lambda: admin
    try:
        assert (
            TestClient(app)
            .post(f"/api/documents/{doc}/pages/1/pid/read")
            .json()["started"]
            is True
        )
    finally:
        app.dependency_overrides.pop(access.current_scope, None)
    assert len(started) == 1


def _read_picture_paper(aim_db, tmp_path, lane):
    doc = _picture_paper(aim_db, tmp_path)
    seen = []
    stop = _fake_vision(lane, seen)
    try:
        R.read_page(doc, 1)
    finally:
        stop.set()
    return doc


def test_a3_a_paper_the_send_gate_refuses_is_left_out_and_nothing_of_it_handed_over(
    aim_db, tmp_path, lane
):
    doc = _read_picture_paper(aim_db, tmp_path, lane)
    run, image = chat_tools.dispatch("query_drawing", {"document_id": doc, "page": 1}, allowed_document_ids=frozenset({doc}),
                                     pages_used=[], may_send=lambda ids: set(), parts_allowed=True)  # fmt: skip
    assert image is None and not run.ok and run.label == chat_tools.LEFT_OUT_LABEL
    assert run.context == [] and run.left_out_documents == [doc]
    assert "query_drawing" in chat_tools.DOCUMENT_TOOLS


def test_a4_the_drawing_tool_is_served_only_on_the_app_lane(aim_db, tmp_path, lane):
    doc = _read_picture_paper(aim_db, tmp_path, lane)
    run, _ = chat_tools.dispatch("query_drawing", {"document_id": doc, "page": 1}, allowed_document_ids=frozenset({doc}),
                                 pages_used=[], parts_allowed=False)  # fmt: skip
    assert not run.ok and run.note == chat_tools.NO_DRAWING_TOOL and run.context == []
    ok, _ = chat_tools.dispatch("query_drawing", {"document_id": doc, "page": 1}, allowed_document_ids=frozenset({doc}),
                                pages_used=[], parts_allowed=True)  # fmt: skip
    assert ok.ok and "AI reading of the picture, to be checked" in ok.context[0]


# ------------------------------------------------------------------ reviewer A delta and reviewer B of #2195


def test_b1_a_code_only_listing_in_chat_is_context_with_its_code_mark_never_a_numbered_source(
    aim_db, tmp_path, monkeypatch
):
    from app import chat_agentic

    monkeypatch.setattr(settings, "pid_vision_reading_enabled", True)
    doc = _vector_paper(aim_db, tmp_path)
    R.read_page(doc, 1)  # no app: code's part alone
    loop = chat_agentic.ChatInvestigation(
        "k-pid",
        "what is on page 1?",
        readable=frozenset({doc}),
        selected=frozenset({doc}),
    )
    said = loop.tool_page(aim_db, {"document_id": doc, "page": 1})
    # the page's own text may be a source; the listing never is, nor is it kept as the document's own words
    assert not any("STRUCTURED READING" in x["text"] for x in loop.sources)
    assert not any("STRUCTURED READING" in p["text"] for p in loop.passages.values())
    listing = [
        c
        for c in loop.context
        if c["raw"].startswith("STRUCTURED READING OF THE DRAWING")
    ]
    assert len(listing) == 1 and listing[0]["ai_reading"] is True
    assert (
        R.CODE_LABEL in listing[0]["label"]
        and "AI reading of the picture" not in listing[0]["label"]
    )
    assert "C1" in said


def test_b2_a_document_with_no_checksum_matches_no_stored_reading(
    aim_db, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "pid_vision_reading_enabled", True)
    doc = _vector_paper(aim_db, tmp_path)
    with aim_db:
        aim_db.execute("UPDATE documents SET sha256 = '' WHERE id = ?", (doc,))
    R.read_page(doc, 1)  # stored under the empty checksum
    assert R.stored(aim_db, doc, 1) is None and R.pages_of(aim_db, doc) == []
    with aim_db:
        aim_db.execute("PRAGMA ignore_check_constraints = ON")
        aim_db.execute(
            "UPDATE pid_drawing_readings SET file_sha256 = 'x' WHERE document_id = ?",
            (doc,),
        )
    assert R.stored(aim_db, doc, 1) is None


def test_b3_upstream_follows_read_connections_only_and_lists_unsure_ones_apart():
    reading = {"equipment": [{"tag": "P-1", "page": 1, "box": [0, 0, 1, 1], "confidence": R.READ}],
               "valves": [{"tag": "XV-2", "page": 1, "box": [5, 0, 6, 1], "confidence": R.READ},
                          {"tag": "XV-3", "page": 1, "box": [9, 0, 10, 1], "confidence": R.UNSURE}],
               "instruments": [], "lines": [],
               "connections": [{"from": "P-1", "to": "XV-2", "flow": "P-1 -> XV-2", "confidence": R.READ},
                               {"from": "XV-3", "to": "P-1", "flow": "XV-3 -> P-1", "confidence": R.UNSURE}]}  # fmt: skip
    up = R.upstream_of(reading, "XV-2")
    assert [i["tag"] for i in up["upstream"]] == [
        "P-1"
    ]  # the unsure XV-3 -> P-1 is never followed
    assert [(c["from"], c["to"]) for c in up["unsure_not_followed"]] == [
        ("XV-3", "P-1")
    ]
    assert up["joined_direction_not_read"] == []
