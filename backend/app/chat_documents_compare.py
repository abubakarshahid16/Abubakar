"""COMPARE 2 TO 20 SELECTED DOCUMENTS IN CHAT (owner objectives 3 and 5; package 009, milestone 3).

Measured before this (2 Dec 2026, invented documents): "compare these documents" with ten papers picked found no side to compare
(`chat_comparison.resolve_sides` needs designations typed in the question), so the turn became a free answer with no structure and no
value compared by code. This module answers it as ONE structured comparison of the picked papers:

  * WHAT WAS READ, by code: every picked paper with its revision, its pages, the pages that could not be read (`page_ledger`), the
    pages that did not fit the model's material, and its stored picture readings (`document_parts`, labelled with the AI mark, `aim_review_gate.AI_MARK`).
    A paper still being read is named and left out; an unread page is never taken as "the paper does not say".
  * VALUES COMPARED BY CODE: a value printed after the same label in two or more papers ("Design pressure: 10 barg") is read with
    the comparison module's own unit reader (`claims.extract_measurements`, `claims.normalise`) and compared in code: the same,
    different, or "cannot be compared by code" (a unit it cannot read, a gauge against an absolute value, several values in one
    paper, a different limit word). Datasheet fields already read (`datasheets.list_facts`) come first. A shared label is no proof
    that both papers speak of the same item: the screen says so, and an engineer decides.
  * REVISIONS: papers that carry the same document number are named as revisions of one another; the same file picked twice is said.
  * WHAT AGREES AND WHAT DIFFERS, written by the model the reader chose (the Claude app through MCP first, USD 0; the local model
    otherwise), from page-labelled material. Every point must quote at least two papers word for word with a page; code finds each
    quote on its page (or on exactly one other page of that paper, then the page is corrected), drops a point whose quotes are not
    found, that quotes fewer than two papers, or that carries a number none of its quotes holds, and counts what it dropped.

PRIVACY (CLAUDE.md rule 1): only the papers the reader picked AND may read are compared (rule 5: an intersection); a picked paper the
reader may not read stops the comparison without naming it. On Claude the call runs under `claude_approved.per_request_consent` for
exactly the picked papers, so the send gate (`claude_approved.refusal`: the block list, the register, Local only) is asked as for any
chat request; nothing here logs document text.
"""

from __future__ import annotations

import json
import logging
import re
import time

from . import claims, document_parts as DP, part_search, synthesis
from .aim_review_gate import AI_MARK
from .db import connect

log = logging.getLogger(__name__)

MIN_DOCUMENTS, MAX_DOCUMENTS = 2, 20
#: The material handed to the model, in characters, shared equally by the papers. Claude reads a large context; the local model's
#: window is the setting's (`settings.num_ctx`), less the answer and the instructions.
CLAUDE_MATERIAL_CHARS = 200_000
CHARS_PER_TOKEN = 3
LOCAL_ANSWER_TOKENS = 1500
#: The most rows the values table shows (the rest are counted).
MAX_VALUE_ROWS = 60
MAX_POINTS = 12
#: Two normalised values this close (relative) are the same value.
SAME_TOLERANCE = 0.005
PROMPT_VERSION = "chat-documents-compare-v2"

#: A comparison VERB only (review B1 of 3ae52368): never a bare "different" ("is a different seal used?") or "agree" ("do they agree
#: with the standard?"), which ask something else of the papers.
_ASKS = re.compile(
    r"\bcompar(?:e|ed|es|ison|isons|ing)\b|\bversus\b|\bvs\.?(?!\w)|\bdifferences?\s+between\b|\bdifferences\b|\bdisagree\w*\b",
    re.IGNORECASE,
)


def asks(question: str, selected_count: int) -> bool:
    """A comparison of the papers the reader picked: two to twenty picked, and the question asks to compare them."""
    return MIN_DOCUMENTS <= int(selected_count or 0) <= MAX_DOCUMENTS and bool(_ASKS.search(question or ""))


def over_limit_notice(question: str, selected_count: int) -> str | None:
    """The notice when more than twenty papers are picked and a comparison is asked (review B4): no silent ordinary answer."""
    if int(selected_count or 0) > MAX_DOCUMENTS and _ASKS.search(question or ""):
        return (f"You picked {selected_count} documents. A comparison takes up to {MAX_DOCUMENTS}: pick {MAX_DOCUMENTS} or fewer to "
                "compare them. This answer is an ordinary one, not a comparison.")
    return None


# ------------------------------------------------------------------ what was read, by code


def _papers(ids: list[str]) -> list[dict]:
    marks = ",".join("?" * len(ids))
    rows = connect().execute(
        f"""SELECT d.id, d.filename, d.status, d.page_count, d.sha256, c.title, c.revision, c.document_number
            FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id
            WHERE d.id IN ({marks})""",
        ids,
    ).fetchall()
    return [dict(r) for r in rows]


def display_name(paper: dict) -> str:
    if paper.get("_name"):
        return str(paper["_name"])
    title = str(paper.get("title") or "").strip()
    if title:
        return title
    return str(paper.get("filename") or paper["id"]).rsplit(".", 1)[0]


def name_papers(papers: list[dict]) -> None:
    """Two papers with one name are told apart (review B2): by their revision, else by their label (D2)."""
    names: dict[str, list[dict]] = {}
    for p in papers:
        names.setdefault(display_name(p).lower(), []).append(p)
    for same in names.values():
        if len(same) < 2:
            continue
        revisions = [str(p.get("revision") or "").strip() for p in same]
        unique = all(revisions) and len(set(revisions)) == len(revisions)
        for p, rev in zip(same, revisions, strict=True):
            p["_name"] = f"{display_name(p)} (revision {rev})" if unique else f"{display_name(p)} ({p['label']})"


def _state(status: str) -> str:
    """"ready" (searchable), "not readable" (finished with nothing searchable) or "still being read"."""
    from . import states

    if status in states.ANSWERABLE_STATES:
        return "ready"
    return "not readable" if status in states.TERMINAL_STATES else "still being read"


def page_texts(document_id: str, approximate: set[int] | None = None) -> dict[int, str]:
    """{page: the AUTHOR's text}: the page's own text where it was extracted, else the searchable passages that start on it (a page
    rebuilt from passages: its number is approximate, added to `approximate`). Never a picture reading (`readings`): an AI's words
    are not the page's (review A2 of 3ae52368)."""
    conn = connect()
    out: dict[int, str] = {}
    for r in conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,)):
        if str(r["text"] or "").strip():
            out[int(r["page_no"])] = str(r["text"])
    by_page: dict[int, list[str]] = {}
    for r in conn.execute(
        "SELECT page_start, text FROM chunks WHERE document_id = ? AND retrievable = 1 ORDER BY ordinal", (document_id,)
    ):
        if r["page_start"] is not None and int(r["page_start"]) not in out:
            by_page.setdefault(int(r["page_start"]), []).append(str(r["text"] or ""))
    for page, texts in by_page.items():
        out[page] = "\n".join(texts)
        if approximate is not None:
            approximate.add(page)
    return dict(sorted(out.items()))


