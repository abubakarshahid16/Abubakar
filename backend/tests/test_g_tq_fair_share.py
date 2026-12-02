"""Every contract part gets a fair share of a technical query's evidence (lead-4's score of 26 Nov 2026: the 4 misses were parts never
listed while one part filled up to 8 of 14 places). Invented hits only."""

from __future__ import annotations

from app import technical_query_contracts as C


def hit(doc, score, page=1):
    return {
        "document_id": doc,
        "rerank_score": score,
        "page_start": page,
        "text": f"invented {doc} {page}",
    }


def test_every_part_with_a_hit_is_listed_even_when_one_part_scores_higher_everywhere():
    big = [hit("big", 9 - n * 0.1, n) for n in range(8)]
    small = [[hit(f"part{n}", -5.0 - n)] for n in range(6)]
    got = C.fair_share([big, *small])
    assert {h["document_id"] for h in got} == {"big", *(f"part{n}" for n in range(6))}
    assert (
        sum(1 for h in got if h["document_id"] == "big") == C.PER_PART_LISTED
    )  # never 8 of one part
    assert [h["rerank_score"] for h in got] == sorted(
        (h["rerank_score"] for h in got), reverse=True
    )  # the reranker's order


def test_the_list_never_passes_its_cap_and_keeps_each_parts_best():
    parts = [
        [hit(f"p{n}", 1.0 - n * 0.01, 1), hit(f"p{n}", 0.5 - n * 0.01, 2)]
        for n in range(40)
    ]
    got = C.fair_share(parts)
    assert len(got) == C.MAX_PASSAGES
    assert all(
        h["page_start"] == 1 for h in got
    )  # the best of each part before any second passage


def test_a_part_with_no_hit_adds_nothing():
    assert C.fair_share([[], [hit("a", 1.0)]]) == [hit("a", 1.0)]


# ---- a passage is quoted by what stands verbatim on its own pages, never dropped for its reading order
from app import db  # noqa: E402
from app.technical_queries import _verbatim_quote  # noqa: E402

from .test_technical_queries import temp_storage  # noqa: E402, F401 - the fixture is used by name

PAGE1 = "Invented header. 4.2 Invented Pumps The invented pumps shall be of the invented centrifugal type with invented mechanical seals"
PAGE2 = "and invented bearings. Invented table: A 12 B 14 Invented footer."


def _pages():
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES ('c1','c.pdf',?,1,'c.pdf','ready','2026-01-01')",
            ("f" * 64,),
        )
        for n, text in ((1, PAGE1), (2, PAGE2)):
            conn.execute(
                "INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES ('c1',?,?,?,0,1)",
                (n, text, len(text)),
            )


def test_a_passage_running_over_two_pages_is_kept_whole():
    _pages()
    passage = "The invented pumps shall be of the invented centrifugal type with invented mechanical seals and invented bearings."
    with db.connect() as conn:
        assert _verbatim_quote(conn, "c1", 1, 2, passage) == passage


def test_a_passage_in_another_reading_order_is_quoted_by_its_longest_verbatim_run():
    _pages()
    reordered = "A B 12 14 Invented table: The invented pumps shall be of the invented centrifugal type with invented mechanical seals"
    with db.connect() as conn:
        got = _verbatim_quote(conn, "c1", 1, 2, reordered)
    # widened on the page to its whole sentence (review of update 13, N4), across the page break
    assert got == (
        "4.2 Invented Pumps The invented pumps shall be of the invented centrifugal type with invented mechanical seals "
        "and invented bearings."
    )


def test_a_cut_quote_never_drops_the_negation_before_it():
    from app.technical_query_match import whole_sentences

    page = "Invented intro. The invented pump shall not be started before the invented grout has cured for seven days. Next."
    run = "be started before the invented grout has cured for seven days."
    assert whole_sentences(page, run) == (
        "The invented pump shall not be started before the invented grout has cured for seven days."
    )
    # no sentence start within reach and a negation just before the run: no quote at all, never the inverted fragment
    long_page = "x" * 700 + " the invented pump shall not " + run
    assert whole_sentences(long_page, run) is None


