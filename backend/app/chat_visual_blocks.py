"""Charts and diagrams in a CHAT answer (a fenced ```chart or ```diagram block of JSON) and how the answer checks pass them.

A VALID BLOCK IS SET ASIDE, ANYTHING ELSE IS TEXT. The claim checker (`answer.verify_claims`) removes an uncited sentence that
states a figure; a chart's JSON is all figures, so a chart would always be stripped. A block is set aside ONLY when it parses as a
drawable chart or diagram under the schema below AND every word in it is a short label (`_label`: at most 40 characters, at most
six words, no sentence punctuation, no judgement word such as "fails" or "reject"). Anything else - bad JSON, an unknown key, a
long title, a label that reads as a sentence - loses its fence lines and is checked as ordinary text, so an uncited claim written
inside a fence is removed exactly as one written outside it.

ONLY CHAT SETS BLOCKS ASIDE: `verify_claims(..., visual_blocks=True)` is passed by the chat callers alone; a technical-query reply
and its correction retry check every line as before.

EVERY CHAT ANSWER PATH ENDS IN `finalize` (`chat.ask`, the web turn): whatever wrote the answer, the text is normalised
(line breaks and space characters, the rule shared with the screen), a block is rebuilt there or becomes text.

THE NUMBER CHECK IS THE SERVER'S AND LIVES ONLY IN THE MESSAGE'S METADATA: every number of a block (a chart's values and points,
and any number written in its words, digits inside a tag included; a diagram's labels) is looked for in the passages the block
names (`sources`, the answer's [S1] numbers). The result goes to `visual_checks` (a list keyed by the SHA-256 of the block's body
as the server wrote it), stored with the message and returned with it. THE SCREEN NEVER READS A CHECK FROM THE BLOCK TEXT: it
shows "Checked by code" only for a block whose hash matches a server record; any other block says "AI-made, not checked". A
"check" key in the block JSON is ignored on both sides. Small numbers (0 to 10, and 100) are neither evidence nor missing.

A table is NOT set aside: each of its rows is a sentence with its own [S1 "quote"], checked as any sentence is.

ONLY THE CLAUDE CHAT LANE ASKS FOR THESE BLOCKS (`chat_claude_first`): the local model's prompt (`answer.SYSTEM_PROMPT`) and the
document comparison's prompt do not mention them.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import secrets

from . import numparse

#: THE FENCE RULE, SHARED WORD FOR WORD WITH THE SCREEN (`frontend/.../visual/visualSpec.ts`: NEWLINES, SPACES, FENCE_OPEN,
#: FENCE_CLOSE; both sides are tested on the same inputs, `frontend/.../visual/fenceCases.json`). The text is normalised first:
#: every line break (\r\n, \r, U+2028, U+2029) becomes \n and every other space character (tab, NBSP, the U+2000 spaces, U+FEFF
#: ...) becomes a plain space; then a fence is a line of "```" with optional spaces and the block's kind.
_NEWLINES = re.compile("\r\n|[\r\u2028\u2029\u0085]")
_SPACES = re.compile("[\t\v\f\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000\ufeff]")


def normalise(text: str) -> str:
    return _SPACES.sub(" ", _NEWLINES.sub("\n", text or ""))


#: The kinds of fenced block the server checks and the screen draws: THE SAME LIST as the screen's (`visualSpec.ts` BLOCK_KINDS; a
#: parity test reads both). "calc": a calculation code works out again (`chat_calc_check`, goal 6).
BLOCK_KINDS = ("chart", "diagram", "gantt", "timeline", "visual", "calc")
_KINDS = "|".join(BLOCK_KINDS)
#: The fenced blocks that may be drawn (on normalised text).
_BLOCK = re.compile(rf"^ *``` *({_KINDS}) *\n(.*?)^ *``` *$", re.DOTALL | re.MULTILINE | re.IGNORECASE)
_OPENING = re.compile(rf"^\s*```\s*({_KINDS})\s*$", re.IGNORECASE)
_OPENING_LINE = re.compile(rf"^ *``` *({_KINDS}) *$\n?", re.MULTILINE | re.IGNORECASE)

LABEL_MAX = 40
LABEL_WORDS = 6
UNIT_MAX = 20
MAX_POINTS = 200
MAX_SERIES = 8
MAX_NODES = 40
CHART_KINDS = ("bar", "line", "pie", "scatter")
_CHART_KEYS = {"type", "title", "x_label", "y_label", "unit", "labels", "series", "sources", "check", "orientation", "stacked"}
_DIAGRAM_KEYS = {"title", "direction", "nodes", "edges", "sources", "check"}

#: Sentence punctuation: . ! ? ; : (a "." between digits, as in 12.5, is a number, not a sentence end).
_SENTENCE_MARK = re.compile(r"[!?;:]|\.(?!\d)|(?<!\d)\.")
#: Words that make a label a judgement or a reasoned sentence, not a name.
_JUDGEMENT = re.compile(
    r"\b(fail(s|ed|ing|ure)?|pass(es|ed)?|reject(s|ed)?|accept(s|ed|able)?|unacceptable|compl(y|ies|iant|iance)|non-?compliant|"
    r"violat(e|es|ed|ion)|shall|must|should|because|therefore|so|since|ok|nok|not|wrong|correct|clause|"
    r"too|below|above|exceed(s|ed|ing)?|under|insufficient|inadequate|adequate|than|meets?|met|deficien(t|cy))\b", re.IGNORECASE)

#: Numbers that prove nothing when found (they are printed on almost every page).
def trivial(n: float) -> bool:
    return n == 100 or (0 <= n <= 10 and float(n).is_integer())


def _label(v, limit: int = LABEL_MAX) -> str | None:
    """A short label, or None when it is not one (not a string, too long, a sentence, a judgement)."""
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        return None
    s = str(v).strip()
    if not s or len(s) > limit or len(s.split()) > LABEL_WORDS:
        return None
    if _SENTENCE_MARK.search(s) or _JUDGEMENT.search(s):
        return None
    return s


def _loose_label(v, _limit: int = LABEL_MAX) -> str | None:
    """W19 P9-1: any words; only to carry an old block the short-label rule refuses into `visual_spec`, which labels them."""
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        return None
    s = str(v).strip()
    return s or None


def _opt_label(o: dict, key: str, limit: int = LABEL_MAX, label=_label):
    """(ok, value): an absent or empty field is fine (None); a present one must be a short label."""
    v = o.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        return True, None
    got = label(v, limit)
    return got is not None, got


def _num(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return v


def _sources(v) -> list[int] | None:
    if v is None:
        return []
    if not isinstance(v, list):
        return None
    out: list[int] = []
    for x in v:
        if isinstance(x, str) and re.fullmatch(r"[Ss]?\d{1,3}", x.strip()):
            x = int(x.strip().lstrip("Ss"))
        if isinstance(x, bool) or not isinstance(x, int) or not 1 <= x <= 999:
            return None
        if x not in out:
            out.append(x)
    return out


def _json(raw: str) -> dict | None:
    try:
        v = json.loads(raw)
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _bar_options(o: dict) -> dict | None:
    """A bar chart's optional layout: "orientation" ("vertical", the default, or "horizontal") and "stacked" (true or false).
    Written into the rebuilt chart only when not the default, so a chart without them is rebuilt exactly as before; None when
    either is not valid or is given for another kind of chart."""
    orientation, stacked = o.get("orientation"), o.get("stacked")
    if (orientation is not None or stacked is not None) and o.get("type") != "bar":
        return None
    if orientation not in (None, "vertical", "horizontal") or not isinstance(stacked, (bool, type(None))):
        return None
    return {**({"orientation": "horizontal"} if orientation == "horizontal" else {}), **({"stacked": True} if stacked else {})}


def parse_chart(raw: str, label=_label) -> dict | None:
    """The chart, rebuilt from its validated fields; None when it is not a drawable chart of short labels (`label`: the rule
    for its words; `_loose_label` only when the block is carried into the visual grammar)."""
    o = _json(raw)
    if o is None or set(o) - _CHART_KEYS or o.get("type") not in CHART_KINDS:
        return None
    kind = o["type"]
    spec: dict = {"type": kind}
    for key, limit in (("title", LABEL_MAX), ("x_label", LABEL_MAX), ("y_label", LABEL_MAX), ("unit", UNIT_MAX)):
        ok, val = _opt_label(o, key, limit, label)
        if not ok:
            return None
        if val is not None:
            spec[key] = val
    bar_options = _bar_options(o)
    if bar_options is None:
        return None
    spec.update(bar_options)
    labels_raw = o.get("labels", [])
    if not isinstance(labels_raw, list):
        return None
    labels = [label(x) for x in labels_raw]
    if any(x is None for x in labels):
        return None
    series_raw = o.get("series")
    if not isinstance(series_raw, list) or not 1 <= len(series_raw) <= MAX_SERIES or (kind == "pie" and len(series_raw) != 1):
        return None
    series, total = [], 0
    for s in series_raw:
        if not isinstance(s, dict) or set(s) - {"name", "values", "points"}:
            return None
        ok, name = _opt_label(s, "name", LABEL_MAX, label)
        if not ok:
            return None
        if kind == "scatter":
            pts = s.get("points")
            if not isinstance(pts, list) or "values" in s:
                return None
            points = []
            for p in pts:
                if not isinstance(p, list) or len(p) != 2 or _num(p[0]) is None or _num(p[1]) is None:
                    return None
                points.append([p[0], p[1]])
            total += len(points)
            series.append({"name": name or "", "points": points})
        else:
            vals = s.get("values")
            if not isinstance(vals, list) or "points" in s or not labels or len(vals) != len(labels):
                return None
            if any(v is not None and _num(v) is None for v in vals):
                return None
            if kind == "pie" and any(v is not None and v < 0 for v in vals):
                return None
            total += len(vals)
            series.append({"name": name or "", "values": vals})
    if total == 0 or total > MAX_POINTS:
        return None
    if spec.get("stacked") and any(v is not None and v < 0 for s in series for v in s["values"]):
        return None  # a stack of a negative value has no honest drawing
    srcs = _sources(o.get("sources"))
    if srcs is None:
        return None
    spec.update(labels=labels, series=series, sources=srcs)
    return spec


def parse_diagram(raw: str, label=_label) -> dict | None:
    """The diagram (JSON form only), rebuilt from its validated fields; None when it is not one of short labels."""
    o = _json(raw)
    if o is None or set(o) - _DIAGRAM_KEYS:
        return None
    nodes_raw, edges_raw = o.get("nodes"), o.get("edges")
    if not isinstance(nodes_raw, list) or not isinstance(edges_raw, list) or not 1 <= len(nodes_raw) <= MAX_NODES:
        return None
    if o.get("direction") not in (None, "LR", "TB"):
        return None
    ok, title = _opt_label(o, "title", LABEL_MAX, label)
    if not ok:
        return None
    nodes, ids = [], set()
    for n in nodes_raw:
        if not isinstance(n, dict) or set(n) - {"id", "label"}:
            return None
        nid, words = label(n.get("id")), label(n.get("label"))
        if nid is None or words is None or nid in ids:
            return None
        ids.add(nid)
        nodes.append({"id": nid, "label": words})
    edges = []
    for e in edges_raw:
        if not isinstance(e, dict) or set(e) - {"from", "to", "label"}:
            return None
        a, b = label(e.get("from")), label(e.get("to"))
        ok, words = _opt_label(e, "label", LABEL_MAX, label)
        if a not in ids or b not in ids or not ok:
            return None
        edges.append({"from": a, "to": b, "label": words})
    srcs = _sources(o.get("sources"))
    if srcs is None:
        return None
    spec = {"direction": o.get("direction") or "LR", "nodes": nodes, "edges": edges, "sources": srcs}
    if title:
        spec = {"title": title, **spec}
    return spec


# ------------------------------------------------------------------------------------------------------------ the number check

def numbers_in(text: str) -> list[float]:
    """Every number printed in a text, read by the one number parser (`app.numparse`): decimals, signs and thousands
    separators as it reads them, and the digits inside a tag or a standard's number ("B16" gives 16, "6D" gives 6), so a
    block's words and the passages are read the same way. A negative also gives its size ("V-100" or a range "3-5")."""
    out: list[float] = []
    for n in numparse.find_numbers(text or ""):
        if n.value is None or not math.isfinite(n.value):
            continue  # a compound ("5.3.2", "1,2,3") is not one number
        out.append(n.value)
        if n.value < 0:
            out.append(-n.value)
    return out


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))


