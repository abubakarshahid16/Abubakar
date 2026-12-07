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

#: THE FENCE RULE, SHARED WORD FOR WORD WITH THE SCREEN (`frontend/.../visual/visualSpec.ts`: NEWLINES, SPACES, FENCE_OPEN,
#: FENCE_CLOSE; both sides are tested on the same inputs, `frontend/.../visual/fenceCases.json`). The text is normalised first:
#: every line break (\r\n, \r, U+2028, U+2029) becomes \n and every other space character (tab, NBSP, the U+2000 spaces, U+FEFF
#: ...) becomes a plain space; then a fence is a line of "```" with optional spaces and the block's kind.
_NEWLINES = re.compile("\r\n|[\r\u2028\u2029\u0085]")
_SPACES = re.compile("[\t\v\f\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000\ufeff]")


def normalise(text: str) -> str:
    return _SPACES.sub(" ", _NEWLINES.sub("\n", text or ""))


#: The fenced blocks that may be drawn (on normalised text).
_BLOCK = re.compile(r"^ *``` *(chart|diagram) *\n(.*?)^ *``` *$", re.DOTALL | re.MULTILINE | re.IGNORECASE)
_OPENING = re.compile(r"^\s*```\s*(chart|diagram)\s*$", re.IGNORECASE)
_OPENING_LINE = re.compile(r"^ *``` *(chart|diagram) *$\n?", re.MULTILINE | re.IGNORECASE)

LABEL_MAX = 40
LABEL_WORDS = 6
UNIT_MAX = 20
MAX_POINTS = 200
MAX_SERIES = 8
MAX_NODES = 40
CHART_KINDS = ("bar", "line", "pie", "scatter")
_CHART_KEYS = {"type", "title", "x_label", "y_label", "unit", "labels", "series", "sources", "check"}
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


def _opt_label(o: dict, key: str, limit: int = LABEL_MAX):
    """(ok, value): an absent or empty field is fine (None); a present one must be a short label."""
    v = o.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        return True, None
    got = _label(v, limit)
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


def parse_chart(raw: str) -> dict | None:
    """The chart, rebuilt from its validated fields; None when it is not a drawable chart of short labels."""
    o = _json(raw)
    if o is None or set(o) - _CHART_KEYS or o.get("type") not in CHART_KINDS:
        return None
    kind = o["type"]
    spec: dict = {"type": kind}
    for key, limit in (("title", LABEL_MAX), ("x_label", LABEL_MAX), ("y_label", LABEL_MAX), ("unit", UNIT_MAX)):
        ok, val = _opt_label(o, key, limit)
        if not ok:
            return None
        if val is not None:
            spec[key] = val
    labels_raw = o.get("labels", [])
    if not isinstance(labels_raw, list):
        return None
    labels = [_label(x) for x in labels_raw]
    if any(x is None for x in labels):
        return None
    series_raw = o.get("series")
    if not isinstance(series_raw, list) or not 1 <= len(series_raw) <= MAX_SERIES or (kind == "pie" and len(series_raw) != 1):
        return None
    series, total = [], 0
    for s in series_raw:
        if not isinstance(s, dict) or set(s) - {"name", "values", "points"}:
            return None
        ok, name = _opt_label(s, "name")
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
    srcs = _sources(o.get("sources"))
    if srcs is None:
        return None
    spec.update(labels=labels, series=series, sources=srcs)
    return spec


