"""WHAT CODE CHECKS OF A LETTER THE AI WROTE (`letter_reply`): its parts, every quote on its page, and what a person has to settle before it goes.

Nothing here rewrites a sentence or takes a decision out: a fault is listed beside the letter in plain words and holds approval until a person says
that it is settled; a blank COMPANY has to fill in holds it in any case."""

from __future__ import annotations

import json
import re
from typing import Any

from . import letter_reader, letters
from . import technical_query_direct as D
from .db import connect

_MARK = re.compile(r"\[S(\d{1,3})\]")
#: One bracket that holds source numbers and nothing else, a page beside them left out: "[S1, S2]", "[S1-S3]", "[S1, p. 12]".
_MARKS = re.compile(r"[\[\u3010]\s*(S\s?\d{1,3}(?:\s*(?:,|;|&|and|to|-|\u2013)\s*S?\s?\d{1,3}\b)*)(?:\s*[,;]?\s*(?:pages?|pp?\.)\s*\d[\d ,\u2013-]*)?\s*[\]\u3011]", re.IGNORECASE)
_SPAN = re.compile(r"(\d{1,3})\s*(?:-|\u2013|to)\s*S?\s?(\d{1,3})", re.IGNORECASE)
#: A place COMPANY fills in: whatever stands in square brackets and is no source mark, closed or not; the asked words in round ones; a line to write on.
_BLANK = re.compile(r"\[(?!S\d{1,3}\])[^\[\]]{0,400}\]?|\(\s*COMPANY (?:to|has to|must) (?:fill|insert|complete|add)\b[^()]{0,400}\)?|_{3,}", re.IGNORECASE)
_DECIDE = re.compile(r"^(?:\[S\d{1,3}\]|[\W\d_])*decide first\b\W*", re.IGNORECASE)
_SENT = re.compile(r"\b(?:closed|open|issued|sent|transmitted|delivered)\b", re.IGNORECASE)
_NOT_SENT = re.compile(r"\b(?:not|to be|yet|unsent|sign|draft\w*|review|cancel\w*|hold|pending)\b", re.IGNORECASE)
RIGHT, INCOMPLETE, WRONG, UNCLEAR = "right", "incomplete", "wrong", "unclear"
NO_FORM = "its answer could not be read"


def shown_as_sent(row: dict[str, Any]) -> bool:
    """A letter of ours counts as gone out when a person's log gives it a status that says so and no step still to do."""
    status = row["log_status"] or ""
    return bool(row["in_log"] and row["state"] != letters.WRITTEN and _SENT.search(status) and not _NOT_SENT.search(status))


def _form(text: str) -> dict[str, Any]:
    """The one JSON object asked for. Its fields keep the letter, what a person decides and the notes apart: none is ever guessed from headings."""
    text = str(text or "")
    for at in (m.start() for m in re.finditer(r"\{", text)):
        try:
            found, _end = json.JSONDecoder(strict=False).raw_decode(text, at)
        except ValueError:
            continue
        if isinstance(found, dict) and "letter" in found:
            break
    else:
        raise D.NotWritten(NO_FORM)
    if not all(isinstance(found.get(k), str) and found[k].strip() for k in ("subject", "letter")) or not all(isinstance(found.get(k), list) for k in ("references", "decide", "notes", "sources")):
        raise D.NotWritten(NO_FORM)
    return found


def _lines(found: Any) -> list[str]:
    said = [" ".join(_marks(str(x)).split()) for x in found or [] if isinstance(x, str)] if isinstance(found, list) else []
    return [x for x in said if x.lower().strip(" .-") not in ("", "none", "n/a")]


def _marks(text: str) -> str:
    """Every source mark in the one shape "[S1]". A bracket that holds anything else is left as it stands: it is a place to fill in."""

    def one(m: re.Match) -> str:
        spread = _SPAN.sub(lambda r: ",".join(map(str, range(int(r[1]), min(int(r[2]), int(r[1]) + 20) + 1))) if int(r[1]) <= int(r[2]) else r[0], m[1])
        return "".join(f"[S{int(n)}]" for n in dict.fromkeys(re.findall(r"\d+", spread)))

    return _MARKS.sub(one, text)


