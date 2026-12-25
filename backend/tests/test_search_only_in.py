"""Search inside one sort of paper only (`search_only_in`), and the shared search tool's `only_in`. Invented papers."""

from __future__ import annotations

import json

import pytest

from app import (
    agentic_rag,
    chat_agentic,
    db,
    document_register,
    document_register_list,
    library_reader,
    search,
    search_only_in,
)
from tests.test_tq_g_feature_off import storage  # noqa: F401 - the autouse database fixture

#: a person said what each paper is, so no word in an invented name decides it
BY_HAND = json.dumps(
    {document_register.FIELDS["type"]: {"where": document_register.WHERE_BY_HAND}}
)
NOW = "2026-12-25T00:00:00Z"
PAPERS = {
    "doc_contract": ("SCHEDULE X.pdf", "contract", "CONTRACT_DOCUMENT"),
    "doc_spec": (
        "Example specification 0009.pdf",
        "specification",
        "CONTRACT_DOCUMENT",
    ),
    "doc_drawing": ("Example drawing 0009.pdf", "drawing", "CONTRACT_DOCUMENT"),
    "doc_standard": ("Example standard 0009.pdf", "standard", "COMPANY_STANDARD"),
    "doc_plan": ("Example plan 0009.pdf", "procedure", "CONTRACT_DOCUMENT"),
    "doc_rule": (
        "Example company rule 0009.pdf",
        "company_procedure",
        "COMPANY_STANDARD",
    ),
    "doc_method": ("Example method 0009.pdf", "procedure", "CONTRACTOR_SUBMITTAL"),
    "doc_note": ("Example note on contracts 0009.pdf", "contract", "COMPANY_STANDARD"),
    "doc_letter": ("Example letter 0009.pdf", "correspondence", None),
}

CONTRACT = {"doc_contract", "doc_spec", "doc_plan"}
STANDARD = {"doc_standard", "doc_rule", "doc_note"}


@pytest.fixture
def papers(storage):  # noqa: ARG001, F811
    with db.connect() as conn:
        for n, (doc, (name, kind, role)) in enumerate(PAPERS.items()):
            conn.execute(
                "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, page_count, uploaded_at) "
                "VALUES (?, ?, ?, 1, 'x', 'ready', 1, ?)",
                (doc, name, f"{n:064d}", NOW),
            )
            conn.execute(
                "INSERT INTO document_kinds (document_id, kind, state, routed_at, confirmed_by) VALUES (?, ?, 'confirmed', ?, NULL)",
                (doc, kind, NOW),
            )
            if role:
                conn.execute(
                    "INSERT INTO document_classification (document_id, document_role, register_kind, suggested_by, register_evidence) VALUES (?, ?, ?, 'test', ?)",
                    (doc, role, kind, BY_HAND),
                )
    return frozenset(PAPERS)


def test_the_contracts_own_papers_are_told_from_the_drawings_of_its_package(papers):
    assert search_only_in.ids(papers, "contract") == CONTRACT


def test_the_standards_alone(papers):
    assert search_only_in.ids(papers, " Standard ") == STANDARD


@pytest.mark.parametrize("word", [None, "", "everything", 7, ["contract"]])
def test_no_choice_searches_everything_the_person_may_open(papers, word):
    assert search_only_in.ids(papers, word) == papers


@pytest.mark.parametrize("word", ["contract", "standard", None])
def test_it_never_gives_a_paper_that_was_not_allowed(papers, word):
    assert search_only_in.ids(
        papers - {"doc_contract", "doc_standard"}, word
    ) <= papers - {"doc_contract", "doc_standard"}
    assert search_only_in.ids(frozenset(), word) == frozenset()


def test_the_offered_choices_are_the_ones_it_knows():
    assert set(search_only_in.CHOICE["enum"]) == set(search_only_in.CHOICES)


class _Loop(agentic_rag.Loop):
    def __init__(self, readable):
        super().__init__(
            "k",
            "What does the contract say?",
            readable=readable,
            authority=readable,
            provider=None,
            minutes=1,
        )
        self.asked: list[frozenset[str]] = []

    def _search(self, query, within):  # noqa: ARG002
        self.asked.append(within)
        return []


