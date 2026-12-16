"""Goal 7 (20 people at once): the search CPU path does each piece of work once, and every result is unchanged.

1. The ranked field (keyword + dense + fusion + cross-encoder + floor + cap) is built once per question, scope and library
   state, and each caller cuts its own `limit` from it (`search._ranked_field`). PARITY: on an invented corpus ingested by
   the real pipeline (staged e5 and cross-encoder), 30 invented questions give the same top-10 ids in the same order, the same
   answer passages and the same coverage table as with nothing kept (`SEARCH_CACHE_SECONDS = 0`, every call builds).
2. The coverage table asks ONE posting query per term (`fts_index.term_documents`) instead of one FTS count per term and
   document: the same table as the per-document `term_occurrences` loop, in any scope.
3. The same field asked while it is being built waits for it (single flight); a field whose rerank did not run is never kept;
   another scope or a library change builds again.

Invented text only. Single process."""

from __future__ import annotations

import threading
import time
from textwrap import wrap

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import answer, coverage, db, fts_index, search
from app.config import settings
from app.ingest import IngestionWorker
from app.main import app

#: {document key: [(clause heading, clause body)]}, one clause per page. Invented.
CORPUS = {
    "PUMPS": [
        (
            "4.1 Seal Flush Plan",
            "The mechanical seal flush plan (MSFP) of the pump shall be plan 11 with a cyclone separator.",
        ),
        (
            "4.2 Net Positive Suction Head",
            "The Net Positive Suction Head (NPSH) margin shall be at least 1.2 m over the rated flow.",
        ),
        (
            "4.3 Vibration",
            "Bearing housing vibration of the pump shall not exceed 3.0 mm/s during the factory acceptance test.",
        ),
        (
            "4.4 Nozzle Loads",
            "Nozzle loads on the pump casing shall not exceed twice the tabulated values.",
        ),
        (
            "4.5 Test Duration",
            "The factory acceptance test (FAT) shall run for 4 hours at the rated point.",
        ),
    ],
    "PIPING": [
        (
            "6.1 Pipe Rack Spacing",
            "Pipe rack spacing shall be 6 m between portals for the main rack.",
        ),
        (
            "6.2 Support Span",
            "The support span of the cable tray shall not exceed 3 m on straight runs.",
        ),
        (
            "6.3 Corrosion Allowance",
            "The corrosion allowance of carbon steel piping shall be 3 mm for the flare stack header.",
        ),
        (
            "6.4 Relief Valve Sizing",
            "The pressure safety valve (PSV) shall be sized for the fire case with a 21 percent overpressure.",
        ),
        (
            "6.5 Leakage Class",
            "The leakage class of the relief valve seat shall be class V when tested with water.",
        ),
    ],
    "CIVIL": [
        (
            "8.1 Concrete Cover",
            "Concrete cover to reinforcement of the foundation shall be 50 mm minimum for buried members.",
        ),
        (
            "8.2 Earthing and Bonding",
            "Earthing and bonding of the steel structure shall connect every column to the earthing grid.",
        ),
        (
            "8.3 Lightning Protection",
            "The lightning protection system (LPS) shall protect every structure above 15 m.",
        ),
        (
            "8.4 Fire Water",
            "The fire water pump shall deliver 300 m3/h at 10 barg to the ring main.",
        ),
        (
            "8.5 Hazardous Areas",
            "The hazardous area classification of the pipe rack shall be zone 2 within 3 m of flanges.",
        ),
    ],
    "COATING": [
        (
            "2.1 Dry Film Thickness",
            "The dry film thickness (DFT) of the coating system shall be 250 um in three coats.",
        ),
        (
            "2.2 Cathodic Protection",
            "Cathodic protection (CP) of the storage tank bottom shall use impressed current anodes.",
        ),
        (
            "2.3 Insulation",
            "Insulation of the steel structure shall be 50 mm mineral wool under a cladding.",
        ),
        (
            "2.4 Design Pressure",
            "The design pressure of the pressure vessel shall be the maximum allowable working pressure (MAWP).",
        ),
        (
            "2.5 Examination",
            "Non destructive examination (NDE) of valve bodies shall cover 100 percent of the castings.",
        ),
    ],
}

