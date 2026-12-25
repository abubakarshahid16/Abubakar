"""W19 P9-3: EVIDENCE LABELS PER SECTION OF A CHAT ANSWER (owner decision of 8 Dec 2026, #1584 comment 7495368291).

Before this, the claim checker (`answer.verify_claims`) removed every uncited sentence holding a digit or an abbreviation and every
sentence whose quote failed, so useful reasoning was cut and half sentences were left. Now, in chat only and behind
CHAT_EVIDENCE_LABELS_ENABLED (the way back), the AI labels each section of its answer with one of eight classes, code checks them and
nothing is deleted for being unchecked:

  * verified contract fact / verified standard requirement: every checkable sentence of the section carries a quote found on its
    page, every figure is on the cited page, every clause number is found in the cited source in a clause context, and the source is
    not only an AI picture reading. Failing any of these, the section is RELABELLED "unverified, needs confirmation" (never deleted).
  * source-supported AI interpretation: at least one quote found on its page, nothing failed, nothing evidence-bound left uncited.
  * general engineering knowledge, AI recommendation/opinion, owner assumption: kept with their label only while they hold nothing
    evidence-bound. An uncited figure, code, clause number, obligation ("shall", "the contract requires") or words in quotation marks
    make the section "unverified, needs confirmation" (owner's decision: those kinds stay evidence-bound), and uncited quotation
    marks are taken off the words, so they never read as the document's.
  * calculated by code: only code may say it; a section the AI marks so is relabelled "unverified, needs confirmation".
  * a section with no label of the AI's gets code's own: "source-supported AI interpretation" when quotes were found and nothing
    failed or was left unchecked, "unverified, needs confirmation" otherwise, no label when it holds nothing checkable.
  * A heading starts a new section; a label line belongs to the section it is in; a label line in a table or a code fence starts
    nothing.

THE LABEL IS NEVER IN THE TEXT. Code takes every label line the AI wrote out of the answer and stores the labels OUT OF BAND, in the
answer's `verification["evidence_labels"]["sections"]`: per section its class, why code changed it, the line of the answer it is
drawn above and a SHA-256 of that line. The screen draws a label only from that record (REVIEW.md, 7 Dec, #2194: a "checked by code"
mark comes from server metadata, never from text the AI wrote); any label-like line in an answer (the AI's, a web page's, the local
model's) is shown as the characters it is. Labels and reasons are fixed strings: no document text, file name or page in them.

What stays evidence-bound (CLAUDE.md rule 4): a quote is shown only when it is on the page; a citation [Sn] stays only beside a
sentence that passed; a failed quote, a wrong source number, a figure not on the cited page or an opposite-meaning sentence loses its
citation (and quote) so it is never shown as the document's words - its own words stay, tidied, under the "unverified" label, and a
clause number in it is marked "(clause not checked)"; a clause number a passing sentence names that the cited source does not hold is
marked "(clause not found in the source)" in place. Unverified text never becomes a contractor-facing CRS comment or a final
technical-query reply: this module runs for chat answers only (technical-query and review paths call `verify_claims` without it).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

CONTRACT = "verified contract fact"
STANDARD = "verified standard requirement"
INTERPRETATION = "source-supported AI interpretation"
GENERAL = "general engineering knowledge"
OPINION = "AI recommendation/opinion"
CALCULATED = "calculated by code"
ASSUMPTION = "owner assumption"
UNVERIFIED = "unverified, needs confirmation"
#: The eight classes, in the order the screen and the prompt name them.
CLASSES = (
    CONTRACT,
    STANDARD,
    INTERPRETATION,
    GENERAL,
    OPINION,
    CALCULATED,
    ASSUMPTION,
    UNVERIFIED,
)

#: Why code relabelled a section (fixed words, never document text).
WHY_QUOTE = "a quote was not found on the cited page"
WHY_UNCITED = "a figure, code, clause or obligation with no quoted source"
WHY_UNQUOTED = "words in quotation marks with no checked source"
WHY_CLAUSE = "a clause number was not found in the cited source"
WHY_NO_QUOTE = "no quoted source"
WHY_PICTURE = "read from a picture, not from page text"
WHY_CODE = "only code may mark a value calculated by code"
WHYS = (
    WHY_QUOTE,
    WHY_UNCITED,
    WHY_UNQUOTED,
    WHY_CLAUSE,
    WHY_NO_QUOTE,
    WHY_PICTURE,
    WHY_CODE,
)

#: Written in place beside a clause number (fixed words).
CLAUSE_NOT_FOUND = "(clause not found in the source)"
CLAUSE_NOT_CHECKED = "(clause not checked)"
#: Written in place after the words of a quote that was not found in its source, kept because the sentence needs them (fixed words).
QUOTE_NOT_FOUND = "(quote not found in the source \u2014 to be checked)"

#: How the AI is told (chat prompts, the switch on). Short; one place.
PROMPT = """