def parse_diagram(raw: str) -> dict | None:
    """The diagram (JSON form only), rebuilt from its validated fields; None when it is not one of short labels."""
    o = _json(raw)
    if o is None or set(o) - _DIAGRAM_KEYS:
        return None
    nodes_raw, edges_raw = o.get("nodes"), o.get("edges")
    if not isinstance(nodes_raw, list) or not isinstance(edges_raw, list) or not 1 <= len(nodes_raw) <= MAX_NODES:
        return None
    if o.get("direction") not in (None, "LR", "TB"):
        return None
    ok, title = _opt_label(o, "title")
    if not ok:
        return None
    nodes, ids = [], set()
    for n in nodes_raw:
        if not isinstance(n, dict) or set(n) - {"id", "label"}:
            return None
        nid, label = _label(n.get("id")), _label(n.get("label"))
        if nid is None or label is None or nid in ids:
            return None
        ids.add(nid)
        nodes.append({"id": nid, "label": label})
    edges = []
    for e in edges_raw:
        if not isinstance(e, dict) or set(e) - {"from", "to", "label"}:
            return None
        a, b = _label(e.get("from")), _label(e.get("to"))
        ok, label = _opt_label(e, "label")
        if a not in ids or b not in ids or not ok:
            return None
        edges.append({"from": a, "to": b, "label": label})
    srcs = _sources(o.get("sources"))
    if srcs is None:
        return None
    spec = {"direction": o.get("direction") or "LR", "nodes": nodes, "edges": edges, "sources": srcs}
    if title:
        spec = {"title": title, **spec}
    return spec


# ------------------------------------------------------------------------------------------------------------ the number check

_NUMBER = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?")


def _to_number(raw: str) -> float | None:
    bare = raw.lstrip("+-")
    t = raw.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", bare) else raw.replace(",", ".")
    try:
        n = float(t)
    except ValueError:
        return None
    return n if math.isfinite(n) else None


