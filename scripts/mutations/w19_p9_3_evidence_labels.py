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
        anchor='        words = re.sub(r"[ \\t]+([.,;:!?])", r"\\1", _QUOTED_CITATION.sub("", segment)).rstrip()\n',
        replacement="        words = segment.rstrip()\n",
        target=_T,
        keyword="failed_quotes_keep_their_words or verified_label_with_a_failed_quote",
        tags=("honesty", "critical"),
    ),
    Mutation(
        id="M7402",
        phase=7402,
        description="a verified section keeps its label with an uncited figure in it",
        path=_S,
        anchor="            if self.unchecked:\n                problems.append(WHY_UNCITED)\n",
        replacement="            pass\n",
        target=_T,
        keyword="uncited_figure_is_relabelled",
        tags=("honesty", "critical"),
    ),
    Mutation(
        id="M7403",
        phase=7403,
        description="clause numbers are no longer checked against the cited source",
        path=_S,
        anchor='    pattern = re.compile(r"(?<![\\d.])" + re.escape(number) + r"(?!\\d)")\n',
        replacement='    return True\n    pattern = re.compile(r"(?<![\\d.])" + re.escape(number) + r"(?!\\d)")\n',
        target=_T,
        keyword="clause_numbers_are_checked",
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
        description="uncited reasoning is removed again with the switch on",
        path=_A,
        anchor='                if labelled and checkable(bare, question) and not bare.rstrip().endswith(":"):\n',
        replacement="                if False:\n",
        target=_T,
        keyword="general_knowledge_with_a_figure_is_kept",
        tags=("honesty",),
    ),
)