EVIDENCE LABELS: start each section of the answer (the part under each heading, or the whole answer when it has one part) with a
line of its own: [Evidence: <class>]. The classes: verified contract fact; verified standard requirement; source-supported AI
interpretation; general engineering knowledge; AI recommendation/opinion; owner assumption; unverified, needs confirmation.
A "verified" section quotes every statement as [Sn "exact words"], with every figure and clause number as the cited page prints it.
Your own reasoning, engineering knowledge and advice are wanted: give them in their own section with their label instead of leaving
them out. Never invent a quote, a clause number or a reference: code checks them and relabels a section that does not pass. Never
label anything "calculated by code": only code does that."""

#: How a chat answer is written (owner, 25 Dec 2026: "not easy to read", "too slow"; a contract question came back as 2,500 words, the same
#: list twice, with the direct answer last). Told to every route of chat that writes from the documents.
WRITE = """

HOW TO WRITE: a busy manager reads this in ten seconds.
- The FIRST line answers the question directly in one short bold sentence with the figure, the date or yes / no in it, and its citation. Put
  there only what a source you quote says; a point you could not confirm is never the first line.
- Then at most three short points (one line each) with what changes the decision: the exception, the condition, what to check. Then stop.
- Longer only when the question asks for a list, a comparison, a summary or details. Then give the list ONCE: never a list and a table of the same.
- Plain words. No introduction, no "let me check", no account of how you searched, no closing summary, no repeated point.
- A real doubt is one short sentence beside the point it concerns.
- A source is written only as [S3 "exact words"]: never its title or name inside the brackets."""

#: Where to look, and when "not found" may be said (live, 25 Dec 2026: "delay penalties" was refused although the contract answers it).
SEARCH_RULE = """

