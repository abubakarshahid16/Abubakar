"""Checks on a technical query's draft reply BEFORE it is kept (owner, 27 Nov 2026 12:32 PKT, on the live Queries page: "hard to read, too
much text, some answers look wrong"; lead-4's order: two code checks, plus one cost/schedule message).

A reply is COMPANY's words to a contractor, so:

  1. NO FIRST-PERSON ADVICE. The local model sometimes ends with "What I'd do: ..." although the query-reply prompt forbids it. That
     paragraph is cut out of the reply and kept beside it as a note for the engineer (`split_advice`); it never reaches the contractor.
     Any first person left after that ("I would ...", "I recommend ...") is a fault (`first_person`): the draft is written again once,
     then stopped with a plain note, as a false quote is.
  2. EVERY [Sn] IS A SOURCE THIS REPLY WAS GIVEN. The answer lane drops a tag whose number it did not supply (`rejected_citations`) and
     keeps the sentence; in a reply that leaves a claim with no source at all. Here a dropped tag, or a tag in the text that is not one of
     the reply's own cited sources, is a fault (`unknown_sources`). The citation rows themselves are matched by `citations_of`.
  3. A COMPANY POSITION WITH A SOURCE. A sentence that states COMPANY's position ("COMPANY confirms ...", "COMPANY does not accept ...")
     and cites no source is marked on the reply for the engineer (`unsourced_positions`); it is not stopped: the engineer may know it.
  3b. AN ENGINEERING CONCLUSION WITH A SOURCE (owner, 2 Dec 2026: "produce only evidence-supported findings"). A point of the reply
     that judges ("... is acceptable", "... does not comply", "... shall be ...") and cites no source anywhere in that point is marked
     for the engineer with its own words (`unsourced_conclusions`): it is not a finding until an engineer checks it. Not stopped either.
  4. ONE COST / SCHEDULE MESSAGE. The page always offers COMPANY's usual cost/schedule sentence beside the reply
     (`technical_query_position`), so the prompt's old stand-in sentence is taken out of a new draft (`drop_cost_standin`).

Text handling only, on this computer; nothing is sent anywhere. Nothing here decides an engineering answer.
"""

from __future__ import annotations

import re
from itertools import pairwise
from typing import Any

#: A paragraph that opens with first-person advice: "What I'd do:", "**What I would do**", "My recommendation:", "- My advice ...".
_ADVICE_HEAD = re.compile(
    r"^\s*+(?:[-*•]\s*+)?(?:\*\*)?\s*+(?:what\s+i(?:['’]d|\s+would)\s+do|my\s+(?:advice|recommendation|suggestion))\b",
    re.IGNORECASE,
)
#: First person in a sentence (outside quotation marks). "I" alone is not matched: it is also a part or class numeral ("Schedule I").
_FIRST_PERSON = re.compile(
    r"(?<![\w'’])(?:I['’](?:d|ll|m|ve)|I\s+(?:would|recommend|suggest|think|believe|advise|propose|can|will|have|am|need|feel)"
    r"|[Mm]y\s+(?:view|advice|recommendation|suggestion|opinion|understanding)|[Ii]n\s+my\s+(?:view|opinion))(?![\w'’])"
)
#: Words that make a following "I" a numeral, not a person ("Schedule I would apply" is not first person).
_NUMERAL_BEFORE = re.compile(
    r"(?:schedule|attachment|annex|appendix|exhibit|part|phase|class|type|zone|division|section|volume|grade|category|level|stage|"
    r"article|table|figure|item)\s*$",
    re.IGNORECASE,
)
_QUOTED = re.compile(r'["“][^"“”\n]*["”]')
_LABEL = re.compile(r"\[S(\d+)")
_ITEM_START = re.compile(r"^\s*+(?:[-*•]\s*+)?(?:\*\*)?\s*+(?:\d{1,2}[.)]|(?:items?|requests?)\s+\d)", re.IGNORECASE)
_BULLET = re.compile(r"^\s*+[-*•]\s++")
#: The stand-in the query-reply prompt used to ask for; the page now offers COMPANY's usual sentence instead. Read once on any run
#: (REVIEW.md): it starts only where a run of spaces or of stars starts, so 50,000 spaces or stars are not rescanned from each one.
_COST_STANDIN = re.compile(r"(?:(?<!\s)\s++|)(?:(?<!\*)\*++|)COMPANY to confirm the cost and schedule position\.?\**", re.IGNORECASE)
#: A sentence that states COMPANY's position (not "COMPANY to confirm ...", which leaves it open).
_POSITION = re.compile(
    r"\bCOMPANY\s+(?:hereby\s+)?(?:confirms|accepts|agrees|approves|requires|rejects|finds|considers|has\s+no\s+objection|"
    r"does\s+not\s+(?:accept|agree|approve|object)|cannot\s+accept|is\s+not\s+in\s+agreement)\b"
)
#: A sentence ends at ". " / "! " / "? ", also when the end is inside bold (".** ").
_SENTENCE = re.compile(r"(?<=[.!?])\s+|(?<=[.!?]\*\*)\s+")
#: A bold heading that OPENS a line's text ("Turning radius** " after the marker "**2. "): never bold inside a sentence.
_OPENING_HEADING = re.compile(r"^([^*\n]{1,120}?\*\*)\s+(?=\S)")
_LINE_MARKER = re.compile(r"^\s*+(?:[-*\u2022]\s++)?(?:\*\*)?\s*+(?:\d{1,2}[.)]\s++)?")

