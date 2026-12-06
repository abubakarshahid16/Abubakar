"""Owner's corrections C.4 and C.5 (6 Dec 2026). C.4: a contractor paper's review investigates the contract parts and specifications that
apply to its SUBJECT (`aim_review.contract_by_subject`, through the app's own search), not only the ones it cites, its tag or a recorded
package; the six-part cap stays only on the Claude API and the local model, the connected Claude app reads what applies, every cut said.
C.5: a part of a contract is never suggested as a contractor submittal (`role_suggestion_guard`).

Invented documents, words and numbers only: no client identifier, no real text. Each new rule has a test that a planted fault breaks
(named in the test's own note)."""

from __future__ import annotations

import json

import pytest

from app import db, fts_index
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
VALVES = (
    "doc_ca_valves"  # technical: requirements about "valves" (a word of several types)
)
PSV = "doc_ca_psvspec"  # technical: requirements about pressure safety valves

SPEC_PAGES = {
    1: "TECHNICAL SPECIFICATION FOR ROTATING EQUIPMENT\n1 Scope\nThis specification covers invented rotating items.\n",
    3: "6 Centrifugal pumps\n6.1 Centrifugal pumps shall have a minimum continuous flow of 30 percent of the rated flow.\n",
    4: "6.2 Each pump shall be supplied with a stainless steel nameplate fixed to its casing.\n",
}
TABLE_PAGES = {
    1: "PUMP INSPECTION MAN-HOURS\nItem Hours Persons\n",
    2: "PUMPS 24 8 0 12\nPUMPS (multistage) 5 1 140\nCOMPRESSORS 6 2 0\n",
}
PAY_PAGES = {
    1: "PAYMENT SCHEDULE\nPayment for the pumps shall be made in two equal parts.\n",
    2: "The pumps shall be invoiced on delivery to the invented site.\n",
}
ONE_PAGES = {
    1: "TECHNICAL SPECIFICATION FOR PIPING\n1 Scope\nThis specification covers invented piping.\n",
    2: "4.4 The pump suction line shall be free of pockets.\n",
}
VALVE_PAGES = {
    1: "TECHNICAL SPECIFICATION FOR VALVES\n1 Scope\nThis specification covers invented valves.\n",
    2: "3.1 Valves shall be tested before shipment.\n3.2 Valves shall carry a stainless steel tag.\n",
}
PSV_PAGES = {
    1: "TECHNICAL SPECIFICATION FOR PRESSURE SAFETY VALVES\n1 Scope\nThis specification covers invented relief devices.\n",
    2: "3.1 Pressure safety valves shall be bench tested before installation.\n",
    3: "3.2 Each pressure safety valve shall be sealed after its set pressure is tested.\n",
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


def test_the_subject_is_the_papers_recorded_equipment_when_nothing_else_names_it(world):
    assert BS.paper_types(world, PAPER, None) == ({"pump"}, "Pump")
    assert (
        BS.paper_type(world, PAPER, "compressor") == "compressor"
    )  # the review's own type first


def test_a_part_stating_requirements_about_the_papers_equipment_applies_by_subject(
    world,
):
    """The app's own search finds the pump specification; nothing cites it, names a tag or records a package."""
    found = CR.applicable(world, PAPER, READABLE)
    assert found.parts == [(SPEC, CR.WHY_SUBJECT)]
    assert CR.WHY_SUBJECT in CR.WHYS


def test_a_mention_in_a_table_is_not_a_requirement(world):
    """Planted fault: counting every passage that names the type (the route's first form) lists the man-hour table."""
    assert BS.about(TABLE_PAGES[2], {"pump"}) == []
    assert TABLE not in dict(CR.applicable(world, PAPER, READABLE).parts)


def test_a_commercial_part_never_applies_by_subject(world):
    """Planted fault: dropping the technical check lists the payment schedule (its sentences oblige about pumps)."""
    assert len(BS.about(PAY_PAGES[1] + PAY_PAGES[2], {"pump"})) == 2
    assert PAY not in dict(CR.applicable(world, PAPER, READABLE).parts)


def test_one_requirement_is_a_passing_word_not_a_subject(world):
    """Planted fault: MIN_REQUIREMENTS = 1 lists the piping specification for its one pump line."""
    assert len(BS.about(ONE_PAGES[2], {"pump"})) == 1
    assert ONE not in dict(CR.applicable(world, PAPER, READABLE).parts)


def test_a_word_of_several_types_does_not_name_the_papers_type(conn):
    """Planted fault: accepting any overlap ("valves" also means a relief valve) lists the general valve specification."""
    fts_index.ensure_schema(conn)
    with conn:
        _part(conn, VALVES, VALVE_PAGES)
        _part(conn, PSV, PSV_PAGES)
        conn.execute(
            "UPDATE document_classification SET equipment_type = 'Pressure Safety Valve' WHERE document_id = ?",
            (PAPER,),
        )
    for d in (VALVES, PSV):
        fts_index.index_document(d)
    types, _phrase = BS.paper_types(conn, PAPER, None)
    assert not BS.names_type("Valves", types) and BS.names_type(
        "Pressure safety valves", types
    )
    assert CR.applicable(conn, PAPER, frozenset({PAPER, VALVES, PSV})).parts == [
        (PSV, CR.WHY_SUBJECT)
    ]


def test_the_search_is_the_apps_own_and_never_leaves_the_parts_the_person_may_read(
    world, monkeypatch
):
    """Planted fault: searching every contract part (not only the readable ones) shows in the scope the search is given."""
    from app import search

    scopes = []
    real = search.search

    def spy(question, *a, allowed_document_ids, **k):
        scopes.append(frozenset(allowed_document_ids))
        return real(question, *a, allowed_document_ids=allowed_document_ids, **k)

    monkeypatch.setattr(search, "search", spy)
    found = CR.applicable(world, PAPER, READABLE)
    assert (
        scopes
        and all(s <= READABLE for s in scopes)
        and HIDDEN not in set().union(*scopes)
    )
    # a part that would apply but the person may not read: never searched, never named, never counted (whether it applies is not known)
    assert HIDDEN not in dict(found.parts) and found.hidden == 0


def test_the_plan_never_names_an_unreadable_part_and_automatic_sends_no_contract(world):
    from app import review_leaving

    class Facts:
        paper_approved, is_contract = True, False

    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(
        world, PAPER, READABLE, review_leaving._Gate(Facts()), {PAPER}, out, None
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
        None,
    )
    assert [(d["id"], d["why"]) for d in out["leaving"]] == [(SPEC, CR.WHY_SUBJECT)]
    assert HIDDEN not in json.dumps(out)


def test_a_search_that_fails_is_said_and_the_other_routes_stand(world, monkeypatch):
    from app import review_leaving

    def boom(*_a, **_k):
        raise OSError("invented index fault")

    monkeypatch.setattr(BS, "search_hits", boom)
    found = CR.applicable(world, PAPER, READABLE)
    assert found.parts == [] and found.subject_failed

    class Gate:
        def why_not(self, _row, _kind):
            return None

    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(world, PAPER, READABLE, Gate(), {PAPER}, out, None)
    assert out["not_sent"][-1]["reason"] == BS.SEARCH_FAILED


def test_the_switch_off_finds_nothing_by_subject(world):
    from app.config import settings

    settings.contract_requirements_enabled = False
    try:
        assert CR.applicable(world, PAPER, READABLE).parts == []
    finally:
        settings.contract_requirements_enabled = True


# ---- C.4: how many parts are read: a stated cap on the API, the lane's own size on the connected app ---------------------------


@pytest.fixture
def many(world):
    ids = [f"doc_ca_spec{n}" for n in range(8)]
    # each its own words: the search keeps one of two near-identical passages (`search.deduplicate`)
    said = [
        ("Booster pumps shall be painted grey.", "Every pump must carry a plate."),
        (
            "Firewater pumps shall start within ten seconds.",
            "Diesel driven pumps shall hold fuel for eight hours.",
        ),
        ("Sump pumps shall be vertical.", "A sump pump shall have a strainer basket."),
        (
            "Dosing pumps shall be diaphragm type.",
            "Each dosing pump shall have a calibration pot.",
        ),
        (
            "Pump bearings shall be rated for forty thousand hours.",
            "Pump couplings shall be of the spacer type.",
        ),
        (
            "Pumps in hydrocarbon service shall have dual seals.",
            "Seal pots of the pumps shall be fitted with level gauges.",
        ),
        (
            "Canned pumps shall have a rotor position monitor.",
            "The pumps shall be tested at the vendor works.",
        ),
        (
            "Pump baseplates shall be grouted after alignment.",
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
    for d in ids:
        fts_index.index_document(d)
    return ids


def test_the_api_lane_keeps_its_stated_cap_and_says_n_of_m(world, many):
    """Planted fault: no cap on the paid lane (8 listed)."""
    found = CR.applicable(world, PAPER, READABLE | set(many))
    assert (
        len(found.parts) == CR.MAX_PARTS == 6 and found.cut == 3
    )  # 9 apply: SPEC and the 8 copies
    assert "6 of the 9 contract parts that apply are read" in found.cut_reason()
    assert found.cut_reason().startswith(CR.CUT_REASON)


def test_the_connected_app_reads_every_part_that_applies(world, many):
    """Planted fault: the six-part cap kept on the MCP lane (6 listed, 3 cut)."""
    found = CR.applicable(world, PAPER, READABLE | set(many), lane=True)
    assert len(found.parts) == 9 and found.cut == 0


def test_the_connected_apps_size_still_cuts_and_says_so(world, many, monkeypatch):
    from app.aim_review import mcp_sizes

    order, _hidden = CR.ordered(world, PAPER, READABLE | set(many), None)
    room = sum(CR._chars(world, d) for d, _w in order[:4])
    monkeypatch.setitem(
        mcp_sizes._SIZES, "material", room
    )  # room for the first four parts' text, not the fifth
    found = CR.applicable(world, PAPER, READABLE | set(many), lane=True)
    assert len(found.parts) == 4 and found.cut == 5
    assert (
        found.cut_reason()
        == f"{CR.LANE_CUT_REASON} (4 of the 9 contract parts that apply are read)"
    )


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


def test_the_run_reads_only_the_subject_parts_on_its_stored_list(world, many):
    """A part found by subject but NOT on the list shown before the start is never searched, read or sent; one on it is carried."""
    _shown(world, "run_ca_1", LISTED | {SPEC}, consent=[SPEC])
    r, model = _run(world, "run_ca_1", LISTED | {SPEC}, _model())
    assert r.status == "done", r.stop_reason
    carried = set().union(*(set(c["carries"]) for c in model.asked))
    assert SPEC in carried and not carried & set(many)
    assert [x["id"] for x in r.references if x.get("kind") == CR.KIND_WORDS] == [SPEC]


def test_the_run_on_the_connected_app_has_no_six_part_cap(world, many, monkeypatch):
    from app.aim_review import mcp_sizes

    monkeypatch.setattr(mcp_sizes, "on", lambda: True)
    order, _hidden = CR.ordered(world, PAPER, READABLE | set(many), None)
    listed, cut = CR.kept(world, order, mcp_sizes.on())
    assert len(listed) == 9 and cut == 0
    monkeypatch.setattr(mcp_sizes, "on", lambda: False)
    assert CR.kept(world, order, mcp_sizes.on())[1] == 3


# ---- C.5: a part of a contract is never suggested as a contractor submittal ----------------------------------------------------


@pytest.fixture
def loose(conn):
    """Two role-less papers whose kind reads "procedure": one carries a contract part's label on its first page, one does not."""
    with conn:
        for d, first in (("doc_ca_sched", "SCHEDULE \"Q\" - ATTACHMENT 2\nInvented inspection procedure\n"),
                         ("doc_ca_proc", "INSPECTION PROCEDURE\nInvented steps of an inspection\n")):  # fmt: skip
            _doc(conn, d, f"{d}.pdf", "CONTRACTOR_SUBMITTAL", {1: first})
            conn.execute(
                "UPDATE document_classification SET document_role = NULL WHERE document_id = ?",
                (d,),
            )
            conn.execute(
                "INSERT INTO document_kinds (document_id, kind, state, evidence, router_version, routed_at)"
                " VALUES (?, 'procedure', 'suggested', ?, '1', 'x')",
                (
                    d,
                    json.dumps(
                        {
                            "role_suggestion": {
                                "role": "CONTRACTOR_SUBMITTAL",
                                "basis": "kind",
                                "kind": "procedure",
                            }
                        }
                    ),
                ),
            )
    return conn


def test_the_one_click_offer_never_groups_a_contract_part_as_a_submittal(loose):
    """Planted fault: the guard removed from `pending_groups` (the schedule's attachment offered as a contractor submittal)."""
    from app.api import upload_role_suggestion as U

    class All:
        is_admin = True

        def may_read(self, _d):
            return True

    roles = {
        d: g["role"] for g in U.pending_groups(loose, All()) for d in g["document_ids"]
    }
    assert roles == {
        "doc_ca_sched": "CONTRACT_DOCUMENT",
        "doc_ca_proc": "CONTRACTOR_SUBMITTAL",
    }


def test_the_served_suggestion_of_a_contract_part_is_a_contract_document(loose):
    """Planted fault: the guard removed from `doc_router.of_documents` (the stored submittal suggestion served as it was)."""
    from app import doc_router

    served = doc_router.of_documents(["doc_ca_sched", "doc_ca_proc"])
    said = {
        d: v["document_kind_evidence"].get("role_suggestion", {}).get("role")
        for d, v in served.items()
    }
    assert said == {
        "doc_ca_sched": "CONTRACT_DOCUMENT",
        "doc_ca_proc": "CONTRACTOR_SUBMITTAL",
    }
    assert served["doc_ca_sched"]["document_kind_evidence"]["role_suggestion"][
        "why"
    ].startswith("a part of a contract")


def test_a_stored_contract_kind_keeps_its_evidence_but_not_a_submittal_suggestion(
    loose,
):
    """Planted fault: the served evidence of a paper whose stored kind is a contract (served as stored) keeps the page's
    "contractor submittal" suggestion."""
    from app import doc_router

    stored = {"cue": "router", "role_suggestion": {"role": "CONTRACTOR_SUBMITTAL", "basis": "page", "page": "review",
                                                   "kind": "contract", "kind_says": "CONTRACT_DOCUMENT"}}  # fmt: skip
    with loose:
        loose.execute(
            "UPDATE document_kinds SET kind = 'contract', evidence = ? WHERE document_id = 'doc_ca_proc'",
            (json.dumps(stored),),
        )
    got = doc_router.of_documents(["doc_ca_proc"])["doc_ca_proc"]
    assert (
        got["document_kind"] == "contract"
        and got["document_kind_evidence"]["cue"] == "router"
    )
    offer = got["document_kind_evidence"]["role_suggestion"]
    assert (offer["role"], offer["page"], offer["instead_of"]) == (
        "CONTRACT_DOCUMENT",
        "review",
        "CONTRACTOR_SUBMITTAL",
    )


def test_the_written_suggestion_of_a_contract_part_is_a_contract_document(
    loose, monkeypatch
):
    """Planted fault: the guard removed from `document_kind.suggest_kind_and_role`."""
    from app import document_kind
    from app.config import settings

    monkeypatch.setattr(settings, "upload_role_suggestion_enabled", True)
    monkeypatch.setattr(
        document_kind, "upload_context", lambda _d: "review"
    )  # uploaded on the review page: "submittal" by page
    assert (
        document_kind.suggest_kind_and_role("doc_ca_sched")["role"]
        == "CONTRACT_DOCUMENT"
    )
    assert (
        document_kind.suggest_kind_and_role("doc_ca_proc")["role"]
        == "CONTRACTOR_SUBMITTAL"
    )


def test_a_persons_choice_is_never_overruled(loose):
    from app import role_suggestion_guard as G

    with loose:
        loose.execute(
            "UPDATE document_kinds SET state = 'confirmed' WHERE document_id = 'doc_ca_sched'"
        )
    offer = {"role": "CONTRACTOR_SUBMITTAL", "basis": "kind", "kind": "procedure"}
    assert (
        G.guarded(loose, "doc_ca_sched", offer) == offer
    )  # an engineer confirmed it is a procedure, not a contract part
    assert G.guarded(loose, "doc_ca_proc", {"role": "COMPANY_STANDARD"}) == {
        "role": "COMPANY_STANDARD"
    }
    db.reset_connection()


def _rows(table):
    return [
        tuple(r) for r in db.connect().execute(f"SELECT * FROM {table} ORDER BY 1, 2")
    ]


def test_the_suggestion_guard_writes_no_role_and_no_document(loose, monkeypatch):
    """Review of #2145 (send gate): every C.5 path is read-only for roles. `document_classification` (every column) and `documents`
    are the same before and after the guard, the one-click groups, the served evidence and the written suggestion, on a contract
    part that holds a stored submittal suggestion. The kind row's evidence is not compared: `suggest_kind_and_role` wrote it before
    this change too. Planted fault: `classification.set_role(...)` called inside `guarded`."""
    from app import doc_router, document_kind
    from app import role_suggestion_guard as G
    from app.api import upload_role_suggestion as U
    from app.config import settings

    class All:
        is_admin = True

        def may_read(self, _d):
            return True

    monkeypatch.setattr(settings, "upload_role_suggestion_enabled", True)
    monkeypatch.setattr(document_kind, "upload_context", lambda _d: "review")
    ids = ["doc_ca_sched", "doc_ca_proc"]
    tables = ("document_classification", "documents")
    before = {t: _rows(t) for t in tables}
    assert {r[0] for r in before["document_classification"]} >= set(
        ids
    )  # role-less rows exist, so a role write would show
    assert G.contract_part_ids(loose, ids).keys() == {
        "doc_ca_sched"
    }  # the fixture holds a contract part ...
    offer = json.loads(
        loose.execute(
            "SELECT evidence FROM document_kinds WHERE document_id = 'doc_ca_sched'"
        ).fetchone()[0]
    )["role_suggestion"]
    assert (
        offer["role"] == "CONTRACTOR_SUBMITTAL"
    )  # ... with a stored submittal suggestion
    for d in ids:
        G.guarded(loose, d, dict(offer))
    U.pending_groups(loose, All())
    doc_router.of_documents(ids)
    for d in ids:
        document_kind.suggest_kind_and_role(d)
    assert {t: _rows(t) for t in tables} == before
    db.reset_connection()