def block_numbers(kind: str, spec: dict) -> list[float]:
    """Every number the block shows: a chart's data, and any number written in a chart's or diagram's words."""
    words: list[str] = [spec.get("title") or ""]
    nums: list[float] = []
    if kind == "chart":
        words += [spec.get("x_label") or "", spec.get("y_label") or "", *spec["labels"]]
        for s in spec["series"]:
            words.append(s.get("name") or "")
            nums += [v for v in s.get("values", []) if v is not None]
            nums += [c for p in s.get("points", []) for c in p]
    else:
        words += [n["label"] for n in spec["nodes"]] + [e["label"] or "" for e in spec["edges"]]
    return nums + [n for w in words for n in numbers_in(w)]


def check_numbers(numbers: list[float], sources: list[int], passages: list[dict]) -> dict:
    """The stored check: state found / missing / no_source / small_only, the numbers checked, those missing, how many not counted."""
    distinct: list[float] = []
    for n in numbers:
        if not any(_same(n, d) for d in distinct):
            distinct.append(n)
    counted = [n for n in distinct if not trivial(abs(n))]
    ignored = len(distinct) - len(counted)
    named = [n for n in sources if 1 <= n <= len(passages)]
    base = {"sources": named, "ignored": ignored}
    if not named:
        return {"state": "no_source", "checked": [], "missing": [], **base}
    if not distinct:
        return {"state": "no_numbers", "checked": [], "missing": [], **base}
    printed = [p for i in named for p in numbers_in(str(passages[i - 1].get("text") or ""))]
    missing = [n for n in counted if not any(_same(n, p) for p in printed)]
    found = [n for n in counted if n not in missing]
    state = "missing" if missing else ("found" if found else "small_only")
    return {"state": state, "checked": found, "missing": missing, **base}


