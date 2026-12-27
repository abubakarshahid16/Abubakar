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
    r"|(?<![A-Za-z0-9\-])(?<!SAES )L-(?P<n>\d+)(?:-(?P<y>\d\d))?(?![\d\-])|\b(?:letters?|repl(?:y|ies))\s+(?P<m>0\d+)(?:-(?P<x>\d\d))?(?![\d\-])"
)
_OWNER = r"\b(?:our|kjo(?:'s|\u2019s)?|company(?:'s|\u2019s)?|unsent)\s+(?:(?:own|unsent|written|earlier|waiting|draft)\s+)*"
#: Directly before a number: whose it is, "the contractor's reply 0033"; any other reply is ours.
_THEIRS = re.compile(r"(?i)\b(?:contractor(?:'s|\u2019s)|their|its)\s+(?:\w+\s+)?(?:(?:letters?|repl(?:y|ies))\s+)?$")
_OURS = re.compile(rf"(?i){_OWNER}(?:letters?\s+|repl(?:y|ies)\s+)?$|\brepl(?:y|ies)\s+$")
#: What the reader sees at once, the title first: the letter named earliest is the one the card is about.
_FIELDS = ("title", "do", "short", "text", "save")


#: "our replies 0033 and 0034" names two, both ours
_ONE = r"(?:0\d+|L-\d+)(?:-\d\d)?"
_MORE = re.compile(rf"(?i)(?P<said>(?:{_OWNER})?\b(?:letters|replies)\s+){_ONE}(?:(?:\s*,\s*|\s+and\s+|\s*,\s*and\s+){_ONE})+(?![\d\-])")


def _each(m: re.Match) -> str:
    return re.sub(r"(?i)(,\s*(?:and\s+)?|\band\s+)(?=0|L-)", lambda x: f"{x[0]}{m['said']}", m[0])


def _tail(reference: str) -> tuple[str, str]:
    """(its digits as they are written, its year ending) of a full number: "...-L-0033-26" is ("0033", "26")."""
    m = re.search(r"L-(\d+)(?:-(\d\d))?$", reference.upper())
    return (m[1], m[2] or "") if m else ("", "")


def _whose(m: re.Match, before: str) -> str:
    """The side these words name: ours, theirs, or "" where they leave it open."""
    if _THEIRS.search(before):
        return "in"
    return letters.OUT if (m["m"] and m[0].lower().startswith("repl")) or _OURS.search(before) else ""


def _meant(m: re.Match, before: str, rows: list[dict[str, Any]], quoted: set[str]) -> dict[str, Any] | None:
    """The one letter these words mean; None when the list does not hold it, or more than one is left. A number written with its zeros or its year
    is that number only: "L-00012" is never our "L-0012-31", also when ours is the only one in the list. A bare "L-33" can be theirs or ours, and no
    wording tells it for sure ("our reply to L-33"): it is the contractor's letter only when the card quotes that letter itself."""
    if m["whole"]:
        return next((r for r in rows if r["letter"] == letters.key(m["whole"])), None)
    digits, year = m["n"] or m["m"], m["y"] or m["x"] or ""
    same = [(r, *_tail(r["reference"])) for r in rows]
    same = [x for x in same if x[1] and int(x[1]) == int(digits) and (not year or x[2] == year) and (x[1] == digits or not digits.startswith("0"))]
    if not year and not digits.startswith("0"):
        same = [x for x in same if x[0]["side"] != letters.OUT and _quoted(x[0], quoted) and _whose(m, before) != letters.OUT]
    elif not year and (whose := _whose(m, before)):  # with its year a number says itself whose it is
        same = [x for x in same if (x[0]["side"] == letters.OUT) == (whose == letters.OUT)]
    return same[0][0] if len(same) == 1 else None


def _quoted(r: dict[str, Any], behind: set[str]) -> bool:
    return r["document_id"] in behind or r.get("read_from") in behind  # its other copy is the same letter


def _out(r: dict[str, Any], named: bool, behind: set[str]) -> dict[str, Any]:
    digits, year = _tail(r["reference"])
    return {"letter": r["letter"], "ref": f"L-{digits}{f'-{year}' if year else ''}" if digits else r["reference"], "ours": r["side"] == letters.OUT, "named": named, "quoted": _quoted(r, behind)}


