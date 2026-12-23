"""Mutations for the own-designation credit (2026-10-02, M1950-M1955): in a
one-document scope the document's own designation counts as shared for every
passage of it. File: backend/app/lexical.py. Target:
tests/test_lexical_own_designation.py.
"""

from __future__ import annotations

from ._base import APP, Mutation

_T = "tests/test_lexical_own_designation.py"
_TAG = ("own_designation",)

MUTATIONS: tuple[Mutation, ...] = (
    Mutation(id="M1950", phase=1950,
             description="the designation of a scope named wholly by it is no longer credited",
             path=APP / "lexical.py",
             anchor="        if _once(_scope_wholly_named, term, scope_ids):",
             replacement="        if False and _once(_scope_wholly_named, term, scope_ids):",
             target=_T, keyword="cover_only or answering_page_passes", tags=_TAG),
    Mutation(id="M1951", phase=1951,
             description="the designation credit is given although another document is in scope",
             path=APP / "lexical.py",
             anchor="        if have != wanted and not (fragment_ok and wanted in have):\n            return False",
             replacement="        if have != wanted and not (fragment_ok and wanted in have):\n            continue",
             target=_T, keyword="foreign_file or wider_scope", tags=_TAG),
    Mutation(id="M1952", phase=1952,
             description="a standard held as two files loses the designation credit",
             path=APP / "lexical.py",
             anchor="    if len(rows) != len(scope):\n        return False\n    # A long designation",
             replacement="    if len(rows) != 1:\n        return False\n    # A long designation",
             target=_T, keyword="two_files", tags=_TAG),
)

# --- stranded citation (M1953-M1954) and designation fragment (M1955) --------
_V = "tests/test_verify_claims_stranded_citation.py"
MUTATIONS = MUTATIONS + (
    Mutation(id="M1953", phase=1953,
             description="a citation after the full stop is no longer joined to its sentence",
             path=APP / "answer.py",
             anchor="        for segment in _join_stranded_citations(_segments(line), punctuation=labelled or query_labels):",
             replacement="        for segment in _segments(line):",
             target=_V, keyword="after_the_full_stop_is_kept", tags=("stranded_citation",)),
    Mutation(id="M1954", phase=1954,
             description="any segment after the first is joined to the one before it",
             path=APP / "answer.py",
             anchor="        elif joined and only.match(segment):",
             replacement="        elif joined:",
             target=_V, keyword="not_absorbed or wrong_figure or unquoted", tags=("stranded_citation",)),
    Mutation(id="M1955", phase=1955,
             description="a fragment of a designation no longer counts as naming the document",
             path=APP / "lexical.py",
             anchor="        if have != wanted and not (fragment_ok and wanted in have):",
             replacement="        if have != wanted:",
             target=_T, keyword="long_designation", tags=_TAG),
    #: 2 Dec 2026 (second reviewer's live test, the scorer of the query re-check): a value written only inside a checked quote, and a
    #: bold heading's title, stay in the answer shown.
    Mutation(id="M2100-01", phase=2100,
             description="a checked quote is dropped again: 'listed as [S10]' where the value belonged",
             path=APP / "answer.py",
             anchor="            shown = _QUOTED_CITATION.sub(\n",
             replacement="            shown = plain\n            _unused = _QUOTED_CITATION.sub(\n",
             target="tests/test_cited_values_kept.py", keyword="value_only_inside or table_answer", tags=("render",)),
    Mutation(id="M2100-02", phase=2100,
             description="a bold heading loses its title when the sentence after it is removed",
             path=APP / "answer.py",
             anchor="    m = _OPENING_BOLD.match(line)\n",
             replacement="    m = None\n",
             target="tests/test_cited_values_kept.py", keyword="heading_keeps_its_title", tags=("render",)),
    Mutation(id="M2100-03", phase=2100,
             description="the opposite-meaning check reads the inlined quote: the quote lends the sentence its own 'not'",
             path=APP / "answer.py",
             anchor="            plain = _QUOTED_CITATION.sub(lambda m: f\"[S{m.group(1)}]\", segment)\n",
             replacement="            plain = _QUOTED_CITATION.sub(lambda m, seg=segment: _shown_citation(m, seg), segment)\n",
             target="tests/test_cited_values_kept.py", keyword="opposite_of_its_quote", tags=("honesty",)),
    Mutation(id="M2100-04", phase=2100,
             description="a heading whose whole block was removed is left as a bare title",
             path=APP / "answer.py",
             anchor="            if block and all(b[\"drop\"] or not b[\"segments\"] for b in block):\n",
             replacement="            if False:\n",
             target="tests/test_cited_values_kept.py", keyword="whole_block_was_removed", tags=("render",)),
    Mutation(id="M2100-05", phase=2100,
             description="an unchecked quote of an image-only page is shown inline as the document's words",
             path=APP / "answer.py",
             anchor='                lambda m, seg=segment, img=image_cites: f"[S{m.group(1)}]" if m.start() in img else _shown_citation(m, seg, query_labels),\n',
             replacement="                lambda m, seg=segment, img=image_cites: _shown_citation(m, seg, query_labels),\n",
             target="tests/test_cited_values_kept.py", keyword="image_only", tags=("honesty",)),
    Mutation(id="M2100-06", phase=2100,
             description="a sentence citing an image-only page is kept whatever its text quotes say",
             path=APP / "answer.py",
             anchor="            if from_image:\n                if quotes_ok:\n",
             replacement="            if from_image:\n                if True:\n",
             target="tests/test_cited_values_kept.py", keyword="image_cite", tags=("honesty",)),
    Mutation(id="M2100-07", phase=2100,
             description="the figure check reads the sentence with its quote inlined",
             path=APP / "answer.py",
             anchor="            _figures_ok, figures_removed = ground_numbers(plain, passages)\n",
             replacement="            _figures_ok, figures_removed = ground_numbers(shown, passages)\n",
             target="tests/test_cited_values_kept.py", keyword="never_read_the_inlined_quote", tags=("honesty",)),
)
