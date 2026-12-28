"""Faults of the whole walk through the live app (owner, 25 Dec 2026: "fix all of them"): the find box forgives a mistyped word, the
Standards Library finds a subject, and neither waits at its first opening. INVENTED papers only."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import access, db, fts_index, helper_process, paper_covers, submittal_review, warmup
from app import document_register_list as L
from app import document_register_shown as shown
from app import standards_subject_search as subject
from app.main import app
from tests.test_document_register_search import ALL, _paper, library  # noqa: F401 - fixture
from tests.test_document_register_shown import STD, STD_PAGE, _doc, temp_db  # noqa: F401 - fixture


def _page(q: str, ids=ALL) -> dict:
    return L.listing(access.AccessScope(user_id=None, allowed_document_ids=frozenset(ids)), q=q, sort="best")


def _ids(page: dict) -> list[str]:
    return [r["document_id"] for r in page["rows"]]


@pytest.mark.parametrize(
    ("typed", "right", "read"),
    [
        ("fire water pump datahseet", "fire water pump datasheet", [("datahseet", "datasheet")]),
        ("fier water pmup datashet", "fire water pump datasheet", [("fier", "fire"), ("pmup", "pump"), ("datashet", "datasheet")]),
        ("mechancial datasheet hot oil", "mechanical datasheet hot oil", [("mechancial", "mechanical")]),
        ("firewatter demand calcualtoin", "firewater demand calculation", [("firewatter", "firewater"), ("calcualtoin", "calculation")]),
    ],
)
def test_a_mistyped_word_is_read_as_the_nearest_printed_one_and_it_is_said(typed, right, read):
    page, wanted = _page(typed), _page(right)
    assert _ids(page) == _ids(wanted) != []
    assert [(w["typed"], w["read"]) for w in page["read_as"]] == read
    assert wanted["read_as"] == [] and page["partial_match"] is False


@pytest.mark.parametrize(
    "q",
    [
        "TQ-47",  # a number is never "nearly" another number
        "saes z 005",
        "0001-0783",
        "dump datasheet",  # four letters: another word, not a slip
        "turbine datasheet",
    ],
)
def test_a_number_or_another_word_is_never_read_as_a_slip(q):
    page = _page(q)
    assert (page["total"], page["read_as"]) == (0, []), q


def test_changed_places_are_read_right_though_the_letters_stand_inside_another_word():
    _paper("rect", "999999X-1234-SP-0003-0001", "DATASHEET\nBATTERY RECTIFIER WATER PUMP")
    page = _page("fier water demand", (*ALL, "rect"))
    assert (_ids(page), page["read_as"]) == (["calc"], [{"typed": "fier", "read": "fire"}])
    page = _page("ectifier", (*ALL, "rect"))  # part of a word finds its paper as it always did
    assert (_ids(page), page["read_as"]) == (["rect"], [])
    assert _page("tifier datasheets oil", (*ALL, "rect"))["read_as"] == [], "a part of a word is no slip"


def test_words_that_stand_side_by_side_as_typed_come_before_the_same_words_apart():
    _paper("apart", "999999X-1234-SP-0003-0001", "DATASHEET\nPUMPS, FIRE DOORS, WELL AND WATER")
    _paper("beside", "999999X-1234-SP-0003-0002", "DATASHEET\nZONE FIRE WATER AND WELL PUMPS")
    assert _ids(_page("fire water well pumps", ("apart", "beside"))) == ["beside", "apart"]


@pytest.mark.parametrize("typed", ["inspection", "production", "plumbing"])
def test_another_long_word_is_not_a_slip_and_the_near_papers_stay(typed):
    _paper("skid", "999999X-1234-SP-0003-0001", "FIRE PUMP INJECTION SKID")
    _paper("guard", "999999X-1234-SP-0003-0002", "FIRE PUMP PROTECTION PUMPING PLAN")
    page = _page(f"fire pump {typed}", ("skid", "guard"))
    assert (sorted(_ids(page)), page["partial_match"], page["read_as"]) == (["guard", "skid"], True, [])


def test_a_word_printed_in_a_paper_that_a_filter_hides_is_no_slip():
    _paper("valve", "999999X-1234-SP-0003-0001", "DATASHEET\nVALVE")
    _paper("value", "999999X-1234-SP-0003-0002", "DATASHEET\nVALUE")
    scope = access.AccessScope(user_id=None, allowed_document_ids=frozenset({"valve", "value"}))
    page = L.listing(scope, q="value", sort="best", filters={"number": "0003-0001"})
    assert (page["total"], page["read_as"]) == (0, [])


def test_a_word_that_stands_in_a_paper_is_never_changed():
    _paper("valve", "999999X-1234-SP-0003-0001", "DATASHEET\nVALVE")
    _paper("value", "999999X-1234-SP-0003-0002", "DATASHEET\nVALUE")
    ids = (*ALL, "valve", "value")
    assert (_ids(_page("value datasheet", ids)), _page("value datasheet", ids)["read_as"]) == (["value"], [])
    # and one that only stands in a paper the person may not open is unknown to them: read from their own papers alone (rule 5)
    page = _page("value datasheet", (*ALL, "valve"))
    assert (_ids(page), page["read_as"]) == (["valve"], [{"typed": "value", "read": "valve"}])


# ------------------------------------------------------------------------------------------------ the Standards Library


@pytest.fixture()
def standards(temp_db):  # noqa: F811
    submittal_review.ensure_schema()
    with db.connect() as c:
        paper_covers.ensure(c)
    for doc, name, clause in (
        ("s1", "SAES-Z-901.pdf", "This standard covers fire water pumps and their drivers in invented plants."),
        ("s2", "SAES-Z-902.pdf", "This standard covers pumps for hot oil. The water system and fire alarms are in others."),
        ("s3", "SAES-Z-903.pdf", "This standard covers invented widgets."),
        ("s4", "Fire Water Pumps SAES-Z-904.pdf", ""),
    ):
        _doc(doc, name, "", role=STD)
        with db.connect() as c:
            c.execute("INSERT INTO paper_governs(document_id, clause, cut, page, guessed, tables_json, follows_json, clauses_json)"
                      " VALUES (?, ?, 0, 1, 0, '[]', '[]', '[]')", (doc, clause))  # fmt: skip
    _doc("contract", "Fire water pumps.pdf", "", role="CONTRACT_DOCUMENT")
    return TestClient(app)


def _find(client, q: str) -> dict:
    r = client.get("/api/standards/search", params={"q": q})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_subject_is_found_in_the_scope_clause_its_name_first_and_the_phrase_before_loose_words(standards):
    assert _find(standards, "fire water pumps") == {"ids": ["s4", "s1", "s2"], "partial_match": False, "read_as": [], "also": []}
    assert _find(standards, "firewater pump")["ids"][:2] == ["s4", "s1"]
    assert _find(standards, "widget")["ids"] == ["s3"]
    assert _find(standards, "SAES-Z-903")["ids"] == ["s3"] == _find(standards, "z 903")["ids"]
    assert _find(standards, "wid")["ids"] == [], "of a clause only whole words count"
    assert _find(standards, "fier water pumps") == {**_find(standards, "fire water pumps"), "read_as": [{"typed": "fier", "read": "fire"}]}
    assert standards.get("/api/standards/search").status_code == 422
    assert standards.get("/api/standards/search", params={"q": "x", "other": "1"}).status_code == 422


def test_the_standard_named_after_most_of_the_words_is_given_beside_one_that_only_mentions_them_all(standards):
    _doc("s6", "Fire Water Systems SAES-Z-906.pdf", "", role=STD)
    with db.connect() as c:
        c.execute("DELETE FROM documents WHERE id = 's4'")
    assert sorted(_find(standards, "fire water pumps")["ids"]) == ["s1", "s2", "s6"]
    assert sorted(_find(standards, "fire water drivers")["ids"]) == ["s1", "s6"]
    assert _find(standards, "fire water 9999")["ids"] == [], "never without the number that was typed"


def test_a_standard_the_person_may_not_open_is_neither_found_nor_used(standards):
    may = access.AccessScope(user_id=None, allowed_document_ids=frozenset({"s2", "s3", "contract"}))
    app.dependency_overrides[access.current_scope] = lambda: may
    try:
        assert _find(standards, "fire water pumps")["ids"] == ["s2"]
        assert _find(standards, "drivers") == {"ids": [], "partial_match": False, "read_as": [], "also": []}
    finally:
        app.dependency_overrides.pop(access.current_scope)


def test_the_library_shows_the_title_the_cover_prints_and_stores_nothing(standards):
    _doc("s5", "SAES-Z-999.pdf", STD_PAGE, role=STD)
    conn = db.connect()
    before = conn.total_changes
    row = next(r for r in standards.get("/api/standards").json() if r["id"] == "s5")
    assert row["title"] is None and row["shown_title"] == shown.for_documents(conn, {"s5": "SAES-Z-999.pdf"})["s5"]["title"][0]
    assert conn.total_changes == before


# ------------------------------------------------------------------------------------------------ the first opening


def test_the_counts_of_the_library_come_from_an_index_that_no_other_read_uses(standards):
    from app import standards as S

    conn = db.connect()
    may = frozenset({"s1", "s2"})

    def asked(read) -> list[str]:
        seen: list[str] = []
        conn.set_trace_callback(seen.append)
        read(allowed_document_ids=may)
        conn.set_trace_callback(None)
        return [q for q in seen if "standard_requirements" in q and q.lstrip().upper().startswith(("SELECT", "WITH"))]

    def plans(queries: list[str]) -> str:
        return " / ".join(r[3] for q in queries for r in conn.execute("EXPLAIN QUERY PLAN " + q))

    listed, queue = asked(S.list_standards), asked(S.verification_queue)
    assert listed and queue
    assert "COVERING INDEX idx_standard_requirements_counts" in plans(listed)
    before = plans(queue)
    with conn:
        conn.execute("DROP INDEX idx_standard_requirements_counts")
    assert plans(queue) == before


def test_the_title_pages_are_read_ahead_beside_the_server_and_nothing_is_written(temp_db, monkeypatch):  # noqa: F811
    for n in range(shown.FEW + 5):
        _doc(f"d{n}", f"SAES-Z-{100 + n}.pdf", STD_PAGE, role=STD)
    shown._READ.clear()
    sent, real = [], helper_process.LOOKUP.run

    def run(work, *args):
        sent.append(work.__name__)
        return real(work, *args)

    monkeypatch.setattr(helper_process.LOOKUP, "run", run)
    conn = db.connect()
    before = list(conn.iterdump())
    names = [name for name, _step in warmup.STEPS]
    assert names.index("register") < names.index("deliverables")
    dict(warmup.STEPS)["register"]()
    assert "read_papers" in sent and list(conn.iterdump()) == before
    sent.clear()
    TestClient(app).get("/api/register", params={"limit": 200}).raise_for_status()
    assert sent == [], "read again at the first opening"


def test_many_papers_are_read_the_same_in_parts_as_one_by_one(temp_db, monkeypatch):  # noqa: F811
    names = {f"d{n}": f"SAES-Z-{100 + n}.pdf" for n in range(shown.FEW + 3)}
    for doc, name in names.items():
        _doc(doc, name, STD_PAGE.replace("999", name[7:10]), role=STD)
    conn = db.connect()
    shown._READ.clear()
    one_by_one = {d: shown.for_documents(conn, {d: n}, set(names))[d] for d, n in names.items()}
    shown._READ.clear()
    monkeypatch.setattr(shown, "AT_ONCE", 7)
    assert shown.for_documents(conn, names) == one_by_one


def test_a_big_library_of_long_scope_clauses_is_searched_quickly(standards):
    """6,000 characters is the most that is kept of a clause; 1,000 of them took 1.2 seconds a search when each was read by a pattern."""
    import time

    from app import document_register_search as search

    filler = " ".join(f"clause{chr(97 + n % 26)}{chr(97 + n // 26 % 26)} vessel" for n in range(400))[:5900]
    rows = [{"document_id": f"b{n}", "title": f"INVENTED BOOK {n}"} for n in range(1500)]
    about = {r["document_id"]: f"{r['title']} {filler} {'fire water pumps' if n % 500 == 7 else ''}" for n, r in enumerate(rows)}
    assert set(search.rank(db.connect(), rows, "fire water pump", {}, about).scores) == {"b7", "b507", "b1007"}
    began = time.process_time()
    search.rank(db.connect(), rows, "fire water pump", {}, about)
    assert time.process_time() - began < 0.6


def _says(doc: str, *passages: str) -> None:
    with db.connect() as c:
        for n, text in enumerate(passages):
            c.execute("INSERT INTO chunks(id, document_id, filename, ordinal, text, page_start, page_end, token_count, content_hash)"
                      " VALUES (?, ?, '', ?, ?, 1, 1, 9, ?)", (f"{doc}-{n}", doc, n, text, f"{doc}-{n}"))  # fmt: skip
    fts_index.ensure_schema()
    fts_index.index_document(doc)


def test_an_equal_word_is_looked_for_too_and_named(standards):
    _doc("coat", "Protective Coatings SAES-Z-905.pdf", "", role=STD)
    _doc("ground", "Grounding SAES-Z-906.pdf", "", role=STD)
    assert _find(standards, "painting") == {"ids": ["coat"], "partial_match": False, "read_as": [], "also": [{"typed": "painting", "read": "coating"}]}
    assert _find(standards, "earthing")["ids"] == ["ground"]
    assert _find(standards, "coatings")["ids"] == ["coat"], "the other way round nothing is lost"
    assert _find(standards, "widget")["also"] == []


def test_what_a_standard_speaks_of_finds_it_and_a_single_mention_does_not(standards):
    _doc("coat", "Protective Coatings SAES-Z-905.pdf", "", role=STD)
    _says("coat", *["The coating of steel is done in the shop."] * 6)
    _says("s3", "Steel is delivered with its coating.", *["Widgets are invented."] * 6)
    _says("contract", *["The coating of steel is done in the shop."] * 6)
    assert _find(standards, "painting of steel")["ids"] == ["coat"], "one mention is no subject, and a paper outside the library is never named"


def test_words_far_apart_in_a_scope_clause_come_after_a_standard_that_speaks_of_them(standards):
    _doc("pumps", "Centrifugal Pumps SAES-Z-907.pdf", "", role=STD)
    _says("pumps", *["The fire pump starts by itself."] * 8, *["Seals."] * 4)
    ids = _find(standards, "fire pump")["ids"]
    assert ids[0] == "s4" and ids.index("pumps") < ids.index("s2")


def test_the_text_of_a_paper_outside_the_callers_list_finds_nothing(standards):
    _doc("coat", "Protective Coatings SAES-Z-905.pdf", "", role=STD)
    _says("coat", *["The coating of steel is done in the shop."] * 6)
    rows = [{"document_id": "s3", "name": "SAES-Z-903.pdf", "title": None, "number": "SAES-Z-903", "button": "standard", "type_words": "Standard"}]
    assert subject.search(db.connect(), rows, "coating of steel", {}, {}).scores == {}


def test_a_number_is_searched_as_a_number_only(standards):
    _says("s1", *["Compare SAES-Z-903 for steel."] * 9)
    assert _find(standards, "SAES-Z-903")["ids"] == ["s3"]


@pytest.mark.parametrize(
    ("q", "found", "others", "also"),
    [
        # (words, (title, what its text says), other papers that must stay out, the word the page names)
        ("ups", ("Power Supplies", "The uninterruptible power supply feeds the panel."), [("Isolation Valves", "The valve upstream is closed; an upset is avoided."), ("Upstream Works", "Upstream.")], ["uninterruptible power supply"]),
        ("steam generator", ("Steam Generators", "The steam generator is fired."), [("Diesel Genset", "The genset uses no steam.")], []),
        ("noise", ("Noise Control", "The noise is below the limit."), [("Acoustic Emission Testing", "Acoustic emission finds cracks."), ("Weld Quality", "Sound practice and soundness.")], []),
        ("crane", ("Cranes", "The crane lifts."), [("Hoists", "The hoist lifts.")], []),
        ("h2s", ("Hydrogen Sulfide Safety", "The hydrogen sulfide alarm rings."), [], ["hydrogen sulfide"]),
        ("non-destructive testing", ("NDT of Welds", "NDT is done by a level II person."), [], ["ndt"]),
        ("nde", ("Weld Checks", "Non-destructive testing is done."), [("Double Ended Switchgear", "Ended.")], ["non destructive testing"]),
        ("fire fighting", ("Firefighting", "Firefighting water."), [("Fire Proofing of Steel", "Passive fire protection by concrete.")], []),
        ("relief valves", ("Pressure Devices", "The PSV is set."), [], ["psv"]),
        ("hydrostatic test", ("Shop Tests", "The hydrotest is done."), [("Pneumatic Tests", "The pneumatic pressure test is done with air.")], ["hydrotest"]),
        ("nondestructive testing", ("NDE of Welds", "NDE is done."), [("Double Ended Switchgear", "Ended.")], ["nde"]),
        ("painting", ("Tank Work", "The coating is applied."), [], ["coating"]),
    ],
)  # fmt: skip
def test_equal_words_are_equal_and_no_wider_and_the_page_names_them(standards, q, found, others, also):
    for n, (title, text) in enumerate([found, *others]):
        _doc(f"p{n}", f"{title} SAES-Z-92{n}.pdf", "", role=STD)
        _says(f"p{n}", *[text] * 8, *["Other words."] * 2)
    answer = _find(standards, q)
    assert (answer["ids"], [a["read"] for a in answer["also"]]) == (["p0"], also)


@pytest.mark.parametrize(
    ("q", "title", "text"),
    [
        ("welds", "Shop Checks", "The welds are checked."),
        ("pipe supports", "Steel Structures", "The pipes stand on supports."),
        ("tank painting", "Steel Structures", "The tanks get a coating."),
        ("bolt torque", "Flanged Joints", "The bolts get a torque."),
        ("pump vibration", "Rotating Machines", "The pumps are checked for vibration."),
        ("weld repair", "Fabrication", "Welding repair is allowed once."),
    ],
)
def test_a_short_word_that_is_no_name_keeps_its_endings_in_the_text(standards, q, title, text):
    _doc("a", f"{title} SAES-Z-930.pdf", "", role=STD)
    _says("a", *[text] * 8, *["Other words."] * 2)
    assert _find(standards, q)["ids"] == ["a"]
