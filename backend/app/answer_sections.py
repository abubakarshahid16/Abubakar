"""W19 P9-3: EVIDENCE LABELS PER SECTION OF A CHAT ANSWER (owner decision of 8 Dec 2026, #1584 comment 7495368291).

Before this, the claim checker (`answer.verify_claims`) removed every uncited sentence holding a digit or an abbreviation and every
sentence whose quote failed, so useful reasoning was cut and half sentences were left. Now, in chat only and behind
CHAT_EVIDENCE_LABELS_ENABLED (the way back), the AI labels each section of its answer with one of eight classes and code checks the
evidence-bound ones; nothing is deleted for being unchecked:

  * verified contract fact / verified standard requirement: code requires every checkable sentence of the section to carry a quote
    found on its page, every figure on the cited page, every clause number found in the cited source, and no AI picture reading as
    the only source. Failing any of these, the section is RELABELLED "unverified, needs confirmation" (never deleted).
  * source-supported AI interpretation: at least one quote found on its page, no failed quote, every clause number resolved.
  * general engineering knowledge, AI recommendation/opinion, owner assumption: kept with their label; a failed quote or an
    unresolved clause number in them makes the section "unverified, needs confirmation".
  * calculated by code: only code may say it; a section the AI marks so is relabelled "unverified, needs confirmation".
  * a section with no label of the AI's gets code's: "source-supported AI interpretation" when quotes were found and nothing
    failed, "unverified, needs confirmation" when anything was not checked or failed, no label when it holds nothing checkable.

What stays evidence-bound (CLAUDE.md rule 4): a quote is shown only when it is on the page; a citation [Sn] stays only beside a
sentence that passed; a failed quote, a wrong source number, a figure not on the cited page or an opposite-meaning sentence loses its
citation (and quote) so it is never shown as the document's words - its own words stay, under the "unverified" label.

The label shown is written by CODE as a line of its own (`chip`), in a form the AI is never told (U+27E6/U+27E7 brackets), so the
screen draws a label only from code. Labels and reasons are fixed strings: no document text, file name or page in them.
Unverified text never becomes a contractor-facing CRS comment or a final technical-query reply: this module runs for chat answers
only (technical-query and review paths call `verify_claims` without it).
"""

from __future__ import annotations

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
WHY_UNCITED = "a figure, code or clause with no quoted source"
WHY_CLAUSE = "a clause number was not found in the cited source"
WHY_NO_QUOTE = "no quoted source"
WHY_PICTURE = "read from a picture, not from page text"
WHY_CODE = "only code may mark a value calculated by code"

#: How the AI is told (chat prompts, the switch on). Short; one place.
PROMPT = """

EVIDENCE LABELS: start each section of the answer (the part under each heading, or the whole answer when it has one part) with a
line of its own: [Evidence: <class>]. The classes: verified contract fact; verified standard requirement; source-supported AI
interpretation; general engineering knowledge; AI recommendation/opinion; owner assumption; unverified, needs confirmation.
A "verified" section quotes every statement as [Sn "exact words"], with every figure and clause number as the cited page prints it.
Your own reasoning, engineering knowledge and advice are wanted: give them in their own section with their label instead of leaving
them out. Never invent a quote, a clause number or a reference: code checks them and relabels a section that does not pass. Never
label anything "calculated by code": only code does that."""

#: A label line the AI writes: "[Evidence: general engineering knowledge]" (bold or bulleted too). Also the code's own form, so a copy
#: of a code label is re-checked, never trusted. Bounded: the line is looked at only up to `_LINE_CAP` characters.
_LABEL_LINE = re.compile(
    r"^[ \t]*+(?:[-*>#][ \t]*+)*+(?:\*\*|__)?+[\[⟦][ \t]*+evidence[ \t]*+:[ \t]*+([^\]⟧\n]{1,160}+)[\]⟧]"
    r"(?:\*\*|__)?+[ \t]*+$",
    re.IGNORECASE,
)
_LINE_CAP = 300
_WORDS = re.compile(r"[a-z]+")