def test_a_passage_with_no_long_verbatim_run_is_not_quoted():
    _pages()
    with db.connect() as conn:
        assert (
            _verbatim_quote(
                conn,
                "c1",
                1,
                2,
                "Nothing of this stands on the invented pages at all, not one long run.",
            )
            is None
        )


def test_the_engineer_sees_the_best_listed_passages_of_the_fair_share_pool(monkeypatch):
    from app.technical_queries import import_message, prepare_evidence

    from .test_technical_queries import envelope, hold_contract

    page = "Invented page text " + " ".join(
        f"Invented passage number {n} words." for n in range(40)
    )
    with db.connect() as conn:
        for n in range(20):
            hold_contract(f"k{n}")
            conn.execute(
                "INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES (?,1,?,?,0,1)",
                (f"k{n}", page, len(page)),
            )
    monkeypatch.setattr(
        "app.search.search",
        lambda q, **k: {
            "hits": [
                {
                    "document_id": k["document_id"],
                    "page_start": 1,
                    "page_end": 1,
                    "rerank_score": -float(n),
                    "text": f"Invented passage number {n} words.",
                }
                for n in range(8)
            ]
        },  # fmt: skip
    )
    item, _ = import_message(envelope("listed-1"), "u1", False, False)
    got = prepare_evidence(
        item["id"], frozenset(f"k{n}" for n in range(20)), "u1", True, False, "u1"
    )
    assert len(got["evidence"]) == C.LISTED
    assert (
        len({e["document_id"] for e in got["evidence"]}) == C.LISTED
    )  # 20 parts each scoring the same: one passage each, the best 12


def test_a_passage_far_below_the_best_is_not_listed_and_the_page_counts_it():
    # lead-4's measure on evidence run 14: the right passage was rank 1 or 2; a floor 4 below the best keeps every hit (lead-4's decision)
    hits = [hit(f"p{n}", s) for n, s in enumerate((5.0, 4.0, 2.5, 2.1, 1.0, -3.0))]
    kept = [h for n, h in enumerate(hits) if not C.below_floor(hits, n, h)]
    assert [h["rerank_score"] for h in kept] == [
        5.0,
        4.0,
        2.5,
        2.1,
        1.0,
    ]  # at least MIN_LISTED, then only within SCORE_FLOOR of the best
    assert (
        C.floor_note(hits, 5)
        == " 1 more found passage(s) scored more than 4 below the best and are not listed."
    )
    low = [hit(f"q{n}", s) for n, s in enumerate((-5.0, -9.0, -9.5))]
    assert not any(
        C.below_floor(low, n, h) for n, h in enumerate(low)
    )  # never fewer than MIN_LISTED


def test_a_cut_quote_with_no_full_stop_near_starts_at_its_clause_or_is_dropped_on_a_negation():
    from app.technical_query_match import whole_sentences

    run = "be started before the invented grout has cured for seven days"
    page = "x" * 700 + " the invented pump, after the invented check " + run
    assert (
        whole_sentences(page, run) == "after the invented check " + run
    )  # widened to the last clause mark
    far = (
        "x" * 700
        + " the invented pump shall not in any invented case whatsoever "
        + run
    )
    assert (
        whole_sentences(far, run) is None
    )  # a negation more than four words back: no quote


@__import__("pytest").fixture(autouse=True)
def _each_contract_on_its_own(monkeypatch):
    """These tests pin the way back of TQ_CONTRACTS_ONE_SEARCH_ENABLED: one search per contract (the default, one search over every
    contract together, is pinned in test_o14_tq_contracts_together.py)."""
    from app.config import settings

    monkeypatch.setattr(settings, "tq_contracts_one_search_enabled", False)
