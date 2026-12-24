"""Owner C.6 (6 Dec 2026): ONE answer to "what kind is this document", and every count by kind agrees.

"Establish one consistent source of truth for document classifications, register counts, dashboard counts and drawing/P&ID
counts." `document_register_list.kinds` is the one answer (the register type with the role, an engineer-confirmed kind first,
the kind reader's suggestion when the register reader recorded none), `kind_counts` the one count, both over `library_ids`
(what the person may open, less merged files kept as the original). Here every place that counts documents by kind is read
for the same person and must say the same number; a forged disagreement must be caught. Invented values only.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import access, chat_counts, classification, corpus, db, metrics
from app import document_register as R
from app import document_register_list as L
from app.api import drawing_tags as drawing_tags_api
from app.config import settings
from app.main import app

NOW = "2026-12-06T00:00:00Z"


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "kinds.sqlite")
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    db.reset_connection()
    db.init_db()
    from app import fts_index

    fts_index.ensure_schema()   # the Dashboard's figures read the keyword index too
    yield
    db.reset_connection()


def _doc(conn, doc_id, *, status="ready", register_kind=None, role=None, recorded=None, confirmed=False):
    conn.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at)"
                 " VALUES (?,?,?,1,?,?,1,?)", (doc_id, f"INV-{doc_id}-9999.pdf", f"sha-{doc_id}", f"{doc_id}.pdf", status, NOW))
    if register_kind or role:
        conn.execute("INSERT INTO document_classification (document_id,register_kind,document_role,suggested_by)"
                     " VALUES (?,?,?,'rules')", (doc_id, register_kind, role))
    if recorded:
        if confirmed:
            conn.execute("INSERT INTO users (id,email,display_name,password_hash,created_at) VALUES ('eng','e@invented.test','e','x',?)"
                         " ON CONFLICT DO NOTHING", (NOW,))
        conn.execute("INSERT INTO document_kinds (document_id,kind,state,routed_at,confirmed_by) VALUES (?,?,?,?,?)",
                     (doc_id, recorded, "confirmed" if confirmed else "suggested", NOW, "eng" if confirmed else None))


@pytest.fixture
def library():
    with db.connect() as conn:
        _doc(conn, "c1", role="CONTRACT_DOCUMENT")
        _doc(conn, "c2", register_kind="contract")
        _doc(conn, "s1", role="COMPANY_STANDARD")
        _doc(conn, "d1", recorded="datasheet")                                  # no register type: the kind reader's suggestion
        _doc(conn, "d2", register_kind="procedure", recorded="datasheet", confirmed=True)   # an engineer's kind wins
        _doc(conn, "pr1", register_kind="procedure", status="processing")
        _doc(conn, "p1", register_kind="pid")
        _doc(conn, "dw1", register_kind="drawing")
        _doc(conn, "o1")                                                        # nothing decides it: other, awaiting a type
        _doc(conn, "m1", register_kind="contract", status="split_into_parts")    # a merged file kept as the original
        _doc(conn, "h1", register_kind="drawing")                               # the person may not open it
        _doc(conn, "cd1", register_kind="drawing", role="CONTRACT_DOCUMENT")    # a drawing in a contract package is a drawing
        _doc(conn, "sb1", role="CONTRACTOR_SUBMITTAL", recorded="datasheet")    # a submittal's kind is what it is
        # the register's type "contract" only repeats the role: a GUESS of the kind reader does not outrank it (17 Dec 2026: the Type
        # column and the tab say one thing); an engineer's confirmed kind does (cd3)
        _doc(conn, "cd2", register_kind="contract", role="CONTRACT_DOCUMENT", recorded="drawing")
        _doc(conn, "cd3", register_kind="contract", role="CONTRACT_DOCUMENT", recorded="drawing", confirmed=True)
        _doc(conn, "cp1", register_kind="contract", role="CONTRACT_DOCUMENT", recorded="procedure")  # still a contract paper
    return frozenset({"c1", "c2", "s1", "d1", "d2", "pr1", "p1", "dw1", "o1", "m1", "cd1", "sb1", "cd2", "cp1", "cd3"})


def _scope(allowed):
    return access.AccessScope(user_id=None, allowed_document_ids=frozenset(allowed), unrestricted=True)


def _number(sentence: str) -> int:
    return int(sentence.split()[0])


def places(allowed) -> dict[str, dict[str, int]]:
    """{place: {kind: count, "documents": total}} for every place that counts documents by kind, for one person."""
    scope = _scope(allowed)
    one = L.kind_counts(allowed)
    listing = L.listing(scope)
    coverage = classification.coverage(scope)
    corpus_by = {k: corpus.kind_counts(k, allowed_document_ids=allowed) for k in ("procedure", "datasheet", "drawing", "pid")}
    chat = {k: _number(chat_counts.answer(f"how many {w}", allowed_document_ids=allowed)["answer"])
            for k, w in (("procedure", "procedures"), ("datasheet", "datasheets"), ("drawing", "drawings"), ("pid", "pids"),
                         ("contract", "contracts"))}
    with db.connect() as conn:
        drawing_tags_api.drawing_tags.ensure(conn)
    backfill = drawing_tags_api.backfill_progress(scope)
    return {
        "one home (kind_counts)": {**{r["kind"]: r["count"] for r in one["by_kind"]}, "documents": one["documents"]},
        "Documents page buttons (/api/register)": {
            **{b["id"]: b["count"] for b in listing["buttons"] if b["id"] != "all"},
            "documents": next(b["count"] for b in listing["buttons"] if b["id"] == "all")},
        "Dashboard (coverage.by_kind)": {r["kind"]: r["count"] for r in coverage["by_kind"]},
        "Dashboard documents tile (metrics)": {"documents": metrics.corpus(sorted(allowed))["documents"]},
        "Chat counts": chat,
        "Chat 'what is loaded' (corpus)": {k: v["loaded"] + v["not_loaded"] for k, v in corpus_by.items()},
        "Drawing / P&ID counts (drawing tags)": {"drawing": backfill["drawing_documents"], "pid": backfill["pid_documents"]},
    }


def disagreements(found: dict[str, dict[str, int]]) -> list[str]:
    """Every (place, kind) whose count differs from the one home's."""
    home = found["one home (kind_counts)"]
    return [f"{place}: {kind} {n} != {home[kind]}" for place, counts in found.items()
            for kind, n in counts.items() if n != home[kind]]