#: A request's answer that is only "Yes." / "No." / "Partly." (the prompt forbids a bare one: it hides what was found, N3).
_BARE = re.compile(r"^\s*+(?:[-*\u2022]\s*+)?(?:\*\*)?\s*+(?:\d{1,2}[.)]\s*+)?(?:\*\*)?\s*+(?:yes|no|partly)\s*+[.!]?\s*+(?:\*\*)?\s*+$", re.IGNORECASE)
#: A sentence that states a cost or schedule POSITION (not only a money or time word): only with a source may it stand in the reply.
_COST_POSITION = re.compile(
    r"\b(?:impacts?|change\s+orders?|variation\s+orders?|entitle\w*|compensat\w*|no\s+(?:basis|grounds)|extensions?\s+of\s+time|"
    r"reimburs\w*|claims?|(?:additional|extra)\s+(?:cost|costs|time|payment)|cost\s+implications?|delay\s+damages)\b",
    re.IGNORECASE,
)  # a real position word: "COMPANY confirms the coating schedule" names no cost or time position (builder H's replay of #1992)
#: Words that judge: a sentence holding one states an engineering conclusion (compliance, acceptance, a requirement, a sufficiency).
_CONCLUSION = re.compile(
    r"\b(?:is|are|was|were|be|remains?)\s+(?:not\s+|therefore\s+|also\s+)?(?:acceptable|unacceptable|compliant|non-compliant|"
    r"sufficient|insufficient|adequate|inadequate|suitable|unsuitable|satisfactory|unsatisfactory|permitted|allowed|required|"
    r"mandatory|correct|incorrect|in\s+(?:line|accordance|compliance)\s+with)\b"
    r"|\b(?:complies|comply|conforms?|meets|satisfies|exceeds|falls\s+short|does\s+not\s+(?:comply|conform|meet|satisfy)|"
    r"shall\s+be)\b",  # "must be" / "should be" are instructions ("the weld must be inspected"), not judgements
    re.IGNORECASE,
)
#: Someone else's words reported, or a question echoed back: "the contractor states ...", "you asked whether ...". Not COMPANY's judgement.
_REPORTED = re.compile(
    r"\b(?:states|says|claims|asserts|reports|asks|proposes|requests|asked|said|claimed|whether|"
    r"(?:stated|reported|proposed|requested)\s+that)\b",
    re.IGNORECASE,
)
#: A paragraph that opens with a source label ("[S1] ...", "See [S1].", "Source: [S2]"): it belongs to the point before it.
_SOURCE_LEAD = re.compile(r"^\s*+(?:\(?\s*+(?:see|source|sources|ref(?:erence)?)\s*+:?\s*+)?\[S\d+", re.IGNORECASE)
#: At most this many unsourced conclusions are written into their mark; the rest are counted ("and N more").
CONCLUSIONS_SHOWN = 3
#: Words that leave a point open or say nothing was found: such a sentence is a disclosure, never a conclusion.
_OPEN_WORDS = re.compile(
    r"\b(?:no\s+source|not\s+(?:found|stated|specified|covered|mentioned|confirmed)|could\s+not\s+(?:be\s+)?(?:found|confirm\w*)|"
    r"cannot\s+be\s+confirmed|to\s+be\s+confirmed|COMPANY\s+to\s+confirm|does\s+not\s+(?:state|specify|mention|cover))\b",
    re.IGNORECASE,
)
#: A last line that stops mid-sentence: it ends on a lower-case word or a comma, colon, semicolon or dash (N1).
_MID_SENTENCE = re.compile(r"[a-z,;:\u2013-]\s*$")

