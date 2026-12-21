"""The three prompts of the focused review (`focused`): the writer, the checking engineer, the resolution. Generic words only: no
paper, kind, client or project is named, and no example is taken from a real document. Each asks for ONE JSON object."""

from __future__ import annotations

#: The shape of one comment, shared by the writer and the checking engineer's additions.
COMMENT_SHAPE = """{"severity": "must fix" | "should fix" | "clarification",
 "finding": "<ONE issue in ONE sentence of at most 30 words: what is wrong and where>",
 "field": "<the field, row, section or note it is about>",
 "page": <page number>,
 "quote": "<a SHORT verbatim quote copied exactly from that page, the words the finding rests on>",
 "basis": {"type": "held rule" | "engineering knowledge" | "contract", "rule": "<rule id from THE RULES, when one applies>",
           "book": "<book alias, when a held book>", "clause": "<clause, when a held book>",
           "see_also": "<alias of a reference-practice book, only BESIDE a governing basis, optional>"},
 "evidence": "<optional, at most 25 words: the paper's value against the rule's or the other paper's value>",
 "action": "<ONE imperative sentence of at most 20 words: what the author must do (revise, state, correct, confirm ...)>",
 "numbers": null | {"paper_value": "...", "paper_unit": "...", "operator": "<=|>=|<|>|==|!=", "rule_value": "...",
                    "rule_unit": "...", "arithmetic": "<the arithmetic you did, written out>"}}
HOW A COMMENT IS WRITTEN (as a senior client engineer writes one on a comment sheet): ONE issue per comment; two issues are two
comments, each with its own page and quote. "finding": one sentence, at most 30 words. "evidence": only when it helps, at most
25 words. "action": one imperative sentence, at most 20 words. No lists in brackets: name at most 3 items, otherwise write "see
page N". Plain words only: never a rule id, an item id, a comment id or a word about this review's own steps in these three
texts."""

WRITE_TASK = """TASK - REVIEW THE PAPER AS A SENIOR ENGINEER OF THE CLIENT. %(part)s
THE PAPER: %(identity)s

THE RULE BOOKS of this review (alias, name, why it was chosen; a book marked as reference practice only is advice, never a
requirement):
%(books)s

THE RULES held for this paper (rule id, book alias, clause, page of the book, the rule's own words, when it applies). A rule
with a "mark" of reference practice only is good practice, NOT a requirement of this paper, unless the paper or its contract
adopts that family of standards: never write it as non-compliance; at most a "should fix" or a clarification saying so:
%(rules)s

%(basis_rule)s
%(earlier)s
Write ONLY the comments a senior client engineer would really raise before approving this paper:
- errors and wrong values;
- inconsistencies between fields, sheets, notes, tables, units or sections of the paper;
- physically implausible values: show the arithmetic in "numbers";
- non-compliance with a rule above that applies to this paper (cite its rule id, book alias and clause);
- missing information that matters for this stage of the paper. All blank, "by vendor", "later" or "to be advised" entries of
  ONE kind go into ONE comment (name at most 3 of them, then "see page N"); never one comment per blank field;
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

#: The checking engineer's generic sweep: every check is reported in its coverage list (`focused_basis.coverage_of`).
GENERIC_CHECKS = (
    ("K1", "governing codes and standards the paper should invoke but does not cite"),
    (
        "K2",
        "internal consistency between fields, sheets, notes, units, section cross-references, day counts and definitions",
    ),
    ("K3", "entries required at this stage of the paper that are blank"),
    ("K4", "sentences cut off or incomplete"),
    ("K5", "the revision block, the revision description and the approvals"),
    (
        "K6",
        "materials against the service, including trim, spring and bolting condition and hardness limits for sour, chloride "
        "or hydrogen service",
    ),
    ("K7", "temperature and pressure limits against the design conditions"),
    ("K8", "certification, marking and testing required by the governing codes"),
    (
        "K9",
        "service-specific requirements (for example liquid against gas certification, two-phase service)",
    ),
)

#: Said to the writer and the checking engineer: which book a basis must be.
BASIS_RULE = """THE BASIS OF A COMMENT: when a GOVERNING book (one the paper or its contract cites, or one that governs the equipment
type: see "why" above) has a clause on the point, that clause is the basis. A book marked reference practice only may appear
only as "see_also" beside a governing basis or beside engineering knowledge; never as the only basis, and never on a
"must fix". Cite the clause printed directly above the rule's words in THE RULES, never another clause of the book."""