#: 30 invented questions: plain words, abbreviations, numbers, identifiers, a question nothing answers.
QUESTIONS = [
    "pump seal flush plan",
    "pipe rack spacing",
    "fire water pump",
    "coating thickness",
    "valve leakage class",
    "earthing and bonding",
    "hazardous area classification",
    "relief valve sizing",
    "concrete cover",
    "design pressure",
    "MAWP of the pressure vessel",
    "what is the DFT of the coating system",
    "NPSH of the pump",
    "PSV set pressure",
    "cathodic protection of the storage tank",
    "factory acceptance test duration",
    "nozzle load on the pump",
    "support span of the cable tray",
    "corrosion allowance for the flare stack",
    "insulation of the steel structure",
    "earthing grid connection",
    "how thick is the concrete foundation cover",
    "seal chamber of the pump",
    "non destructive examination of the valve",
    "lightning protection system",
    "what does MSFP mean",
    "test duration for the FAT",
    "zone 2 within 3 m of flanges",
    "class V seat leakage",
    "boiler feed water chemistry",
]


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    root = tmp_path_factory.mktemp("g7cpu")
    mp = pytest.MonkeyPatch()
    mp.setattr(settings, "data_dir", root)
    mp.setattr(settings, "upload_dir", root / "uploads")
    mp.setattr(settings, "db_path", root / "g7.sqlite")
    db.reset_connection()
    db.init_db()
    fts_index.ensure_schema()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    client = TestClient(app)
    ids: dict[str, str] = {}
    for key, clauses in CORPUS.items():
        path = root / f"{key}.pdf"
        pdf = pymupdf.open()
        for heading, body in clauses:
            page = pdf.new_page()
            page.insert_text((72, 90), heading, fontsize=12)
            for i, line in enumerate(wrap(body, 80)):
                page.insert_text((72, 120 + i * 16), line, fontsize=11)
        pdf.save(str(path))
        pdf.close()
        with open(path, "rb") as fh:
            response = client.post(
                "/api/documents", files={"file": (f"{key}.pdf", fh, "application/pdf")}
            )
        assert response.status_code in (200, 201), response.text
        ids[key] = response.json()["document"]["id"]
        IngestionWorker().process(ids[key])
    statuses = {
        k: db.connect()
        .execute("SELECT status FROM documents WHERE id = ?", (d,))
        .fetchone()[0]
        for k, d in ids.items()
    }
    if any(s != "ready" for s in statuses.values()):
        mp.undo()
        pytest.fail(f"the invented corpus did not ingest (models staged?): {statuses}")
    yield {"ids": ids, "all": frozenset(ids.values())}
    db.reset_connection()
    mp.undo()


def _picture(question: str, scope: frozenset[str]) -> dict:
    """What a caller sees of one question: the search page's ids and order, the answer's passages, the coverage table."""
    page = search.search(question, limit=10, allowed_document_ids=scope, labelled=True)
    told = answer.answer(question, tier="extract", allowed_document_ids=scope)
    few = search.search(question, limit=3, allowed_document_ids=scope)
    return {
        "page": [h["chunk_id"] for h in page["hits"]],
        "scores": [h["score"] for h in page["hits"]],
        "labelled": [p["chunk_id"] for p in page.get("labelled_passages") or []],
        "reranked": page["reranked"],
        "total": page["total"],
        "excluded": [
            (e.get("chunk_id"), e.get("reason")) for e in page["shortlist_excluded"]
        ],
        "census": page["document_census"],
        "few": [h["chunk_id"] for h in few["hits"]],
        "answer_type": told.get("answer_type"),
        "answer": [p.get("chunk_id") for p in told.get("passages") or []],
        "coverage": [
            (r["document_id"], r["status"], r["distinguishing_terms"])
            for r in (told.get("coverage") or {}).get("documents") or []
        ],
    }


def test_thirty_questions_give_the_same_results_with_the_field_kept_as_with_nothing_kept(
    library, monkeypatch
):
    narrow = library["all"] - {library["ids"]["COATING"]}
    reference = {}
    monkeypatch.setattr(
        search, "SEARCH_CACHE_SECONDS", 0.0
    )  # nothing kept: every call builds its own field
    for scope in (library["all"], narrow):
        for q in QUESTIONS:
            reference[(scope, q)] = _picture(q, scope)
    assert sum(1 for v in reference.values() if v["page"]) >= 50, (
        "the corpus answered nothing, so nothing was compared"
    )
    assert sum(1 for v in reference.values() if v["coverage"]) >= 10, (
        "no coverage table was built, so it was not compared"
    )
    monkeypatch.setattr(search, "SEARCH_CACHE_SECONDS", 120.0)
    search.clear_search_cache()
    built = []
    real = search._build_field
    monkeypatch.setattr(
        search, "_build_field", lambda *a, **k: built.append(a[0]) or real(*a, **k)
    )
    for scope in (library["all"], narrow):
        for q in QUESTIONS:
            assert _picture(q, scope) == reference[(scope, q)], q
    # the search page, the answer and the narrower cut asked ONE field per question and scope (the answer's own
    # front-matter retry at twice the depth is a different field and may add one)
    assert len(built) <= 2 * len(QUESTIONS) * 2 and len(built) >= len(QUESTIONS) * 2