def test_every_place_says_the_one_homes_number(library):
    found = places(library)
    assert disagreements(found) == []
    home = found["one home (kind_counts)"]
    # the rule itself, on invented papers: an engineer's kind wins, the kind reader's suggestion fills a gap, the role decides
    # Contract and Standard, the merged original and the paper the person may not open are not counted
    assert {k: home[k] for k in ("contract", "standard", "datasheet", "procedure", "pid", "drawing", "other", "documents")} == {
        "contract": 4, "standard": 1, "datasheet": 3, "procedure": 1, "pid": 1, "drawing": 3, "other": 1, "documents": 14}
    assert L.kind_of("cd2", library) == "contract" and L.kind_of("cd3", library) == "drawing" and L.kind_of("cp1", library) == "contract"


def test_a_forged_disagreement_is_caught(library):
    found = places(library)
    found["Dashboard (coverage.by_kind)"]["drawing"] += 1
    assert disagreements(found) == ["Dashboard (coverage.by_kind): drawing 4 != 3"]


def test_a_place_reading_another_field_is_caught(library, monkeypatch):
    """The planted fault: the Dashboard counts by the kind reader's field alone, as an older place did."""
    def by_recorded_kind(scope):
        with db.connect() as conn:
            rows = conn.execute("SELECT kind, COUNT(*) FROM document_kinds GROUP BY kind").fetchall()
        got = {r[0]: r[1] for r in rows}
        return {"by_kind": [{"kind": b, "label": w, "count": got.get(b, 0)} for b, w in R.BUTTONS if b not in R.SHOWN_AS],
                "kind_boundary": None, "awaiting_type": 0}

    monkeypatch.setattr(classification, "_by_kind", by_recorded_kind)
    caught = disagreements(places(library))
    assert "Dashboard (coverage.by_kind): contract 0 != 4" in caught and "Dashboard (coverage.by_kind): datasheet 2 != 2" not in caught