CHECK_TASK = """TASK - YOU ARE THE CHECKING ENGINEER. Another engineer reviewed the paper above and wrote THE COMMENTS below. %(part)s
THE PAPER: %(identity)s

THE RULE BOOKS of this review:
%(books)s

THE RULES held for this paper:
%(rules)s

THE COVERAGE LIST: the checklist items this paper should be checked for (item id = rule id above). Use it to find what the
comments MISSED; never write one
comment per topic, and never a comment that a topic is met:
%(coverage)s

THE GENERIC CHECKS (go through EVERY one, one by one):
%(generic)s

%(basis_rule)s

THE COMMENTS:
%(comments)s

Sweep the paper completely: go through EVERY topic of THE COVERAGE LIST and EVERY generic check above, against the whole of the
pages above. Then do three things:
1. ADD: every material problem the comments lack (same rules as the writer: no compliance comments; all blank entries of one
   kind in ONE comment; a short verbatim quote copied from the page you name). Do not hold back: a missed real problem is worse
   than a long answer.
2. CHALLENGE: a comment that is wrong, not supported by the page, a duplicate, or cites the wrong basis (including a
   reference-practice book used alone where a governing book has a clause). For each give
   {"id": "<comment id>", "action": "remove" | "fix basis" | "merge", "basis": <the right basis, for "fix basis">,
    "merge_with": "<the comment id it repeats, for "merge">", "reason": "<why, one sentence>"}.
3. COVERAGE: for EVERY generic check id, {"check": "K1", "status": "covered" | "added" | "not applicable", "by": "<the
   comment id that covers it, or the id of your addition (E + number in the order of ADD), or empty>"}. AND for EVERY item id
   of THE COVERAGE LIST, one row in "items" (this is how the review proves each item was judged; an item you leave out is shown
   to the engineer as not judged): %(item_row)s

Reply with ONE JSON object only: {"add": [<comment>, ...], "challenge": [<challenge>, ...], "coverage": [<coverage>, ...], "items": [<item row>, ...]}
where each comment is
%(shape)s
"""

RESOLVE_TASK = """TASK - RESOLVE THE CHECKING ENGINEER'S CHALLENGES. You wrote THE COMMENTS below on the paper above (the pages
the challenged comments name). The checking engineer challenged some of them. For EACH challenge decide: "accept" (it is right)
or "reject" (your comment stands), with a one-sentence reason. For an accepted "merge" you may give "comment": the one merged
finding in your own words (ONE issue, one sentence of at most 30 words), with its "evidence" (optional, at most 25 words) and
"action" (one imperative sentence, at most 20 words).
THE PAPER: %(identity)s

THE COMMENTS:
%(comments)s

THE CHALLENGES (numbered):
%(challenges)s
%(rebase)s
Reply with ONE JSON object only: {"decisions": [{"n": <challenge number>, "decision": "accept" | "reject",
"reason": "...", "comment": "<only for an accepted merge, optional>", "evidence": "<optional>", "action": "<optional>", "basis": <only for an accepted re-base: the new basis>}, ...]}
"""

#: One row of the item account (`focused_items`): the checking engineer's and the item sweep's answer for ONE checklist item.
ITEM_ROW = """{"item": "<item id>", "status": "raised" | "no defect found" | "not applicable" | "cannot judge",
   "by": "<for raised: the comment id that raises it (W..., or E + number of your addition)>",
   "why": "<for cannot judge: why, one short sentence (a page not read, a value on no page ...)>"}"""