def _clean(n: float):
    return int(n) if float(n).is_integer() else n


def block_hash(body: str) -> str:
    """The key of a block's server check: SHA-256 of the block's body exactly as the server wrote it (`visualSpec.blockHash`)."""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def checked_block(kind: str, body: str, passages: list[dict], owner_dates: frozenset[str] = frozenset(),
                  counts: list[dict] | None = None) -> tuple[str, dict] | None:
    """The block rebuilt from its validated fields (no "check" key: an AI-written one is ignored) and the server's number check
    with the block's hash; None when it is not a valid block (it is then ordinary text). The check is NEVER written into the
    block: it goes to the message's `visual_checks`, which the screen matches by hash. `counts`: the library counts code gave this
    turn (`chat_library_counts`, server-side): a chart whose every value equals them is "counted" (`chat_library_counts.counted_check`)."""
    if kind in ("gantt", "timeline"):
        return _schedule_block(kind, body, passages, owner_dates)
    if kind == "calc":
        from . import chat_calc_check

        return chat_calc_check.checked_block(body, passages) if chat_calc_check.enabled() else None
    from . import visual_spec

    if kind == "visual":
        if not visual_spec.enabled():
            return None
        block, record = visual_spec.block(body, passages, counts)
        return (block, record) if record is not None else None
    spec = parse_chart(body) if kind == "chart" else parse_diagram(body)
    if spec is None:  # W19 P9-1, label, never drop: a block refused only for its words is carried into the grammar
        return visual_spec.carry_over(kind, body, passages, counts)
    check = check_numbers(block_numbers(kind, spec), spec["sources"], passages)
    if kind == "chart" and counts:
        from . import chat_library_counts

        check = chat_library_counts.counted_check(visual_spec.from_legacy(kind, spec), counts) or check
    canonical = json.dumps(spec, ensure_ascii=False)
    stored = {"hash": block_hash(canonical), **check,
              "checked": [_clean(x) for x in check["checked"]], "missing": [_clean(x) for x in check["missing"]]}
    return f"```{kind}\n{canonical}\n```", stored


def _schedule_block(kind: str, body: str, passages: list[dict], owner_dates: frozenset[str] = frozenset()) -> tuple[str, dict] | None:
    """A ```gantt or ```timeline block (`chat_gantt`): rebuilt from its validated fields, with the server's date check and the
    dates, floats and critical path CODE worked out, stored under `schedule`; None when it is not valid or the way-back switch
    CHAT_GANTT_ENABLED is off."""
    from . import chat_gantt

    if not chat_gantt.enabled():
        return None
    spec = chat_gantt.parse_gantt(body) if kind == "gantt" else chat_gantt.parse_timeline(body)
    if spec is None:
        return None
    check = chat_gantt.check(kind, spec, passages, owner_dates)
    canonical = json.dumps(spec, ensure_ascii=False)
    stored = {"hash": block_hash(canonical), **check,
              "checked": [_clean(x) for x in check["checked"]], "missing": [_clean(x) for x in check["missing"]]}
    return f"```{kind}\n{canonical}\n```", stored


# --------------------------------------------------------------------------------------- chart and table: do the figures agree?

