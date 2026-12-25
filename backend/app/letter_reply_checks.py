"""WHAT CODE CHECKS OF A LETTER THE AI WROTE (`letter_reply`): its parts, every quote on its page, and what a person has to settle before it goes.

Nothing here rewrites a sentence or takes a decision out: a fault is listed beside the letter in plain words and holds approval until a person says
that it is settled; a blank COMPANY has to fill in holds it in any case."""

from __future__ import annotations

import re
from typing import Any

from . import letter_reader, letters
from . import technical_query_direct as D
from .db import connect

_HEADS = {"verdict": "verdict", "findings": "findings", "subject": "subject", "references": "references?", "letter": "letter", "decide": "decide first",
          "notes": r"notes(?: for company)?(?: \(not sent\))?", "sources": "sources"}  # fmt: skip
_NAMES = "|".join(f"(?P<{k}>{v})" for k, v in _HEADS.items())
_HEAD = re.compile(rf"^[ \t#*_]{{0,6}}(?:{_NAMES})[ \t*_:]{{0,6}}$", re.IGNORECASE)
#: "VERDICT: Wrong. ..." on one line; in capitals only, so that "Subject: ..." inside the letter's own text begins nothing.
_HEAD_BESIDE = re.compile(r"^[ \t#*_]{0,6}(?P<name>VERDICT|FINDINGS|SUBJECT|REFERENCES?|LETTER|DECIDE FIRST|NOTES|SOURCES)[*_]{0,3}[ \t]*:[ \t*_]*(?P<beside>\S.*)$")
_KEY = {"REFERENCE": "references", "DECIDE FIRST": "decide"}
_MARK = re.compile(r"\[S(\d{1,3})\]")
#: A place COMPANY fills in: anything in square brackets that is no source mark, a bracket never closed, an empty line to write on.
_BLANK = re.compile(r"\[(?!S\d{1,3}\])[^\[\]]{0,400}\]?|\(\s*COMPANY (?:to|has to|must) (?:fill|insert|complete|add)\b[^()]{0,400}\)?|_{3,}", re.IGNORECASE)
_DECIDE = re.compile(r"[*_]{0,3}\bdecide first\b[*_]{0,3}\s?[:.,-]?[*_]{0,3}\s*", re.IGNORECASE)
_POINT = re.compile(r"^(?:[-*\u2022]\s+|\(?\d{1,2}[.)]\s+)+")
_NOT_SENT = re.compile(r"\b(?:not|draft|pending|unsent|hold)\b", re.IGNORECASE)
RIGHT, INCOMPLETE, WRONG, UNCLEAR = "right", "incomplete", "wrong", "unclear"
_RESULTS = (
    (INCOMPLETE, re.compile(r"^(?:incomplete|not complete|partly (?:right|correct))\b", re.IGNORECASE)),
    (WRONG, re.compile(r"^(?:wrong|incorrect|partly wrong|not (?:right|correct))\b", re.IGNORECASE)),
    (RIGHT, re.compile(r"^(?:right|correct)\b(?!\s*,?\s*(?:but|except|apart|although|only))", re.IGNORECASE)),
)


def shown_as_sent(row: dict[str, Any]) -> bool:
    """A letter of ours counts as gone out when a person's log holds it with a status and no step still to do."""
    return bool(row["in_log"] and row["state"] != letters.WRITTEN and (row["log_status"] or "").strip() and not _NOT_SENT.search(row["log_status"]))