#: Also the digits inside a letter+digit token ("B16.34" gives 16.34, "6D" gives 6): a block's words and the passages are read so.
_NUMBER_IN_TOKEN = re.compile(r"(?<![\d.,])(?:(?<!\w)[-+])?\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str, *, in_tokens: bool = False) -> list[float]:
    """Every number printed in a text, as the browser's `numbersIn` reads it ("1,200" is 1200, "-3" also gives 3); with
    `in_tokens` also the digits inside a tag or a standard's number, so "B16" is a number to find, not a word that hides one."""
    out: list[float] = []
    for m in (_NUMBER_IN_TOKEN if in_tokens else _NUMBER).finditer(text or ""):
        n = _to_number(m.group(0))
        if n is not None:
            out.append(n)
            if n < 0:
                out.append(-n)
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
    return nums + [n for w in words for n in numbers_in(w, in_tokens=True)]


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
    printed = [p for i in named for p in numbers_in(str(passages[i - 1].get("text") or ""), in_tokens=True)]
    missing = [n for n in counted if not any(_same(n, p) for p in printed)]
    found = [n for n in counted if n not in missing]
    state = "missing" if missing else ("found" if found else "small_only")
    return {"state": state, "checked": found, "missing": missing, **base}


def _clean(n: float):
    return int(n) if float(n).is_integer() else n


def block_hash(body: str) -> str:
    """The key of a block's server check: SHA-256 of the block's body exactly as the server wrote it (`visualSpec.blockHash`)."""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def checked_block(kind: str, body: str, passages: list[dict]) -> tuple[str, dict] | None:
    """The block rebuilt from its validated fields (no "check" key: an AI-written one is ignored) and the server's number check
    with the block's hash; None when it is not a valid block (it is then ordinary text). The check is NEVER written into the
    block: it goes to the message's `visual_checks`, which the screen matches by hash."""
    spec = parse_chart(body) if kind == "chart" else parse_diagram(body)
    if spec is None:
        return None
    check = check_numbers(block_numbers(kind, spec), spec["sources"], passages)
    canonical = json.dumps(spec, ensure_ascii=False)
    stored = {"hash": block_hash(canonical), **check,
              "checked": [_clean(x) for x in check["checked"]], "missing": [_clean(x) for x in check["missing"]]}
    return f"```{kind}\n{canonical}\n```", stored


#: What stands in for a block of data that could not be drawn (its raw JSON is never shown as checked or unchecked prose).
LEFT_OUT = "(A chart or diagram the AI wrote could not be drawn, so it was left out. AI-made, to be checked.)"


def finalize(text: str, passages: list[dict]) -> tuple[str, dict, list[dict]]:
    """THE ONE FINAL STEP OF EVERY CHAT ANSWER (`chat.ask` and the web turn, before the answer is stored or sent as done),
    whatever path wrote it - no tools, the local lane, the investigation, the document path. Every chart/diagram block is
    rebuilt by `checked_block` (any "check" the AI wrote is dropped and the server's is written; a block whose sources name no
    passage is "no_source": AI-made, to be checked); a block that is not valid loses its fences and is ordinary text (its
    figures checked against the passages when there are any, `answer.ground_numbers`), except raw JSON, which is left out
    with a plain note (`LEFT_OUT`). Returns the text, the counts and the server's checks keyed by block hash."""
    counts = {"blocks": 0, "numbers_found": 0, "to_be_checked": 0}
    checks: list[dict] = []
    if not text or "```" not in text:
        return text, counts, checks
    text = normalise(text)

    def take(m: re.Match) -> str:
        got = checked_block(m.group(1).lower(), m.group(2), passages)
        if got is None:
            body = m.group(2).rstrip("\n")
            if body.lstrip().startswith(("{", "[")):  # data the AI wrote, not sentences for a reader: never shown raw, unchecked
                return LEFT_OUT
            if passages:
                from . import answer as answer_mod

                body, _removed = answer_mod.ground_numbers(body, passages)
            return body
        block, check = got
        counts["blocks"] += 1
        if check["state"] == "found":
            counts["numbers_found"] += 1
        elif check["state"] != "no_numbers":
            counts["to_be_checked"] += 1
        kept.append(block)
        checks.append(check)
        return _marker(kept.nonce, len(kept) - 1)

    kept = Stash()
    out = _OPENING_LINE.sub("", _BLOCK.sub(take, text))  # an opening line never closed is not a block
    return restore(re.sub(r"\n{3,}", "\n\n", out).strip(), kept), counts, checks


def finalize_result(result: dict, passages: list[dict]) -> dict:
    """`finalize` on a chat result's answer. The server's checks go to `visual_checks` (stored with the message, returned by the
    API, matched by the screen by hash; always written, so nothing earlier survives) and the counts to its verification."""
    answer_text = result.get("answer")
    checks: list[dict] = []
    if isinstance(answer_text, str):
        result["answer"], counts, checks = finalize(answer_text, passages)
        if counts["blocks"] and isinstance(result.get("verification"), dict):
            result["verification"] = {**result["verification"], "visual_blocks": counts}
    result["visual_checks"] = checks
    return result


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


def stash(text: str, passages: list[dict] | None = None) -> tuple[str, Stash]:
    """The text with each VALID chart/diagram block replaced by a marker line (its number check stored in it); an invalid one
    loses its fence lines and stays as ordinary text for the claim check."""
    blocks = Stash()
    text = normalise(text)

    def take(m: re.Match) -> str:
        got = checked_block(m.group(1).lower(), m.group(2), passages or [])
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
    return _OPENING_LINE.sub("", out), blocks  # an opening line never closed is not a block either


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
INSTRUCTIONS = """

TABLES, CHARTS AND DIAGRAMS: when the question asks for a comparison, a trend, a breakdown or a flow, show it, not only words.
- A comparison of several items on several values: a markdown table. Every row ends with its own citation [Sn "exact words"]; a
  row you cannot quote is not written.
- A chart ONLY when the numbers come from the sources: write a fenced block ```chart containing JSON:
  {"type": "bar" | "line" | "pie" | "scatter", "title": "...", "x_label": "...", "y_label": "...", "unit": "bar",
   "labels": ["A", "B"], "series": [{"name": "...", "values": [10, 12]}], "sources": [1, 2]}
  (scatter: "series": [{"name": "...", "points": [[x, y], ...]}]). Every number is copied from the source numbers listed in
  "sources", with its unit; a value you do not have is null, never 0. Label both axes. A pie states a whole (a total), so its
  shares add up to it; never give a percentage without what it is a percentage of.
- A flow or block diagram: a fenced block ```diagram containing JSON
  {"title": "...", "direction": "LR", "nodes": [{"id": "a", "label": "..."}], "edges": [{"from": "a", "to": "b", "label": "..."}],
   "sources": [1]} - only what the sources say is connected to what.
- Every title, label, name and node text is a short name (at most 40 characters, no sentence, no verdict); a block with a
  sentence in it is not drawn. No other keys.
- Never a chart or diagram for a question that has a one-line answer. Write the sentences of your answer outside the block, with
  their citations as always."""