def _ask(loop, **inp):
    with db.connect() as conn:
        return loop.tool_search(conn, {"query": "sour service material", **inp})


def test_the_search_tool_looks_only_where_it_is_told(papers):
    loop = _Loop(papers)
    for only in ("contract", "standard", None):
        _ask(loop, only_in=only)
    assert loop.asked == [CONTRACT, STANDARD, papers]


def test_the_choice_and_the_named_papers_hold_together(papers):
    loop = _Loop(papers - {"doc_spec"})
    _ask(
        loop,
        only_in="contract",
        document_ids=["doc_contract", "doc_drawing", "doc_spec"],
    )
    assert loop.asked == [{"doc_contract"}]


def test_nothing_of_that_sort_is_said_and_not_searched(papers):
    loop = _Loop(papers)
    said = _ask(loop, only_in="standard", document_ids=["doc_drawing"])
    assert "search without only_in" in said and "doc_" not in said
    assert loop.asked == []


def test_each_paper_here_has_the_kind_it_was_made_for(papers):
    from app.document_register_list import kinds_for_search

    kinds = kinds_for_search(papers, papers)
    assert (
        kinds["doc_contract"],
        kinds["doc_spec"],
        kinds["doc_plan"],
        kinds["doc_rule"],
    ) == ("contract", "specification", "procedure", "company")


def test_a_file_that_is_still_being_split_is_searched_until_its_parts_are_there(papers):
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO merged_pdf_plans (document_id, outcome, checked_at, accepted_at) VALUES ('doc_contract', 'merged', ?, ?)",
            (NOW, NOW),
        )
    assert "doc_contract" not in document_register_list.library_ids(
        papers
    )  # the counts leave it out
    assert search_only_in.ids(papers, "contract") == CONTRACT


def test_the_kinds_are_decided_with_every_paper_the_person_may_read(
    papers, monkeypatch
):
    seen = []
    monkeypatch.setattr(
        document_register_list,
        "kinds_for_search",
        lambda ids, readable: seen.append((set(ids), set(readable))) or {},
    )
    _ask(_Loop(papers), only_in="contract", document_ids=["doc_spec"])
    assert seen == [({"doc_spec"}, set(papers))]


def test_a_paper_outside_the_persons_access_is_answered_as_without_the_choice(papers):
    said = [
        _ask(
            _Loop(papers - {"doc_contract"}),
            document_ids=["doc_contract"],
            only_in=only,
        )
        for only in (None, "contract", "standard")
    ]
    assert said[0] == said[1] == said[2]


def test_the_assistants_search_can_look_in_the_contract_alone_and_no_other_reader_is_changed(
    papers, monkeypatch
):
    asked = []
    monkeypatch.setattr(
        search,
        "search",
        lambda q, **kw: asked.append(kw["allowed_document_ids"]) or {"hits": []},
    )
    plain = library_reader.Reader(papers)
    plain.call("search_library", {"query": "delay", "only_in": "contract"})
    assert asked.pop() == papers  # the writers of formal replies keep their tools

    read = []
    whole = search_only_in.ids
    monkeypatch.setattr(
        search_only_in, "ids", lambda *a: read.append(a[1]) or whole(*a)
    )
    reader = library_reader.Reader(papers - {"doc_spec"}, sorts=True)
    for only_in in ("contract", "contract", "standard", None):
        reader.call(
            "search_library",
            {"query": "delay"} | ({"only_in": only_in} if only_in else {}),
        )
    assert asked == [
        CONTRACT - {"doc_spec"},
        CONTRACT - {"doc_spec"},
        STANDARD,
        papers - {"doc_spec"},
    ]
    assert read == ["contract", "standard"]  # each sort is worked out once
    asked.clear()
    alone = library_reader.Reader({"doc_letter"}, sorts=True)
    answer, _ = alone.call("search_library", {"query": "x", "only_in": "contract"})
    assert "search without only_in" in answer[0]["text"] and asked == []
    assert chat_agentic.SEARCH["input_schema"]["properties"]["only_in"] is search_only_in.CHOICE
