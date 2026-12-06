"""Owner's corrections C.4 and C.5 (6 Dec 2026). C.4: a contractor paper's review investigates the contract parts and specifications that
apply to its SUBJECT (`aim_review.contract_by_subject`: every page looked through by code), not only the ones it cites, its tag or a recorded
package; the six-part cap stays only on the Claude API and the local model, the connected Claude app reads what applies, every cut said.
C.5: a part of a contract is never suggested as a contractor submittal (`role_suggestion_guard`).

Invented documents, words and numbers only: no client identifier, no real text. Each new rule has a test that a planted fault breaks
(named in the test's own note)."""

from __future__ import annotations

import json

import pytest

from app import fts_index
from app.aim_review import contract_by_subject as BS
from app.aim_review import contract_reqs as CR
from tests.test_aim_method_helpers import BOOK_A, BOOK_B, PAPER, _doc, open_aim_db
from tests.test_o14_contract_requirements import _model, _run, _shown

LISTED = frozenset({BOOK_A, BOOK_B})
SPEC = "doc_ca_pumpspec"  # technical: two requirements about pumps (applies by subject)
TABLE = "doc_ca_pumptable"  # technical: pumps only in a man-hour table (no requirement)
PAY = "doc_ca_pumppay"  # commercial: obligations about paying for pumps
ONE = "doc_ca_oneline"  # technical: ONE requirement about pumps
HIDDEN = "doc_ca_hidden"  # applies by subject; the person may not read it
SPEC_PAGES = {
    1: "TECHNICAL SPECIFICATION FOR ROTATING EQUIPMENT\n1 Scope\nThis specification covers invented rotating items.\n",
    3: "6 Pumps\n6.1 Pumps shall have a minimum continuous flow of 30 percent of the rated flow.\n",
    4: "6.2 Each pump shall be supplied with a stainless steel nameplate fixed to its casing.\n",
}
TABLE_PAGES = {
    1: "PUMP INSPECTION MAN-HOURS\nItem Hours Persons\n",
    2: "PUMPS 24 8 0 12\nPUMPS (multistage) 5 1 140\nCOMPRESSORS 6 2 0\n",
}
PAY_PAGES = {
    1: "PAYMENT SCHEDULE\nPayment for the pumps shall be made in two equal parts.\n",
    2: "The pumps shall be invoiced on delivery to the invented site. The pumps shall be paid within thirty days of the invoice.\n",
}
ONE_PAGES = {
    1: "TECHNICAL SPECIFICATION FOR PIPING\n1 Scope\nThis specification covers invented piping.\n",
    2: "4.4 Pumps shall be fitted with a suction strainer.\n",
}


def _part(
    conn,
    doc_id: str,
    pages: dict[int, str],
    role: str = "CONTRACT_DOCUMENT",
    name: str | None = None,
) -> None:
    """An invented contract part: its pages, and one passage per page in the app's keyword index (as the ingest writes them)."""
    _doc(conn, doc_id, name or f"{doc_id}.pdf", role, pages)
    for n, text in pages.items():
        conn.execute(
            "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, section, kind, text, token_count,"
            " content_hash, retrievable) VALUES (?, ?, ?, ?, ?, ?, NULL, 'prose', ?, ?, ?, 1)",
            (f"{doc_id}-c{n}", doc_id, f"{doc_id}.pdf", n, n, n, text, len(text.split()), f"h-{doc_id}-{n}"),
        )  # fmt: skip