_ALIASES = {
    "verified contract fact": CONTRACT,
    "contract fact": CONTRACT,
    "verified contract": CONTRACT,
    "verified standard requirement": STANDARD,
    "standard requirement": STANDARD,
    "verified standard": STANDARD,
    "source supported ai interpretation": INTERPRETATION,
    "source supported interpretation": INTERPRETATION,
    "ai interpretation": INTERPRETATION,
    "interpretation": INTERPRETATION,
    "general engineering knowledge": GENERAL,
    "general knowledge": GENERAL,
    "engineering knowledge": GENERAL,
    "ai recommendation opinion": OPINION,
    "ai recommendation or opinion": OPINION,
    "ai recommendation": OPINION,
    "ai opinion": OPINION,
    "recommendation": OPINION,
    "opinion": OPINION,
    "recommendation opinion": OPINION,
    "calculated by code": CALCULATED,
    "owner assumption": ASSUMPTION,
    "assumption": ASSUMPTION,
    "unverified needs confirmation": UNVERIFIED,
    "unverified": UNVERIFIED,
    "needs confirmation": UNVERIFIED,
}

#: A clause-like reference with its number: "Clause 7.4", "Section 5.2.1", "Art. 9", "para 304.1.2", "§ 12". Possessive runs,
#: looked at only up to `SEGMENT_CAP` characters of a sentence.
_CLAUSE_REF = re.compile(
    r"(?:\b(?:sub-?clauses?|clauses?|cl\.|sections?|sec\.|articles?|art\.|sub-?articles?|paragraphs?|paras?\.?)|§)"
    r"[ \t]*+(\d{1,4}+(?:\.\d{1,4}+){0,6}+)(?![\d.]\d)",
    re.IGNORECASE,
)
SEGMENT_CAP = 2000
SOURCE_CAP = 200_000


def enabled() -> bool:
    """The way-back switch CHAT_EVIDENCE_LABELS_ENABLED (default on). Off: every chat answer is checked exactly as before."""
    from .config import settings

    return bool(getattr(settings, "chat_evidence_labels_enabled", True))


def prompt() -> str:
    """The label instruction for a chat prompt: the switch on, `PROMPT`; off, nothing (the prompt exactly as before)."""
    return PROMPT if enabled() else ""


def canonical(words: str) -> str | None:
    """One of the eight classes for what the AI wrote, or None (not a class)."""
    head = (words or "").split(";", 1)[0]
    key = " ".join(_WORDS.findall(head.lower()))
    return _ALIASES.get(key)


def label_line(line: str) -> tuple[bool, str | None]:
    """(is this line a label line, the class it names or None). A label line is consumed by code whatever it names."""
    if len(line) > _LINE_CAP or "vidence" not in line:
        return False, None
    m = _LABEL_LINE.match(line)
    if not m:
        return False, None
    return True, canonical(m.group(1))


def clause_numbers(text: str) -> list[str]:
    """The clause-like numbers a sentence names ("Clause 7.4" -> "7.4")."""
    return [m.group(1) for m in _CLAUSE_REF.finditer((text or "")[:SEGMENT_CAP])]


def resolves(number: str, passages: list[dict]) -> bool:
    """The clause number is printed in one of the passages (its text, or its locator / section / clause field), as a whole number:
    "5.2" is found in "5.2" or "5.2.1", never in "15.2" or "5.20"."""
    pattern = re.compile(r"(?<![\d.])" + re.escape(number) + r"(?!\d)")
    for p in passages:
        for value in (
            p.get("text"),
            p.get("locator"),
            p.get("section"),
            p.get("clause"),
        ):
            if isinstance(value, str) and value and pattern.search(value[:SOURCE_CAP]):
                return True
    return False