#: The item sweep (`focused_items.sweep`): asked ONCE per part, only for the checklist items no answer accounted for.
SWEEP_TASK = """TASK - YOU ARE THE CHECKING ENGINEER. THE ITEMS below are checklist items of this review that no one has yet judged
against the paper above. %(part)s
THE PAPER: %(identity)s

THE RULE BOOKS of this review:
%(books)s

THE ITEMS NOT YET JUDGED (rule id, book alias, clause, page of the book, the rule's own words, when it applies):
%(rules)s

%(basis_rule)s
%(bar)s
THE COMMENTS ALREADY WRITTEN (do not write them again):
%(comments)s

Judge EVERY item above against the whole of the pages above, one by one. Then:
1. ADD: a comment for each real problem an item shows that the comments lack (same rules as the writer: no compliance comments;
   all blank entries of one kind in ONE comment; a short verbatim quote copied from the page you name).
2. ITEMS: for EVERY item above one row %(item_row)s

Reply with ONE JSON object only: {"add": [<comment>, ...], "items": [<item row>, ...]} where each comment is
%(shape)s
"""


#: Added to the resolution when code found comments whose ONLY basis is a reference-practice book (`focused_basis`).
REBASE = """
Some challenges above are "re-base" requests made by code: the comment's only basis is a book marked reference practice only.
If a GOVERNING rule below has a clause on the same point, "accept" and give "basis": {"type": "held rule", "rule": "<its rule
id>"}; otherwise "reject" (the comment keeps its basis, flagged as reference practice only).
THE GOVERNING RULES:
%(rules)s
"""


# ------------------------------------------------------------------ the comment bar (`comment_bar`, way back AIM_COMMENT_BAR_ENABLED)

#: The classes of a comment under the bar, as the AI writes them. Only DEFECT and NEEDED stay comments; the rest are observations.
BAR_DEFECT, BAR_NEEDED = "defect", "needed question"
BAR_CHECKLIST, BAR_OWNER, BAR_EDITORIAL, BAR_NOT_RAISED = (
    "checklist item, no defect found",
    "owner's own setting",
    "editorial",
    "not raised",
)
BARS = (BAR_DEFECT, BAR_NEEDED, BAR_CHECKLIST, BAR_OWNER, BAR_EDITORIAL, BAR_NOT_RAISED)

#: The comment's shape with its bar (added after the severity line when the bar is on).
_SHAPE_ANCHOR = ' "finding": "<ONE issue in ONE sentence of at most 30 words: what is wrong and where>",\n'
BAR_SHAPE_LINE = (
    ' "bar": "defect" | "needed question" | "checklist item, no defect found" | "owner\'s own setting" | "editorial" | '
    '"not raised",\n'
)

#: What the writer and the checking engineer are told (generic: no paper, kind, client or project is named).
BAR_RULES = """
THE COMMENT BAR (what a senior client engineer would keep and sign). Give EVERY comment a "bar":
- "defect": the paper STATES something wrong, inconsistent, implausible or against a rule above that applies to it, and the quote
  shows it. Only a defect is a "must fix" or a "should fix".
- "needed question": the paper is silent or unclear on a value or requirement that APPLIES to this paper and is truly needed at
  its stage (a design value, a rating, a material, an entry left blank or "by vendor"): a "clarification" that asks for it.
- "checklist item, no defect found": a rule or checklist requirement the paper is silent on where nothing the paper states is
  wrong and the value is not needed at this stage. A generic "add a provision for ..." or "consider specifying ..." is this.
- "owner's own setting": a value or choice the paper's OWN owner sets on purpose (its own tables, its own stated policy, its own
  categories or targets). Never ask to "raise or justify" it; at most it is a question for the engineer.
- "editorial": wording, spelling, formatting, numbering style, the revision block and revision descriptions. A required
  approval or signature missing on a paper issued for use is NOT editorial.
- "not raised": a point a senior reviewer would not raise. Examples: a gap in a numbering sequence; the same item number under
  a different area or unit code; one value given in gauge and in absolute units (the two agree: no conflict); asking again for a
  package, document or deliverable the paper already provides; a check that passes (a value within its limit) written as a row.
A value that breaks an applicable rule is always a "defect", whatever else it is (even if the owner set it, even if it looks
editorial). A value left blank, "by vendor" or "to be confirmed" is always a "needed question", never an observation. Only "defect" and "needed question" go to the author. Every other bar is kept for the engineer as an observation, never lost:
write it all the same, with its quote, when you have one.
"""