BEFORE YOU SAY SOMETHING IS NOT THERE: people ask in everyday words and documents use their own. Think which words a contract or a standard uses
for the thing asked, and search those too (a penalty for delay stands as liquidated damages or a reduction in contract price; a cap as a limit or
aggregate liability; a guarantee as warranty or defects liability; who wins in a conflict as order of precedence). A question about money, time,
duties or risk is settled by the contract's own agreement and schedules: look there first and read the whole article. Then look for the same
subject in the other schedules (an option, a price, an exception) and in the project's own specification, which goes before a general standard;
read the meaning the contract gives to a capitalised term the answer rests on. Ask for all the searches and pages you need in one step. A source
marked "older revision" is not in force: open the same article in the newer copy and answer from that; when you cannot, say so in one sentence. Only after at least three searches with different words may you say it was not found, and then say which words you tried. Never tell the
person to upload a document.
BEFORE YOU SAY SOMETHING WAITS, IS NEW OR HAS NO ANSWER: read that letter or form whole, every page, and look for the other papers with the same
number and the later ones on the same subject; the answer often stands on its other page or in the next letter. Give the date of what you report;
when that date has passed, say so. Stop searching as soon as the deciding text is read whole."""


def writing() -> str:
    return SEARCH_RULE + WRITE


_NEWLINES = re.compile("\r\n|[\r\u2028\u2029\u0085]")
_SPACES = re.compile("[\t\v\f\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000\ufeff\u200b-\u200d\u2060]")
#: A label line: "[Evidence: general engineering knowledge]" (bold or bulleted too), and the bracket form of an older build. It is
#: taken out of the text whatever it names. Looked at only up to `_LINE_CAP` characters (a longer line is ordinary text, and the
#: screen never draws a label from text anyway).
_LABEL_LINE = re.compile(
    r"^ *+(?:[-*>#] *+)*+(?:\*\*|__)?+[\[⟦] *+evidence *+: *+([^\]⟧\n]{1,160}+)[\]⟧](?:\*\*|__)?+ *+$",
    re.IGNORECASE,
)
_LINE_CAP = 600
_WORDS = re.compile(r"[a-z]+")
FENCE = re.compile(r"^ *+```")

_ALIASES = {
    "verified contract fact": CONTRACT, "contract fact": CONTRACT, "verified contract": CONTRACT,
    "verified standard requirement": STANDARD, "standard requirement": STANDARD, "verified standard": STANDARD,
    "source supported ai interpretation": INTERPRETATION, "source supported interpretation": INTERPRETATION,
    "ai interpretation": INTERPRETATION, "interpretation": INTERPRETATION,
    "general engineering knowledge": GENERAL, "general knowledge": GENERAL, "engineering knowledge": GENERAL,
    "ai recommendation opinion": OPINION, "ai recommendation or opinion": OPINION, "ai recommendation": OPINION,
    "ai opinion": OPINION, "recommendation": OPINION, "opinion": OPINION, "recommendation opinion": OPINION,
    "calculated by code": CALCULATED,
    "owner assumption": ASSUMPTION, "assumption": ASSUMPTION,
    "unverified needs confirmation": UNVERIFIED, "unverified": UNVERIFIED, "needs confirmation": UNVERIFIED,
}  # fmt: skip

_CLAUSE_WORD = r"(?:sub-?clauses?|clauses?|cl\.|sections?|sec\.|articles?|art\.|sub-?articles?|paragraphs?|paras?\.?)"
#: A clause-like reference with its number: "Clause 7.4", "Section 5.2.1", "Art. 9", "para 304.1.2", "§ 12". Possessive runs,
#: looked at only up to `SEGMENT_CAP` characters of a sentence.
_CLAUSE_REF = re.compile(
    r"(?:\b" + _CLAUSE_WORD + r"|§)[ \t]*+(\d{1,4}+(?:\.\d{1,4}+){0,6}+)(?![\d.]\d)",
    re.IGNORECASE,
)
#: An obligation stated as the document's: "shall", "is required to", "the contract requires".
_OBLIGATION = re.compile(
    r"\b(?:shall|is required to|are required to|obliged to|obligat\w{0,10}+)\b"
    r"|\b(?:contract|standard|specification|schedule|datasheet|clause|agreement)s?+ (?:requires?|says|states|specifies|mandates|obliges)\b",
    re.IGNORECASE,
)
#: Words in quotation marks (two words or more) in a sentence that cites nothing.
_QUOTED_WORDS = re.compile(r'"([^"\n]{3,400}+)"|“([^”\n]{3,400}+)”')
SEGMENT_CAP = 2000
SOURCE_CAP = 200_000

#: What a failed citation leaves behind, tidied: a lead-in that pointed at it, empty brackets, double spaces, an emptied bold.
_GONE = "\x00"
_ORPHAN_LEAD_IN = re.compile(
    r"(?:,[ \t]*+)?\b(?:as (?:stated|given|shown|set out|required|specified|defined) (?:in|by)|according to|in accordance with"
    r"|as per|refer to|per|see|cf\.?|from)[ \t]*+" + _GONE,
    re.IGNORECASE,
)
_EMPTY_BRACKETS = re.compile(r"\([ \t,;:.]*+\)|\[[ \t,;:.]*+\]")
_EMPTY_BOLD = re.compile(r"\*\*[ \t]*+\*\*")
_BOLD_TAIL = re.compile(r"(?<=\S)[ \t]++\*\*(?=[ \t]|[.,;:!?)|]|$)")
_DOUBLE_SPACE = re.compile(r"(?<=\S)[ \t]{2,}+")
_SPACE_PUNCT = re.compile(r"(?<![ \t])[ \t]++([.,;:!?)])")


def enabled() -> bool:
    """The way-back switch CHAT_EVIDENCE_LABELS_ENABLED (default on). Off: every chat answer is checked exactly as before."""
    from .config import settings

    return bool(getattr(settings, "chat_evidence_labels_enabled", True))


def prompt() -> str:
    """The label instruction for a chat prompt: the switch on, `PROMPT`; off, nothing (the prompt exactly as before)."""
    return PROMPT if enabled() else ""


def normalise(line: str) -> str:
    """A line as the screen reads it (`visualSpec.normaliseText` and trimmed): what the anchor hash is taken of."""
    return _SPACES.sub(" ", _NEWLINES.sub("\n", line or "")).strip()


def line_hash(line: str) -> str:
    return hashlib.sha256(normalise(line).encode("utf-8")).hexdigest()


def canonical(words: str) -> str | None:
    """One of the eight classes for what the AI wrote, or None (not a class)."""
    head = (words or "").split(";", 1)[0]
    key = " ".join(_WORDS.findall(head.lower()))
    return _ALIASES.get(key)


def label_line(line: str) -> tuple[bool, str | None]:
    """(is this line a label line, the class it names or None). A label line is taken out of the text whatever it names."""
    if len(line) > _LINE_CAP or "vidence" not in line.lower():
        return False, None
    m = _LABEL_LINE.match(normalise(line))
    if not m:
        return False, None
    return True, canonical(m.group(1))


def strip_labels(text: str) -> str:
    """Every label line taken out (an answer that cites nothing: no label is drawn for it, none is left as text)."""
    return "\n".join(
        line for line in (text or "").split("\n") if not label_line(line)[0]
    )


def clause_numbers(text: str) -> list[str]:
    """The clause-like numbers a sentence names ("Clause 7.4" -> "7.4")."""
    return [m.group(1) for m in _CLAUSE_REF.finditer((text or "")[:SEGMENT_CAP])]


def resolves(number: str, passages: list[dict]) -> bool:
    """The clause number is in a cited passage IN A CLAUSE CONTEXT: after a clause word ("Clause 30", "Section 5.2"), at the start
    of a line as a heading ("5.2 Design", "30. Payment", "30) ..."), or in the passage's locator / section / clause field. A bare
    "30" in "within 30 days" does not resolve "Clause 30". "5.2" is also found as "5.2.1", never as "15.2" or "5.20"."""
    n = re.escape(number)
    in_text = re.compile(
        r"(?:\b" + _CLAUSE_WORD + r"|§)[ \t]*+" + n + r"(?!\d)"
        r"|^[ \t]*+" + n + r"(?:\.\d{1,4}+)*+(?:[.)][ \t]|[ \t]++[A-Z])",
        re.IGNORECASE | re.MULTILINE,
    )
    in_field = re.compile(r"(?<![\d.])" + n + r"(?!\d)")
    for p in passages:
        text = p.get("text")
        if isinstance(text, str) and in_text.search(text[:SOURCE_CAP]):
            return True
        for value in (p.get("locator"), p.get("section"), p.get("clause")):
            if isinstance(value, str) and value and in_field.search(value[:500]):
                return True
    return False


def mark_clauses(text: str, numbers: set[str], words: str) -> str:
    """Each clause reference whose number is in `numbers` gets `words` beside it, in place."""
    if not numbers:
        return text

    def mark(m: re.Match) -> str:
        return f"{m.group(0)} {words}" if m.group(1) in numbers else m.group(0)

    return _CLAUSE_REF.sub(mark, text[:SEGMENT_CAP]) + text[SEGMENT_CAP:]


def obligation_or_quote(bare: str) -> tuple[bool, bool]:
    """(states an obligation as the document's, holds words in quotation marks) - for a sentence that cites nothing."""
    head = (bare or "")[:SEGMENT_CAP]
    return bool(_OBLIGATION.search(head)), bool(_QUOTED_WORDS.search(head))


def unquote(segment: str) -> str:
    """Quotation marks taken off words a sentence quotes with no checked source (the words stay)."""
    return (
        _QUOTED_WORDS.sub(lambda m: m.group(1) or m.group(2), segment[:SEGMENT_CAP])
        + segment[SEGMENT_CAP:]
    )


#: A citation whose quote is PART OF THE SENTENCE ("It names [S1 "pump A"], [S2 "pump B"] and [S3 "pump C"]."): what stands just
#: before it is the segment's start, a separator, an opening bracket or one of these words. Removing such a quote left "It names,,
#: and." (found on live, 15 Dec 2026: 5 of 20 answers); its words are kept instead, unquoted, labelled when not found.
_GRAMMAR_WORDS = frozenset(
    "and or nor of the a an to by with from between versus vs as is are was were be been being named names name include includes "
    "including called lists list listing reads read says say states state shows show gives give such both either neither namely "
    "into for on at than".split()
)
_GRAMMAR_MARKS = ",;:(\u2013\u2014"
#: A lead-in that points at a citation as its source ("as stated in", "see", "per"): the citation is the sentence's evidence, not
#: part of what it says, and goes with its lead-in as before.
_LEAD_IN_TAIL = re.compile(
    r"\b(?:as (?:stated|given|shown|set out|required|specified|defined) (?:in|by)|according to|in accordance with|as per|refer to"
    r"|per|see|cf\.?)[ \t]*+$",
    re.IGNORECASE,
)
_LIST_START = re.compile(r"^[ \t>*#\-\u2022\d.)]*+$")
_LAST_WORD = re.compile(r"([A-Za-z]++)\W*+$")
#: After a removal: a conjunction left before the end ("names and."), separators doubled (",,"), a separator before the end, a
#: separator at the start. Possessive runs with a look-behind, so a long run of spaces or commas is read once (REVIEW.md, 8 Dec).
_DANGLING_CONJ = re.compile(r"(?<![ \t])[ \t]++(?:and|or|nor)[ \t]*+(?=[.!?;:)]|$)", re.IGNORECASE)
_REPEAT_SEP = re.compile(r"(?<![,;])([,;])(?:[ \t]*+[,;])++")
_SEP_BEFORE_END = re.compile(r"(?<![,;])[,;]++(?=[ \t]*+(?:[.!?)]|$))")
_SEP_AT_START = re.compile(r"^([ \t]*+(?:[-*\u2022>]|\d{1,3}[.)])?)[ \t]*+[,;][ \t]*+")


def _in_grammar(before: str) -> bool:
    """The citation that follows `before` is part of the sentence (see `_GRAMMAR_WORDS`), not evidence after a finished clause."""
    tail = before[-80:].replace(_GONE, "").rstrip(" \t*")
    if _LEAD_IN_TAIL.search(tail):
        return False
    if not tail or _LIST_START.match(tail) or tail[-1] in _GRAMMAR_MARKS:
        return True
    word = _LAST_WORD.search(tail[-30:])
    return bool(word) and tail[-1].isalpha() and word.group(1).lower() in _GRAMMAR_WORDS


#: ... and, for `needs_words` alone (the letters keep their own list above), words after which a sentence names a paper or a title.
_GOES_ON = _GRAMMAR_WORDS | frozenset("comes come came titled entitled headed then after before means mean equals follows precedes prevails".split())
_ONE_CITE = re.compile(r"\[S\d{1,3}(?!\w)[^\[\]\n]{0,1200}\]")


def needs_words(before: str, quote: str = "") -> bool:
    """The sentence goes on in the quote itself ("after the Letter of Intent comes [S1 "Schedule H"], then"): without its words a paper or a
    title is gone from the sentence, although the rest of it reads well (live, 25 Dec 2026). A long quote the sentence has said already is
    not said twice."""
    said = " ".join(quote.lower().split())
    if len(said.split()) >= 5 and said in " ".join(before.lower().split()):
        return False
    tail = before[-4000:].rstrip(" \t*,;")
    for _ in range(40):  # "comes [S1 "Schedule H"] and [S2 "Schedule C"]": the citations before this one, one at a time
        cut = tail.removesuffix(" and").removesuffix(" or").rstrip(" \t*,;")
        at = cut.rfind("[S") if cut.endswith("]") else -1
        if at < 0 or not _ONE_CITE.fullmatch(cut, at):
            break
        tail = cut[:at].rstrip(" \t*,;")
    word = _LAST_WORD.search(tail[-30:])
    return bool(word) and tail[-1].isalpha() and word.group(1).lower() in _GOES_ON and not _LEAD_IN_TAIL.search(tail[-80:])


def without_citations(segment: str, citation: re.Pattern, found=None) -> str:
    """A failed sentence without its citations and quotes, tidied: a lead-in that pointed at a citation ("as stated in", "see",
    "per") goes with it, then empty brackets, an emptied bold, double spaces and a space before punctuation; a clause number left
    in it is marked `CLAUSE_NOT_CHECKED`. A quote that is part of the sentence keeps its words, without quotation marks so they
    never read as the document's, followed by `QUOTE_NOT_FOUND` unless `found(match)` says the quote stands on its source; then
    separators and a conjunction left dangling are cleaned. Code never rewrites the AI's words: it only takes out or labels."""

    def drop(m: re.Match) -> str:
        quote = " ".join((m.group(2) or "").split()) if m.lastindex and m.lastindex >= 2 else ""
        if not quote or not _in_grammar(segment[: m.start()]):
            return _GONE
        return quote if found is not None and found(m) else f"{quote} {QUOTE_NOT_FOUND}"

    text = citation.sub(drop, segment)
    text = _ORPHAN_LEAD_IN.sub(_GONE, text)
    text = text.replace(_GONE, "")
    text = _EMPTY_BRACKETS.sub("", text)
    text = _EMPTY_BOLD.sub("", text)
    text = _BOLD_TAIL.sub("**", text)
    text = _DOUBLE_SPACE.sub(" ", text)
    text = _SPACE_PUNCT.sub(r"\1", text).rstrip()
    text = _DANGLING_CONJ.sub("", text)
    text = _REPEAT_SEP.sub(r"\1", text)
    text = _SEP_BEFORE_END.sub("", text)
    text = _SEP_AT_START.sub(lambda m: m.group(1) + (" " if m.group(1).strip() else ""), text)
    text = _SPACE_PUNCT.sub(r"\1", _DOUBLE_SPACE.sub(" ", text)).rstrip()
    return mark_clauses(text, set(clause_numbers(text)), CLAUSE_NOT_CHECKED)


@dataclass
class Section:
    """What the checker saw in one section of the answer."""

    claimed: str | None = None
    explicit: bool = False  # a label line of the AI's is in it
    heading: bool = False  # a heading opened it
    seen: bool = (
        False  # a line of content (not a heading, a label or a blank) was read in it
    )
    verified: int = 0  # sentences whose quotes (and figures) passed, from page text
    picture: int = (
        0  # passed, but every source is an AI picture reading or an image-only page
    )
    failed: int = 0  # cited, and a quote, source number, figure or meaning failed: kept without its citation
    unchecked: int = 0  # uncited sentence with a figure, code, abbreviation, clause or obligation: kept
    unquoted: int = (
        0  # uncited sentence with words in quotation marks: kept without the marks
    )
    unresolved: int = 0  # a clause number not found in the cited source
    content: bool = False  # anything of it is shown
    cited: list[dict] = field(default_factory=list)
    #: set on a line of the section above it (`by_line`): which section it is part of
    part_of: int | None = None
    #: a sentence or a table's row without any source stands in it
    bare: bool = False

    def troubled(self) -> bool:
        return bool(self.failed or self.unresolved or self.unchecked or self.unquoted)

    def standing(self) -> tuple[bool, bool]:
        """(something is wrong with it, something of it is proved): only lines alike in both are one part, so a line that proves nothing never
        stands under its neighbour's "verified"."""
        return self.troubled(), bool(self.verified or self.picture)

    def take(self, other: Section) -> None:
        """`other`'s content joins this one."""
        for f in ("verified", "picture", "failed", "unchecked", "unquoted", "unresolved"):
            setattr(self, f, getattr(self, f) + getattr(other, f))
        self.seen, self.content = self.seen or other.seen, self.content or other.content
        self.cited.extend(other.cited)
        self.bare = self.bare or other.bare

    def label(self) -> tuple[str | None, str | None]:
        """(the label shown, why code changed it or None)."""
        if not self.content:
            return None, None
        problems = []
        if self.failed:
            problems.append(WHY_QUOTE)
        if self.unresolved:
            problems.append(WHY_CLAUSE)
        if self.unchecked:
            problems.append(WHY_UNCITED)
        if self.unquoted:
            problems.append(WHY_UNQUOTED)
        claimed = self.claimed
        if claimed == UNVERIFIED:
            return UNVERIFIED, None
        if claimed == CALCULATED:
            return UNVERIFIED, _why(claimed, [WHY_CODE, *problems])
        if claimed in (CONTRACT, STANDARD) and not problems and not self.verified:
            problems.append(WHY_PICTURE if self.picture else WHY_NO_QUOTE)
        if (
            claimed == INTERPRETATION
            and not problems
            and not (self.verified or self.picture)
        ):
            problems.append(WHY_NO_QUOTE)
        if claimed in (
            CONTRACT,
            STANDARD,
            INTERPRETATION,
            GENERAL,
            OPINION,
            ASSUMPTION,
        ):
            return (
                (claimed, None)
                if not problems
                else (UNVERIFIED, _why(claimed, problems))
            )
        # no label of the AI's (or one that names no class): code's own
        if problems:
            return UNVERIFIED, "; ".join(problems)
        if self.verified or self.picture:
            return INTERPRETATION, None
        return None, None


#: The line under a table's heading row, with or without outer bars.
TABLE_RULE = re.compile(r"^\s{0,3}(?:\|\s{0,3})?:?-{1,40}:?\s{0,3}(?:\|\s{0,3}(?::?-{1,40}:?\s{0,3})?){1,40}$")

#: Words that say nothing of their own: "Yes.", "**No.**", a lead-in that ends in a colon. What they mean stands in the sentence beside them.
_SAYS_NOTHING = re.compile(r"^\W*(?:(?:yes|no|partly|not? yet)\W*|[^\n]{0,200}:\W*|\W*)$", re.IGNORECASE)


def states_something(segment: str) -> bool:
    """A sentence or a row that says something of its own, so without a source it is not proved by its neighbours."""
    return not _SAYS_NOTHING.match(segment.strip()[:400]) and re.search(r"[^\W\d_]{2}", segment) is not None


def table_rows(lines: list[str]) -> set[int]:
    """The lines of the real tables of the answer: a row of headings, the rule under it, the rows after it. A sentence that only holds a "|" is no table."""
    out: set[int] = set()
    for n in range(1, len(lines)):
        if n in out or "|" not in lines[n - 1] or len(lines[n]) > 2000 or not TABLE_RULE.match(lines[n]):
            continue
        out |= {n - 1, n}
        k = n + 1
        while k < len(lines) and "|" in lines[k]:
            out.add(k)
            k += 1
    return out


def by_line(sections: list[Section], lines: list[int]) -> tuple[list[Section], list[int]]:
    """The sections as they are labelled, and which one each line is in. The checker read every line apart (`part_of`). A section with nothing
    wrong is one, as ever. When one line of it states a figure with no quote, or its quote was not found, THAT line is a section of its own,
    "unverified", and the lines before and after it keep what they proved: nearly every part read "unverified" although 13 of 13 points were
    found on their pages (live, 25 Dec 2026), so the word had lost its meaning. A line is never shown as better than it checked out."""
    home = [n if s.part_of is None else s.part_of for n, s in enumerate(sections)]
    troubled = {h for h, s in zip(home, sections, strict=True) if s.troubled()}
    out: list[Section] = []
    place: list[int] = []
    for h, s in zip(home, sections, strict=True):
        if s.bare and h in troubled and (s.verified or s.picture):  # words without a source are not proved by the sentence or the row beside them
            s.unchecked += 1
    for n, s in enumerate(sections):
        joins = n > 0 and home[n] == home[n - 1] and (home[n] not in troubled or s.standing() == sections[n - 1].standing())
        if joins:
            out[-1].take(s)
        else:
            out.append(s)
        place.append(len(out) - 1)
    return out, [place[n] for n in lines]


def _why(claimed: str, problems: list[str]) -> str:
    return f"the AI labelled it {claimed}; " + "; ".join(problems)


def summary(
    sections: list[Section],
    labels: list[tuple[str | None, str | None]],
    anchors: dict[int, tuple[int, str]],
    ends: dict[int, int] | None = None,
) -> dict:
    """What is stored with the answer's verification, the ONLY place the screen draws a label from: per labelled section its
    label, what the AI claimed, why code changed it, the line it is drawn above and that line's SHA-256, and its last line `until` (fixed words, numbers and a
    hash only)."""
    rows = []
    for at, (s, (label, why)) in enumerate(zip(sections, labels, strict=True)):
        if not label or at not in anchors:
            continue
        line, digest = anchors[at]
        rows.append(
            {
                "label": label,
                "claimed": s.claimed if s.explicit else None,
                "why": why,
                "line": line,
                "anchor": digest,
                "until": max((ends or {}).get(at, line), line),
            }
        )
    return {
        "sections": rows,
        "relabelled": sum(
            1 for r in rows if r["claimed"] and r["claimed"] != r["label"]
        ),
        "unconfirmed": sum(s.failed for s in sections),
        "not_checked": sum(s.unchecked + s.unquoted for s in sections),
    }
