"""W19 P9-3: evidence labels per section of a chat answer (`backend/app/answer_sections.py`, `answer.verify_claims`).
Target: backend/tests/test_w19_p9_3_evidence_labels.py."""

from __future__ import annotations

from ._base import APP, Mutation

_T = "tests/test_w19_p9_3_evidence_labels.py"
_S = APP / "answer_sections.py"
_A = APP / "answer.py"

MUTATIONS: tuple[Mutation, ...] = (
    Mutation(
        id="M7401",
        phase=7401,
        description="a failed quote is shown with its words and citation (an invented quote on screen)",
        path=_A,
        anchor="        words = answer_sections.without_citations(segment, _QUOTED_CITATION, found=quote_found)\n",
        replacement="        words = segment.rstrip()\n",
        target=_T,
        keyword="failed_quotes_keep_their_words or dangling_words",
        tags=("honesty", "critical"),
    ),
    Mutation(
        id="M7402",
        phase=7402,
        description="an uncited figure, code or obligation no longer makes its section unverified",
        path=_S,
        anchor="        if self.unchecked and not reading:\n            problems.append(WHY_UNCITED)\n",
        replacement="",
        target=_T,
        keyword="uncited_figure_is_relabelled or evidence_bound_even_under_general",
        tags=("honesty", "critical"),
    ),
    Mutation(
        id="M7403",
        phase=7403,
        description="a clause number resolves on any bare number in the source ('30 days' for Clause 30)",
        path=_S,
        anchor="        if isinstance(text, str) and in_text.search(text[:SOURCE_CAP]):\n",
        replacement="        if isinstance(text, str) and in_field.search(text[:SOURCE_CAP]):\n",
        target=_T,
        keyword="clause_context",
        tags=("honesty",),
    ),
    Mutation(
        id="M7404",
        phase=7404,
        description="the AI may mark its own work 'calculated by code'",
        path=_S,
        anchor="        if claimed == CALCULATED:\n            return UNVERIFIED, _why(claimed, [WHY_CODE, *problems])\n",
        replacement="        if claimed == CALCULATED:\n            return claimed, None\n",
        target=_T,
        keyword="calculated_by_code_is_codes_alone",
        tags=("honesty",),
    ),
    Mutation(
        id="M7405",
        phase=7405,
        description="uncited quotation marks are kept, so the AI's words read as the document's",
        path=_A,
        anchor="                        segment = answer_sections.unquote(segment)\n",
        replacement="                        pass\n",
        target=_T,
        keyword="evidence_bound_even_under_general",
        tags=("honesty",),
    ),
    Mutation(
        id="M7406",
        phase=7406,
        description="the AI's label line is left in the answer's text",
        path=_A,
        anchor="            if is_label:\n                if not in_table(line_index):\n",
        replacement="            if False:\n                if not in_table(line_index):\n",
        target=_T,
        keyword="never_trusted or label_is_not_in_the_text",
        tags=("honesty", "critical"),
    ),
)