_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_CITE = re.compile(r'\[S\d+(?:\s*,\s*S?\d+)*(?:\s+"[^"\n]*")?\]')
_TOTAL = re.compile(r"^(grand\s+)?(total|sum)\b", re.IGNORECASE)
_FENCE_LINE = re.compile(r"^ *```")
#: THE SCREEN'S FENCE RULE, word for word (`visualSpec.ts` FENCE_OPEN / FENCE_CLOSE): a fence opens only on ``` + letters, closes only on
#: a bare ```; an unclosed one swallows the rest as code. Anything else that starts with ``` (```python3) is not a fence on the screen.
_FENCE_OPEN = re.compile(r"^ *``` *[A-Za-z]* *$")
_FENCE_CLOSE = re.compile(r"^ *``` *$")
MAX_DIFFERENCES = 8


def _cells(line: str) -> list[str]:
    t = line.strip()
    t = t[1:] if t.startswith("|") else t
    t = t[:-1] if t.endswith("|") else t
    return [c.strip() for c in t.split("|")]


def pipe_tables(text: str) -> list[dict]:
    """The pipe tables of a (normalised) answer, outside any fence, by the SAME rule as the screen (`Markdown.blocksOf`): a line
    with a "|" followed by a separator line, then the rows while the lines hold a "|" (a blank line followed by more rows does
    not end the table). Each is {header, rows (separator lines dropped; extra cells kept in the last cell), body}, `body` being
    the text the screen hashes."""
    lines = text.split("\n")
    out: list[dict] = []
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if _FENCE_OPEN.match(line):  # code on the screen: skipped to its closing line; never closed: the rest is code
            i += 1
            while i < len(lines) and not _FENCE_CLOSE.match(lines[i]):
                i += 1
            i += 1
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if "|" not in line or nxt is None or "-" not in nxt or not _SEPARATOR.match(nxt):
            i += 1
            continue
        body = [line]
        j = i + 1
        while j < len(lines):
            cur = lines[j]
            if "|" in cur and cur.strip() and not _FENCE_LINE.match(cur):
                body.append(cur.rstrip())
                j += 1
            elif not cur.strip():  # a blank line inside a table: it goes on when the next non-blank line is a row
                k = j
                while k < len(lines) and not lines[k].strip():
                    k += 1
                starts_new = k + 1 < len(lines) and "-" in lines[k + 1] and bool(_SEPARATOR.match(lines[k + 1]))
                if k < len(lines) and "|" in lines[k] and not _FENCE_LINE.match(lines[k]) and not starts_new:
                    j = k
                    continue
                break
            else:
                break
        header = _cells(body[0])
        width = len(header)
        rows = []
        for raw in body[1:]:
            if _SEPARATOR.match(raw):
                continue
            c = _cells(raw)
            if len(c) > width:
                c = c[:width - 1] + [" | ".join(c[width - 1:])]
            rows.append(c + [""] * (width - len(c)))
        out.append({"header": header, "rows": rows, "body": "\n".join(body)})
        i = j
    return out


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", _CITE.sub("", s or "")).strip().casefold()


def _cell(cell: str, header: str = "") -> tuple[float | None, str]:
    """(value, unit) of a table cell: its one number (read by `numparse`) and the words left beside it, or the unit in the
    header's brackets when the cell has none. (None, "") when the cell is not one number."""
    clean = re.sub(r"(?<=\d)[ \u202f](?=\d{3}(?!\d))", "", _CITE.sub("", cell or "").strip())  # "1 250" is 1250
    nums = [n for n in numparse.find_numbers(clean) if n.value is not None]
    if len(nums) != 1:
        return None, ""
    n = nums[0]
    unit = _balanced((clean[:n.start] + " " + clean[n.end:]).strip(" ,;:"))
    if not unit:
        m = re.search(r"\(([^)]{1,10})\)\s*$", header or "")
        word = m.group(1).strip() if m else ""
        unit = "" if word.casefold() in _QUALIFIERS else word  # "Pressure (design)" names a kind of pressure, not a unit
    return n.value, unit


#: A bracket in a column header that says WHICH value the column holds, not its unit.
_QUALIFIERS = frozenset({"design", "operating", "normal", "max", "min", "maximum", "minimum", "test", "rated", "actual", "calc",
                         "calculated", "set", "required", "allowable", "nominal", "mean", "average"})


def _balanced(s: str) -> str:
    """The text with an unmatched bracket removed ("( bar)" from "(12 bar)"; "bar(g)" stays whole)."""
    s = s.strip()
    while s.count(")") > s.count("("):
        s = (s[:s.rfind(")")] + s[s.rfind(")") + 1:]).strip()
    while s.count("(") > s.count(")"):
        s = (s[:s.find("(")] + s[s.find("(") + 1:]).strip()
    return s


def _unit_key(u: str) -> str:
    return re.sub(r"[\s.()]", "", u or "").casefold()


def _units_agree(a: str, b: str) -> bool:
    """The same unit, or the same unit with a word after it ("bar max" is bar); "bar(g)" and "barg" are one."""
    if _unit_key(a) == _unit_key(b):
        return True
    return any(_unit_key(x.split()[0]) == _unit_key(y) for x, y in ((a, b), (b, a)) if x.split())


def _decimal(x: float):
    from decimal import Decimal

    return Decimal(repr(round(float(x), 9)))


def _close(a: float, b: float) -> bool:
    """Equal, or one is an ordinary rounding of the other (`answer._is_rounding_of`: fewer decimals, equal when rounded to them):
    33.3 x 3 is 100 as a percentage, 12.35 is 12.4. Never a different figure."""
    if abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b)):
        return True
    from . import answer as answer_mod

    da, db = _decimal(a), _decimal(b)
    return answer_mod._is_rounding_of(format(da, "f"), {format(db, "f")}) or answer_mod._is_rounding_of(format(db, "f"), {format(da, "f")})