def readings(document_id: str) -> dict[int | None, str]:
    """{page or None (its place was not found): the stored picture readings, each under its label}. Kept apart from the page text."""
    try:
        # each reading whole and under its label ("AI reading of the picture, to be checked" for a page read as a picture)
        out: dict[int | None, list[str]] = {}
        for hit in part_search.readings_of(connect(), document_id, {document_id}, full=True):
            out.setdefault(hit["page_no"], []).append(f"{hit['label']}\n{hit['text']}")
        return {page: "\n".join(lines) for page, lines in out.items()}
    except Exception as exc:  # noqa: BLE001 - a comparison is never stopped by the parts store
        log.info("documents compare: picture readings not read (%s)", type(exc).__name__)
        return {}


def unread_pages(document_id: str) -> list[int]:
    """Pages with no searchable text that are not blank (the page ledger): never read, so nothing on them is compared."""
    rows = connect().execute(
        """SELECT page_no FROM page_ledger WHERE document_id = ?
             AND index_status NOT IN ('retrievable', 'excluded')
             AND NOT (native_status = 'empty' AND ocr_status = 'not_required') ORDER BY page_no""",
        (document_id,),
    ).fetchall()
    return [int(r["page_no"]) for r in rows]


def ranges(pages: list[int]) -> str:
    """[1, 2, 3, 7] -> "1-3, 7"."""
    runs: list[list[int]] = []
    for p in sorted(set(pages)):
        if runs and runs[-1][1] == p - 1:
            runs[-1][1] = p
        else:
            runs.append([p, p])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)


# ------------------------------------------------------------------ values compared by code

_LABEL_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9/]*")
_TOPIC_WORD = re.compile(r"[A-Za-z][A-Za-z/]*")
#: Filler words of a label. A limit word (maximum, minimum) is NOT filler: "maximum temperature" and "minimum temperature" are two
#: labels (review A3); its short forms are read as the word.
_LABEL_STOP = frozenset(
    "a an the of is are be shall should must will to at for in on by with as and or per its this that which "
    "not more less than greater lower higher least approx approximately about".split()
)
_LIMIT_FORMS = {"max": "maximum", "min": "minimum", "maximum": "maximum", "minimum": "minimum"}
_LIMIT_WORDS = re.compile(r"\b(?:max(?:imum)?|min(?:imum)?|not\s+(?:more|less|greater|lower)\s+than|at\s+(?:least|most)|up\s+to)\b|[<>≤≥]",
                          re.IGNORECASE)  # fmt: skip


def label_key(text: str) -> str:
    """The label's words, lower case, without filler words: "Design Pressure :" and "design pressure is" are one label."""
    words = [_LIMIT_FORMS.get(w.lower().strip("/"), w.lower().strip("/")) for w in _LABEL_WORD.findall(text or "")]
    words = [w for w in words if w and w not in _LABEL_STOP]
    return " ".join(words[-6:])


def _value_row(label: str, m: claims.Measurement, page: int, quote: str, source: str, limit: str | None) -> dict | None:
    key = label_key(label)
    if not key or not re.search(r"[a-z]{3}", key):
        return None
    return {
        "key": key, "label": " ".join(label.split()).strip(" :=|-–"), "value": m.raw_value, "unit": m.raw_unit,
        "normalized_value": m.normalized_value, "normalized_unit": m.normalized_unit, "reference": m.reference,
        "limit": limit, "page": page, "quote": _quote(quote), "source": source,
    }  # fmt: skip


def _limit_word(text: str) -> str:
    """One word for one limit: "Max." and "Maximum" are the same limit (review A3 of 448cdd77)."""
    word = " ".join(text.lower().rstrip(".").split())
    return _LIMIT_FORMS.get(word, word)


def _quote(text: str, limit: int = 300) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit].rstrip() + " [cut]"


#: A gauge or absolute mark printed after the unit ("10 bar(g)", "10 bar a"), which the unit reader does not keep (review A3).
_MARK_AFTER = re.compile(
    r"(?:[ \t]{0,3}\([ \t]{0,3}(g|a|abs|absolute|gauge)[ \t]{0,3}\)|[ \t](abs|absolute|gauge)\b\.?|[ \t]([ga])\b(?![ \t]*+[A-Za-z]))",
    re.IGNORECASE,
)
#: A limit word printed AFTER the value ("16 barg max", "80 degC (minimum)"), read as the word before it would be (review of #2258).
_LIMIT_AFTER = re.compile(r"[ \t]*+[(\[]?[ \t]*+(max(?:imum)?|min(?:imum)?)\b\.?", re.IGNORECASE)


#: A bare number joined to the value before its unit ("10 to 16 barg", "20 / 16 barg", "10-16 barg", "10 ~ 16 barg"): the unit
#: reader sees only the last number, so the value is a range or a list and is never compared (review of #2258).
_RANGE_BEFORE = re.compile(r"(?<![\w.])\d{1,12}+(?:[.,]\d{1,12}+)?+[ \t]{0,3}(?:to|/|-|~|\u2013|\u2014)[ \t]{0,3}$", re.IGNORECASE)


def _measure(line: str, context: str | None = None, ranges: list | None = None) -> tuple[claims.Measurement, str, str | None] | None:
    """The ONE measured value printed in `line`, as the page prints it: (the measurement with any gauge or absolute mark printed
    after its unit, the text before it, its limit word read before or just after it). None when the line holds none or several,
    or when the value is a range or a list (`ranges` is told). With `context` (the page line a quote sits on), the value is found
    in it and its mark, limit word and range are read there, not only inside the quote."""
    found = claims.extract_measurements(line)
    if len(found) != 1:
        return None
    m = found[0]
    line = context if context is not None else line
    # where THIS measurement stands: its value followed by its own unit (never the first copy of the number elsewhere in the line)
    place = list(re.finditer(rf"(?<![\w.]){re.escape(m.raw_value)}\s*{re.escape(m.raw_unit)}", line))
    if len(place) != 1:
        return None
    before, end = line[: place[0].start()], place[0].end()
    if _RANGE_BEFORE.search(before[-40:]):
        if ranges is not None:
            ranges.append(m.raw_value)
        return None
    mark = _MARK_AFTER.match(line, end) if m.dimension == "pressure" else None  # "6 in a" is no absolute mark
    if mark:
        end = mark.end()
        if m.reference is None:
            letter = next(g for g in mark.groups() if g).lower()[0]
            m = claims.Measurement(m.raw_value, m.raw_unit + f"({letter})", m.normalized_value, m.normalized_unit, m.comparator,
                                   "gauge" if letter == "g" else "absolute")  # fmt: skip
    limit = _LIMIT_WORDS.search(before)
    after = _LIMIT_AFTER.match(line[end : end + 40]) if limit is None else None
    word = limit.group(0) if limit else after.group(1) if after else None
    return m, before, (_limit_word(word) if word else (m.comparator or None))


def values_on_page(page: int, text: str, ranges: list | None = None) -> list[dict]:
    """Every line of the page that prints ONE value with a unit after a short label: {key, label, value, unit, normalised ...}."""
    out = []
    for line in re.split(r"\n|\s\|\s|\t", text or ""):
        line = line.strip()
        if not line or len(line) > 200 or line.startswith("["):
            continue
        measured = _measure(line, ranges=ranges)
        if measured is None or not measured[1].strip():
            continue
        m, before, limit = measured
        row = _value_row(before, m, page, line, "page text", limit)
        if row is not None and 1 <= len(row["key"].split()) <= 6:
            out.append(row)
    return out


