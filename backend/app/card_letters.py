"""WHICH LETTERS A CARD OF THE AI'S READING IS ABOUT (owner, 27 Dec 2026: "are they giving correct answers?"). The reading writes letter numbers
in its sentences; the contractor and we both count from 1, so "33" can be two letters. Here code finds the letter itself: in the list of the
Letters page (`letters.overview`, with the reader's own rights), by the number as it is written and by the papers the card quotes.

The page opens that letter, joins two cards about one letter, and never opens first a question that only our own draft connects with it."""

from __future__ import annotations

import re
from typing import Any

from . import letters
from .chat_analyst import named_in

#: "L-00074", "L-0033-26", "L-74"; after the word letter or reply also the bare number with its zeros, "reply 0033"; or a whole number with
#: the project before the L. "SAES-L-100" is a standard.
_WRITTEN = re.compile(
    r"(?i)(?<![A-Za-z0-9\-])(?P<whole>[A-Z0-9]+(?:-[A-Z0-9]+){2,}-L-\d+(?:-\d\d)?)(?![\d\-])"
    r"|(?<![A-Za-z0-9\-])L-(?P<n>\d+)(?:-(?P<y>\d\d))?(?![\d\-])|\b(?:letters?|repl(?:y|ies))\s+(?P<m>0\d+)(?:-(?P<x>\d\d))?(?![\d\-])"
)
#: Directly before a number: whose it is. "Our reply to L-33" speaks of theirs.
_OURS = re.compile(r"(?i)\b(?:our|kjo(?:'s|\u2019s)?|company(?:'s|\u2019s)?|unsent)\s+(?:(?:own|unsent|written|earlier|waiting|draft)\s+)*(?:letter\s+|reply\s+)?$|\brepl(?:y|ies)\s+$")
#: What the reader sees at once, the title first: the letter named earliest is the one the card is about.
_FIELDS = ("title", "do", "short", "text", "save")


#: "replies 0033 and 0034" names two
_MORE = re.compile(r"(?i)\b(letters|replies)\s+0\d+(?:-\d\d)?(?:(?:\s*,\s*|\s+and\s+|\s*,\s*and\s+)0\d+(?:-\d\d)?)+(?![\d\-])")


def _each(m: re.Match) -> str:
    return re.sub(r"(,\s*(?:and\s+)?|\band\s+)(?=0)", lambda x: f"{x[0]}{m[1]} ", m[0])


def _tail(reference: str) -> tuple[str, str]:
    """(its digits as they are written, its year ending) of a full number: "...-L-0033-26" is ("0033", "26")."""
    m = re.search(r"L-(\d+)(?:-(\d\d))?$", reference.upper())
    return (m[1], m[2] or "") if m else ("", "")


def _of_ours(m: re.Match, before: str) -> bool:
    return bool((m["m"] and m[0].lower().startswith("repl")) or _OURS.search(before))


def _meant(m: re.Match, before: str, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one letter these words mean; None when the list does not hold it, or more than one is left. A number written with its zeros or its year
    is that number only: "L-00012" is never our "L-0012-31", also when ours is the only one in the list."""
    if m["whole"]:
        return next((r for r in rows if r["letter"] == letters.key(m["whole"])), None)
    digits, year = m["n"] or m["m"], m["y"] or m["x"] or ""
    same = [(r, *_tail(r["reference"])) for r in rows]
    same = [x for x in same if x[1] and int(x[1]) == int(digits) and (not year or x[2] == year) and (x[1] == digits or not digits.startswith("0"))]
    if _of_ours(m, before):
        same = [x for x in same if x[0]["side"] == letters.OUT]
    return same[0][0] if len(same) == 1 else None


def _out(r: dict[str, Any], named: bool) -> dict[str, Any]:
    digits, year = _tail(r["reference"])
    return {"letter": r["letter"], "ref": f"L-{digits}{f'-{year}' if year else ''}" if digits else r["reference"], "ours": r["side"] == letters.OUT, "named": named}


def of(card: dict[str, Any], papers: list[dict[str, Any]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The letters of one card, the one it is about first: the contractor's, as its words name them; then ours. Where its words name none of the
    contractor's, the first one it quotes stands last, and is said to be quoted only. One that is named and not in the list hides behind no other."""
    named: list[dict[str, Any]] = []
    lost = False
    for field in _FIELDS:
        said = _MORE.sub(_each, str(card.get(field) or ""))
        for m in _WRITTEN.finditer(said):
            r = _meant(m, said[: m.start()], rows)
            if r is None:
                lost = lost or not (m["y"] or m["x"] or _of_ours(m, said[: m.start()]))
            elif r not in named:
                named.append(r)
    theirs, ours = [r for r in named if r["side"] != letters.OUT], [r for r in named if r["side"] == letters.OUT]
    quoted = []
    if not theirs and not lost:
        by_paper = {r["document_id"]: r for r in rows if r["document_id"] and r["side"] != letters.OUT}
        quoted = [by_paper[p["document_id"]] for p in papers if p["document_id"] in by_paper][:1]
    return [*(_out(r, True) for r in (*theirs, *ours)), *(_out(r, False) for r in quoted)]


def beside(card: dict[str, Any], analysis: dict[str, Any], about: list[dict[str, Any]]) -> set[str]:
    """The ids of the questions that only stand beside the matter: the card's words name a contractor's letter, and neither they name the question
    nor its proof quotes the contractor's own text of it (live, 27 Dec 2026: only our draft connected the two). They are said, never opened first."""
    if not any(x["named"] and not x["ours"] for x in about):
        return set()
    said = {n.upper() for n in named_in(" ".join(str(card.get(f) or "") for f in _FIELDS))}
    quoted = {e["name"].upper() for e in analysis["evidence"] if e.get("question") and e["found"] and e.get("where") in ("asks", "form") and e["n"] in (card.get("sources") or [])}
    return {q["id"] for q in card["questions"] if q["ref"].upper() not in said | quoted}


#: An order to close a matter for good, only as an order of its own: at the start or after a comma. "Why they refuse" and "do not reject" are none.
_ORDER = r"(?P<start>^|[,;:]\s+|\bthen\s+)"
_NOTHING = re.compile(rf"(?i){_ORDER}(?P<verb>(?:accept|pay|confirm|admit|concede|grant|agree to) nothing)(?=\s*(?:$|[.,;:]))")
_REFUSE = re.compile(rf"(?i){_ORDER}(?P<verb>refuse|reject|decline|deny)\b(?=\s+\w)")


_WRITES = re.compile(r"(?i)\b(?P<verb>writes?|prepares?)\s+(?P<a>a|the)\s+(?P<what>refusal|rejection)\b")


def careful(words: str | None) -> str | None:
    """A title or a step never closes a matter for good, whatever the reading wrote: "accept nothing" is "accept nothing yet", "refuse the claim" is
    "check whether to refuse the claim". The contract person decides it."""
    if not words:
        return words
    words = _NOTHING.sub(lambda m: f"{m['start']}{m['verb']} yet", words)
    words = _WRITES.sub(lambda m: f"{m['verb']} {m['a']} draft {m['what']}", words)
    return _REFUSE.sub(lambda m: f"{m['start']}{'check' if m['start'] else 'Check'} whether to {m['verb'].lower()}", words)