def table_totals(table: dict) -> list[str]:
    """A sentence for each column whose total row is not the sum of the rows above it (added by code)."""
    rows = table["rows"]
    total_rows = [r for r in rows if _TOTAL.match(_norm(r[0]))]
    if not total_rows:
        return []
    body = [r for r in rows if not _TOTAL.match(_norm(r[0]))]
    out: list[str] = []
    for t in total_rows:
        for c in range(1, len(table["header"])):
            tv, _ = _cell(t[c], table["header"][c])
            vals = [_cell(r[c], table["header"][c])[0] for r in body]
            if tv is None or not vals or any(v is None for v in vals):
                continue
            s = sum(vals)
            if not _close(s, tv):
                out.append(f"the total of {table['header'][c] or 'a column'} says {_clean(tv)} but its rows add up to {_clean(round(s, 9))}")
    return out


def compare_chart_table(spec: dict, table: dict) -> dict | None:
    """A chart against a table made from the same data: the same records (rows), the same numbers (`numparse`), the same units,
    and totals that add up. None when the table is not about the chart (under half of the chart's labels in its first column)."""
    if spec["type"] == "scatter":
        return None
    data = [r for r in table["rows"] if not _TOTAL.match(_norm(r[0]))]
    total_rows = [r for r in table["rows"] if _TOTAL.match(_norm(r[0]))]
    by_label: dict[str, list[str]] = {}
    for r in data:
        by_label.setdefault(_norm(r[0]), r)
    chart_labels = [_norm(x) for x in spec["labels"]]
    if not chart_labels or sum(1 for x in chart_labels if x in by_label) * 2 < len(chart_labels):
        return None
    diffs: list[str] = []
    for lab, shown in zip(chart_labels, spec["labels"]):
        if lab not in by_label:
            diffs.append(f"{shown} is in the chart but not in the table")
    for r in data:
        if _norm(r[0]) not in set(chart_labels):
            diffs.append(f"{r[0]} is in the table but not in the chart")
    if len(chart_labels) != len(data):
        diffs.append(f"the chart has {len(chart_labels)} records, the table {len(data)}")
    # which table column holds which series: by name, else by position when the numeric columns are exactly the series
    num_cols = [c for c in range(1, len(table["header"])) if any(_cell(r[c], table["header"][c])[0] is not None for r in data)]
    names = [_norm(h) for h in table["header"]]
    cols = {si: names.index(_norm(s["name"]), 1) for si, s in enumerate(spec["series"]) if s.get("name") and _norm(s["name"]) in names[1:]}
    if not cols and len(num_cols) == len(spec["series"]):
        cols = dict(enumerate(num_cols))
    compared = 0
    sums: dict[int, float] = {}
    for si, c in cols.items():
        vals = spec["series"][si]["values"]
        sums[si] = sum(v for v in vals if v is not None)
        for lab, shown, v in zip(chart_labels, spec["labels"], vals):
            r = by_label.get(lab)
            if r is None:
                continue
            tv, tunit = _cell(r[c], table["header"][c])
            if v is None or tv is None:
                if v is None and tv is not None:
                    diffs.append(f"{shown}: the chart has no value, the table says {_clean(tv)}")
                elif v is not None and tv is None and r[c].strip():
                    diffs.append(f"{shown}: the chart says {_clean(v)}, the table says {r[c].strip()}")
                continue
            compared += 1
            if not _close(float(v), tv):
                diffs.append(f"{shown}: the chart says {_clean(v)}, the table {_clean(tv)}")
            cu = spec.get("unit") or ""
            if cu and tunit and not _units_agree(cu, tunit):
                diffs.append(f"{shown}: the chart's unit is {cu}, the table's is {tunit}")
    if spec["type"] == "pie":
        for t in total_rows:
            for si, c in cols.items():
                tv, _ = _cell(t[c], table["header"][c])
                if tv is not None and not _close(sums[si], tv):
                    diffs.append(f"the table's total is {_clean(tv)} but the chart's shares add up to {_clean(round(sums[si], 9))}")
    diffs += table_totals(table)
    seen = list(dict.fromkeys(diffs))
    # nothing could be matched number to number (series and columns not paired): never "agree", said as it is
    state = "differ" if seen else ("agree" if compared else "not_compared")
    return {"state": state, "differences": seen[:MAX_DIFFERENCES], "more": max(0, len(seen) - MAX_DIFFERENCES),
            "chart_rows": len(chart_labels), "table_rows": len(data), "compared": compared,
            "against": ", ".join(h for h in table["header"] if h)}


def _table_record(table: dict, agreement: dict) -> dict:
    return {"hash": block_hash(table["body"]), "state": "no_numbers", "checked": [], "missing": [], "ignored": 0, "sources": [],
            "agreement": agreement, "table": True}


def reconcile(text: str, charts: list[tuple[dict, dict]]) -> list[dict]:
    """The server's chart/table agreement. `charts` holds (spec, stored check) of each chart block of the answer; each stored check
    gets an `agreement` when a table of the answer is about the same records, and the table gets a record keyed by the hash the
    screen computes of its text. A table with a total row that does not add up gets one too. Nothing is hidden: a difference is
    only ever labelled ("figures do not agree: ...")."""
    records: list[dict] = []
    tables = pipe_tables(text)
    matched: set[int] = set()
    by_table: dict[int, dict] = {}
    rank = {"differ": 0, "not_compared": 1, "agree": 2}
    for spec, check in charts:
        for ti, table in enumerate(tables):  # every table about the chart's records is compared, the worst result is the chart's
            got = compare_chart_table(spec, table)
            if got is None:
                continue
            if "agreement" not in check or rank[got["state"]] < rank[check["agreement"]["state"]]:
                check["agreement"] = got
            if ti not in by_table or rank[got["state"]] < rank[by_table[ti]["state"]]:
                by_table[ti] = got
            matched.add(ti)
    records.extend(_table_record(tables[ti], got) for ti, got in sorted(by_table.items()))
    for ti, table in enumerate(tables):
        sums = table_totals(table) if ti not in matched else []
        if sums:
            records.append(_table_record(table, {"state": "differ", "differences": sums[:MAX_DIFFERENCES], "more": max(0, len(sums) - MAX_DIFFERENCES),
                                                 "chart_rows": 0, "table_rows": len(table["rows"]), "compared": 0}))
    return records