def datasheet_values(document_id: str, allowed: frozenset[str]) -> list[dict]:
    """The fields already read from a datasheet (field, value, unit, page), as value rows; none for another kind of paper."""
    from . import datasheets

    try:
        facts = datasheets.list_facts(document_id, allowed_document_ids=allowed)
    except Exception as exc:  # noqa: BLE001 - a paper with no datasheet record is compared from its pages
        log.info("documents compare: no datasheet fields (%s)", type(exc).__name__)
        return []
    out = []
    for f in facts:
        if f.get("is_blank") or f.get("page") is None:
            continue
        raw_value = str(f.get("raw_value") or f.get("field_value") or "").strip()
        raw_unit = str(f.get("raw_unit") or f.get("unit") or "").strip()
        if not raw_value or not raw_unit:
            continue
        label = str(f.get("field_label") or f.get("field_name") or "")
        try:
            m = claims.normalise(raw_value, raw_unit)
        except ValueError:  # an unknown unit (`claims.UnknownUnit`): shown, never compared
            m = claims.Measurement(raw_value, raw_unit, None, None, None)
        row = _value_row(label, m, int(f["page"]), f"{label}: {raw_value} {raw_unit}", "datasheet field", m.comparator)
        if row is not None:
            out.append(row)
    return out


#: Words of a label that names an IDENTIFIER, not a measured property: a document or drawing number, a tag, an item, a revision, a
#: sheet, a date. A value printed after such a label is never counted as a value compared by code unless the question itself names
#: that word (found on live, 15 Dec 2026: "7 values compared by code" were document numbers and ratings the question did not ask
#: about, while the design pressures it did ask about were missed).
IDENTIFIER_WORDS = frozenset(
    "no nos nr number numbers doc docs document documents drawing drawings dwg tag tags item items rev revision revisions sheet "
    "sheets page pages project job po order ref reference serial model code id file issue version date dated figure fig table "
    "clause section note notes contract spec specification standard".split()
)
#: Units that count things or name an identifier, never a measurement: a plain number after one is not compared.
_COUNT_UNITS = frozenset({"no", "no.", "nos", "nos.", "nr", "nr.", "number", "rev", "rev.", "#no"})


_CODE_TOKEN = re.compile(r"^(?=[a-z0-9/]{1,12}$)(?:[a-z/]{1,3}|[a-z/]*\d[a-z0-9/]*)$")


def is_identifier(key: str, topic: set[str]) -> bool:
    """The label is MAINLY an identifier (a document number, tag, revision, ...): its last word is an identifier word, or only codes
    follow the last one ("doc number zq"); and the question does not ask about that word. "Standard flow rate", "sheet thickness",
    "no load current" or "note 2 maximum temperature" name a measured property and are compared (review of #2258)."""
    words = str(key or "").split()
    at = [i for i, w in enumerate(words) if w in IDENTIFIER_WORDS]
    if not at or (set(words) & IDENTIFIER_WORDS & set(topic or ())):
        return False
    return all(_CODE_TOKEN.match(w) for w in words[at[-1] + 1 :])


def _measured_unit(unit: str) -> bool:
    """A printed unit that can stand for a measurement: it holds a letter or a percent sign and is not a counting word."""
    folded = " ".join(str(unit or "").lower().split())
    return bool(re.search(r"[a-z%°µ]", folded)) and folded not in _COUNT_UNITS


def _plain_number(raw: str) -> float | None:
    value = claims.parse_value(str(raw or ""))  # None when it is not one plain number: then it is not compared
    return float(value) if isinstance(value, (int, float)) else None


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= SAME_TOLERANCE * max(abs(a), abs(b), 1e-12)


def compare_values(rows_by_paper: dict[str, list[dict]]) -> list[dict]:
    """One row per label printed in two or more papers: each paper's value(s), and the code's decision. A paper's first source wins
    a label (datasheet fields before page text); several different values of one label in one paper are kept and not compared."""
    labels: dict[str, dict[str, list[dict]]] = {}
    for paper, rows in rows_by_paper.items():
        for r in rows:
            labels.setdefault(r["key"], {}).setdefault(paper, []).append(r)
    out = []
    for key, by_paper in labels.items():
        if len(by_paper) < 2:
            continue
        cells, why = {}, None
        for paper, rows in by_paper.items():
            first_source = rows[0]["source"]
            rows = [r for r in rows if r["source"] == first_source]
            distinct = []
            for r in rows:
                if not any(r["value"] == d["value"] and r["unit"] == d["unit"] for d in distinct):
                    distinct.append(r)
            cells[paper] = distinct
        flat = [c for cs in cells.values() for c in cs]
        if any(len(cs) > 1 for cs in cells.values()):
            status, why = "cannot_compare", "one paper prints more than one value for this label"
        elif any(c["normalized_value"] is None for c in flat):
            # a unit the converter does not hold is still compared when every paper prints the SAME unit and a plain number
            plain = [_plain_number(c["value"]) for c in flat]
            if (len({c["unit"] for c in flat}) == 1 and all(v is not None for v in plain) and len({c["limit"] for c in flat}) == 1
                    and _measured_unit(flat[0]["unit"])):
                status = "same" if all(v == plain[0] for v in plain) else "different"
            else:
                status, why = "cannot_compare", "a unit the code cannot convert"
        elif len({c["normalized_unit"] for c in flat}) > 1:
            status, why = "cannot_compare", "the values are different kinds of quantity"
        elif len({c["reference"] for c in flat}) > 1:
            stated = {c["reference"] for c in flat}
            status, why = "cannot_compare", (
                "the reference (gauge or absolute) is not stated in every paper" if None in stated
                else "gauge and absolute values are not compared")
        elif len({c["limit"] for c in flat}) > 1:
            status, why = "cannot_compare", "one paper states a limit (such as maximum) and another a plain value"
        elif len({c["unit"] for c in flat}) == 1 and all(_plain_number(c["value"]) is not None for c in flat):
            # the same unit printed in every paper: the printed numbers are compared exactly (review A3: 10.00 against 10.04 differ)
            first = _plain_number(flat[0]["value"])
            status = "same" if all(_plain_number(c["value"]) == first for c in flat) else "different"
        else:
            first = flat[0]["normalized_value"]
            status = "same" if all(_same(first, c["normalized_value"]) for c in flat) else "different"
            # said on the screen: converted units are compared within a tolerance, never exactly (review A4 of 448cdd77)
            why = f"different units, converted and compared within {SAME_TOLERANCE:.1%}"
        if status == "cannot_compare" and not any(len(cs) > 1 for cs in cells.values()):
            # the cells that CAN be compared with each other (same kind, same gauge or absolute, same limit word) still are:
            # "16 barg" and "1600 kPag" are the same even when a third paper prints "16 bara"
            groups: dict[tuple, list[dict]] = {}
            for c in flat:
                if c["normalized_value"] is not None:
                    groups.setdefault((c["normalized_unit"], c["reference"], c["limit"]), []).append(c)
            for group in groups.values():
                if len(group) >= 2:
                    same = all(_same(group[0]["normalized_value"], c["normalized_value"]) for c in group)
                    why += f"; {len(group)} of the values can be compared with each other and are {'the same' if same else 'different'}"
        label = max((c["label"] for c in flat), key=len)
        out.append({"key": key, "label": label, "status": status, "why": why, "cells": cells})
    order = {"different": 0, "cannot_compare": 1, "same": 2}
    out.sort(key=lambda r: (order[r["status"]], -len(r["cells"]), r["key"]))
    return out