@dataclass
class Section:
    """What the checker saw in one section of the answer."""

    claimed: str | None = None
    explicit: bool = False  # it began with a label line of the AI's
    verified: int = 0  # sentences whose quotes (and figures) passed, from page text
    picture: int = (
        0  # passed, but every source is an AI picture reading or an image-only page
    )
    failed: int = 0  # cited, and a quote, source number, figure or meaning failed: kept without its citation
    unchecked: int = 0  # uncited sentence with a figure, code or abbreviation: kept
    unresolved: int = 0  # a clause number not found in the cited source
    uncited_clauses: list[str] = field(
        default_factory=list
    )  # clause numbers of uncited sentences, resolved at the end
    cited: list[dict] = field(
        default_factory=list
    )  # the passages its passing sentences cite
    content: bool = False  # anything of it is shown

    def label(self) -> tuple[str | None, str | None]:
        """(the label shown, why code changed it or None)."""
        for number in self.uncited_clauses:
            if not resolves(number, self.cited):
                self.unresolved += 1
        self.uncited_clauses = []
        if not self.content:
            return None, None
        problems = []
        if self.failed:
            problems.append(WHY_QUOTE)
        if self.unresolved:
            problems.append(WHY_CLAUSE)
        claimed = self.claimed
        if claimed in (CONTRACT, STANDARD):
            if self.unchecked:
                problems.append(WHY_UNCITED)
            if not problems and not self.verified:
                problems.append(WHY_PICTURE if self.picture else WHY_NO_QUOTE)
            return (
                (claimed, None)
                if not problems
                else (UNVERIFIED, _why(claimed, problems))
            )
        if claimed == INTERPRETATION:
            if not problems and not (self.verified or self.picture):
                problems.append(WHY_NO_QUOTE)
            return (
                (claimed, None)
                if not problems
                else (UNVERIFIED, _why(claimed, problems))
            )
        if claimed == CALCULATED:
            return UNVERIFIED, _why(claimed, [WHY_CODE, *problems])
        if claimed in (GENERAL, OPINION, ASSUMPTION):
            return (
                (claimed, None)
                if not problems
                else (UNVERIFIED, _why(claimed, problems))
            )
        if claimed == UNVERIFIED:
            return UNVERIFIED, None
        # no label of the AI's (or one that names no class): code's own
        if problems or self.unchecked:
            return UNVERIFIED, "; ".join(problems or [WHY_UNCITED])
        if self.verified or self.picture:
            return INTERPRETATION, None
        return None, None


def plain(text: str) -> str:
    """An answer that cites nothing (a general answer of Claude-first chat): each label line of the AI's becomes code's label, with
    no evidence behind it (a "verified" or "interpretation" label becomes "unverified, needs confirmation", "calculated by code"
    too); other lines unchanged."""
    out = []
    for line in (text or "").split("\n"):
        is_label, named = label_line(line)
        if not is_label:
            out.append(line)
            continue
        label, why = Section(claimed=named, explicit=True, content=True).label()
        if label:
            out.append(chip(label, why))
    return "\n".join(out)


def _why(claimed: str, problems: list[str]) -> str:
    return f"the AI labelled it {claimed}; " + "; ".join(problems)


def chip(label: str, why: str | None) -> str:
    """The label line code writes into the answer; the screen draws it as a label (`Markdown.tsx`, EVIDENCE_LINE)."""
    return f"⟦evidence: {label}; {why}⟧" if why else f"⟦evidence: {label}⟧"


def summary(
    sections: list[Section], labels: list[tuple[str | None, str | None]]
) -> dict:
    """What is stored with the answer's verification: per section its label, what the AI claimed and why code changed it (fixed
    words and counts only)."""
    rows = [
        {"label": lab, "claimed": s.claimed if s.explicit else None, "why": why}
        for s, (lab, why) in zip(sections, labels, strict=True)
        if lab
    ]
    return {
        "sections": rows,
        "relabelled": sum(
            1 for r in rows if r["claimed"] and r["claimed"] != r["label"]
        ),
        "unconfirmed": sum(s.failed for s in sections),
        "not_checked": sum(s.unchecked for s in sections),
    }