def _parts(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {k: [] for k in _HEADS}
    now = None
    for line in str(text or "").replace("\r", "").split("\n"):
        alone, beside = _HEAD.match(line), _HEAD_BESIDE.match(line)
        to = alone.lastgroup if alone else _KEY.get(beside["name"], beside["name"].lower()) if beside else None
        if to and (now != "sources" or to in ("decide", "notes")):  # a list of points after the sources is still read
            now = to
            if beside and not alone:
                out[now].append(beside["beside"])
        elif now:
            out[now].append(line)
    if not any(x.strip() for x in out["letter"]):
        raise D.NotWritten("its answer could not be read")
    return out


def _lines(lines: list[str]) -> list[str]:
    """The points of a list, a line that goes on joined to its point. "Decide first" always begins a point of its own."""
    out: list[str] = []
    for line in lines:
        said = line.strip()
        if not said:
            continue
        if _POINT.match(said) or not out or _DECIDE.match(said.lstrip("*_ ")):
            out.append(_POINT.sub("", said))
        else:
            out[-1] += f" {said}"
    return [x for x in out if x.lower().strip(" .*_") not in ("none", "n/a", "")]


def _split(notes: list[str]) -> tuple[list[str], list[str]]:
    """(what a person decides, the ordinary notes). A bare "Decide first" is a heading: every point after it is one to decide."""
    decide, plain, all_after = [], [], False
    for said in notes:
        rest = _DECIDE.sub("", said, count=1).strip() if _DECIDE.search(said) else None
        if rest is not None and not re.search(r"\w", _MARK.sub("", rest)):
            all_after = True
        elif rest is not None or all_after:
            decide.append(said if rest is None else rest)
        else:
            plain.append(said)
    return decide, plain


def _whole_blanks(text: str) -> str:
    """A bracket that holds words keeps them in one piece: source marks and brackets inside it are taken out of it, the marks set behind it."""
    out, at = [], 0
    while (start := text.find("[", at)) >= 0:
        deep, end = 0, start
        for end in range(start, min(len(text), start + 600)):
            deep += {"[": 1, "]": -1}.get(text[end], 0)
            if deep == 0:
                break
        inside = text[start + 1 : end]
        if deep or not re.search(r"\b(?:COMPANY|fill|insert|TBC|TBD|to be)\b", inside, re.IGNORECASE):
            out.append(text[at : start + 1])
            at = start + 1
            continue
        marks = "".join(f"[S{n}]" for n in dict.fromkeys(re.findall(r"\bS ?(\d{1,3})\b", inside)))
        words = re.sub(r"[\[\]]", "", re.sub(r"[ ,;]*(?:\bsee\s+)?\[?\bS ?\d{1,3}\b\]?", "", inside))
        out += [text[at:start], f"[{' '.join(words.split())}]", f" {marks}" if marks else ""]
        at = end + 1
    return "".join(out) + text[at:]


def _marks(text: str) -> str:
    return D.plain_marks(_whole_blanks(text))


def _verdict(lines: list[str]) -> tuple[str, str]:
    """(right / incomplete / wrong / unclear, the words shown). One that says neither is shown as it is, never taken for right."""
    said = " ".join(_MARK.sub("", " ".join(lines)).replace("*", "").replace("_", "").split())
    result = next((name for name, pattern in _RESULTS if pattern.match(said)), UNCLEAR)
    if result == UNCLEAR:
        return result, f"No clear result: {said}" if said else "No clear result"
    return result, said[:1].upper() + said[1:]


def _named(lines: list[str]) -> dict[int, dict]:
    """The sources, also where a number is written "S1" or a page "12-13"."""
    text = "\n".join(lines)
    text = re.sub(r'("n"\s*:\s*)"\s*\[?S?\s?(\d{1,3})\]?\s*"', r"\1\2", text)
    return D.sources_of(re.sub(r'("page"\s*:\s*)"[^\d"]{0,8}(\d+)[^"]{0,20}"', r"\1\2", text).split("\n"))


def _clause(said: str) -> str:
    """The number itself of "Sub-Article 7.1.9", so that it is looked for on the page too."""
    number = re.search(r"\d+(?:\.\d+)+", said)
    return number.group(0) if number else said


def made(text: str, check: bool, reader, held: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The AI's answer as it is stored and shown. `held`: the words it was given beside the opened pages, without an earlier text of its own.
    Raises `NotWritten` when no letter is in it."""
    parts = _parts(text)
    marked = {k: _marks("\n".join(parts[k])).split("\n") for k in ("verdict", "findings", "decide", "notes")}
    result, verdict = _verdict(marked["verdict"]) if check else (None, None)
    decide, notes = _split(_lines(marked["notes"]))
    named = _named(parts["sources"])
    sources, read = [], {d for d, _page in reader.opened}  # words that are right by chance in a paper nobody opened prove nothing
    with connect() as conn:
        for n, s in sorted(named.items()):
            if s["document_id"] not in read:
                sources.append({"n": n, "document_id": None, "name": s["paper"] or "a paper that was not opened", "page": s["page"], "clause": s["clause"], "quote": s["quote"], "found": "no", "clause_seen": True})
                continue
            got = D.checked_source(conn, {**s, "clause": _clause(s["clause"])}, reader)
            sources.append({"n": n, "document_id": s["document_id"], "name": s["paper"] or D._stored_name(conn, s["document_id"]) or "a paper held without a title", "page": got["page"], "clause": s["clause"],
                            "quote": got["words"] or s["quote"], "found": "yes" if got["words"] else "picture" if got["seen"] else "no", "clause_seen": got["clause_seen"]})  # fmt: skip
        opened = " ".join(D._page_text(conn, d, p, p) for d, p in sorted(reader.opened))
    said = {
        "result": result, "verdict": verdict, "findings": _lines(marked["findings"]) if check else [], "subject": " ".join(parts["subject"]).replace("*", ""),
        "references": parts["references"], "letter": "\n".join(parts["letter"]), "decide": [*(_DECIDE.sub("", x, count=1) for x in _lines(marked["decide"])), *decide], "notes": notes, "sources": sources,
        "numbers": D.lone_numbers(re.sub(r"(?m)^\s*\d{1,2}[.)]\s", "", "\n".join(parts["letter"])), f"{opened} {held}"),
    }  # fmt: skip
    return again(said, rows)


def again(said: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The text as it stands now, its marks in one shape, with its faults and blanks (after the AI, and after each change by a person)."""
    said = {
        **said,
        "subject": " ".join(clean(_marks(said["subject"])).split()).strip("_ "),
        "references": [x for x in (" ".join(clean(_marks(_POINT.sub("", line.strip()))).split()).strip("*_ ") for line in said["references"]) if x and x.lower().strip(".") not in ("none", "n/a")],
        "letter": re.sub(r"\n{3,}", "\n\n", _marks(said["letter"])).strip(),
    }  # fmt: skip
    text = f"{said['subject']}\n\n" + "\n\n".join(said["references"]) + f"\n\n{said['letter']}"
    in_letter = {int(n) for n in _MARK.findall(said["letter"])}
    used = in_letter | {int(n) for n in _MARK.findall(" ".join([*said["findings"], *said["decide"]]))}
    listed = {s["n"]: s for s in said["sources"]}
    faults = []
    if said.get("result") == UNCLEAR:
        faults.append("The AI gave no clear result for this letter. Read what it says before you rely on it.")
    if gone := sorted(n for n in used if n not in listed or listed[n]["found"] == "no"):
        faults.append(f"The words behind {_which(gone)} were not found on the page named. Read the page before you rely on the sentence.")
    if seen := sorted(n for n in used if n in listed and listed[n]["found"] == "picture"):
        faults.append(f"The words behind {_which(seen)} were read from the picture of a page. Compare them.")
    if unseen := sorted(n for n in used if n in listed and listed[n]["found"] == "yes" and not listed[n]["clause_seen"]):
        faults.append(f"The clause number of {_which(unseen)} was not seen on its page. Check it.")
    if not in_letter and said.get("result") != RIGHT:  # a letter found right is given back as COMPANY wrote it, without marks
        faults.append("The letter names no source.")
    if lone := [x for x in said.get("numbers", []) if re.search(rf"(?<![\w.]){re.escape(x)}(?!\w)", _MARK.sub("", said["letter"]))]:
        faults.append(f"Numbers in the letter that stand on no page the AI opened: {', '.join(lone[:12])}. Check them.")
    if said.get("kept_back"):
        faults.append(f"{said['kept_back']} of the AI's readings were too long to reach it whole. Something may be missing.")
    ours = {r["letter"]: r for r in rows if r["side"] == letters.OUT}
    named = [letters.key(n) for n in letter_reader.numbers(text)]
    if kept := [ours[n]["reference"] for n in dict.fromkeys(named) if n in ours and not shown_as_sent(ours[n])]:
        faults.append(f"It names a letter of ours that nobody has shown as sent: {', '.join(kept)}.")
    return {**said, "faults": faults, "blanks": list(dict.fromkeys(" ".join(m.group(0).split()) for m in _BLANK.finditer(text)))}


def _which(numbers: list[int]) -> str:
    said = [f"S{n}" for n in numbers]
    return ("source " if len(said) == 1 else "sources ") + (said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}")


def clean(text: str) -> str:
    """The letter as it goes out: no source marks."""
    return re.sub(r"[ \t]+([.,;:])", r"\1", re.sub(r"[ \t]*\[S\d{1,3}\]", "", text))