#: The note when a draft still speaks as "I" after the advice was taken out (shown where the reply would be).
FIRST_PERSON_NOTE = (
    "the draft spoke as “I” instead of as COMPANY, so it is not shown: press Write the reply again (under Redo), "
    "or write the reply yourself"
)
#: The note when a draft names a source it was not given.
UNKNOWN_SOURCE_NOTE = (
    "the draft named a source it was not given, so it is not shown: press Write the reply again (under Redo), "
    "or write the reply yourself"
)
#: The note when a draft was cut off before its end (the model stopped mid-sentence, N1).
CUT_OFF_NOTE = (
    "the draft stopped in the middle of a sentence, so it is not shown: press Write the reply again (under Redo), "
    "or write the reply yourself"
)
#: The marks beside a reply that stopped before its end (owner's permanent directive of 6 Dec 2026, goals first: a rule labels a result,
#: never hides it). It was refused whole before, losing every answered request with the one unfinished line.
CUT_OFF_MARK = (
    "The AI stopped early; its last line was removed. Check every question is answered."
)


def cut_off_mark(dropped: str) -> str:
    """CUT_OFF_MARK with the line taken out beside it, so nothing is cut without its full text shown (owner, 15 Nov 2026)."""
    return CUT_OFF_MARK + (f" The line taken out: \u201c{dropped}\u201d" if dropped.strip() else "")


MID_SENTENCE_MARK = "The reply ends mid-sentence. Finish it yourself, then approve."
#: The note when a request is answered with a bare "Yes." or "No." (N3).
BARE_NOTE = (
    "the draft answered a request with a bare \u201cYes\u201d or \u201cNo\u201d, so it is not shown: press Write the reply again "
    "(under Redo), or write the reply yourself"
)
#: The mark on a cost or schedule sentence with no source, taken out of the reply (for the engineer only).
COST_MARK = "Cost or schedule words with no source were removed. Add a source if needed: "
#: The same sentences KEPT in the reply (owner, 16 Dec 2026): highlighted in the letter view, said beside it.
COST_KEPT_MARK = "A cost or schedule position in the reply has no source of its own (highlighted): confirm it or add its clause: "
#: The mark beside the reply on the advice that was taken out of it (for the engineer only).
ADVICE_MARK = "Advice for you, not the contractor, was removed from the reply: "
#: The mark on an older AI draft (written before these checks) that speaks as "I"; such a draft is not approved.
FIRST_PERSON_MARK = "This reply speaks as \u201cI\u201d, not as COMPANY."
#: The mark on a COMPANY position that cites no source.
UNSOURCED_MARK = "A COMPANY position has no source. Add the clause or document, then approve."
#: Said beside a reply when the quote check removed sentences from it (each removed whole, never leaving a bare citation mark).
REMOVED_MARK = "Sentences were removed: their quote is not on the cited page. Number removed: "
#: Said beside a reply whose sentences the quote check could not confirm and KEPT, each labelled in place (`answer.QUERY_LABELS`;
#: TQ benchmark round 8, 15 Dec 2026: the check used to remove them whole). The team's list of what failed follows it.
UNCONFIRMED_MARK = "Kept, to be checked: "


#: What is to be checked on a kept "Numbers compared:" line: its INPUT figures (code works the difference out itself).
NUMBERS_WHY = "the input figures have no source given (code works out the difference itself): check each figure against its document"
_NUMBERS_LINE = re.compile(r"^[ \t>*_\-\u2022]{0,8}+Numbers compared:", re.IGNORECASE)


def _why_kept(point: dict) -> str:
    """Why a kept sentence is to be checked, in words that say WHAT to check (a numbers line: its input figures, #2294 review B)."""
    if _NUMBERS_LINE.match(str(point.get("text") or "")):
        return NUMBERS_WHY
    return str(point.get("why") or "not confirmed")


