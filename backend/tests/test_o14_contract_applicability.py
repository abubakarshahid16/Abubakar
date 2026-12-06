"""Owner's correction C.4 (6 Dec 2026), as kept after five review rounds of #2145: how MANY contract parts a contractor paper's review
reads (a stated cap of six on the Claude API and the local model; on the connected Claude app every part that applies while its text,
as the run reads it, fits the lane's own size; every cut said as "N of M"), the route of every part on every row of the run's record,
and one plain sentence in the plan and the record: parts are found by the paper's own references, its equipment tag and its contract
package only; parts that apply by subject are not looked for yet (word matching could not decide that; a meaning-based check is the
next PR). C.5 is in test_o14_contract_part_role.py.

Invented documents, tags and words only: no client identifier, no real text. Each rule has a test that a planted fault breaks."""

from __future__ import annotations

import json

import pytest

from app.aim_review import contract_reqs as CR
from tests.test_aim_method_helpers import BOOK_A, BOOK_B, PAPER, _doc, open_aim_db
from tests.test_o14_contract_requirements import _model, _run, _shown

LISTED = frozenset({BOOK_A, BOOK_B})
TAG = "QZ-PMP-5520"  # the paper's invented recorded equipment tag
TAGGED = [f"doc_ca_tag{n}" for n in range(9)]  # nine invented parts that name the tag
FIRST = TAGGED[0]
ABOUT = "doc_ca_about"  # states requirements about the paper's kind of equipment, names no tag, cited by nothing
ABOUT_PAGES = {
    1: "TECHNICAL SPECIFICATION FOR ROTATING ITEMS\n1 Scope\nThis specification covers invented rotating items.\n",
    2: "2.1 Pumps shall have a minimum continuous flow.\n2.2 Each pump shall carry a steel nameplate.\n",
}