#: A conflict is a defect (16 Dec 2026, owner's live contract review: a real conflict between two clauses was stored "should fix"
#: but other conflicts were written as clarifications). With AIM_CONTRACT_DRAFTING_ENABLED on, said after the defect line.
_DEFECT_LINE = 'Only a defect is a "must fix" or a "should fix".\n'
CONFLICT_RULE = (
    "  Two clauses of the paper that contradict each other, or a clause that contradicts a paper it cites, are a defect: at\n"
    '  least a "should fix", never a clarification.\n'
)


def bar_rules() -> str:
    """BAR_RULES, with the conflict rule when AIM_CONTRACT_DRAFTING_ENABLED is on (every kind: a contradiction is a defect)."""
    from app.config import settings

    if not getattr(settings, "aim_contract_drafting_enabled", True):
        return BAR_RULES
    return BAR_RULES.replace(_DEFECT_LINE, _DEFECT_LINE + CONFLICT_RULE, 1)


def bar_on() -> bool:
    from .comment_bar import on

    return on()


def shape() -> str:
    """COMMENT_SHAPE, with the "bar" line when the comment bar is on (off: exactly as before)."""
    return (
        COMMENT_SHAPE.replace(_SHAPE_ANCHOR, _SHAPE_ANCHOR + BAR_SHAPE_LINE, 1)
        if bar_on()
        else COMMENT_SHAPE
    )


_WRITE_ANCHOR = "Every quote is copied exactly from the page you name.\n"
_CHECK_ANCHOR = "\nTHE COMMENTS:\n%(comments)s\n"


def write_task() -> str:
    """WRITE_TASK, with THE COMMENT BAR after its rules when the bar is on (off: exactly as before)."""
    return (
        WRITE_TASK.replace(
            _WRITE_ANCHOR, _WRITE_ANCHOR + bar_rules().replace("%", "%%"), 1
        )
        if bar_on()
        else WRITE_TASK
    )


def check_task() -> str:
    """CHECK_TASK, with THE COMMENT BAR before the comments when the bar is on (off: exactly as before). The checking engineer's
    additions carry a bar too; a generic check (the revision block included) that finds no defect is an observation. With the
    checker's bar challenge on as well (`comment_bar.check_on`), a fourth task asks it to name every writer's bar it disagrees with
    (`BAR_CHECK`), in the same request (off: exactly as with the bar alone)."""
    if not bar_on():
        return CHECK_TASK
    task = CHECK_TASK.replace(
        _CHECK_ANCHOR, "\n" + bar_rules().replace("%", "%%") + _CHECK_ANCHOR, 1
    )
    from .comment_bar import check_on

    if check_on():
        task = task.replace(_THREE, _FOUR, 1).replace(
            _CHECK_REPLY_ANCHOR, BAR_CHECK.replace("%", "%%") + _CHECK_REPLY_BAR, 1
        )
    return task


#: The checking engineer's fourth task under the checker's bar challenge (`comment_bar.check_on`): the writer's bar is checked, both
#: ways. Code only labels what it names ("Checker disagrees: may be a real defect" / "Checker: no defect stated"); nothing moves.
BAR_CHECK = """4. BAR: check the "bar" the writer gave EVERY writer's comment above (an id starting with W; never your own additions,
   E ids), both ways:
   - a comment classed as an observation ("checklist item, no defect found", "owner's own setting", "editorial", "not raised")
     that is in fact a real defect the paper states, or a needed question;
   - a comment classed "defect" or "needed question" that states no defect: a generic ask ("add a provision for ...", "consider
     specifying ...", "please confirm ..." with nothing wrong on the page), or a value the paper does not need at its stage.
   For each one you disagree with give {"id": "<the writer's comment id, W...>", "bar": "<the class you hold>", "reason": "<why, one sentence>"}.
   List only disagreements. The writer's class is kept; the engineer sees yours beside it.
"""
_THREE, _FOUR = "Then do three things:", "Then do four things:"
_FIVE = "Then do five things:"