def unconfirmed_mark(points: list[dict]) -> str | None:
    """The team-only mark for the sentences kept with a label (`answer.QUERY_LABELS`): how many, what the label means, that the reply is not
    approved while one stands, and each one as the AI wrote it (with its unconfirmed quote) and why it failed. None when there are none.
    Never cut (each sentence is at most what the check stored, 2,000 characters)."""
    rows = [p for p in points or [] if isinstance(p, dict) and str(p.get("text") or "").strip()]
    if not rows:
        return None
    n = len(rows)
    listed = " ".join(f"{i}) {_why_kept(p)}: {' '.join(str(p['text']).split())}" for i, p in enumerate(rows, 1))
    return (
        f"{UNCONFIRMED_MARK}{n} sentence{'' if n == 1 else 's'} of the AI's reply could not be confirmed in the cited source and "
        f"{'is' if n == 1 else 'are'} kept, each with one label saying why (or, in a part whose quotes were all found, one line for the "
        "part), ending in \u201cto be checked\u201d; the quotation marks of a "
        "quote that was not confirmed are taken off. Each is an AI reading, to be checked: check it against its source, then correct "
        f"or delete it and remove its label; the reply cannot be approved while one stands. What failed, as the AI wrote it: {listed}"
    )


#: The mark on an engineering conclusion that cites no source, with its own words (for the engineer only).
CONCLUSION_MARK = "No source for this conclusion. Add a source or remove it, then approve: "


# ------------------------------------------------------------------ one evidence line per part (goal 22, 16 Dec 2026)
#
# The quote check (`answer.verify_claims`, label_failed) labels every uncited sentence that states a figure, code or position
# "(no source given for this - to be checked)"; a benchmark reply carried 17 to 22 such labels and read as not ready. In a PART of
# the reply (a numbered request or a heading opens one) whose cited sentences all kept their citations (each quote found on its
# page) and that holds no failed quote or unconfirmed sentence, those labels are replaced by ONE line for the part, in the rule-4
# class words ("unverified, needs confirmation"), saying how many statements have no source of their own. A sentence that FAILED
# (a quote not found, a figure not on the cited page) keeps its own label in place, and so does every no-source sentence of a part
# where anything failed or nothing was cited. The team's list of every kept sentence and why (`unconfirmed_mark`) is unchanged, and
# the reply is held from approval while the line stands (`technical_query_auto.approval_reasons`). Plain string work.

PART_LABEL_HEAD = "(Evidence for this part: unverified, needs confirmation."
PART_LABEL = (PART_LABEL_HEAD + " Its quotes were found in their sources; {n} statements in it have no source of their own"
              " - to be checked)")
#: A line that opens a new part: a numbered request, a markdown heading, or a bold heading line.
_PART_START = re.compile(r"^[ \t]{0,8}+(?:#{1,6}[ \t]|(?:[-*\u2022][ \t]{1,4}+)?(?:\*\*)?[ \t]{0,4}+\(?\d{1,2}[.)][ \t*]|\*\*[^*\n]{1,120}+\*\*[ \t:]*+$)")
_CITED = re.compile(r"\[S\d{1,3}\b")
#: Any label of a sentence that FAILED its check (a quote not found; a sentence not confirmed; a source number the AI was not given,
#: `technical_query_auto.SOURCE_LABEL`), in any form a person may retype.
_FAILED_LABEL = re.compile(r"\(\s*(?:quote\s+not\s+(?:in\s+the\s+source|confirmed\s+in\s+its\s+source|found\s+in\s+the\s+source)"
                           r"|not\s+confirmed\s+in\s+the\s+sources|source\s+not\s+given\s+to\s+the\s+ai)\b", re.IGNORECASE)


def group_part_labels(answer: str) -> tuple[str, int]:
    """`answer` with the no-source labels of each fully-quoted part replaced by one line for the part (see above), and how many
    sentence labels were so grouped. A part with fewer than two such labels is left as it is (one label is already one line)."""
    from .answer import QUERY_NO_SOURCE_LABEL

    lines = (answer or "").split("\n")
    parts: list[list[str]] = [[]]
    for line in lines:
        if _PART_START.match(line) and parts[-1]:
            parts.append([])
        parts[-1].append(line)
    out: list[str] = []
    grouped = 0
    for part in parts:
        text = "\n".join(part)
        n = text.count(QUERY_NO_SOURCE_LABEL)
        if n < 2 or not _CITED.search(text) or _FAILED_LABEL.search(text) or PART_LABEL_HEAD in text:
            out.extend(part)
            continue
        part = [ln.replace(" " + QUERY_NO_SOURCE_LABEL, "").replace(QUERY_NO_SOURCE_LABEL, "") for ln in part]
        end = len(part)
        while end and not part[end - 1].strip():
            end -= 1
        out.extend([*part[:end], PART_LABEL.format(n=n), *part[end:]])
        grouped += n
    return "\n".join(out), grouped