@pytest.fixture
def conn(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.fixture
def world(conn):
    with conn:
        for n, d in enumerate(TAGGED):
            _doc(conn, d, f"{d}.pdf", "CONTRACT_DOCUMENT",
                 {1: f"EQUIPMENT SCHEDULE {n}\n", 2: f"Item {TAG}: invented row {n} of the schedule, see clause {n}.\n" * (n + 1)})  # fmt: skip
        _doc(conn, ABOUT, f"{ABOUT}.pdf", "CONTRACT_DOCUMENT", ABOUT_PAGES)
        conn.execute(
            "UPDATE document_classification SET equipment_tags = ? WHERE document_id = ?",
            (json.dumps([TAG]), PAPER),
        )
    return conn


READABLE = frozenset({PAPER, ABOUT, *TAGGED, BOOK_A, BOOK_B})


# ---- what is looked for, said once ----------------------------------------------------------------------------------------------


def test_a_part_that_applies_by_subject_alone_is_not_looked_for_and_the_plan_says_so_once(
    world,
):
    """Planted fault: the sentence not said in the plan (a manager would think every part that applies was looked for)."""
    from app import review_leaving

    found = CR.applicable(world, PAPER, READABLE, "pump")
    assert ABOUT not in dict(found.parts) and found.note == CR.NOT_BY_SUBJECT
    assert {w for _d, w in found.parts} == {CR.WHY_TAG}

    class Gate:
        def why_not(self, _row, _kind):
            return None

    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(world, PAPER, READABLE, Gate(), {PAPER}, out, None)
    said = [x for x in out["not_sent"] if x["reason"] == CR.NOT_BY_SUBJECT]
    assert len(said) == 1
    assert "_" not in CR.NOT_BY_SUBJECT  # everyday words: no internal name


def test_nothing_is_said_for_a_paper_that_is_not_a_contractors(world, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "contract_requirements_enabled", False)
    assert CR.applicable(world, PAPER, READABLE).note == ""


# ---- how many parts are read: a stated cap on the API, the lane's own size on the connected app ---------------------------------


def test_the_api_lane_keeps_its_stated_cap_and_says_n_of_m(world):
    """Planted fault: no cap on the paid lane (9 listed)."""
    found = CR.applicable(world, PAPER, READABLE)
    assert len(found.parts) == CR.MAX_PARTS == 6 and found.cut == 3
    assert "6 of the 9 contract parts that apply are read" in found.cut_reason()
    assert found.cut_reason().startswith(CR.CUT_REASON)


def test_the_connected_app_reads_every_part_that_applies(world):
    """Planted fault: the six-part cap kept on the MCP lane (6 listed, 3 cut)."""
    found = CR.applicable(world, PAPER, READABLE, lane=True)
    assert len(found.parts) == 9 and found.cut == 0


def test_the_connected_apps_size_still_cuts_and_says_so(world, monkeypatch):
    from app.aim_review import mcp_sizes

    order, _hidden = CR.ordered(world, PAPER, READABLE, None)
    room = sum(CR._chars(world, d) for d, _w in order[:4])
    monkeypatch.setitem(
        mcp_sizes._SIZES, "material", room
    )  # room for the first four parts' text, not the fifth
    found = CR.applicable(world, PAPER, READABLE, lane=True)
    assert len(found.parts) == 4 and found.cut == 5
    assert (
        found.cut_reason()
        == f"{CR.LANE_CUT_REASON} (4 of the 9 contract parts that apply are read)"
    )


def test_the_material_step_holds_the_parts_within_the_lanes_total(world, monkeypatch):
    """The contract parts are read in a material step of their own (`material`, its own total): what `kept` keeps on the lane fits it,
    and the step itself stops at the total even when handed more."""
    from app.aim_review import library as L
    from app.aim_review import mcp_sizes
    from app.aim_review.material import material

    monkeypatch.setattr(mcp_sizes, "on", lambda: True)
    order, _hidden = CR.ordered(world, PAPER, READABLE, None)
    room = sum(CR._chars(world, d) for d, _w in order[:4])
    monkeypatch.setitem(mcp_sizes._SIZES, "material", room)
    text = L.BookText(world)
    for parts in (
        CR.kept(world, order, True)[0],
        order,
    ):  # what is kept, and every part (more than the total)
        books = [
            {"alias": f"P{n}", "book": d, "identifier": d, "chosen_subjects": "all"}
            for n, (d, _w) in enumerate(parts)
        ]
        rows, _stats = material({"books": books, "_pool": []}, text)
        assert sum(len(r["page_text"]) for r in rows) <= room


def test_the_plan_knows_its_lane_from_its_own_ai_review_part():
    """Planted fault: reading the lane from the switch alone (an API plan would then list past the stated cap)."""
    from app import review_engine as RE
    from app import review_engine_general as G

    on_app = RE.Plan(
        "claude", [RE.Part(RE.AI_REVIEW, RE.ON_CLAUDE, G.GENERAL_ON_CLAUDE_MCP)]
    )
    on_api = RE.Plan(
        "claude", [RE.Part(RE.AI_REVIEW, RE.ON_CLAUDE, G.GENERAL_ON_CLAUDE)]
    )
    assert G.on_mcp(on_app) and not G.on_mcp(on_api) and not G.on_mcp(RE.Plan("local"))


def test_the_run_on_the_connected_app_has_no_six_part_cap(world, monkeypatch):
    from app.aim_review import mcp_sizes

    monkeypatch.setattr(mcp_sizes, "on", lambda: True)
    order, _hidden = CR.ordered(world, PAPER, READABLE, None)
    listed, cut = CR.kept(world, order, mcp_sizes.on())
    assert len(listed) == 9 and cut == 0
    monkeypatch.setattr(mcp_sizes, "on", lambda: False)
    assert CR.kept(world, order, mcp_sizes.on())[1] == 3


def _scanned(conn, doc_id: str, ocr: str) -> None:
    _doc(
        conn,
        doc_id,
        f"{doc_id}.pdf",
        "CONTRACT_DOCUMENT",
        {1: "TECHNICAL SPECIFICATION FOR ROTATING ITEMS\n", 2: ""},
    )
    conn.execute(
        "INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at,"
        " batch_no) VALUES (?, 2, ?, ?, 'invented', 'invented', 200, 9, 0.1, '2026-12-06', 0)",
        (doc_id, ocr, len(ocr)),
    )  # fmt: skip


def test_a_scanned_part_is_sized_by_its_recognised_text(conn, monkeypatch):
    """Planted fault: sizing by the page text alone keeps a scanned part on the lane that `_pick` then reads in part ("0 of N")."""
    from app.aim_review import mcp_sizes

    ocr = f"2.1 Item {TAG} shall be vertical. 2.2 Item {TAG} shall have a drain. " * 40
    with conn:
        _scanned(conn, "doc_ca_scan2", ocr)
    assert CR._chars(conn, "doc_ca_scan2") >= len(ocr)
    monkeypatch.setitem(
        mcp_sizes._SIZES, "material", len(ocr) // 2
    )  # room for the page text, not the recognised text
    assert CR.kept(conn, [("doc_ca_scan2", CR.WHY_TAG)], True) == ([], 1)


# ---- the run's record: the route on every row, and the same sentence once ------------------------------------------------------


def test_the_run_reads_only_the_parts_on_its_stored_list_and_says_once_what_is_looked_for(
    world,
):
    """A part NOT on the list shown before the start is never read or sent; one on it is carried, and its row in the run's record
    keeps the route it was found by. Planted faults: the route missing on a read part's row; the sentence not in the record."""
    _shown(world, "run_ca_1", LISTED | {FIRST}, consent=[FIRST])
    r, model = _run(world, "run_ca_1", LISTED | {FIRST}, _model())
    assert r.status == "done", r.stop_reason
    carried = set().union(*(set(c["carries"]) for c in model.asked))
    assert FIRST in carried and not carried & set(TAGGED[1:]) and ABOUT not in carried
    rows = [x for x in r.references if x.get("kind") == CR.KIND_WORDS]
    assert [(x["id"], x["why"]) for x in rows] == [(FIRST, CR.WHY_TAG)]
    said = [x for x in r.references if x.get("reason") == CR.NOT_BY_SUBJECT]
    assert [x["status"] for x in said] == [CR.NOT_LOOKED]


def test_a_part_the_gate_refuses_keeps_its_route_in_the_record(world, monkeypatch):
    """Planted fault: the route missing on a refused part's row."""
    from app.aim_review import engine

    real = engine.gate_checker
    monkeypatch.setattr(engine, "gate_checker",
                        lambda: (lambda inner: lambda d: "invented_refusal" if d == FIRST else inner(d))(real()))  # fmt: skip
    _shown(world, "run_ca_3", LISTED | {FIRST}, consent=[FIRST])
    r, _model_used = _run(world, "run_ca_3", LISTED | {FIRST}, _model())
    rows = [x for x in r.references if x.get("id") == FIRST]
    assert [(x["status"], x["why"]) for x in rows] == [(CR.NOT_SENT, CR.WHY_TAG)]
