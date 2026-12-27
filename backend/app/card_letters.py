"""WHICH LETTERS A CARD OF THE AI'S READING IS ABOUT (owner, 27 Dec 2026: "are they giving correct answers?"). The reading writes letter numbers
in its sentences; the contractor and we both count from 1, so "33" can be two letters. Here code finds the letter itself: in the list of the
Letters page (`letters.overview`, with the reader's own rights), by the number as it is written and by the papers the card quotes.

The page opens that letter, joins two cards about one letter, and passes over a contractor's question that only our own draft connects with it."""

from __future__ import annotations

import re
from typing import Any

from . import letters
from .chat_analyst import named_in

#: "L-00074", "L-0033-26", "L-74"; after the word letter or reply also the bare number with its zeros, "reply 0033". "SAES-L-100" is a standard.
_WRITTEN = re.compile(r"(?i)(?<![A-Za-z0-9\-])L-(?P<n>\d+)(?:-(?P<y>\d\d))?(?![\d\-])|\b(?:letters?|repl(?:y|ies))\s+(?P<m>0\d+)(?:-(?P<x>\d\d))?(?![\d\-])")
_OURS = re.compile(r"(?i)\b(?:our|ours|kjo(?:'s|\u2019s)?|company(?:'s|\u2019s)?|unsent|reply|replies)\b[^.;,]{0,40}$")
#: What the reader sees at once, the title first: the letter named earliest is the one the card is about.
_FIELDS = ("title", "do", "short", "text", "save")


def _tail(reference: str) -> tuple[str, str]:
    """(its digits as they are written, its year ending) of a full number: "...-L-0033-26" is ("0033", "26")."""
    m = re.search(r"L-(\d+)(?:-(\d\d))?$", reference.upper())
    return (m[1], m[2] or "") if m else ("", "")


def _meant(m: re.Match, before: str, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one letter these words can mean; None when none or more than one is left."""
    digits, year = m["n"] or m["m"], m["y"] or m["x"] or ""
    same = [(r, *_tail(r["reference"])) for r in rows]
    same = [x for x in same if x[1] and int(x[1]) == int(digits) and (not year or x[2] == year)]
    if len(same) > 1:  # written exactly so, with all its zeros
        same = [x for x in same if x[1] == digits and x[2] == year] or [x for x in same if x[1] == digits] or same
    if len(same) > 1 and ((m["m"] and m[0].lower().startswith("repl")) or _OURS.search(before)):
        same = [x for x in same if x[0]["side"] == letters.OUT]
    return same[0][0] if len(same) == 1 else None


def _out(r: dict[str, Any]) -> dict[str, Any]:
    digits, year = _tail(r["reference"])
    return {"letter": r["letter"], "ref": f"L-{digits}{f'-{year}' if year else ''}" if digits else r["reference"], "ours": r["side"] == letters.OUT}


def of(card: dict[str, Any], papers: list[dict[str, Any]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The letters of one card, the one it is about first: the contractor's, as they are named, else the first one it quotes; then ours."""
    named: list[dict[str, Any]] = []
    for field in _FIELDS:
        said = str(card.get(field) or "")
        for m in _WRITTEN.finditer(said):
            r = _meant(m, said[: m.start()], rows)
            if r is not None and r not in named:
                named.append(r)
    theirs = [r for r in named if r["side"] != letters.OUT]
    if not theirs:
        quoted = {p["document_id"] for p in papers}
        by_paper = {r["document_id"]: r for r in rows if r["document_id"] in quoted and r["side"] != letters.OUT}
        theirs = [by_paper[p["document_id"]] for p in papers if p["document_id"] in by_paper][:1]
    return [_out(r) for r in (*theirs, *(r for r in named if r["side"] == letters.OUT))]


def questions(card: dict[str, Any], analysis: dict[str, Any], about: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The contractor's questions a card shows. On a card about a letter only those that its own words name or its proof quotes from the
    contractor's own text: one that only our draft connects with it is about another matter (live, 27 Dec 2026)."""
    if not about:
        return card["questions"]
    said = {n.upper() for n in named_in(" ".join(str(card.get(f) or "") for f in _FIELDS))}
    quoted = {e["name"].upper() for e in analysis["evidence"] if e.get("question") and e["found"] and e.get("where") in ("asks", "form") and e["n"] in (card.get("sources") or [])}
    return [q for q in card["questions"] if q["ref"].upper() in said | quoted]


#: A step that closes the matter for good. The reading may advise it only until a person has decided: the condition is said with it.
_FOR_GOOD = re.compile(r"(?i)\b(?:accept|pay|confirm|agree to|admit|concede|grant)\s+(?:nothing|none|no)\b|\b(?:refuse|reject|decline|deny)\b|\b(?:do not|don't|never)\s+(?:accept|pay|agree|confirm)\b")
_CONDITION = re.compile(r"(?i)\b(?:until|unless|before|yet|if|without|quickly|once|when|after|whether)\b")
UNTIL = "until the contract person has decided"


def careful(words: str | None) -> str | None:
    """A title or a step that says "accept nothing" or "refuse" for good, with the condition it lacks."""
    if not words or not (m := _FOR_GOOD.search(words)) or _CONDITION.search(words):
        return words
    if re.match(r"(?i)refuse|reject|decline|deny", m[0]):
        return f"{words.rstrip('. ')}: only the contract person can decide that"
    return f"{words.rstrip('. ')} {UNTIL}"