# ------------------------------------------------------------------ the material for the model, packed honestly


def _topic_words(question: str) -> set[str]:
    text = _ASKS.sub(" ", question or "")
    words = {w.lower() for w in _TOPIC_WORD.findall(text) if len(w) >= 3}
    filler = {"these", "those", "documents", "document", "papers", "paper", "selected", "files", "file", "between", "what",
              "where", "which", "how", "they", "them", "please", "all", "each", "other", "with", "and", "the", "for", "show",
              "tell", "list", "give", "does", "say", "says", "about", "points", "point", "against", "from", "their"}  # fmt: skip
    return words - filler - _LABEL_STOP


def _block(paper: dict, page: int | None, text: str, approximate: set[int]) -> str:
    if page is None:
        return f"--- readings of pictures, page not found ---\n{text.strip()}"
    note = " (page number approximate)" if page in approximate else ""
    return f"--- page {page}{note} ---\n{text.strip()}"


def pack(papers: list[dict], texts: dict[str, dict[int, str]], budget: int, topic: set[str],
         read: dict[str, dict] | None = None, approx: dict[str, set[int]] | None = None) -> tuple[str, dict[str, dict]]:  # fmt: skip
    """The model's material, never longer than `budget` characters (review A5 of 3ae52368: the local window is real): each paper under
    its label with an equal share, whole pages in order (pages naming the subject first), each page's picture readings under their
    own label after its text, readings with no page in a block of their own. A page is never cut silently: when not even one fits,
    its start is given with a mark. Returns the material and, per paper, the pages given, left out and cut."""
    read, approx = read or {}, approx or {}
    heads = {}
    for paper in papers:
        pages = texts[paper["id"]]
        head = f"=== {paper['label']}: {display_name(paper)}"
        if paper.get("revision"):
            head += f" (revision {paper['revision']})"
        heads[paper["id"]] = head + f"; {paper.get('page_count') or len(pages)} pages ==="
    share = max(0, (budget - sum(len(h) + 3 for h in heads.values())) // max(1, len(papers)))
    blocks, given = [], {}
    for paper in papers:
        pid, pages, readings_of = paper["id"], texts[paper["id"]], read.get(paper["id"], {})
        full = {p: pages[p] + (("\n" + readings_of[p]) if p in readings_of else "") for p in pages}
        full.update({p: t for p, t in readings_of.items() if p is not None and p not in full})
        order = sorted(full, key=lambda p: (not any(w in full[p].lower() for w in topic), p)) if topic else sorted(full)
        if None in readings_of:
            order.append(None)
            full[None] = readings_of[None]
        used, chosen, cut, body = 0, [], None, []
        for p in order:
            piece = _block(paper, p, full[p], approx.get(pid, set()))
            if used + len(piece) + 1 <= share:
                chosen.append(p)
                used += len(piece) + 1
        if not chosen and order and share > 200:
            cut = order[0]
            mark = "\n[page cut here: the rest of this page did not fit]"
            body.append(_block(paper, cut, full[cut], approx.get(pid, set()))[: share - len(mark) - 1] + mark)
        body = [_block(paper, p, full[p], approx.get(pid, set())) for p in sorted(chosen, key=lambda p: (p is None, p or 0))] + body
        blocks.append(heads[pid] + "\n" + "\n".join(body))
        given[pid] = {"given": sorted(p for p in chosen if p is not None),
                      "left_out": sorted(p for p in set(full) - set(chosen) - {cut} if p is not None),
                      "cut": [cut] if cut is not None else []}  # fmt: skip
    return "\n\n".join(blocks), given


SYSTEM_PROMPT = """You compare engineering documents for an engineer and a manager. Use ONLY the documents in the material.
Each document is labelled D1, D2, ... and each of its pages "--- page N ---".
Compare them on what the reader asks about; with no subject named, on what matters most to an engineer: scope, design values,
materials, requirements, dates and revisions.
- "agree": points on which two or more documents say the same thing.
- "differ": points on which documents say different things (a different value, requirement, material, revision or scope).
Every point quotes AT LEAST TWO documents: for each, the label ("D2"), the page number and a short EXACT quote copied word for word
from that page (5 to 30 words). A quote that is not word for word on its page is removed, and so is a point left with fewer than two.
Never say a document "does not mention" something: compare only what you can quote.
Text under a label like "[picture 2, read from its picture ..., AI, to be checked]" is an AI's reading of a picture, not the
author's words: read it to understand a drawing, but NEVER quote it; quote only the documents' own text.
At most 12 points in each list. Plain words; name a document by its label (D1).
- "values": the SAME quantity (the same property of the same item, such as the design pressure of the vessel) printed in two or more
  documents, whatever words label it in each. "quantity" names it; for each document give the label, the page, a short EXACT quote
  from that page holding the value (3 to 30 words) and "value": the number and its unit exactly as printed ("16 barg"). Only
  measured values with a unit; never a document number, tag, revision, date or other identifier unless the question asks about it.
  You only say which values are the same quantity: code finds each quote and compares the values. At most 20."""

_POINTS = {
    "type": "array",
    "items": {
        "type": "object",
        "required": ["point", "sources"],
        "properties": {
            "point": {"type": "string"},
            "sources": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["doc", "page", "quote"],
                    "properties": {"doc": {"type": "string"}, "page": {"type": "integer"}, "quote": {"type": "string"}},
                },
            },
        },
    },
}
_PAIRS = {
    "type": "array",
    "items": {
        "type": "object",
        "required": ["quantity", "sources"],
        "properties": {
            "quantity": {"type": "string"},
            "sources": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["doc", "page", "quote", "value"],
                    "properties": {"doc": {"type": "string"}, "page": {"type": "integer"}, "quote": {"type": "string"},
                                   "value": {"type": "string"}},
                },
            },
        },
    },
}  # fmt: skip
SCHEMA = {"type": "object", "required": ["agree", "differ"], "properties": {"agree": _POINTS, "differ": _POINTS, "values": _PAIRS}}
#: W19 P9-2 (CHAT_ANSWER_SHAPE_ENABLED on, the visual grammar on, Claude through the connected app): the comparison may carry
#: visuals AS DATA, objects of the one grammar; code links each to the quotes it kept (its "sources") and the server's number
#: check looks for every stated number in those quotes. The local engine is never told the grammar (its small window).
SCHEMA_VISUALS = {**SCHEMA, "properties": {**SCHEMA["properties"], "visuals": {"type": "array", "items": {"type": "object"}}}}
VISUALS_LINE = """
- "visuals" (optional): when a table or chart of the compared values answers better than the lists, objects of the VISUALS rules
  below, of values your points quote; leave their "sources" out (code links them to the quotes it keeps)."""


# ------------------------------------------------------------------ the quote check


def _squash(text: str) -> str:
    return " ".join(str(text or "").replace("“", '"').replace("”", '"').replace("’", "'").split()).casefold()