#: What stands in for a block of data that could not be drawn (its raw JSON is never shown as checked or unchecked prose).
LEFT_OUT = "(A chart or diagram the AI wrote could not be drawn, so it was left out. AI-made, to be checked.)"


def finalize(text: str, passages: list[dict], owner_dates: frozenset[str] = frozenset(),
             counts: list[dict] | None = None) -> tuple[str, dict, list[dict]]:
    """THE ONE FINAL STEP OF EVERY CHAT ANSWER (`chat.ask` and the web turn, before the answer is stored or sent as done),
    whatever path wrote it - no tools, the local lane, the investigation, the document path. Every chart/diagram block is
    rebuilt by `checked_block` (any "check" the AI wrote is dropped and the server's is written; a block whose sources name no
    passage is "no_source": AI-made, to be checked); a block that is not valid loses its fences and is ordinary text (its
    figures checked against the passages when there are any, `answer.ground_numbers`), except raw JSON, which is left out
    with a plain note (`LEFT_OUT`). Returns the text, the counts and the server's checks keyed by block hash."""
    tally = {"blocks": 0, "numbers_found": 0, "to_be_checked": 0}
    checks: list[dict] = []
    if not text:
        return text, tally, checks
    if "```" not in text:  # no block, but a table's total row is still added up by code
        checks.extend(reconcile(normalise(text), []))
        return text, tally, checks
    text = normalise(text)

    def take(m: re.Match) -> str:
        if _calc_off(m):  # CHAT_CALC_CHECK_ENABLED off: a ```calc fence stays exactly the characters it was
            return m.group(0)
        got = checked_block(m.group(1).lower(), m.group(2), passages, owner_dates, counts)
        if got is None and m.group(1).lower() == "visual":
            return _visual_left_out(m.group(2))
        if got is None and m.group(1).lower() == "calc":
            from . import chat_calc_check

            return chat_calc_check.LEFT_OUT
        if got is None:
            body = m.group(2).rstrip("\n")
            if body.lstrip().startswith(("{", "[")):  # data the AI wrote, not sentences for a reader: never shown raw, unchecked
                return LEFT_OUT
            if passages:
                from . import answer as answer_mod

                body, _removed = answer_mod.ground_numbers(body, passages)
            return body
        block, check = got
        tally["blocks"] += 1
        if check["state"] in ("found", "counted"):
            tally["numbers_found"] += 1
        elif check["state"] != "no_numbers":
            tally["to_be_checked"] += 1
        kept.append(block)
        checks.append(check)
        if block.startswith("```chart"):
            charts.append((parse_chart(m.group(2)), check))
        elif block.startswith("```visual"):
            from . import visual_spec

            view = visual_spec.legacy_view(check)
            if view is not None:
                charts.append((view, check))
        return _marker(kept.nonce, len(kept) - 1)

    kept = Stash()
    charts: list[tuple[dict, dict]] = []
    out = _unopened(_BLOCK.sub(take, text))  # an opening line never closed is not a block
    final = restore(re.sub(r"\n{3,}", "\n\n", out).strip(), kept)
    checks.extend(reconcile(final, charts))  # chart against table, and totals that add up: by code, only ever a label
    return final, tally, checks


def finalize_result(result: dict, passages: list[dict], owner_dates: frozenset[str] = frozenset()) -> dict:
    """`finalize` on a chat result's answer. The server's checks go to `visual_checks` (stored with the message, returned by the
    API, matched by the screen by hash; always written, so nothing earlier survives) and the counts to its verification.
    `owner_dates`: the turn's project-fact dates and the dates code calculated from them (`chat_gantt.date_status`).
    `result["library_counts"]`: what the library-count tool gave this turn (server-side, `chat_library_counts`); taken out here
    (never stored or shown) and used only to mark a chart whose values equal them "counted"."""
    answer_text = result.get("answer")
    library = result.pop("library_counts", None)
    library = [c for c in library if isinstance(c, dict)] if isinstance(library, list) else None
    if library:
        result["library_counted"] = True  # stored: the turn never goes to a model as history (`chat_model.history`)
    checks: list[dict] = []
    if isinstance(answer_text, str):
        result["answer"], counts, checks = finalize(answer_text, passages, owner_dates, library)
        if counts["blocks"] and isinstance(result.get("verification"), dict):
            result["verification"] = {**result["verification"], "visual_blocks": counts}
    result["visual_checks"] = checks
    return result


def _visual_left_out(body: str) -> str:
    from . import visual_spec

    return visual_spec.block(body, [])[0] if visual_spec.enabled() else LEFT_OUT  # the sentence with its reason


def is_opening(piece: str) -> bool:
    return bool(_OPENING.match(piece))


def _marker(nonce: str, i: int) -> str:
    """What a block stands for while the text is checked: letters only (no figure), with a nonce the AI cannot have written."""
    return f"⟦visual block {nonce} " + "".join(chr(ord("a") + int(d)) for d in str(i)) + "⟧"


class Stash(list):
    """The blocks set aside, their markers' nonce, and the counts for the answer's verification."""

    def __init__(self):
        super().__init__()
        self.nonce = "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(12))
        self.counts = {"blocks": 0, "numbers_found": 0, "to_be_checked": 0}