def test_every_count_states_its_boundary_and_never_counts_an_unreadable_paper(library):
    one = L.kind_counts(library)
    assert one["boundary"].startswith("Counted over the library documents you can open")
    assert "1 merged file kept as the original is counted apart" in one["boundary"]
    assert "h1" not in L.kinds(library) and "m1" not in L.kinds(library)
    assert L.kind_of("h1", library) is None and L.kind_of("dw1", library) == "drawing"
    assert L.kinds(frozenset()) == {} and L.kind_counts(frozenset())["documents"] == 0
    assert "counted apart" in L.listing(_scope(library))["boundary"]


def test_the_register_record_of_a_merged_original_still_opens(library):
    body = TestClient(app).get("/api/register/m1")   # not counted, but its own record still opens by id
    assert body.status_code == 200 and body.json()["row"]["document_id"] == "m1"


def test_the_review_page_picker_can_read_the_one_answer(library):
    """For C.10: `picker_group_of(kinds()[id], role)` places every paper in the picker's six groups from the one answer."""
    from app import paper_picker

    found = L.kinds(library)
    roles = {"sb1": "CONTRACTOR_SUBMITTAL", "c1": "CONTRACT_DOCUMENT", "cd1": "CONTRACT_DOCUMENT", "s1": "COMPANY_STANDARD"}
    groups = {d: L.picker_group_of(k, roles.get(d)) for d, k in found.items()}
    assert set(groups.values()) <= set(paper_picker.GROUPS)
    assert groups["sb1"] == "Submittals" and groups["cd1"] == "Drawings" and groups["p1"] == "Drawings"
    assert groups["c1"] == groups["c2"] == "Contracts and Specifications" and groups["s1"] == "Standards"
    assert groups["d1"] == groups["o1"] == "Other"


def test_the_type_column_and_the_tab_say_one_thing_and_the_picker_counts_the_documents_page_set(library):
    """17 Dec 2026: a contract-role paper whose kind is only a guess shows Contract in the Type column AND sits under the Contract tab;
    a paper with no recorded type shows the kind that decided its tab, not "Unknown"; the review picker counts exactly the documents
    the Documents page counts (merged originals left out, said in words)."""
    from app import paper_picker

    scope = _scope(library)
    rows = {r["document_id"]: r for r in L.all_rows(scope)}
    assert rows["cd2"]["type_words"] == R.label_of("contract") and rows["cd2"]["button"] == "contract"
    assert rows["cd3"]["button"] == "drawing"
    assert rows["d1"]["type_words"] == "Datasheet" and rows["d1"]["button"] == "datasheet"   # no register type: the decided kind
    assert rows["o1"]["type_words"] == "Unknown"
    picked = paper_picker.picker(scope)
    page = next(b["count"] for b in L.listing(scope)["buttons"] if b["id"] == "all")
    assert picked["total"] == page == 14
    assert "1 merged file kept as the original is left out" in picked["boundary"]


def test_the_documents_button_equals_the_review_headers_contract_reading_for_contract_role_papers(library):
    """The Documents button and the review header's "contract document?" reading (`paper_issuer.contract_parts`) agree for every
    paper whose role is contract document and whose register type repeats it (a guess never moves it; an engineer's kind does)."""
    from app import paper_issuer

    ids = ["c1", "cd2", "cd3", "cp1"]
    with db.connect() as conn:
        header = paper_issuer.contract_parts(conn, ids)
    kinds = L.kinds(library)
    for i in ids:
        assert (kinds[i] == "contract") == (i in header), i