def of(card: dict[str, Any], papers: list[dict[str, Any]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The letters of one card, the one it is about first: the contractor's, the one its title names, then those it quotes, then what it only names (that is a
    next step; it was opened first, live, 27 Dec 2026); then ours. Where its words name none of the
    contractor's, the first one it quotes stands last (before one that is a next step only), and is said to be quoted only. One that is named and not in the list hides behind no other."""
    named: list[dict[str, Any]] = []
    in_title: list[dict[str, Any]] = []
    lost, behind = False, {p["document_id"] for p in papers if p["document_id"]}
    for field in _FIELDS:
        said = _MORE.sub(_each, str(card.get(field) or ""))
        for m in _WRITTEN.finditer(said):
            r = _meant(m, said[: m.start()], rows, behind)
            if r is None:
                lost = lost or not (m["y"] or m["x"] or _whose(m, said[: m.start()]) == letters.OUT)
            elif r not in named:
                named.append(r)
                if field == "title":
                    in_title.append(r)
    theirs, ours = [r for r in named if r["side"] != letters.OUT], [r for r in named if r["side"] == letters.OUT]
    theirs.sort(key=lambda r: 0 if r in in_title else 1 if _quoted(r, behind) else 2)
    # one that is named as a next step only does not hide the letter the card proves something from
    only_next = bool(theirs) and theirs[0] not in in_title and not _quoted(theirs[0], behind)
    quoted = []
    if not lost and (only_next or not theirs):
        by_paper = {d: r for r in rows if r["side"] != letters.OUT for d in (r["document_id"], r.get("read_from")) if d}
        quoted = [by_paper[p["document_id"]] for p in papers if p["document_id"] in by_paper][:1]
    said, proof = [_out(r, True, behind) for r in (*theirs, *ours)], [_out(r, False, behind) for r in quoted]
    return [*proof, *said] if only_next else [*said, *proof]


def beside(card: dict[str, Any], analysis: dict[str, Any], about: list[dict[str, Any]]) -> set[str]:
    """The ids of the questions that only stand beside the matter: the card's words name a contractor's letter, and neither they name the question
    nor its proof quotes the contractor's own text of it (live, 27 Dec 2026: a draft of ours was all that connected the two). They are said, never opened first."""
    if not about or not about[0]["named"] or not any(x["named"] and not x["ours"] for x in about):
        return set()
    proofs = [e for e in analysis["evidence"] if e["found"] and e["n"] in (card.get("sources") or []) and e.get("where") != "draft"]
    said = {n.upper() for n in named_in(" ".join([*(str(card.get(f) or "") for f in _FIELDS), *(str(e.get("quote") or "") for e in proofs)]))}
    quoted = {e["name"].upper() for e in proofs if e.get("question") and e.get("where") in ("asks", "form")}
    return {q["id"] for q in card["questions"] if q["ref"].upper() not in said | quoted}


#: An order to close a matter for good, only as an order of its own: at the start, after a comma, "then" or "and".
_ORDER = r"(?P<start>^|[,;:.]\s+|\b(?:then|and)\s+)"
_NOTHING = re.compile(rf"(?i){_ORDER}(?P<verb>(?:accept|pay|confirm|admit|concede|grant|agree to) nothing)(?=\s*(?:$|[.,;:]))")
_REFUSE = re.compile(rf"(?i){_ORDER}(?P<verb>refuse|reject|decline|deny)\b(?=\s+(?!or\b|and\b)\w)")
_WRITES = re.compile(r"(?i)\b(?P<verb>writes?|prepares?)\s+(?P<a>a|the)\s+(?P<what>refusal|rejection)\b")
#: Words that make the rest of the sentence a question or somebody else's act: "ask why they refuse", "decide whether to accept or reject".
_OPEN = re.compile(r"(?i)\b(?:whether|why|how|if|never|who|they)\b[^.;]*$|\bnot\b[^,.;]*$")


def careful(words: str | None) -> str | None:
    """A title or a step never closes a matter for good, whatever the reading wrote: "accept nothing" is "accept nothing yet", "refuse the claim" is
    "check whether to refuse the claim". The contract person decides it."""
    if not words:
        return words

    def softer(m: re.Match) -> str:
        if _OPEN.search(m.string[: m.start("verb")]):
            return m[0]
        if m["verb"].lower().endswith("nothing"):
            return f"{m[0]} yet"
        return f"{m['start']}{'check' if m['start'] and m['start'][0] != '.' else 'Check'} whether to {m['verb'].lower()}"

    words = _NOTHING.sub(softer, words)
    words = _WRITES.sub(lambda m: f"{m['verb']} {m['a']} draft {m['what']}", words)
    return _REFUSE.sub(softer, words)
