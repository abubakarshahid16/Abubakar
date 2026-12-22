"""A QUERY REPLY THAT IS TOO LONG, OR WHOSE SENTENCES CARRY NO SOURCE MARK, WRITTEN ONCE MORE (scores of 23 Dec 2026: letters of 450 to 850
words where COMPANY signs 20 to 130, and one with 21 sentences without their source; the rule in the prompt alone did not hold them).

Code counts (`reason`): above `LONGEST` words, or `UNSOURCED` failed sentences, the connected Claude app is asked ONCE for the same letter
again, shorter and with its marks, with the list of what must still stand in it. The second letter goes through the same unchanged check and
takes the first one's place only when code finds nothing lost (`lost`: every value with its unit, clause, document and tag number, every name,
and the decisions), no more failed sentences than before, and a real gain. Otherwise the first letter stands exactly as it was: complete
comes before short. Nothing here leaves the machine by itself and no text is logged.
"""

from __future__ import annotations

import re

#: The words of a letter (its Basis, citations and labels left out) above which it is asked for again, and what is asked for.
LONGEST = 300
WANTED = 220
#: Failed sentences that make a letter unfit to send, however short it is.
UNSOURCED = 4
#: A shorter letter must be this much shorter to be worth the change.
GAIN = 0.85

REVISE = (
    "\n\nWRITE THE SAME REPLY AGAIN, BETTER. Your previous reply is below. {why}\n"
    "Keep EVERY decision, condition, limit, responsibility, instruction and request in it, with the same meaning; add nothing new. Join the "
    "items that share a decision, say each thing once in its own place, put a condition into the sentence it limits, and leave out how the "
    "sources were read. Aim for about {wanted} words without the citations, more only when a point would be lost. Every sentence that states "
    "a requirement, a value or COMPANY's position ends with its own mark [S1 \"exact words\"]: the quote stands inside the mark, never in the "
    "sentence. These must all still stand in it, word for word: {keep}\n"
    "YOUR PREVIOUS REPLY:\n{text}"
)

_BASIS = re.compile(r"^\*\*Basis\*\*.*", re.MULTILINE | re.DOTALL)
#: A clause, a document, a tag or any other code: a token of digits with letters, dots, slashes or hyphens in it.
_CODE = re.compile(r"(?<![\w.])(?=[\w./-]*\d)(?:[A-Za-z]{1,12}[-./]?|\d{1,6}[-./])[\w./-]*\w")
_VALUE = re.compile(r"(?<![\w.])[-+\u2212]?\d[\d,.]*\s?(?:%|\u00b0\s?[CF]|(?:bar|mbar|psi|k?Pa|MPa|mm|cm|km|m|ft|inch|in|kg|t|k?W|MW|k?V|Hz|h|hours?|days?|weeks?|months?|years?|MMSCFD|BPD|MBD|gpm|ppm|dB)\w{0,3}\b)")
_NAME = re.compile(r"(?<=[a-z,;] )[A-Z][A-Za-z&]{3,}(?: [A-Z][A-Za-z&]{2,}){0,4}")
#: The decisions a letter can take, each with the words that say it.
_DECISIONS = {
    "no conflict": re.compile(r"\bno (?:real |actual )?conflict\b", re.I),
    "a conflict": re.compile(r"\b(?:there is|is|as) a (?:real )?conflict\b", re.I),
    "not accepted": re.compile(r"\bnot (?:be )?(?:accepted|acceptable|approved|permitted|allowed)\b", re.I),
    "not yet confirmed": re.compile(r"\bnot yet (?:be )?(?:confirmed|accepted|approved)\b", re.I),
    "accepted": re.compile(r"(?<!not )(?<!not be )(?<!not yet )(?<!not yet be )\b(?:accepted|acceptable|approved)\b", re.I),
    "incorrect": re.compile(r"\b(?:incorrect|not correct)\b", re.I),
    "a condition": re.compile(r"\b(?:unless|except|provided (?:that)?|only (?:if|when|after|where)|subject to|on condition)\b", re.I),
    "no cost or time": re.compile(r"\bno (?:additional |extra |change (?:in|to) |impact on |effect on )?(?:cost|schedule|time)\b|\bwithout (?:additional |extra )?(?:cost|time)\b", re.I),
}


def _letter(text: str, *, basis: bool = False) -> str:
    """The words a reader sees: without citations and the app's labels, and without the Basis unless asked for."""
    from .answer import _QUOTED_CITATION, QUERY_LABELS

    text = text if basis else _BASIS.sub("", text or "")
    text = _QUOTED_CITATION.sub(" ", text)
    for label in QUERY_LABELS:
        text = text.replace(label, " ")
    return text


def words(text: str) -> int:
    return len(re.findall(r"\w[\w'./-]*", _letter(text)))


def failed(dropped: list[dict]) -> int:
    return sum(bool(d.get("kept")) for d in dropped)


def reason(text: str, dropped: list[dict]) -> str | None:
    """Why the letter is asked for again, in words for the app; None when it is fit as it is."""
    count, bad = words(text), failed(dropped)
    why = []
    if count > LONGEST:
        why.append(f"It has {count} words without its citations: a manager does not read it to the end.")
    if bad >= UNSOURCED:
        why.append(f"{bad} of its sentences have no source mark, or one whose quote is not in its source.")
    return " ".join(why) or None


def _plain(text: str) -> str:
    return re.sub(r"[\s,]+", "", text).casefold()


def facts(text: str) -> list[str]:
    """Every code, value with its unit and name of the letter, each once, as written."""
    said = _letter(text)
    said = re.sub(r"(?m)^\s*\**(?:\(?\d{1,3}[.)]|Items?\s[\d, and-]+)", " ", said)  # the numbers of a list are not facts
    found = [m.group(0).strip(" .,;") for rx in (_CODE, _VALUE, _NAME) for m in rx.finditer(said)]
    return list({_plain(f): f for f in found if len(_plain(f)) > 1}.values())


def lost(first: str, second: str) -> list[str]:
    """What the first letter says and the second does not: facts (its Basis counts, a clause may move there) and decisions."""
    whole, theirs = _plain(_letter(second, basis=True)), _letter(second)
    ours = _letter(first)
    out = [f for f in facts(first) if not re.search(r"(?<!\d)" + re.escape(_plain(f)) + r"(?!\d)", whole)]
    return out + [name for name, rx in _DECISIONS.items() if bool(rx.search(ours)) != bool(rx.search(theirs))]


def prompt_for(prompt: str, text: str, why: str) -> str:
    return prompt + REVISE.format(why=why, wanted=WANTED, keep="; ".join(facts(text)) or "(none)", text=_letter(text, basis=True).strip())


def better(first: str, first_dropped: list[dict], second: str, second_dropped: list[dict], verified: int) -> bool:
    """The second letter may take the first one's place: something of it is confirmed, nothing is lost, no more sentences failed, and it is
    clearly shorter or has clearly fewer failed sentences."""
    bad, was = failed(second_dropped), failed(first_dropped)
    if not verified or bad > was or lost(first, second):
        return False
    return words(second) <= GAIN * words(first) or (bad <= was // 2 and was >= UNSOURCED and words(second) <= words(first))