def stash(text: str, passages: list[dict] | None = None, kinds: tuple[str, ...] = BLOCK_KINDS) -> tuple[str, Stash]:
    """The text with each VALID chart/diagram block replaced by a marker line (its number check stored in it); an invalid one
    loses its fence lines and stays as ordinary text for the claim check. `kinds`: the kinds set aside (chat's document answer on
    the local pipeline sets aside its ```calc blocks only, `answer.chat_calc`); a block of another kind is left as it is."""
    blocks = Stash()
    text = normalise(text)

    def take(m: re.Match) -> str:
        if m.group(1).lower() not in kinds or _calc_off(m):
            return m.group(0)
        got = checked_block(m.group(1).lower(), m.group(2), passages or [])
        if got is None and m.group(1).lower() == "visual":
            blocks.append(_visual_left_out(m.group(2)))  # set aside too: data, never checked as sentences (not counted)
            return _marker(blocks.nonce, len(blocks) - 1)
        if got is None and m.group(1).lower() == "calc":  # data, never checked as sentences; the final step leaves it out
            blocks.append(m.group(0).rstrip("\n"))
            return _marker(blocks.nonce, len(blocks) - 1)
        if got is None:
            return m.group(2).rstrip("\n")
        block, check = got
        blocks.append(block)
        blocks.counts["blocks"] += 1
        if check["state"] == "found":
            blocks.counts["numbers_found"] += 1
        elif check["state"] != "no_numbers":
            blocks.counts["to_be_checked"] += 1
        return _marker(blocks.nonce, len(blocks) - 1)

    out = _BLOCK.sub(take, text)
    if tuple(kinds) != BLOCK_KINDS:
        return out, blocks
    return _unopened(out), blocks  # an opening line never closed is not a block either


def _calc_off(m: re.Match) -> bool:
    from . import chat_calc_check

    return m.group(1).lower() == "calc" and not chat_calc_check.enabled()


def _unopened(text: str) -> str:
    """The text without an opening fence line left over (never closed); a ```calc line stays while CHAT_CALC_CHECK_ENABLED is off."""
    return _OPENING_LINE.sub(lambda m: m.group(0) if _calc_off(m) else "", text)


def restore(text: str, blocks: Stash) -> str:
    """Each marker replaced once by its block; a block whose marker line was dropped is put at the end (never lost, never twice)."""
    for i, block in enumerate(blocks):
        marker = _marker(blocks.nonce, i)
        if marker in text:
            text = text.replace(marker, block, 1).replace(marker, "")
        else:
            text = (text.rstrip() + "\n\n" + block).strip()
    return text


#: The lines the Claude chat prompt carries. Stated once, here, so a test can pin who gets them.
DRAWING_LINE = """- A request to SEE a drawing, P&ID or figure of a document is never answered with a ```diagram block: the screen shows the
  document's own page; say which document and page.
"""


#: The Gantt and timeline lines of the Claude chat prompt (`chat_gantt`); taken out while CHAT_GANTT_ENABLED is off.
GANTT_LINES = """- A programme, schedule or plan over time: a fenced block ```gantt of JSON with "title", "groups" [{id, label, parent}],
  "tasks" [{id, label, group, start, finish, duration_days, milestone, depends: [ids], baseline_start, baseline_finish,
  actual_start, actual_finish, date_basis, sources: [1]}], "anchors" [{id, label, date, basis}], "sources" [1]. Only id, label
  and sources are required. Dates are YYYY-MM-DD only. date_basis is "stated" (written in the cited source), "calculated"
  (write no date: code works it out from the duration, what the task depends on or an anchor) or "owner assumption" (the person
  gave it). A date or duration the sources do not give is not written: never invent a date or a duration; never work out a date, a float or a critical path
  yourself. Write depends only where the source says what follows what.
- Dated events only (milestones, letters, meetings): ```timeline of JSON with "title", "lanes" [{id, label}], "events" [{id,
  label, lane, date, date_basis, sources}], "sources".
- Never draw a schedule as text bars or characters in a table.
"""


def prompt_for_now(prompt: str) -> str:
    """The Claude chat prompt with the drawing line only while CHAT_ORIGINAL_PAGES_ENABLED is on (its way back): off, the prompt is
    exactly what it was before W18. The Gantt and timeline lines only while CHAT_GANTT_ENABLED is on (its way back)."""
    from .config import settings

    if not bool(getattr(settings, "chat_gantt_enabled", True)):
        prompt = prompt.replace(GANTT_LINES, "")
    return prompt if bool(getattr(settings, "chat_original_pages_enabled", True)) else prompt.replace(DRAWING_LINE, "")


INSTRUCTIONS = """

TABLES, CHARTS AND DIAGRAMS: when the question asks for a comparison, a trend, a breakdown or a flow, show it, not only words.
- A comparison of several items on several values: a markdown table. Every row ends with its own citation [Sn "exact words"]; a
  row you cannot quote is not written.
- A chart ONLY when the numbers come from the sources: write a fenced block ```chart containing JSON:
  {"type": "bar" | "line" | "pie" | "scatter", "title": "...", "x_label": "...", "y_label": "...", "unit": "bar",
   "labels": ["A", "B"], "series": [{"name": "...", "values": [10, 12]}], "sources": [1, 2]}
  (scatter: "series": [{"name": "...", "points": [[x, y], ...]}]; a bar chart may add "orientation": "horizontal" for long
  names, and "stacked": true when the series are parts of one whole). Every number is copied from the source numbers listed in
  "sources", with its unit; a value you do not have is null, never 0. Label both axes. A pie states a whole (a total), so its
  shares add up to it; never give a percentage without what it is a percentage of.
- A flow or block diagram: a fenced block ```diagram containing JSON
  {"title": "...", "direction": "LR", "nodes": [{"id": "a", "label": "..."}], "edges": [{"from": "a", "to": "b", "label": "..."}],
   "sources": [1]} - only what the sources say is connected to what.
- Every title, label, name and node text is a short name (at most 40 characters, no sentence, no verdict); a block with a
  sentence in it is not drawn. No other keys.
- A request to SEE a drawing, P&ID or figure of a document is never answered with a ```diagram block: the screen shows the
  document's own page; say which document and page.
""" + GANTT_LINES + """- Never a chart or diagram for a question that has a one-line answer. Write the sentences of your answer outside the block, with
  their citations as always."""


