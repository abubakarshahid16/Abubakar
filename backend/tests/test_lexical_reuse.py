"""One answer reads a question's corpus facts once (`lexical.reuse`), not once per passage judged.

Found in TQ benchmark round r8b (16 Dec 2026): a technical-query draft by the connected Claude app took about 68 minutes although
the model answered in about 140 s. `lexical.assess` was asked for every passage of the draft (the candidate gate before the model,
`answerability.assess` after it), and each call re-read the SAME facts of the long question from the database: its terms, their
acronym equivalents, spelling corrections and counts (about 10 s a call, 26 to 28 minutes per attempt). None of these depend on the
passage. Inside `reuse()` each is read once; the verdicts are the same. Invented values only.
"""

from __future__ import annotations

import time

import pytest

from app import acronyms, answer, answerability, fts_index, glossary, lexical

TERMS = [f"term{n:02d}" for n in range(15)]
QUESTION = " ".join(TERMS)
SCOPE = frozenset({"doc-a", "doc-b"})


@pytest.fixture
def corpus(monkeypatch):
    """A fake corpus: every fact costs `delay` seconds and is counted by (name, first argument)."""
    calls: dict[tuple[str, str], int] = {}
    state = {"delay": 0.0}

    def fact(name, value):
        def read(first=None, *args, **kwargs):
            calls[(name, str(first))] = calls.get((name, str(first)), 0) + 1
            if state["delay"]:
                time.sleep(state["delay"])
            return value(first) if callable(value) else value
        return read

    monkeypatch.setattr(lexical, "distinctive_terms", fact("terms", lambda _q: list(TERMS)))
    monkeypatch.setattr(fts_index, "indexed_count", fact("indexed", 500))
    monkeypatch.setattr(lexical, "_scope_wholly_named", fact("named_scope", False))
    monkeypatch.setattr(lexical, "_names_an_indexed_document", fact("named_doc", False))
    monkeypatch.setattr(acronyms, "equivalents", fact("equivalents", lambda t: [t.upper()] if t.endswith("1") else []))
    monkeypatch.setattr(fts_index, "fuzzy_corpus_match", fact("fuzzy", None))
    # term00..term11 are in the corpus, term12..term14 are not (absent words)
    monkeypatch.setattr(fts_index, "term_occurrences", fact("count", lambda f: 0 if f[-2:] in ("12", "13", "14") else 7))
    monkeypatch.setattr(glossary, "expansions", lambda _q: {})
    return calls, state


def passages(n: int) -> list[str]:
    """Invented passages, each holding a different handful of the question's terms."""
    return [(TERMS[i % 12] if i % 4 == 0 else " ".join(TERMS[k] for k in range(len(TERMS)) if (k + i) % 3 == 0))
            + f" filler words {i}" for i in range(n)]  # every 4th passage shares one term only: refused


def judge(texts: list[str]) -> list[dict]:
    return [lexical.assess(QUESTION, t, None, allowed_document_ids=SCOPE) for t in texts]


def test_same_verdicts_with_and_without_reuse(corpus):
    texts = passages(40)
    before = judge(texts)
    with lexical.reuse():
        after = judge(texts)
    assert after == before
    assert {v["ok"] for v in before} == {True, False}  # the invented set exercises both verdicts


def test_each_fact_read_once_inside_a_block_and_afresh_outside(corpus):
    calls, _ = corpus
    texts = passages(25)
    with lexical.reuse():
        judge(texts)
    assert calls[("terms", QUESTION)] == 1
    assert all(n == 1 for n in calls.values()), {k: n for k, n in calls.items() if n != 1}
    calls.clear()
    judge(texts[:3])  # outside a block: nothing is remembered
    assert calls[("terms", QUESTION)] == 3


def test_a_nested_block_shares_and_the_memory_ends_with_the_outer_block(corpus):
    calls, _ = corpus
    with lexical.reuse():
        judge(passages(2))
        with lexical.reuse():
            judge(passages(2))
        assert calls[("terms", QUESTION)] == 1
    assert lexical._REUSE.get() is None
    with lexical.reuse():
        judge(passages(1))
    assert calls[("terms", QUESTION)] == 2  # a new block reads afresh


def test_a_list_handed_out_is_a_copy(corpus):
    with lexical.reuse():
        first = lexical.assess(QUESTION, "x", None, allowed_document_ids=SCOPE)
        first["terms"].append("changed by a caller")
        second = lexical.assess(QUESTION, "x", None, allowed_document_ids=SCOPE)
    assert "changed by a caller" not in second["terms"]


def test_many_passages_stay_fast_when_each_fact_is_slow(corpus):
    """The bound: 150 passages, a question of 15 terms, every corpus read 2 ms. Read per passage this is about 150 x 47 reads (about
    14 s); read once it is 47 reads (about 0.1 s)."""
    _, state = corpus
    texts = passages(150)
    state["delay"] = 0.002
    started = time.perf_counter()
    with lexical.reuse():
        judge(texts)
    assert time.perf_counter() - started < 2.0


def test_one_answer_is_one_block_for_the_gate_and_the_answerability_check(monkeypatch):
    seen = []

    def fake_answer(*_a, **_k):
        seen.append(lexical._REUSE.get() is not None)
        return {"answer_type": "insufficient_evidence", "passages": []}

    def fake_assess(*_a, **_k):
        seen.append(lexical._REUSE.get() is not None)
        return {"verdict": answerability.INSUFFICIENT, "reason": "", "evidence": []}

    monkeypatch.setattr(answer, "_answer", fake_answer)
    monkeypatch.setattr(answerability, "assess", fake_assess)
    monkeypatch.setattr(answerability, "judge", lambda q, r, v, p: v)
    monkeypatch.setattr(answerability, "judge_provider", lambda: None)
    answer.answer("an invented question", allowed_document_ids=SCOPE, limit=3)
    assert seen == [True, True]
    assert lexical._REUSE.get() is None