def on_page(quote: str, page_text: str) -> bool:
    want = _squash(quote)
    return bool(want) and want in _squash(page_text)


_DOC_LABEL = re.compile(r"\bD(\d{1,2})\b")


#: The shortest quote code stands a point on (review A4 of 3ae52368): fewer words are found almost anywhere.
MIN_QUOTE_WORDS = 5


def _locate(quote: str, pages: dict, page) -> object:
    """The page whose text holds the quote: the page given, else the one other page that holds it; None: none or several."""
    if page in pages and on_page(quote, pages[page]):
        return page
    hits = [p for p, t in pages.items() if p is not None and on_page(quote, t)]
    return hits[0] if len(hits) == 1 else None


def check_points(raw: list, papers_by_label: dict[str, dict], texts: dict[str, dict[int, str]]) -> tuple[list[dict], dict[str, int]]:
    """The points whose quotes stand on their pages in two or more papers, with any page corrected by code; and what was dropped. A
    quote is a source only where it stands in the AUTHOR's page text; one found only in a picture reading (an AI's words, context
    only: owner's decision of 2 Dec 2026), or nowhere, is not a source."""
    kept, dropped = [], {"quote_not_found": 0, "fewer_than_two": 0, "number_not_quoted": 0, "malformed": 0}
    for item in (raw or [])[:MAX_POINTS]:
        if not isinstance(item, dict) or not isinstance(item.get("point"), str) or not isinstance(item.get("sources"), list):
            dropped["malformed"] += 1
            continue
        good = []
        for s in item["sources"]:
            if not isinstance(s, dict):
                continue
            paper = papers_by_label.get(str(s.get("doc") or "").strip().upper())
            quote = str(s.get("quote") or "").strip().strip('"')
            if paper is None or len(quote.split()) < MIN_QUOTE_WORDS:
                continue
            try:
                page = int(s.get("page"))
            except (TypeError, ValueError):
                page = None
            # only the AUTHOR's page text is a source: a picture reading is context, never quoted as a claim (owner, 2 Dec 2026)
            found = _locate(quote, texts.get(paper["id"], {}), page)
            if found is None:
                continue
            if not any(g["document_id"] == paper["id"] and _squash(g["quote"]) == _squash(quote) for g in good):
                good.append({"label": paper["label"], "document_id": paper["id"], "page": found, "quote": quote})
        if len(good) < len(item["sources"]) and len({g["document_id"] for g in good}) < 2:
            dropped["quote_not_found"] += 1
            continue
        if len({g["document_id"] for g in good}) < 2:
            dropped["fewer_than_two"] += 1
            continue
        point = " ".join(item["point"].split())
        # the summary's own number check (`synthesis.first_unsupported_value`): a figure in the point must stand in one of its quotes
        bare = _DOC_LABEL.sub(" ", point)
        held = set().union(*(synthesis.span_numbers(g["quote"]) for g in good))
        if synthesis.first_unsupported_value(bare, held) is not None:
            dropped["number_not_quoted"] += 1
            continue
        kept.append({"point": point, "sources": good})
    return kept, dropped


# ------------------------------------------------------------------ values the AI paired, compared by code

#: The most value pairs of the AI's that code checks; the shortest quote that holds a value.
MAX_PAIRS = 20
MIN_VALUE_QUOTE_WORDS = 3
#: Said on every row the AI paired: the pairing is the AI's reading, the comparison is code's (REVIEW.md, 7 Dec 2026: page text
#: cannot prove which printed value belongs to a field, so code never pairs by guess; the AI pairs, code calculates).
PAIRED_BY_AI = "paired by the AI as one quantity, to be checked"


def check_pairs(raw: list, papers_by_label: dict[str, dict], texts: dict[str, dict[int, str]],
                topic: set[str]) -> tuple[list[dict], int]:  # fmt: skip
    """The AI's value pairs that stand: each value printed in its quote, each quote on its page (or the one other page that holds
    it), one measured value with a unit, two or more papers, never an identifier the question does not ask about. Each pair is
    compared by code (`compare_values`) and returned as a value row marked "paired": "ai"; with the count of pairs dropped."""
    out, dropped = [], 0
    for item in (raw or [])[:MAX_PAIRS]:
        if not isinstance(item, dict) or not isinstance(item.get("quantity"), str) or not isinstance(item.get("sources"), list):
            dropped += 1
            continue
        quantity = " ".join(item["quantity"].split())[:80]
        key = label_key(quantity)
        if not key or is_identifier(key, topic):
            dropped += 1
            continue
        by_paper: dict[str, list[dict]] = {}
        for s in item["sources"]:
            if not isinstance(s, dict):
                continue
            paper = papers_by_label.get(str(s.get("doc") or "").strip().upper())
            quote = str(s.get("quote") or "").strip().strip('"')
            value = " ".join(str(s.get("value") or "").split())
            if paper is None or not value or len(quote.split()) < MIN_VALUE_QUOTE_WORDS:
                continue
            try:
                page = int(s.get("page"))
            except (TypeError, ValueError):
                page = None
            found = _locate(quote, texts.get(paper["id"], {}), page)
            if found is None or paper["id"] in by_paper:
                continue
            # the value, its unit, its gauge or absolute mark and its limit word are read from the QUOTE as the page prints it,
            # never from the AI's `value`; the AI's number only has to be the one value the quote holds (review of #2258)
            flat = " ".join(quote.split())[:400]
            measured = _measure(flat, context=_line_of(flat, texts.get(paper["id"], {}).get(found, "")))
            number = _AI_NUMBER.search(value)
            if measured is None or number is None or _plain_number(measured[0].raw_value) != _plain_number(number.group(0)):
                continue
            row = _value_row(quantity, measured[0], found, quote, "paired by the AI", measured[2])
            if row is None or not _measured_unit(row["unit"]):
                continue
            row.update({"key": f"ai{len(out)}:{key}", "label": quantity, "quote": _quote(quote), "source": "paired by the AI"})
            by_paper[paper["id"]] = [row]
        if len(by_paper) < 2:
            dropped += 1
            continue
        compared = compare_values(by_paper)
        if len(compared) != 1:
            dropped += 1
            continue
        row = compared[0]
        row["why"] = PAIRED_BY_AI + (f"; {row['why']}" if row["why"] else "")
        row["paired"] = "ai"
        row["key"] = key
        out.append(row)
    return out, dropped


def _line_of(quote: str, page_text: str) -> str:
    """The page line the quote sits on, at most 200 characters either side of it (the quote itself when it spans lines)."""
    want = quote.casefold()
    for line in re.split(r"\n|\s\|\s|\t", page_text or ""):
        flat = " ".join(line.split())
        at = flat.casefold().find(want)
        if at >= 0:
            return flat[max(0, at - 200) : at + len(quote) + 200]
    return quote


#: The number the AI gives as the value ("16 barg" -> "16"): it must be the one value its quote prints.
_AI_NUMBER = re.compile(r"(?<![\w.])\d{1,12}+(?:[.,]\d{1,12}+)?+")


def _cells_signature(row: dict) -> frozenset:
    return frozenset((pid, c["page"], c["value"], c["unit"]) for pid, cs in row["cells"].items() for c in cs)


# ------------------------------------------------------------------ the model