def test_the_coverage_table_is_the_same_as_one_count_per_term_and_document(library):
    docs = sorted(library["all"])
    terms = [
        "seal",
        "pump",
        "spacing",
        "MSFP",
        "DFT",
        "zone",
        "3.0",
        "plan 11",
        "boiler",
        "--",
        '"unclosed',
        "NEAR(",
    ]
    for scope in (
        library["all"],
        frozenset(docs[:2]),
        frozenset({docs[0], "doc_not_there"}),
        frozenset(),
    ):
        ids = sorted(scope)
        reference = {
            d: [
                t
                for t in terms
                if fts_index.term_occurrences(t, d, allowed_document_ids=scope) > 0
            ]
            for d in ids
        }
        assert coverage._incidence(terms, ids, scope) == reference
    assert any(coverage._incidence(terms, docs, library["all"]).values()), (
        "no term was found, so nothing was compared"
    )


def test_the_posting_query_never_names_a_document_outside_the_scope(library):
    docs = sorted(library["all"])
    assert fts_index.term_documents(
        "pump", allowed_document_ids=frozenset(docs)
    ) <= frozenset(docs)
    one = frozenset({library["ids"]["CIVIL"]})
    assert (
        fts_index.term_documents("pump", allowed_document_ids=one) == one
    )  # "fire water pump" is in CIVIL
    assert (
        fts_index.term_documents(
            "pump", allowed_document_ids=frozenset({library["ids"]["COATING"]})
        )
        == frozenset()
    )
    assert (
        fts_index.term_documents("pump", allowed_document_ids=frozenset())
        == frozenset()
    )


def _fake_field(calls, gate=None, reranked=True):
    def build(question, *a, **k):
        calls.append(question)
        if gate is not None:
            gate.wait(5)
        return {
            "question": question,
            "pool": (),
            "pool_before_rerank": True,
            "keyword_candidates": 0,
            "dense_candidates": 0,
            "reranked": reranked,
            "heading_precedence": None,
            "low_confidence": False,
            "timings": {},
            "spelling_corrections": {},
            "synonyms_searched": {},
            "shortlist_excluded": [],
            "document_census": {},
        }

    return build


def test_the_same_field_asked_while_it_is_built_is_built_once(library, monkeypatch):
    calls, gate = [], threading.Event()
    monkeypatch.setattr(search, "_build_field", _fake_field(calls, gate))
    scope = library["all"]
    results = []
    threads = [
        threading.Thread(
            target=lambda n=n: results.append(
                search.search("rated flow", limit=3 + n, allowed_document_ids=scope)
            )
        )
        for n in range(4)
    ]
    for t in threads:
        t.start()
    time.sleep(0.3)
    gate.set()
    for t in threads:
        t.join()
    assert calls == ["rated flow"] and len(results) == 4


def test_a_field_whose_rerank_did_not_run_is_not_kept(library, monkeypatch):
    calls = []
    monkeypatch.setattr(search, "_build_field", _fake_field(calls, reranked=False))
    scope = library["all"]
    search.search("rated head", limit=3, allowed_document_ids=scope)
    search.search("rated head", limit=4, allowed_document_ids=scope)
    assert len(calls) == 2


def test_another_scope_or_a_library_change_builds_again(library, monkeypatch):
    calls = []
    monkeypatch.setattr(search, "_build_field", _fake_field(calls))
    scope = library["all"]
    search.search("rated speed", limit=3, allowed_document_ids=scope)
    search.search(
        "rated speed", limit=4, allowed_document_ids=scope
    )  # same field, another cut: kept
    assert len(calls) == 1
    search.search(
        "rated speed", limit=4, allowed_document_ids=scope - {library["ids"]["PUMPS"]}
    )
    assert len(calls) == 2
    with db.connect() as conn:  # a chunk made not retrievable moves the library stamp
        conn.execute(
            "UPDATE chunks SET retrievable = 0 WHERE id = (SELECT MIN(id) FROM chunks)"
        )
    try:
        search.search("rated speed", limit=5, allowed_document_ids=scope)
        assert len(calls) == 3
    finally:
        with db.connect() as conn:
            conn.execute(
                "UPDATE chunks SET retrievable = 1 WHERE id = (SELECT MIN(id) FROM chunks)"
            )