#: THE CHECKER ANSWERS EACH OBSERVATION (8 Dec 2026; `comment_bar.route`): added to the checking engineer's EXISTING request only when
#: the writer classed comments as observations (none: the request exactly as before). Code only routes what it answers.
OBS_CHECK = """5. OBSERVATIONS: the writer kept the comments %(ids)s off the author's sheet as observations. Answer EACH of them once:
   {"id": "<the writer's comment id, W...>", "answer": "keep" | "needed question" | "defect", "reason": "<why, one sentence>",
    "severity": "<for a defect: must fix | should fix>"}.
   "keep": truly no defect and not needed at this stage (e.g. a checklist item with no defect found, an editorial wording
   point); it stays an observation for the engineer. "needed question" or
   "defect": it goes to the author as that class (a value left blank, "by vendor" or "to be confirmed" is a "needed question").
"""
#: The same single question, asked of the writer in the EXISTING resolution about the checking engineer's own observations (E ids).
OBS_RESOLVE = """
THE CHECKING ENGINEER'S OBSERVATIONS: the checking engineer added the comments %(ids)s (shown above) and kept them off the
author's sheet as observations. Answer EACH of them once: {"id": "<its id, E...>", "answer": "keep" | "needed question" |
"defect", "reason": "<why, one sentence>", "severity": "<for a defect: must fix | should fix>"}. "keep": truly no defect and not
needed at this stage (e.g. a checklist item with no defect found, an editorial wording point); it stays an observation for the
engineer. "needed question" or "defect": it goes to the author as that class (a value left blank, "by vendor" or "to be
confirmed" is a "needed question").
"""
_RESOLVE_REPLY = '"basis": <only for an accepted re-base: the new basis>}, ...]}'
_RESOLVE_REPLY_OBS = '"basis": <only for an accepted re-base: the new basis>}, ...], "observations": [<observation answer>, ...]}'


def with_observations(task: str, ids: list[str]) -> str:
    """The checking engineer's task (already with `BAR_CHECK`) with the fifth task about the writer's observations; no id: as given."""
    if not ids or _FOUR not in task:
        return task
    block = OBS_CHECK % {"ids": ", ".join(ids)}
    return task.replace(_FOUR, _FIVE, 1).replace(
        _CHECK_REPLY_BAR,
        block.replace("%", "%%")
        + _CHECK_REPLY_BAR.replace(
            "]}\n", '], "observations": [<observation answer>, ...]}\n'
        ),
        1,
    )


def resolve_task(ids: list[str]) -> str:
    """RESOLVE_TASK, with the question about the checking engineer's own observations when it made any (none: exactly as before)."""
    if not ids:
        return RESOLVE_TASK
    block = OBS_RESOLVE % {"ids": ", ".join(ids)}
    return RESOLVE_TASK.replace(
        "%(rebase)s\n", "%(rebase)s" + block.replace("%", "%%"), 1
    ).replace(_RESOLVE_REPLY, _RESOLVE_REPLY_OBS, 1)


_CHECK_REPLY_ANCHOR = '\nReply with ONE JSON object only: {"add": [<comment>, ...], "challenge": [<challenge>, ...], "coverage": [<coverage>, ...], "items": [<item row>, ...]}\n'
_CHECK_REPLY_BAR = (
    '\nReply with ONE JSON object only: {"add": [<comment>, ...], "challenge": [<challenge>, ...], "coverage": [<coverage>, ...], '
    '"items": [<item row>, ...], "bar_check": [<bar check>, ...]}\n'
)


assert (
    _WRITE_ANCHOR in WRITE_TASK
    and _CHECK_ANCHOR in CHECK_TASK
    and _SHAPE_ANCHOR in COMMENT_SHAPE
    and _CHECK_REPLY_ANCHOR in CHECK_TASK
    and _THREE in CHECK_TASK
    and _RESOLVE_REPLY in RESOLVE_TASK
    and "%(rebase)s\n" in RESOLVE_TASK
)