APP_NOT_CONNECTED = (
    "The Claude app is not connected, so Claude did not compare these documents. To compare them here, choose The AI on this "
    "computer under Answered by: nothing is sent then."
)
#: The same, under Claude-only reasoning (owner, 16 Dec 2026): the AI on this computer is not offered instead.
APP_NOT_CONNECTED_CLAUDE_ONLY = (
    "The Claude app is not connected, so Claude did not compare these documents. Connect Claude and ask again: the AI on this "
    "computer does not answer instead."
)


def _engine(model: str | None):
    """The engine the reader chose: Claude ONLY through the connected Claude app (USD 0); never the paid API, which is not authorized
    for a comparison (review A6 of 3ae52368): with the app not connected, (None, "claude", APP_NOT_CONNECTED). Else the local model."""
    from . import chat_model, claude_host, claude_only, reasoning_provider as rp

    if model == chat_model.CLAUDE:
        if claude_host.ready(claude_host.CHAT)[0]:
            return claude_host.HostProvider(claude_host.CHAT, step=chat_model.CHAT_STEP), "claude", None
        return None, "claude", (APP_NOT_CONNECTED_CLAUDE_ONLY if claude_only.on() else APP_NOT_CONNECTED)
    if claude_only.on():  # Claude-only reasoning (owner, 16 Dec 2026): the local model does not compare
        return None, "ollama", claude_only.LOCAL_OFF_WORDS
    return rp.OllamaProvider(), "ollama", None


def _failure_words(exc: BaseException) -> str:
    """Why the AI step failed, in plain words; a timeout of the Claude app names the time it was given (review A6)."""
    from . import chat_model, claude_host
    from .config import settings

    if isinstance(exc, claude_host.HostRefused) and "in time" in str(exc):
        minutes = min(float(settings.claude_host_task_timeout_seconds), claude_host.MAX_TIMEOUT) / 60
        return f"the Claude app did not answer within {minutes:g} minutes"
    return chat_model.fallback_words(exc) or "the AI did not answer"


def _ask(engine, provider: str, system: str, prompt: str, shaped: bool = False) -> tuple[str, str | None, float | None]:
    from . import chat_stream, reasoning_provider as rp
    from .claude_host import HostProvider
    from .config import settings

    claude = provider == "claude"
    packet = rp.Packet(
        prompt=prompt, system=system, num_ctx=settings.num_ctx if not claude else 200_000,
        num_predict=4000 if claude else LOCAL_ANSWER_TOKENS, temperature=0.0, json_schema=SCHEMA_VISUALS if shaped else SCHEMA,
        step="chat", prompt_version=PROMPT_VERSION + ("-shape" if shaped else ""),
    )  # fmt: skip
    if isinstance(engine, HostProvider):
        turn = chat_stream.current()
        response = engine.reason(packet, cancel=turn.cancel if turn is not None else None)
    else:
        response = engine.reason(packet)
    return response.text or "", response.model_tag, response.cost_usd


def _parse(text: str) -> dict | None:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```\w*\s*|\s*```$", "", text)
    try:
        value = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            value = json.loads(text[start : end + 1])
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


# ------------------------------------------------------------------ the answer


def _refused(question: str, reason: str, started: float, *, provider: str = "ollama", comparison: dict | None = None) -> dict:
    return {
        "question": question, "answer_type": "insufficient_evidence", "answer": None, "reason": reason, "passages": [],
        "cited": [], "provider": provider, "notices": [reason], "retrieval_mode": "documents_compare", "reranked": False,
        "candidates_considered": 0, "seconds": time.monotonic() - started, "timings": {}, "comparison_why": reason,
        **({"document_comparison": comparison} if comparison else {}),
    }  # fmt: skip


def compare(question: str, document_ids, *, allowed_document_ids: frozenset[str], model: str | None = None, generate=None) -> dict:
    """The comparison of the picked papers (see the module doc). `generate(system, prompt) -> (text, model_tag)` replaces the
    engine (tests); otherwise the reader's choice decides it."""
    started = time.monotonic()
    result = _compare(question, document_ids, allowed_document_ids=allowed_document_ids, model=model, generate=generate,
                      started=started)  # fmt: skip
    if result.get("answer_type") != "generated" and generate is None and _claude_app_down(model):
        # Claude chosen, the app not connected: whatever stopped the comparison (an early refusal too) is said with its own reason,
        # and the turn is never handed to an answer that could reach the paid API (review A of d32ad1c8)
        notices = list(result.get("notices") or [])
        result = {**result, "app_not_connected": True,
                  "notices": notices if APP_NOT_CONNECTED in notices else [*notices, APP_NOT_CONNECTED]}  # fmt: skip
    return result


def _claude_app_down(model: str | None) -> bool:
    from . import chat_model, claude_host

    return model == chat_model.CLAUDE and not claude_host.ready(claude_host.CHAT)[0]