def split_advice(answer: str) -> tuple[str, str | None]:
    """The reply without its first-person advice paragraphs, and that advice (None when there was none). An advice paragraph runs from
    its heading line to the next blank line, with the bullet lines straight after it; a numbered answer after it stays in the reply."""
    lines = (answer or "").replace("\r", "").split("\n")
    kept: list[str] = []
    advice: list[str] = []
    cutting = False
    for line in lines:
        if _ADVICE_HEAD.match(line):
            cutting = True
            advice.append(line.strip())
            continue
        if cutting:
            if not line.strip():
                cutting = "blank"  # the paragraph ended; plain bullets straight after it still belong to it
                continue
            # inside the advice paragraph every line is the advice's own (its steps may be numbered); after its blank line, only plain
            # bullets are, and a numbered answer or a "Request N" line is the reply again
            if cutting == "blank" and (_ITEM_START.match(line) or not _BULLET.match(line)):
                cutting = False
            else:
                advice.append(line.strip())
                continue
        kept.append(line)
    if not advice:
        return answer, None
    reply = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    words = " ".join(re.sub(r"^\s*(?:[-•]\s+)?", "", a.replace("*", "")) for a in advice).strip()
    return reply, words or None


def first_person(answer: str) -> bool:
    """The reply speaks as a person ("I would ...", "I recommend ...", "in my view"), outside quoted words."""
    text = _QUOTED.sub(" ", answer or "")
    for m in _FIRST_PERSON.finditer(text):
        if m.group(0)[0] == "I" and _NUMERAL_BEFORE.search(text[: m.start()]):
            continue
        return True
    return False


def unknown_sources(result: dict[str, Any]) -> list[int]:
    """The source numbers the draft named that it was not given: tags the answer lane dropped, and tags left in the text that are not
    among its cited sources or past the sources supplied."""
    given = len(result.get("passages") or [])
    cited = {n for n in (result.get("cited") or []) if isinstance(n, int)}
    dropped = [n for n in (result.get("rejected_citations") or []) if isinstance(n, int)]
    named = {int(n) for n in _LABEL.findall(result.get("answer") or "")}
    return sorted(set(dropped) | {n for n in named if n < 1 or n > given or n not in cited})


def unsourced_positions(answer: str) -> int:
    """How many sentences state COMPANY's position and cite no source."""
    count = 0
    for sentence in _SENTENCE.split(_QUOTED.sub(" ", answer or "")):
        if _POSITION.search(sentence) and not _LABEL.search(sentence):
            count += 1
    return count


def _points(answer: str) -> list[str]:
    """The reply's points: a numbered request runs to the next one or to a blank line; any other paragraph is a point of its own; a
    paragraph that opens with a source label ("See [S1].") stays with the point before it."""
    out: list[list[str]] = [[]]
    blank = False
    for line in (answer or "").replace("\r", "").split("\n"):
        if not line.strip():
            blank = True
            continue
        # a new point at a numbered request, or after a blank line, unless that paragraph opens with the point's source label
        if _ITEM_START.match(line) or (blank and not _SOURCE_LEAD.match(line)):
            out.append([])
        blank = False
        out[-1].append(line)
    return ["\n".join(p) for p in out if p]


def unsourced_conclusions(answer: str) -> list[str]:
    """The sentences that state an engineering conclusion in a point that cites no source at all (a COMPANY position has its own mark,
    a sentence that says nothing was found, a question and someone else's reported words are not conclusions). A point with a source
    anywhere in it is the source's."""
    found: list[str] = []
    for point in _points(answer):
        if _LABEL.search(point):
            continue
        for sentence in _SENTENCE.split(_QUOTED.sub(" ", point)):
            if sentence.rstrip(" *").endswith("?") or _REPORTED.search(sentence):  # a question, or someone else's words reported
                continue
            if _CONCLUSION.search(sentence) and not _POSITION.search(sentence) and not _OPEN_WORDS.search(sentence):
                found.append(" ".join(sentence.replace("*", "").split()))
    return found


def conclusions_mark(conclusions: list[str]) -> str | None:
    """The mark for the unsourced conclusions: the first CONCLUSIONS_SHOWN in their own words, the rest counted; None when there are none."""
    if not conclusions:
        return None
    more = len(conclusions) - CONCLUSIONS_SHOWN
    return CONCLUSION_MARK + " ".join(conclusions[:CONCLUSIONS_SHOWN]) + (f" (and {more} more)" if more > 0 else "")