# ------------------------------------------------------------------------------------------------ W19 P9-2: one instruction


def shape_on() -> bool:
    """P9-2's way-back switch (CHAT_ANSWER_SHAPE_ENABLED): off, every chat prompt is exactly as before."""
    from .config import settings

    return bool(getattr(settings, "chat_answer_shape_enabled", True))


def grammar_on() -> bool:
    """Claude is told the ```visual grammar: P9-2 on AND the grammar itself on (off, a ```visual block would be left out)."""
    from . import visual_spec

    return shape_on() and visual_spec.enabled()


#: The schedule lines that go with the grammar (the envelope's "data" of a gantt or timeline is `chat_gantt`'s JSON); taken out
#: while CHAT_GANTT_ENABLED is off, as GANTT_LINES are.
SCHEDULE_LINES = """- gantt "data": {"groups" [{id, label, parent}], "tasks" [{id, label, group, start, finish, duration_days, milestone,
  depends: [ids], baseline_start, baseline_finish, actual_start, actual_finish, date_basis, sources}], "anchors" [{id, label, date,
  basis}]}; timeline "data": {"lanes" [{id, label}], "events" [{id, label, lane, date, date_basis, sources}]}. Dates YYYY-MM-DD;
  date_basis "stated" (in the cited source), "calculated" (write no date: code works it out) or "owner assumption". Never invent a
  date or a duration; never work out a date, a float or a critical path yourself; depends only where the source says so.
"""

#: Chat's own lines beside the grammar: citations stay outside a visual; no drawing with characters.
SHAPE_LINES = """- A markdown table of document values: every row ends with its own citation [Sn "exact words"].
- Never draw a chart, bars, a Gantt chart or a timeline with characters. The sentences of the answer stay outside the visual,
  with their citations as always; no visual for a one-line answer.
"""


#: The several-visuals sentence, built from VISUALS_MAX so the prompt and the code state one limit.
def several_visuals_line() -> str:
    return (f"- One fenced block per visual: when the question asks for several (for example a chart and a timeline), write one "
            f"block for each, up to {VISUALS_MAX}. An answer may hold several visuals.\n")


def visual_instructions(legacy: str | None = None) -> str:
    """THE ONE VISUAL INSTRUCTION of every chat route that writes an answer (W19 P9-2): the grammar (`visual_spec.PROMPT`) told
    once, with chat's few lines beside it. Off (`grammar_on` false): `legacy` (each route's text before P9-2, default the chart
    rules `INSTRUCTIONS`) exactly as before, through `prompt_for_now`."""
    from . import chat_calc_check, visual_spec
    from .config import settings

    if not grammar_on():  # goal 6: the calculation instruction (`chat_calc_check.prompt`) follows either way, word for word
        return prompt_for_now(INSTRUCTIONS if legacy is None else legacy) + chat_calc_check.prompt()
    schedule = SCHEDULE_LINES if bool(getattr(settings, "chat_gantt_enabled", True)) else ""
    drawing = DRAWING_LINE.replace("```diagram block", "graph") if bool(getattr(settings, "chat_original_pages_enabled", True)) else ""
    return "\n\n" + visual_spec.PROMPT + "\n" + several_visuals_line() + schedule + SHAPE_LINES + drawing + chat_calc_check.prompt()


#: How a visual travels when the answer itself is a JSON value (the investigation's `finish`, the connected app's reply): as an
#: OBJECT in "visuals", never a fence escaped inside a string.
VISUALS_FIELD = ('"visuals": optional, the answer\'s visuals as JSON objects of the VISUALS rules (not ```visual fences inside the '
                 'text); write a line [visual 1] in the text where the first one goes (without one they follow the text)')
#: The most visuals one answer carries as data.
VISUALS_MAX = 8
_VISUAL_REF = re.compile(r"^[ \t]*\[visual (\d{1,2})\][ \t]*$", re.MULTILINE | re.IGNORECASE)


_ITEM_FENCE = re.compile(r"\A```[ \t]*(?:visual|json)?[ \t]*\n(.*)\n[ \t]*```\Z", re.DOTALL | re.IGNORECASE)


def _one_object(item):
    """A visual the AI wrote as TEXT (the JSON of one object, or that object inside one ```visual or ```json fence) instead of as an
    object: that one object. The item itself is the visual, so nothing is guessed among several; anything else stays as it was and
    is left out with its reason (16 Dec 2026: a second Gantt chart of a chat answer was left out as "could not be read")."""
    if not isinstance(item, str):
        return item
    body = item.strip()
    fenced = _ITEM_FENCE.match(normalise(body))
    if fenced:
        body = fenced.group(1).strip()
    try:
        value = json.loads(body)
    except ValueError:
        return item
    return value if isinstance(value, dict) else item


def place_visuals(text: str, visuals) -> str:
    """`text` with each visual object (`visuals`, as the answer carried them as data) written in as a ```visual block: at its own
    [visual N] line, else after the text. Code only serialises; `finalize` checks, cleans and labels every block as for a fence
    (an item that is not an object becomes a block whose JSON is not a visual, so it is left out WITH its reason, never silently).
    A [visual N] line with no visual N is removed."""
    items = [_one_object(v) for v in list(visuals)[:VISUALS_MAX]] if isinstance(visuals, list) else []
    text = text or ""
    if not items:
        return _VISUAL_REF.sub("", text).strip() if _VISUAL_REF.search(text) else text
    blocks = [f"```visual\n{json.dumps(v, ensure_ascii=False)}\n```" for v in items]
    used: set[int] = set()

    def at(m: re.Match) -> str:
        n = int(m.group(1))
        if 1 <= n <= len(blocks) and n not in used:
            used.add(n)
            return blocks[n - 1]
        return ""

    text = _VISUAL_REF.sub(at, text)
    rest = [b for i, b in enumerate(blocks, start=1) if i not in used]
    return "\n\n".join(x for x in (text.strip(), *rest) if x)

