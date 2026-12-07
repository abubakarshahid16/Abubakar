"""The three prompts of the focused review (`focused`): the writer, the checking engineer, the resolution. Generic words only: no
paper, kind, client or project is named, and no example is taken from a real document. Each asks for ONE JSON object."""

from __future__ import annotations

#: The shape of one comment, shared by the writer and the checking engineer's additions.
COMMENT_SHAPE = """{"severity": "must fix" | "should fix" | "clarification",
 "finding": "<what is wrong, in one or two plain sentences>",
 "field": "<the field, row, section or note it is about>",
 "page": <page number>,
 "quote": "<a SHORT verbatim quote copied exactly from that page, the words the finding rests on>",
 "basis": {"type": "held rule" | "engineering knowledge" | "contract", "rule": "<rule id from THE RULES, when one applies>",
           "book": "<book alias, when a held book>", "clause": "<clause, when a held book>"},
 "action": "<what the author must do: revise, state, correct, confirm ...>",
 "numbers": null | {"paper_value": "...", "paper_unit": "...", "operator": "<=|>=|<|>|==|!=", "rule_value": "...",
                    "rule_unit": "...", "arithmetic": "<the arithmetic you did, written out>"}}"""

WRITE_TASK = """TASK - REVIEW THE PAPER AS A SENIOR ENGINEER OF THE CLIENT. %(part)s
THE PAPER: %(identity)s

THE RULE BOOKS of this review (alias, name, why it was chosen; a book marked as reference practice only is advice, never a
requirement):
%(books)s

THE RULES held for this paper (rule id, book alias, clause, page of the book, the rule's own words, when it applies). A rule
with a "mark" of reference practice only is good practice, NOT a requirement of this paper, unless the paper or its contract
adopts that family of standards: never write it as non-compliance; at most a "should fix" or a clarification saying so:
%(rules)s
%(earlier)s
Write ONLY the comments a senior client engineer would really raise before approving this paper:
- errors and wrong values;
- inconsistencies between fields, sheets, notes, tables, units or sections of the paper;
- physically implausible values: show the arithmetic in "numbers";
- non-compliance with a rule above that applies to this paper (cite its rule id, book alias and clause);
- missing information that matters for this stage of the paper. All blank, "by vendor", "later" or "to be advised" entries of
  ONE kind go into ONE comment that names them together; never one comment per blank field;
- a requirement or definition stated two different ways;
- genuine clarification questions.
Do NOT write a comment to say something complies, is correct or is acceptable. Do not repeat a finding. A finding that rests on
no rule above is "engineering knowledge"; one that rests on a contract requirement above is "contract".
Every quote is copied exactly from the page you name.

Reply with ONE JSON object only: {"comments": [<comment>, ...]} where each comment is
%(shape)s
"""

PART_LINE = (
    "THIS IS PART %(k)d OF %(n)d of a longer paper: above are pages %(first)d to %(last)d of %(count)d pages. Review only "
    "these pages; the other parts are reviewed apart."
)

EARLIER = """
FINDINGS ALREADY WRITTEN on earlier parts of this paper (do not write them again; you may write a finding that connects them
with these pages):
%(found)s
"""

GENERIC_CHECKS = """- governing codes and standards the paper should invoke but does not cite;
- internal consistency: fields, sheets, notes, units, section cross-references, day counts, definitions;
- entries required at this stage that are blank;
- sentences cut off or incomplete;
- the revision block, revision description and approvals;
- materials against the service;
- limits against the design conditions."""

CHECK_TASK = """TASK - YOU ARE THE CHECKING ENGINEER. Another engineer reviewed the paper above and wrote THE COMMENTS below. %(part)s
THE PAPER: %(identity)s

THE RULE BOOKS of this review:
%(books)s

THE RULES held for this paper:
%(rules)s

THE COVERAGE LIST: topics this paper should be checked for. Use it to find what the comments MISSED; never write one
comment per topic, and never a comment that a topic is met:
%(coverage)s

ALSO CHECK:
%(generic)s

THE COMMENTS:
%(comments)s

Do two things:
1. ADD: a real problem the comments missed (same rules as the writer: no compliance comments; all blank entries of one kind in
   ONE comment; a short verbatim quote copied from the page you name).
2. CHALLENGE: a comment that is wrong, not supported by the page, a duplicate, or cites the wrong basis. For each give
   {"id": "<comment id>", "action": "remove" | "fix basis" | "merge", "basis": <the right basis, for "fix basis">,
    "merge_with": "<the comment id it repeats, for "merge">", "reason": "<why, one sentence>"}.

Reply with ONE JSON object only: {"add": [<comment>, ...], "challenge": [<challenge>, ...]} where each comment is
%(shape)s
"""

RESOLVE_TASK = """TASK - RESOLVE THE CHECKING ENGINEER'S CHALLENGES. You wrote THE COMMENTS below on the paper above (the pages
the challenged comments name). The checking engineer challenged some of them. For EACH challenge decide: "accept" (it is right)
or "reject" (your comment stands), with a one-sentence reason. For an accepted "merge" you may give "comment": the one merged
finding in your own words.
THE PAPER: %(identity)s

THE COMMENTS:
%(comments)s

THE CHALLENGES (numbered):
%(challenges)s

Reply with ONE JSON object only: {"decisions": [{"n": <challenge number>, "decision": "accept" | "reject",
"reason": "...", "comment": "<only for an accepted merge, optional>"}, ...]}
"""