def drop_cost_standin(answer: str) -> str:
    """The reply without the prompt's old stand-in cost/schedule sentence (the page offers COMPANY's usual sentence beside it)."""
    out = _COST_STANDIN.sub("", answer or "")
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def cited_in(answer: str, cited: list[int]) -> list[int]:
    """The cited sources still named in the reply (after advice was cut out of it), in their order."""
    named = {int(n) for n in _LABEL.findall(answer or "")}
    return [n for n in cited if n in named]


def stored_first_person(draft: dict[str, Any] | None) -> bool:
    """An AI draft kept before these checks that gives first-person advice or speaks as "I". An engineer's own reply is the engineer's."""
    if not draft or not draft.get("model"):
        return False
    answer = draft.get("answer") or ""
    return any(_ADVICE_HEAD.match(line) for line in answer.splitlines()) or first_person(answer)


def line_shape(answer: str) -> str:
    """The LAST non-empty line's shape with no text: letters become x / X, digits 9, the rest kept, the last 60 characters.
    Logged when a draft is held as cut off, so a check that misfires can be found again without keeping any document text."""
    last = next((line for line in reversed((answer or "").splitlines()) if line.strip()), "")
    masked = "".join(("X" if ch.isupper() else "x") if ch.isalpha() else "9" if ch.isdigit() else ch for ch in last.strip())
    return masked[-60:]  # every letter and digit of any script is masked: no text survives


def without_last_line(answer: str) -> str:
    """The reply with its last line removed, after trailing blank lines are dropped. Called only for a reply the model reports
    it ran out of room on, so the line removed is the one it was still writing; every line above it is kept as written."""
    lines = (answer or "").rstrip().split("\n")
    return "\n".join(lines[:-1]).rstrip()


def cut_off(result: dict[str, Any]) -> bool:
    """The draft stopped before its end: the model ran out of room, or its last line ends mid-sentence."""
    if result.get("truncated"):
        return True
    last = next((line for line in reversed((result.get("answer") or "").splitlines()) if line.strip()), "")
    return bool(_MID_SENTENCE.search(last.replace("*", "").rstrip()))


#: A line that opens "Yes." / "No." and then only says nothing was found: the "No." means "not found" (builder H, N3).
_BARE_THEN_NOT_FOUND = re.compile(
    r"^\s*+(?:[-*\u2022]\s*+)?(?:\*\*)?\s*+(?:\d{1,2}[.)]\s*+)?(?:\*\*)?\s*+(?:yes|no)\s*+[.!]\s*+(?:\*\*)?\s*+.{0,40}?"
    r"\b(?:do(?:es)?\s+not\s+(?:contain|state|mention|include|specify)|not\s+found|no\s+information|not\s+(?:stated|mentioned))\b",
    re.IGNORECASE,
)


_BARE_LINE_MAX = 300


def bare_answer(answer: str) -> bool:
    """A line of the reply that is only "Yes.", "No." or "Partly." (numbered or not), or opens "No." and then says nothing was found."""
    # a bare answer is a short line: a long one is never read by these patterns (their spaces repeat: bounded, never slow)
    lines = (line.strip() for line in (answer or "").splitlines())
    return any(len(line) <= _BARE_LINE_MAX and (_BARE.match(line) or (_BARE_THEN_NOT_FOUND.match(line) and not _LABEL.search(line)))
               for line in lines)  # a sourced "No. ..." is an answer