def _sources(found: list) -> dict[int, dict]:
    """{n: the source}, also where a number is written "S1" or a page "12-13". One that cannot be read is left out: its marks are then named."""
    whole = []
    for s in found:
        if isinstance(s, dict) and (n := re.search(r"\d+", str(s.get("n")))) and (page := re.search(r"\d+", str(s.get("page")))):
            whole.append({**s, "n": int(n[0]), "page": int(page[0])})
    return D.sources_of([json.dumps(whole)]) if whole else {}


def _clause(said: str) -> str:
    """The number itself of "Sub-Article 7.1.9", so that it is looked for on the page too."""
    number = re.search(r"\d+(?:\.\d+)+", said)
    return number.group(0) if number else said


def made(text: str, check: bool, reader, held: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The AI's answer as it is stored and shown. `held`: the words it was given beside the opened pages, without an earlier text of its own.
    Raises `NotWritten` when it is not the form asked for."""
    form = _form(text)
    findings = _lines(form.get("findings")) if check else []
    result = verdict = None
    if check:
        said = str(form.get("result") or "").strip().lower()
        why = " ".join(_MARK.sub("", _marks(str(form.get("why") or ""))).split())
        result = said if said in (INCOMPLETE, WRONG) or (said == RIGHT and not findings) else UNCLEAR  # "right" beside a fault is not right
        verdict = f"{'No clear result' if result == UNCLEAR else said.capitalize()}{f': {why}' if why else ''}"
    notes = _lines(form["notes"])
    sources, read = [], {d for d, _page in reader.opened}  # words that are right by chance in a paper nobody opened prove nothing
    with connect() as conn:
        for n, s in sorted(_sources(form["sources"]).items()):
            if s["document_id"] not in read:
                sources.append({"n": n, "document_id": None, "name": s["paper"] or "a paper that was not opened", "page": s["page"], "clause": s["clause"], "quote": s["quote"], "found": "no", "clause_seen": True})
                continue
            got = D.checked_source(conn, {**s, "clause": _clause(s["clause"])}, reader)
            sources.append({"n": n, "document_id": s["document_id"], "name": s["paper"] or D._stored_name(conn, s["document_id"]) or "a paper held without a title", "page": got["page"], "clause": s["clause"],
                            "quote": got["words"] or s["quote"], "found": "yes" if got["words"] else "picture" if got["seen"] else "no", "clause_seen": got["clause_seen"]})  # fmt: skip
        opened = " ".join(D._page_text(conn, d, p, p) for d, p in sorted(reader.opened))
    said = {
        "result": result, "verdict": verdict, "findings": findings, "subject": form["subject"], "references": [str(x) for x in form["references"]], "letter": form["letter"],
        "decide": [_DECIDE.sub("", x) or x for x in [*_lines(form["decide"]), *(x for x in notes if _DECIDE.match(x))]], "notes": [x for x in notes if not _DECIDE.match(x)], "sources": sources,
        "numbers": D.lone_numbers(re.sub(r"(?m)^\s*\d{1,2}[.)]\s", "", _marks(form["letter"])), f"{opened} {held}"),
    }  # fmt: skip
    return again(said, rows)


def again(said: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The text as it stands now, its marks in one shape, with its faults and blanks (after the AI, and after each change by a person)."""
    letter = re.sub(r"(?m)^[ \t]*[-\u2013\u2014*]{3,}[ \t]*$", "", _marks(said["letter"].replace("\r", "")))
    said = {
        **said,
        "subject": " ".join(clean(_marks(said["subject"])).replace("**", "").split()),
        "references": [x for line in said["references"] if (x := " ".join(clean(_marks(re.sub(r"^\s*[-\u2022*]\s+", "", line))).replace("**", "").split())) and x.lower().strip(" .-") not in ("", "none", "n/a")],
        "letter": re.sub(r"\n{3,}", "\n\n", letter).strip(),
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
    return re.sub(r"[ \t]+([.,;:])", r"\1", re.sub(r"[ \t]*\(\s*\)", "", re.sub(r"[ \t]*\[S\d{1,3}\]", "", text)))