@pytest.fixture
def conn(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.fixture
def world(conn):
    fts_index.ensure_schema(conn)
    with conn:
        for d, pages in (
            (SPEC, SPEC_PAGES),
            (TABLE, TABLE_PAGES),
            (PAY, PAY_PAGES),
            (ONE, ONE_PAGES),
            (HIDDEN, SPEC_PAGES),
        ):
            _part(conn, d, pages)
        conn.execute(
            "UPDATE document_classification SET equipment_type = 'Centrifugal Pump' WHERE document_id = ?",
            (PAPER,),
        )
    for d in (SPEC, TABLE, PAY, ONE, HIDDEN):
        fts_index.index_document(d)
    return conn


READABLE = frozenset({PAPER, SPEC, TABLE, PAY, ONE, BOOK_A, BOOK_B})


# ---- C.4: the subject route ---------------------------------------------------------------------------------------------------

PUMP = "pump"  # the review's own reading of the paper (the stored reading at plan time, the AI's at run time)


def test_no_type_read_by_the_review_nothing_is_looked_for_and_it_is_said(world):
    """Engineering review of #2145 on live data: a guessed type (the paper's recorded equipment, its first page) gave procedures the
    parts of other equipment. Planted fault: falling back to the recorded equipment ("Centrifugal Pump" here) lists the pump
    specification although the review read no type."""
    from app import review_leaving

    found = CR.applicable(world, PAPER, READABLE)
    assert found.parts == [] and found.subject_note == BS.NO_TYPE

    class Gate:
        def why_not(self, _row, _kind):
            return None

    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(world, PAPER, READABLE, Gate(), {PAPER}, out, None)
    assert out["not_sent"][-1]["reason"] == BS.NO_TYPE


def test_a_part_stating_requirements_about_the_papers_equipment_applies_by_subject(
    world,
):
    """Every page of the readable parts is looked through; nothing cites the specification, names a tag or records a package."""
    found = CR.applicable(world, PAPER, READABLE, PUMP)
    assert found.parts == [(SPEC, CR.WHY_SUBJECT)] and found.subject_note == ""
    assert CR.WHY_SUBJECT in CR.WHYS


def test_a_mention_in_a_table_is_not_a_requirement(world):
    """Planted fault: counting every passage that names the type (the route's first form) lists the man-hour table."""
    assert BS.about(TABLE_PAGES[2], {"pump"}) == {}
    assert TABLE not in dict(CR.applicable(world, PAPER, READABLE, PUMP).parts)


def test_a_commercial_part_never_applies_by_subject(world):
    """Planted fault: dropping the technical check lists the payment schedule (its sentences oblige about pumps)."""
    assert len(BS.about(PAY_PAGES[1] + PAY_PAGES[2], {"pump"})) == 2
    assert PAY not in dict(CR.applicable(world, PAPER, READABLE, PUMP).parts)


def test_one_requirement_is_a_passing_word_not_a_subject(world):
    """Planted fault: MIN_REQUIREMENTS = 1 lists the piping specification for its one pump line."""
    assert len(BS.about(ONE_PAGES[2], {"pump"})) == 1
    assert ONE not in dict(CR.applicable(world, PAPER, READABLE, PUMP).parts)


def test_the_type_named_only_as_the_object_is_not_the_subject():
    """Engineering review of #2145: the planted fault "the type word anywhere in the sentence" passed every test. "The Contractor
    shall ensure pumps ..." is a requirement on the Contractor, not about pumps."""
    text = "The Contractor shall ensure pumps are flushed. The Contractor shall make sure that the pumps are painted."
    assert BS.about(text, {"pump"}) == {}
    assert (
        len(BS.about("Pumps shall be flushed. The pumps shall be painted.", {"pump"}))
        == 2
    )


def test_the_subject_is_the_words_before_the_first_modal():
    """Third review of #2145: guessing the head noun of free English leaked again and again. The subject is now the words before the
    first modal, without a clause number, leading determiners, one trailing bracket group and trailing punctuation. Planted faults:
    another modal list; no clause-number strip; no determiner strip; no trailing-bracket strip; a heading run into the sentence kept;
    a long subject read."""
    assert BS.subject("6.1 All of the pumps (code 12) shall be tested.") == "pumps"
    assert BS.subject("Each pump must be tagged.") == "pump"
    assert BS.subject("The pumps should be painted.") == "pumps"
    assert BS.subject("The pumps will be flushed.") == "pumps"
    assert BS.subject("The pumps are to be grouted.") == "pumps"
    assert BS.subject("Every one of the pumps is to be tested.") == "pumps"
    assert (
        BS.subject("6 Pumps\n6.1 Pumps shall have a minimum flow.") == "pumps"
    )  # the heading above is not the subject
    assert (
        BS.subject("Booster\npumps shall be tested.") == "booster pumps"
    )  # a wrapped line is one subject
    assert BS.subject("Pumps are red.") is None  # no modal: no requirement
    assert (
        BS.subject("x " * 200 + "shall be read.") == ""
    )  # a run-on or unreadable subject is never read
    assert BS.names_type("Each of the pumps shall be tagged.", {"pump"})
    assert BS.names_type(
        "Centrifugal pumps (API 610) shall be tested.", L_set("centrifugal_pump")
    )


def L_set(type_id: str) -> set[str]:
    from app.aim_review import library as L

    return set(L.type_set(type_id)[0])


NOT_THE_TYPE = [
    ("centrifugal_pump", "The building housing the pumps shall be ventilated."),
    ("centrifugal_pump", "The foundation supporting the pump shall be level."),
    ("centrifugal_pump", "Information about the pumps shall be submitted."),
    (
        "centrifugal_pump",
        "The Contractor shall supply pumps with a capacity of at least 50 m3/h.",
    ),
    ("centrifugal_pump", "Heat pumps shall be serviced."),
    ("centrifugal_pump", "Booster pumps shall be tested."),
    ("centrifugal_pump", "Pump nameplates shall be of steel."),
    ("centrifugal_pump", "Motors driving centrifugal pumps shall be rated."),
    ("centrifugal_pump", "Pump drivers shall be electric."),
    ("centrifugal_pump", "Seal pots of the pumps shall be fitted with gauges."),
    ("centrifugal_pump", "The Contractor shall ensure pumps are flushed."),
    ("centrifugal_pump", "In outdoor areas, pumps shall be covered."),
    ("storage_tank", "The bund surrounding the tank shall hold the tank's volume."),
    ("storage_tank", "Septic tanks shall be emptied."),
    ("piping", "Fencing along the pipeline shall be two metres high."),
    ("pressure_vessel", "Cable drums shall be stored indoors."),
    ("pressure_vessel", "Drums shall be labelled."),
    ("pressure_vessel", "Supply vessels shall be inspected."),
    ("filter", "Harmonic filters shall be tuned."),
    ("transmitter", "Radio transmitters shall be licensed."),
    ("detector", "Metal detectors shall be calibrated."),
    ("heat_exchanger", "Water coolers shall be provided."),
    ("mixer", "Concrete mixers shall be cleaned."),
    ("cable", "Steel cables shall be greased."),
    ("analyzer", "Spectrum analyzers shall be calibrated."),
    ("manifold", "Exhaust manifolds shall be insulated."),
    ("condenser", "Synchronous condensers shall be run."),
    ("elevator", "Bucket elevators shall be guarded."),
    ("inverter", "Start-up of the plant shall be witnessed."),
    ("inverter", "Back-up power shall be available."),
    ("inverter", "The set-up of each unit shall be recorded."),
    ("inverter", "Start-ups shall be witnessed."),
    ("dcs", "DC power supplies shall be duplicated."),
    ("dcs", "The DC system shall be earthed."),
]


@pytest.mark.parametrize("type_id,sentence", NOT_THE_TYPE)
def test_a_subject_that_is_not_exactly_the_type_never_counts(type_id, sentence):
    """Third review of #2145 (invented sentences): another thing near the type, a compound naming another thing, an abbreviation cut
    short, or a requirement on the Contractor. Planted faults: the spelling anywhere in the subject; the subject ending in a spelling;
    a spelling that alone means another thing used."""
    assert not BS.names_type(sentence, L_set(type_id)), BS.subject(sentence)
    assert BS.about(sentence, L_set(type_id)) == {}


THE_TYPE = [
    ("centrifugal_pump", "The pumps shall be tested."),
    ("centrifugal_pump", "All centrifugal pumps shall be tested."),
    ("centrifugal_pump", "Centrifugal pumps (API 610) shall be tested."),
    ("centrifugal_pump", "Each of the pumps shall be tagged."),
    ("pump", "Pumps shall have drains."),
    ("pressure_vessel", "Each pressure vessel shall be stamped."),
    ("pressure_vessel", "Vessels shall be checked for added loads."),
    ("inverter", "The UPS shall be rated for 30 minutes."),
    ("ball_valve", "Valves shall be tested."),
    ("ball_valve", "All ball valves shall be tested."),
    ("relief_valve", "All relief valves shall be set."),
    ("pressure_gauge", "All gauges shall be calibrated."),
]


@pytest.mark.parametrize("type_id,sentence", THE_TYPE)
def test_a_subject_that_is_exactly_a_spelling_of_the_type_counts(type_id, sentence):
    """The type's own spelling, a generic type's bare spelling for its sub-types, a family word, a head noun one family shares."""
    assert BS.names_type(sentence, L_set(type_id)), BS.subject(sentence)


def test_every_type_of_the_taxonomy_can_be_found_by_its_own_name():
    """Engineering review of #2145: with the vocabulary alone 64 of 87 types (every valve but three, piping, switchgear, columns ...)
    could never match. Planted fault: the taxonomy names dropped from the spellings."""
    from app.aim_review import library as L

    never = [
        t["id"]
        for t in L.taxonomy()
        for name in BS._names(t["name"])
        for form in BS._forms(name)
        if not BS.names_type(form, L.type_set(t["id"])[0])
    ]
    assert never == []


def test_a_parent_word_applies_and_a_siblings_name_does_not():
    """A family word ("valves" for a valve type) states requirements about it; another type's own name ("gate valves" for a ball
    valve, "dosing pumps" for a centrifugal pump) does not, nor a sub-type's name for the generic type. Planted faults: the parent
    words dropped; a sub-type's or a sibling's spelling counted."""
    ball = L_set("ball_valve")
    assert BS.names_type("Valves", ball) and BS.names_type("Ball valves", ball)
    assert not BS.names_type("Gate valves", ball)
    assert BS.names_type("All valves", ball) and not BS.names_type("Block valves", ball)
    relief = L_set("relief_valve")
    assert not BS.names_type("The inlet block valve", relief)
    assert not BS.names_type("Valve numbering", ball)
    pump = L_set(PUMP)
    assert BS.names_type("Rotating equipment", pump) and not BS.names_type(
        "Dosing pumps", pump
    )
    cp = L_set("centrifugal_pump")
    assert BS.names_type("Pumps", cp) and BS.names_type(
        "All pumps", cp
    )  # the generic type's bare spelling, for a sub-type
    assert not BS.names_type(
        "Booster centrifugal pumps", cp
    )  # narrowed: not exactly the type (a recall loss, said)


def test_no_abbreviation_is_cut_into_a_shorter_word():
    """Fresh review of #2145: "dcs" -> "dc" and "ups" -> "up" were invented singulars, so a start-up or a DC supply named a DCS or an
    inverter. Planted faults: every spelling ending in s de-pluralised; a short spelling counted when narrowed."""
    from app.aim_review import library as L

    meant = BS.table()
    assert [s for s in meant if len(s) <= 2] == []
    inverter, _f = L.type_set("inverter")
    said = "Start-up of the plant shall be witnessed. Back-up power shall be available. The set-up of each unit shall be recorded."
    assert BS.about(said, inverter) == {}
    assert (
        BS.about("Start-ups shall be witnessed. Standby UPS shall be tested.", inverter)
        == {}
    )
    assert (
        len(
            BS.about(
                "The UPS shall be rated for 30 minutes. Each UPS shall have a bypass.",
                inverter,
            )
        )
        == 2
    )
    dcs, _f = L.type_set("dcs")
    assert (
        BS.about(
            "DC power supplies shall be duplicated. The DC system shall be earthed.",
            dcs,
        )
        == {}
    )
    assert all(len(st) >= 3 for st in BS._stems(inverter) + BS._stems(dcs))


def test_the_same_sentence_with_other_trailing_cells_counts_once():
    """Engineering review of #2145: table rows that differ only in a trailing cell were two requirements. Planted fault: the whole
    sentence as the key (2 counted)."""
    rows = "Pumps shall be of the material listed in row 4 grade A.\nPumps shall be of the material listed in row 9 grade B."
    assert len(BS.about(rows, {"pump"})) == 1


def test_specifications_first_then_requirements_against_length(conn):
    """A long register with more pump lines does not come before a short specification. Planted fault: ranking by the raw count."""
    lines = [
        "Pumps shall be red.",
        "The pumps shall be flushed with water.",
        "Pumps shall have drains.",
        "Each pump shall carry a plate.",
        "Pumps shall be grouted.",
    ]
    with conn:
        _part(
            conn,
            "doc_ca_long",
            {
                **dict.fromkeys(range(1, 40), "TECHNICAL CLARIFICATIONS LOG\n"),
                40: "\n".join(lines),
            },
        )
        _part(
            conn,
            "doc_ca_short",
            {
                1: "TECHNICAL NOTE\n1.1 Pumps shall be vertical.\n1.2 Each pump shall have a drain."
            },
        )
        _part(
            conn,
            "doc_ca_jobspec",
            {
                1: "JOB SPECIFICATION\n",
                2: "2.1 Pumps shall be green.\n2.2 Pumps shall be quiet.",
            },
            "SPECIFICATION",
        )
        conn.execute("UPDATE documents SET page_count = 400 WHERE id = 'doc_ca_long'")
    got = BS.found(conn, ["doc_ca_long", "doc_ca_short", "doc_ca_jobspec"], PUMP)
    assert got.parts == ["doc_ca_jobspec", "doc_ca_short", "doc_ca_long"]


def test_the_look_through_never_leaves_the_parts_the_person_may_read(
    world, monkeypatch
):
    """Planted fault: looking through every contract part (not only the readable ones) shows in the parts read."""
    looked = []
    real = BS._scan

    def spy(conn, doc_id, *a):
        looked.append(doc_id)
        return real(conn, doc_id, *a)

    monkeypatch.setattr(BS, "_scan", spy)
    found = CR.applicable(world, PAPER, READABLE, PUMP)
    assert looked and set(looked) <= READABLE and HIDDEN not in looked
    # a part that would apply but the person may not read: never read, never named, never counted (whether it applies is not known)
    assert HIDDEN not in dict(found.parts) and found.hidden == 0


def test_a_scanned_page_is_looked_through_by_its_recognised_text(conn):
    """A page with no text layer is read by its recognised text, as the run reads it (measured on live data: one merged part held
    18 requirement sentences about its type in recognised text and 1 in page text). Planted fault: the page text alone."""
    with conn:
        _part(
            conn,
            "doc_ca_scan",
            {1: "TECHNICAL SPECIFICATION FOR ROTATING ITEMS\n1 Scope\n", 2: ""},
        )
        conn.execute(
            "INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at,"
            " batch_no) VALUES ('doc_ca_scan', 2, ?, 60, 'invented', 'invented', 200, 9, 0.1, '2026-12-06', 0)",
            ("2.1 Pumps shall be vertical. 2.2 Each pump shall have a drain valve.",),
        )  # fmt: skip
    assert BS.found(conn, ["doc_ca_scan"], PUMP).parts == ["doc_ca_scan"]


def test_the_look_through_is_cached_and_read_again_when_a_part_changes(
    world, monkeypatch
):
    BS._CACHE.clear()
    assert CR.applicable(world, PAPER, READABLE, PUMP).parts == [(SPEC, CR.WHY_SUBJECT)]
    assert any(k[0] == SPEC for k in BS._CACHE)
    with world:
        world.execute(
            "UPDATE pages SET text = 'Nothing about any equipment here.' WHERE document_id = ? AND page_no = 4",
            (SPEC,),
        )
    assert CR.applicable(world, PAPER, READABLE, PUMP).parts == []


def test_the_plan_never_names_an_unreadable_part_and_automatic_sends_no_contract(world):
    from app import review_leaving

    class Facts:
        paper_approved, is_contract = True, False

    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(
        world, PAPER, READABLE, review_leaving._Gate(Facts()), {PAPER}, out, PUMP
    )
    assert (
        out["leaving"] == []
    )  # Automatic: a contract part goes to the Claude API only on the explicit choice
    assert [(d["id"], d["reason"]) for d in out["not_sent"]] == [
        (SPEC, review_leaving.CONTRACT_WORDS)
    ]
    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(
        world,
        PAPER,
        READABLE,
        review_leaving._Gate(Facts(), explicit=True),
        {PAPER},
        out,
        PUMP,
    )
    assert [(d["id"], d["why"]) for d in out["leaving"]] == [(SPEC, CR.WHY_SUBJECT)]
    assert HIDDEN not in json.dumps(out)


def test_a_look_through_that_fails_is_said_and_the_other_routes_stand(
    world, monkeypatch
):
    from app import review_leaving

    def boom(*_a, **_k):
        raise OSError("invented page fault")

    monkeypatch.setattr(BS, "_scan", boom)
    found = CR.applicable(world, PAPER, READABLE, PUMP)
    assert found.parts == [] and found.subject_note == BS.SCAN_FAILED

    class Gate:
        def why_not(self, _row, _kind):
            return None

    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(world, PAPER, READABLE, Gate(), {PAPER}, out, PUMP)
    assert out["not_sent"][-1]["reason"] == BS.SCAN_FAILED


def test_a_type_with_no_spelling_is_said(world, monkeypatch):
    monkeypatch.setattr(BS, "table", lambda: {})
    found = CR.applicable(world, PAPER, READABLE, PUMP)
    assert found.parts == [] and found.subject_note == BS.NO_SPELLING


def test_the_switch_off_finds_nothing_by_subject(world):
    from app.config import settings

    settings.contract_requirements_enabled = False
    try:
        assert CR.applicable(world, PAPER, READABLE, PUMP).parts == []
    finally:
        settings.contract_requirements_enabled = True


# ---- C.4: how many parts are read: a stated cap on the API, the lane's own size on the connected app ---------------------------


@pytest.fixture
def many(world):
    ids = [f"doc_ca_spec{n}" for n in range(8)]
    said = [  # the type as the whole subject of each sentence
        ("Pumps shall be painted grey.", "Every pump must carry a plate."),
        (
            "The pumps shall start within ten seconds.",
            "Each pump shall hold fuel for eight hours.",
        ),
        ("Pumps shall be vertical.", "A pump shall have a strainer basket."),
        (
            "All pumps shall be of the can type.",
            "Each pump shall have a calibration pot.",
        ),
        ("Pumps shall be stored indoors.", "The pumps shall start on low pressure."),
        (
            "Pumps shall have dual seals.",
            "All pumps shall be fitted with level gauges.",
        ),
        (
            "The pumps shall have a rotor position monitor.",
            "The pumps shall be tested at the vendor works.",
        ),
        (
            "Pumps shall be grouted after alignment.",
            "Pumps shall be aligned with laser tools.",
        ),
    ]
    with world:
        for d, (a, b) in zip(ids, said, strict=True):
            _part(
                world,
                d,
                {
                    1: f"TECHNICAL SPECIFICATION {d[-1]}\n1 Scope\n",
                    2: f"2.1 {a}\n",
                    3: f"2.2 {b}\n",
                },
            )
    return ids


def test_the_api_lane_keeps_its_stated_cap_and_says_n_of_m(world, many):
    """Planted fault: no cap on the paid lane (8 listed)."""
    found = CR.applicable(world, PAPER, READABLE | set(many), PUMP)
    assert (
        len(found.parts) == CR.MAX_PARTS == 6 and found.cut == 3
    )  # 9 apply: SPEC and the 8 copies
    assert "6 of the 9 contract parts that apply are read" in found.cut_reason()
    assert found.cut_reason().startswith(CR.CUT_REASON)


def test_the_connected_app_reads_every_part_that_applies(world, many):
    """Planted fault: the six-part cap kept on the MCP lane (6 listed, 3 cut)."""
    found = CR.applicable(world, PAPER, READABLE | set(many), PUMP, lane=True)
    assert len(found.parts) == 9 and found.cut == 0


def test_the_connected_apps_size_still_cuts_and_says_so(world, many, monkeypatch):
    from app.aim_review import mcp_sizes

    order, _hidden = CR.ordered(world, PAPER, READABLE | set(many), PUMP)
    room = sum(CR._chars(world, d) for d, _w in order[:4])
    monkeypatch.setitem(
        mcp_sizes._SIZES, "material", room
    )  # room for the first four parts' text, not the fifth
    found = CR.applicable(world, PAPER, READABLE | set(many), PUMP, lane=True)
    assert len(found.parts) == 4 and found.cut == 5
    assert (
        found.cut_reason()
        == f"{CR.LANE_CUT_REASON} (4 of the 9 contract parts that apply are read)"
    )


def test_the_material_step_holds_the_parts_within_the_lanes_total(
    world, many, monkeypatch
):
    """The contract parts are read in a material step of their own (`material`, its own total): what `kept` keeps on the lane fits it,
    and the step itself stops at the total even when handed more."""
    from app.aim_review import library as L
    from app.aim_review import mcp_sizes
    from app.aim_review.material import material

    monkeypatch.setattr(mcp_sizes, "on", lambda: True)
    order, _hidden = CR.ordered(world, PAPER, READABLE | set(many), PUMP)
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


def _pump_model():
    from app.aim_review import engine as E
    from tests.test_o14_contract_requirements import _checklist_answer, _judge

    model = E.FakeModel(kind="datasheet", equipment_type=PUMP, subject_key="test_item")
    model.answers = {"aim_checklist": _checklist_answer(model), "aim_judge": _judge}
    return model


def test_the_run_reads_only_the_subject_parts_on_its_stored_list(world, many):
    """A part found by subject but NOT on the list shown before the start is never looked through, read or sent; one on it is carried,
    and its row in the run's record keeps the route it was found by."""
    _shown(world, "run_ca_1", LISTED | {SPEC}, consent=[SPEC])
    r, model = _run(world, "run_ca_1", LISTED | {SPEC}, _pump_model())
    assert r.status == "done", r.stop_reason
    carried = set().union(*(set(c["carries"]) for c in model.asked))
    assert SPEC in carried and not carried & set(many)
    rows = [x for x in r.references if x.get("kind") == CR.KIND_WORDS]
    assert [(x["id"], x["why"]) for x in rows] == [(SPEC, CR.WHY_SUBJECT)]


def test_the_run_with_no_type_says_nothing_was_looked_for(world):
    """The run's AI reading names no type: nothing by subject, and the record says why."""
    _shown(world, "run_ca_2", LISTED | {SPEC}, consent=[SPEC])
    r, _model_used = _run(world, "run_ca_2", LISTED | {SPEC}, _model())
    assert r.status == "done", r.stop_reason
    said = [x for x in r.references if x.get("part") == "Contract parts by subject"]
    assert [(x["status"], x["reason"]) for x in said] == [(CR.NOT_LOOKED, BS.NO_TYPE)]
    assert SPEC not in {x.get("id") for x in r.references}


def test_a_part_the_gate_refuses_keeps_its_route_in_the_record(world, monkeypatch):
    from app.aim_review import engine

    real = engine.gate_checker
    monkeypatch.setattr(
        engine,
        "gate_checker",
        lambda: (lambda inner: lambda d: "invented_refusal" if d == SPEC else inner(d))(
            real()
        ),
    )
    _shown(world, "run_ca_3", LISTED | {SPEC}, consent=[SPEC])
    r, _model_used = _run(world, "run_ca_3", LISTED | {SPEC}, _pump_model())
    rows = [x for x in r.references if x.get("id") == SPEC]
    assert [(x["status"], x["why"]) for x in rows] == [(CR.NOT_SENT, CR.WHY_SUBJECT)]


def test_the_run_on_the_connected_app_has_no_six_part_cap(world, many, monkeypatch):
    from app.aim_review import mcp_sizes

    monkeypatch.setattr(mcp_sizes, "on", lambda: True)
    order, _hidden = CR.ordered(world, PAPER, READABLE | set(many), PUMP)
    listed, cut = CR.kept(world, order, mcp_sizes.on())
    assert len(listed) == 9 and cut == 0
    monkeypatch.setattr(mcp_sizes, "on", lambda: False)
    assert CR.kept(world, order, mcp_sizes.on())[1] == 3


# ---- fresh review of #2145: sizes by what the run reads, a changed type said, the plan end to end, the cache ------------------


def _scanned(conn, doc_id: str, ocr: str) -> None:
    _part(conn, doc_id, {1: "TECHNICAL SPECIFICATION FOR ROTATING ITEMS\n", 2: ""})
    conn.execute(
        "INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at,"
        " batch_no) VALUES (?, 2, ?, ?, 'invented', 'invented', 200, 9, 0.1, '2026-12-06', 0)",
        (doc_id, ocr, len(ocr)),
    )  # fmt: skip


def test_a_scanned_part_is_sized_by_its_recognised_text(conn, monkeypatch):
    """Planted fault: sizing by the page text alone keeps a scanned part on the lane that `_pick` then reads in part ("0 of N")."""
    from app.aim_review import mcp_sizes

    ocr = "2.1 Pumps shall be vertical. 2.2 Each pump shall have a drain. " * 40
    with conn:
        _scanned(conn, "doc_ca_scan2", ocr)
    assert CR._chars(conn, "doc_ca_scan2") >= len(ocr)
    monkeypatch.setitem(
        mcp_sizes._SIZES, "material", len(ocr) // 2
    )  # room for the page text, not the recognised text
    assert CR.kept(conn, [("doc_ca_scan2", CR.WHY_SUBJECT)], True) == ([], 1)


def test_a_run_that_reads_another_type_than_the_plan_says_so(world, monkeypatch):
    """Planted fault: the change of type not said (the plan's list was made for the other type)."""
    from app.aim_review import library as L

    real = L.stored_reading

    def reading(the_type):
        return lambda c, p, a: (
            ("datasheet", the_type, "read") if p == PAPER else real(c, p, a)
        )

    monkeypatch.setattr(L, "stored_reading", reading("compressor"))
    _shown(world, "run_ca_4", LISTED | {SPEC}, consent=[SPEC])
    r, _model_used = _run(world, "run_ca_4", LISTED | {SPEC}, _pump_model())
    assert r.status == "done", r.stop_reason
    assert CR.TYPE_CHANGED in [x.get("reason") for x in r.references]
    monkeypatch.setattr(L, "stored_reading", reading(PUMP))
    _shown(world, "run_ca_5", LISTED | {SPEC}, consent=[SPEC])
    r, _model_used = _run(world, "run_ca_5", LISTED | {SPEC}, _pump_model())
    assert CR.TYPE_CHANGED not in [x.get("reason") for x in r.references]


def test_the_plan_of_a_procedure_with_an_unconfirmed_recorded_type_says_no_type(
    world, monkeypatch
):
    """End to end through `general_leaving` and `aim_review.candidates`: a procedure whose recorded equipment is an unconfirmed guess
    its own title does not name reads no type, so nothing is looked for by subject and the plan says so (the live case of the
    engineering review: both procedures got another equipment's parts from a guessed type)."""
    from types import SimpleNamespace

    from app import review_leaving
    from app.config import settings

    monkeypatch.setattr(
        settings, "equipment_guess_by_kind_enabled", True
    )  # live's setting
    with world:
        world.execute(
            "UPDATE pages SET text = ? WHERE document_id = ? AND page_no = 1",
            (
                "INSPECTION PROCEDURE FOR AN INVENTED UNIT\n1 Purpose\nThis procedure sets out the inspection steps.\n",
                PAPER,
            ),
        )
        world.execute(
            "INSERT OR REPLACE INTO document_kinds (document_id, kind, state, evidence, router_version, routed_at)"
            " VALUES (?, 'procedure', 'confirmed', '{}', '1', '2026-12-06')",
            (PAPER,),
        )
    out = review_leaving.general_leaving(
        world,
        PAPER,
        READABLE,
        SimpleNamespace(paper_approved=True, is_contract=False),
        leaves=True,
        explicit=True,
    )
    assert any(d.get("reason") == BS.NO_TYPE for d in out["not_sent"])
    assert SPEC not in {d.get("id") for d in out["leaving"] + out["not_sent"]}


def test_the_cache_holds_counts_only_keyed_by_the_texts_hash(world):
    """Planted fault: a key of the page count and length only (an edit of the same length is not read again)."""
    BS._CACHE.clear()
    assert CR.applicable(world, PAPER, READABLE, PUMP).parts == [(SPEC, CR.WHY_SUBJECT)]
    assert all(isinstance(v, int) for v in BS._CACHE.values())  # no sentence is kept
    old = world.execute(
        "SELECT text FROM pages WHERE document_id = ? AND page_no = 4", (SPEC,)
    ).fetchone()[0]
    same_length = ("Nothing about any equipment at all is said in here. " * 10)[
        : len(old)
    ]
    with world:
        world.execute(
            "UPDATE pages SET text = ? WHERE document_id = ? AND page_no = 4",
            (same_length, SPEC),
        )
    assert CR.applicable(world, PAPER, READABLE, PUMP).parts == []