def split_unsourced_cost(answer: str) -> tuple[str, str | None]:
    """The reply without its cost or schedule POSITION sentences that cite no source, and those sentences (None when there were none).
    The page offers COMPANY's usual sentence beside the reply, so an unsourced one in it would be a second, and maybe a different,
    message (builder H's table, 27 Nov 2026: 16 replies held their own sentence beside the usual one)."""
    from .answer import split_outside_marks
    from .technical_query_position import raises_cost

    kept_lines: list[str] = []
    moved: list[str] = []
    for line in (answer or "").split("\n"):
        marker = _LINE_MARKER.match(line)  # "1. " / "- " / "**2. ": kept with the line, never split off as a sentence of its own
        prefix = marker.group(0) if marker else ""
        pieces = split_outside_marks(_SENTENCE, line[len(prefix):])
        heading = _OPENING_HEADING.match(pieces[0]) if prefix.rstrip().endswith("**") or prefix.strip().startswith("**") else None
        if heading and not (raises_cost(heading.group(1)) or _COST_POSITION.search(heading.group(1)) or _POSITION.search(heading.group(1))):
            # a heading that opens the line and holds no cost or position words stays when the sentence after it goes
            pieces = [heading.group(1), pieces[0][heading.end() :], *pieces[1:]]
        # a citation written after the full stop ("... not reimbursable. [S1]") belongs to the sentence before it: judged with it, so a
        # sourced sentence is never moved out and its citation never left behind on its own (scorer, 8 Dec 2026)
        pieces = _join_stranded(pieces)
        keep = []
        for piece in pieces:
            bare = _QUOTED.sub(" ", piece)
            if raises_cost(bare) and _COST_POSITION.search(bare) and not _LABEL.search(piece):
                moved.append(piece.strip())
            else:
                keep.append(piece)
        if keep or not line.strip():
            kept_lines.append(prefix + " ".join(keep) if keep else "")
        # a line that held only such sentences goes with them
    if not moved:
        return answer, None
    reply = re.sub(r"\n{3,}", "\n\n", "\n".join(_close_bold(kept_lines))).strip()
    return reply, " ".join(m.replace("*", "") for m in moved).strip() or None


#: A sentence that is nothing but citation marks and punctuation ("[S2].", "**[S1]**"): no words to show.
_ONLY_CITATIONS = re.compile(r"^[\s*.,;:()\u2013\u2014-]*(?:\[S\d+[^\]\n]*\][\s*.,;:()\u2013\u2014-]*)+$")


def _join_stranded(pieces: list[str]) -> list[str]:
    """A piece that is only citation marks goes back on the sentence before it in the same line (as the answer lane does)."""
    out: list[str] = []
    for piece in pieces:
        if out and out[-1].strip() and _ONLY_CITATIONS.match(piece):
            out[-1] = f"{out[-1]} {piece.strip()}"
        else:
            out.append(piece)
    return out


def drop_hollow_citations(answer: str) -> str:
    """The reply without sentences that hold only a citation mark (scorer, 8 Dec 2026: seen three times in query drafts). A mark written
    after its sentence's full stop stays on that sentence; a mark with no sentence before it in its line (a line or a numbered item of
    nothing but "[S2]") is dropped. The caller keeps the source in the reply's sources list: only the empty sentence goes."""
    from .answer import split_outside_marks

    out: list[str] = []
    changed = False
    for line in (answer or "").split("\n"):
        if not line.strip():
            out.append(line)
            continue
        marker = _LINE_MARKER.match(line)
        prefix = marker.group(0) if marker else ""
        pieces = _join_stranded(split_outside_marks(_SENTENCE, line[len(prefix) :]))
        keep = [p.strip() for p in pieces if p.strip() and not _ONLY_CITATIONS.match(p)]
        if len(keep) == len([p for p in pieces if p.strip()]):
            out.append(line)
            continue
        changed = True
        if keep:
            out.append(prefix + " ".join(keep))
    if not changed:
        return answer
    return re.sub(r"\n{3,}", "\n\n", "\n".join(_close_bold(out))).strip()


def _close_bold(lines: list[str]) -> list[str]:
    """No line is left with a lone "**" once a sentence was taken out ("**1." whose heading went): two neighbouring lines that
    each hold an odd number of "**" are one bold span over a line break and stay as they are."""
    out = list(lines)
    i = 0
    while i < len(out):
        if out[i].count("**") % 2:
            nxt = next((j for j in range(i + 1, len(out)) if out[j].strip()), None)
            if nxt is not None and out[nxt].count("**") % 2:
                i = nxt + 1
                continue
            at = out[i].find("**")
            out[i] = (out[i][:at] + out[i][at + 2 :]).rstrip()
        i += 1
    return out


def states_cost(answer: str) -> bool:
    """The reply states a cost or schedule position (any sentence, sourced or not), or holds COMPANY's usual sentence."""
    from .technical_query_position import POSITION_LINE, raises_cost

    text = answer or ""
    if POSITION_LINE in text:
        return True
    return any(raises_cost(b) and _COST_POSITION.search(b) for b in (_QUOTED.sub(" ", p) for p in _SENTENCE.split(text)))


# ------------------------------------------------------------------ an answer that hands the request back (goal 17, live read 16 Dec 2026)