def _compare(question: str, document_ids, *, allowed_document_ids: frozenset[str], model: str | None, generate, started: float) -> dict:
    from . import claude_approved

    picked = sorted({str(d) for d in (document_ids or ()) if d})
    allowed = frozenset(allowed_document_ids)
    if not picked or not set(picked) <= allowed:
        return _refused(question, "You may not open one of the picked documents. Pick the documents again and ask once more.", started)
    if not MIN_DOCUMENTS <= len(picked) <= MAX_DOCUMENTS:
        return _refused(question, f"Pick between {MIN_DOCUMENTS} and {MAX_DOCUMENTS} documents to compare them.", started)
    rows = {r["id"]: r for r in _papers(picked)}
    if len(rows) != len(picked):
        return _refused(question, "A picked document is no longer available.", started)
    papers, waiting, empty = [], [], []
    for n, pid in enumerate(sorted(picked, key=lambda d: (display_name(rows[d]).lower(), d)), start=1):
        paper = {**rows[pid], "label": f"D{n}"}
        state = _state(str(paper["status"] or ""))
        (papers if state == "ready" else waiting if state == "still being read" else empty).append(paper)
    name_papers(papers + waiting + empty)
    approx: dict[str, set[int]] = {p["id"]: set() for p in papers}
    texts = {p["id"]: page_texts(p["id"], approx[p["id"]]) for p in papers}
    read = {p["id"]: readings(p["id"]) for p in papers}
    unread = {p["id"]: unread_pages(p["id"]) for p in papers}
    empty += [p for p in papers if not texts[p["id"]]]
    papers = [p for p in papers if texts[p["id"]]]
    notices = [f"{display_name(p)} is still being read, so it was not compared." for p in waiting]
    notices += [f"No page of {display_name(p)} could be read, so it was not compared." for p in empty]
    if len(papers) < MIN_DOCUMENTS:
        reason = "Fewer than two of the picked documents can be read yet, so there is nothing to compare."
        return {**_refused(question, reason, started), "notices": [*notices, reason]}

    # values, by code, from every page of the AUTHOR's text (not only the pages the model is given; never a picture reading)
    values_by_paper, range_values = {}, []
    for p in papers:
        rows_p = datasheet_values(p["id"], allowed)
        for page, text in texts[p["id"]].items():
            rows_p += values_on_page(page, text, range_values)
        values_by_paper[p["id"]] = rows_p
    topic = _topic_words(question)
    # an identifier (a document number, tag, revision) is never a value compared by code unless the question asks about it
    value_rows = compare_values(values_by_paper)
    identifiers = sum(1 for r in value_rows if is_identifier(r["key"], topic))
    value_rows = [r for r in value_rows if not is_identifier(r["key"], topic)]

    # revisions and repeated files
    by_number: dict[str, list[dict]] = {}
    for p in papers:
        if str(p.get("document_number") or "").strip():
            by_number.setdefault(str(p["document_number"]).strip().upper(), []).append(p)
    revisions = [
        {"document_number": group[0]["document_number"],
         "documents": [{"label": p["label"], "document_id": p["id"], "revision": p.get("revision")} for p in group]}
        for group in by_number.values() if len(group) >= 2
    ]  # fmt: skip
    by_sha: dict[str, list[str]] = {}
    for p in papers:
        if p.get("sha256"):
            by_sha.setdefault(str(p["sha256"]), []).append(p["label"])
    same_file = [labels for labels in by_sha.values() if len(labels) >= 2]

    # the model's points
    provider_note = None
    if generate is not None:
        engine, provider, refusal = None, "test", None
    else:
        engine, provider, refusal = _engine(model)
    from .config import settings

    # the local window is real: what does not fit is said, never sent past it (review A5)
    budget = CLAUDE_MATERIAL_CHARS if provider == "claude" else max(
        0, (int(settings.num_ctx) - LOCAL_ANSWER_TOKENS - 700) * CHARS_PER_TOKEN)  # fmt: skip
    material, given = pack(papers, texts, budget, topic, read, approx)
    from . import chat_stream

    turn = chat_stream.current()
    if turn is not None:  # the streamed answer shows what is happening while the AI writes the points
        turn.emit("step", {"label": f"Compared the values of {len(papers)} documents; the AI is writing the points", "count": None,
                           "done": False})  # fmt: skip
    prompt = f"QUESTION: {question}\n\nMATERIAL:\n{material}"
    from . import chat_visual_blocks

    shaped = provider == "claude" and chat_visual_blocks.grammar_on()  # W19 P9-2: visuals as data, Claude only
    system = SYSTEM_PROMPT + VISUALS_LINE + chat_visual_blocks.visual_instructions() if shaped else SYSTEM_PROMPT
    ids = [p["id"] for p in papers]
    model_tag, cost, failure, parsed = None, None, refusal, None
    try:
        text = None  # Claude was asked and the app is not connected (`refusal`): no other AI answers in its place
        if refusal is not None:
            pass
        elif generate is not None:
            text, model_tag = generate(SYSTEM_PROMPT, prompt)
        elif provider == "claude":
            with claude_approved.per_request_consent(ids):
                text, model_tag, cost = _ask(engine, provider, system, prompt, **({"shaped": True} if shaped else {}))
        else:
            text, model_tag, cost = _ask(engine, provider, SYSTEM_PROMPT, prompt)
        if text is not None:
            parsed = _parse(text)
            if parsed is None:
                failure = "the AI's answer could not be read"
    except Exception as exc:  # noqa: BLE001 - a failed AI step is disclosed, the code's table still stands
        failure = _failure_words(exc)
        log.info("documents compare: model step failed (%s)", type(exc).__name__)

    if chat_stream.cancelled():
        return {**_refused(question, "the reader stopped the comparison", started, provider=provider), "answer_type": "cancelled"}

    by_label = {p["label"]: p for p in papers}
    by_id = {p["id"]: p for p in papers}
    agree, differ, dropped = [], [], {"quote_not_found": 0, "fewer_than_two": 0, "number_not_quoted": 0, "malformed": 0}
    if parsed is not None:
        agree, d1 = check_points(parsed.get("agree") if isinstance(parsed.get("agree"), list) else [], by_label, texts)
        differ, d2 = check_points(parsed.get("differ") if isinstance(parsed.get("differ"), list) else [], by_label, texts)
        dropped = {k: d1[k] + d2[k] for k in dropped}
    removed = sum(dropped.values())

    # the values the AI paired as one quantity (whatever words label them), each compared by code; a pair code already holds is not
    # repeated. Pairing by the AI, calculation by code (REVIEW.md, 7 Dec 2026).
    pairs_removed = 0
    if parsed is not None and isinstance(parsed.get("values"), list):
        paired, pairs_removed = check_pairs(parsed["values"], by_label, texts, topic)
        held = {_cells_signature(r) for r in value_rows}
        value_rows += [r for r in paired if _cells_signature(r) not in held]
    # the rows on the subject the question names count first; with no subject named (or none of the rows on it), every row does
    on_subject = [r for r in value_rows if topic and set(r["key"].split()) & topic]
    counted = on_subject or value_rows
    order = {"different": 0, "cannot_compare": 1, "same": 2}
    subject_ids = {id(r) for r in on_subject}
    value_rows.sort(key=lambda r: (id(r) not in subject_ids, order[r["status"]], -len(r["cells"]), r["key"]))
    hidden = max(0, len(value_rows) - MAX_VALUE_ROWS)
    value_rows = value_rows[:MAX_VALUE_ROWS]

    # passages: one per distinct quote, numbered in the order the points use them
    passages, number = [], {}

    def cite(src: dict) -> str:
        key = (src["document_id"], src["page"], _squash(src["quote"]))
        if key not in number:  # every source is the author's page text (`check_points`)
            paper = next(p for p in papers if p["id"] == src["document_id"])
            passages.append({
                "chunk_id": f"compare-{src['document_id']}-{src['page']}-{len(passages) + 1}", "document_id": src["document_id"],
                "filename": paper["filename"], "page_start": src["page"], "page_end": src["page"], "section": None,
                "text": src["quote"], "kind": "prose", "score": 0.0, "text_source": "extracted",
            })  # fmt: skip
            number[key] = len(passages)
        return f"[S{number[key]}]"

    names = {p["label"]: display_name(p) for p in papers}

    def words(point: str) -> str:
        return _DOC_LABEL.sub(lambda m: names.get(f"D{m.group(1)}", m.group(0)), point)

    lines = []
    if agree:
        lines += ["**What agrees**"] + [f"- {words(pt['point'])} " + " ".join(cite(s) for s in pt["sources"]) for pt in agree]
    if differ:
        lines += (["", "**What differs**"] if lines else ["**What differs**"]) + [
            f"- {words(pt['point'])} " + " ".join(cite(s) for s in pt["sources"]) for pt in differ
        ]

    documents = []
    for p in papers:
        g = given.get(p["id"], {"given": [], "left_out": [], "cut": []})
        documents.append({
            "label": p["label"], "document_id": p["id"], "name": display_name(p), "revision": p.get("revision"),
            "document_number": p.get("document_number"), "pages_total": p.get("page_count"), "pages_given": len(g["given"]),
            "pages_left_out": g["left_out"], "pages_cut": g["cut"], "pages_unread": unread[p["id"]],
            "pages_approximate": sorted(approx[p["id"]]),
            "picture_readings": sum(1 for h in part_search.readings_of(connect(), p["id"], allowed) if h["origin"] == part_search.AI_INTERPRETATION),
            "status": "compared",
        })  # fmt: skip
    for p in waiting + empty:
        documents.append({"label": p["label"], "document_id": p["id"], "name": display_name(p), "revision": p.get("revision"),
                          "document_number": p.get("document_number"), "pages_total": p.get("page_count"), "pages_given": 0,
                          "pages_left_out": [], "pages_cut": [], "pages_unread": [], "pages_approximate": [], "picture_readings": 0,
                          "status": "still being read" if p in waiting else "not readable"})  # fmt: skip
    documents.sort(key=lambda d: int(d["label"][1:]))

    counts = {s: sum(1 for r in counted if r["status"] == s) for s in ("same", "different", "cannot_compare")}
    shown_rows = [
        {"label": r["label"], "status": r["status"], "why": r["why"], "paired": r.get("paired", "same words"),
         "cells": [{"label": by_id[pid]["label"], "document_id": pid, "value": c["value"], "unit": c["unit"], "page": c["page"],
                    "quote": c["quote"], "source": c["source"]}
                   for pid, cs in r["cells"].items() for c in cs]}
        for r in value_rows
    ]  # fmt: skip
    compared = counts["same"] + counts["different"]
    where = "both documents" if len(papers) == 2 else "two or more of the documents"
    named = [r for r in counted if r["status"] in ("same", "different")]
    named.sort(key=lambda r: (order[r["status"]], r["label"].lower()))
    listed = ", ".join(f"{r['label']} ({'different' if r['status'] == 'different' else 'the same'})" for r in named[:6])
    listed += f" and {len(named) - 6} more" if len(named) > 6 else ""
    outside = len(value_rows) + hidden - len(counted) if on_subject else 0
    by_ai = sum(1 for r in counted if r.get("paired") == "ai")
    sentence = (  # only the rows code really compared, of the same quantity, are counted as compared (review A7); the boundary is said
        f"Compared {len(papers)} documents. {compared} value{'' if compared == 1 else 's'} printed in {where} "
        f"{'was' if compared == 1 else 'were'} compared by code ({counts['different']} different, {counts['same']} the same)"
        + (f": {listed}" if listed else "")
        + (f"; {counts['cannot_compare']} could not be compared by code" if counts["cannot_compare"] else "")
        + (f"; {outside} other shared value{'' if outside == 1 else 's'} not on the subject of the question {'is' if outside == 1 else 'are'} "
           "listed but not counted" if outside else "")
        + (f"; {hidden} more are not shown" if hidden else "")
        + ". Values are compared only when both are the same quantity: printed after the same words"
        + (f", or paired by the AI ({by_ai}, to be checked)" if by_ai else "")
        + (f"; {identifiers} shared value{'' if identifiers == 1 else 's'} after a document number, tag or revision label "
           f"{'was' if identifiers == 1 else 'were'} not compared" if identifiers else "") + ". "
        + (f"The AI's points: {len(agree)} agree, {len(differ)} differ." if parsed is not None else
           f"No points were written: {failure}.")
    )  # fmt: skip
    comparison = {
        "documents": documents, "values": shown_rows, "values_hidden": hidden, "revisions": revisions, "same_file": same_file,
        "points": {"agree": len(agree), "differ": len(differ), "removed": removed, "removed_why": dropped},
        "pairs_removed": pairs_removed, "identifiers_not_compared": identifiers, "ranges_not_compared": len(range_values),
        "engine": provider, "sentence": sentence, "values_compared": compared,
    }  # fmt: skip

    for d in documents:
        if d["pages_unread"]:
            word = "Page" if len(d["pages_unread"]) == 1 else "Pages"
            notices.append(f"{word} {ranges(d['pages_unread'])} of {d['name']} could not be read; nothing on them is compared.")
        if d["pages_approximate"]:
            notices.append(f"Page numbers of {d['name']} are approximate on page(s) {ranges(d['pages_approximate'])}: they were "
                           "rebuilt from the searchable text.")
        if d["status"] == "compared" and (d["pages_left_out"] or d["pages_cut"]):
            notices.append(
                f"Only part of {d['name']} fitted what the AI can read at once: {d['pages_given']} of {len(texts[d['document_id']])} read pages "
                "were given to it to write the points" + (f", and page {d['pages_cut'][0]} was cut with a mark" if d["pages_cut"] else "")
                + ". The values table covers every read page."
            )  # fmt: skip
    for r in revisions:
        notices.append("These may be revisions of one document: " + ", ".join(
            f"{names[d['label']]} (revision {d['revision'] or 'not stated'})" for d in r["documents"]) + ".")
    for labels in same_file:
        notices.append("The same file was picked more than once: " + ", ".join(names[x] for x in labels) + ".")
    if range_values:
        notices.append(f"{len(range_values)} value(s) printed as a range or a list (such as 10 to 16) were not compared by code.")
    if pairs_removed:
        notices.append(f"{pairs_removed} value pair(s) named by the AI were not compared: a quote or value was not found on its page, "
                       "it was not one measured value with a unit, it named fewer than two documents, or it was an identifier.")
    if removed:
        notices.append(f"{removed} point(s) written by the AI were removed: their quotes were not found on the pages, they quoted "
                       "fewer than two documents, or they held a number none of their quotes holds.")
    if any(d["picture_readings"] for d in documents):
        notices.append(f"Some pages carry readings of pictures. Those are an AI's words, marked '{AI_MARK}', not the author's.")
    if parsed is not None:
        notices.append("What agrees and what differs is the AI's view; code only found its quotes on the pages.")
    notices.append("AI, to be checked: an engineer confirms every point before it is used. A shared label, or the AI's pairing of two "
                   "values as one quantity, does not prove two documents speak of the same item.")

    base = {
        "question": question, "passages": passages, "cited": list(range(1, len(passages) + 1)), "provider": provider,
        "model": model_tag, "retrieval_mode": "documents_compare", "reranked": False,
        "candidates_considered": sum(len(t) for t in texts.values()), "timings": {}, "truncated": False,
        "seconds": time.monotonic() - started, "document_comparison": comparison, "notices": notices,
        **({"cost_usd": cost} if cost is not None else {}), **({"provider_note": provider_note} if provider_note else {}),
    }  # fmt: skip
    if lines:
        total = len(agree) + len(differ) + removed
        on_pages = len(agree) + len(differ)  # every kept point quotes the author's page text in two papers
        answer_text = "\n".join(lines)
        if shaped and parsed is not None and isinstance(parsed.get("visuals"), list):
            # code links every visual to the quotes it kept: the server's check looks for its stated numbers in them only
            linked = [{**v, "sources": list(range(1, len(passages) + 1))} if isinstance(v, dict) else v for v in parsed["visuals"]]
            answer_text = chat_visual_blocks.place_visuals(answer_text, linked)
        return {**base, "answer_type": "generated", "answer": answer_text, "reason": None,
                "verification": {"verified": on_pages, "total": total, "method": "quotes found on their pages"}}  # fmt: skip
    if failure:
        reason = failure if failure == APP_NOT_CONNECTED else f"The AI could not write the points ({failure})."
        return {**base, "answer_type": "model_unavailable", "answer": None, "comparison_why": reason,
                "app_not_connected": failure == APP_NOT_CONNECTED,
                "reason": f"{reason} The values below were compared by code."}  # fmt: skip
    why = "No point quoted two documents on its pages."
    return {**base, "answer_type": "insufficient_evidence", "answer": None, "comparison_why": why,
            "reason": f"{why} The values below were compared by code."}  # fmt: skip