#: A sentence that asks the contractor (vendor, supplier, ...) to do what the query asks: provide, confirm, submit, clarify ... ("may"
#: is no ask: "You may submit the curve later" grants something, a COMPANY position). Words
#: joined by single runs of spaces only, and judged on a capped sentence (REVIEW.md: no overlapping runs on document text).
_ASK_BACK = re.compile(
    r"\b(?:contractor|vendor|supplier|manufacturer|bidder|subcontractor|you)(?:'s)?\s+(?:is\s+|are\s+)?"
    r"(?:shall|should|must|to|requested\s+to|asked\s+to|required\s+to|needs?\s+to|kindly|please)\s+"
    r"(?:kindly\s+|please\s+|also\s+)?(?:provide|confirm|submit|clarify|advise|specify|state|propose|send|furnish|indicate|"
    r"demonstrate|justify|share|resubmit|re-submit|forward|explain)\b"
    r"|^(?:kindly|please)\s+(?:provide|confirm|submit|clarify|advise|specify|state|send|furnish|indicate|share|resubmit|explain)\b",
    re.IGNORECASE,
)
#: A sentence that OPENS with a verdict is COMPANY's position, whatever it asks after it.
_VERDICT = re.compile(
    r"(?:not\s+|partly\s+|partially\s+)?(?:accepted|acceptable|rejected|approved|agreed|confirmed|noted)\b"
    r"|(?:no\s+objection|not\s+agreed|disagreed|refused)\b",
    re.IGNORECASE,
)
_NOT_FOUND_SENTENCE = re.compile(r"\bnot\s+found\s+in\s+the\s+documents\b|\bno\s+source\b", re.IGNORECASE)
_MARKUP = re.compile(r"\[S\d{1,4}[^\]\n]{0,80}\]|[*_#`]")
_ASK_SENTENCE_MAX = 600
#: At most this many handed-back answers are written into the mark; the rest are counted.
TURNED_BACK_SHOWN = 2
TURNED_BACK_MARK = (
    "Word check, to be checked: this answer may only ask the contractor to provide or confirm something; add COMPANY's position or "
    "next step if missing: "
)


def _answer_parts(answer: str) -> list[str]:
    """The reply's answers: one per numbered request when it has two or more, else the whole reply as one."""
    lines = (answer or "").replace("\r", "").split("\n")
    starts = [n for n, line in enumerate(lines) if _ITEM_START.match(line)]
    if len(starts) < 2:
        return ["\n".join(lines)]
    bounds = [*starts, len(lines)]
    head = "\n".join(lines[: starts[0]])
    return ([head] if head.strip() else []) + ["\n".join(lines[a:b]) for a, b in pairwise(bounds)]


def turned_back(answer: str) -> list[str]:
    """The answers of the reply that MAY only hand the request back to the contractor, by a word check: every sentence of it that says
    something asks the contractor to provide, confirm, submit ... (or says nothing was found), and at least one does. Their opening
    words, for the mark. A guess, labelled as one, for the engineer; never a rewrite: code never writes COMPANY's position."""
    out: list[str] = []
    for part in _answer_parts(answer):
        asks = says = 0
        for raw in _SENTENCE.split(_QUOTED.sub(" ", part)):
            sentence = " ".join(_MARKUP.sub(" ", raw).split())
            sentence = _LINE_MARKER.sub("", sentence).strip(" :-")
            if _VERDICT.match(sentence):  # "Not accepted.", "Rejected:", "Accepted, provided that ...": a COMPANY position
                break
            if len(sentence.split()) < 3:  # a heading, a number, a lone label: says nothing
                continue
            says += 1
            if _NOT_FOUND_SENTENCE.search(sentence[:_ASK_SENTENCE_MAX]):
                continue
            if _ASK_BACK.search(sentence[:_ASK_SENTENCE_MAX]):
                asks += 1
            else:
                break
        else:
            if asks:
                words = " ".join(_MARKUP.sub(" ", part).split())
                out.append(words[:160] + ("..." if len(words) > 160 else ""))
    return out


def turned_back_mark(answer: str) -> str | None:
    """The mark for answers that hand the request back (`turned_back`), or None."""
    found = turned_back(answer)
    if not found:
        return None
    more = len(found) - TURNED_BACK_SHOWN
    return TURNED_BACK_MARK + " / ".join(found[:TURNED_BACK_SHOWN]) + (f" (and {more} more)" if more > 0 else "")
