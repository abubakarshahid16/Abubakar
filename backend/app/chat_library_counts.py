"""THE LIBRARY'S COUNTS FOR A CHART, BY CODE, ON EVERY CHAT ENGINE (goal 8: "a bar chart of the documents by kind" drew a sample of two
searches, because chat had no tool that counts the library; the chat database tools stay off, CHAT_DATABASE_TOOLS_ENABLED).

ONE NARROW TOOL, `library_counts`: how many documents the caller may open, by kind, by role and by kind x role. COUNTS ONLY: never a
title, an id, a file name or a word of a document. The client's register is counted like any document and never named (nothing is
named). The same answer on every engine:
  * the Claude chat (`chat_claude_first`, the Claude API and the connected Claude app) and the app's investigation (`chat_agentic`)
    may call the tool; its result is numbers and fixed words, so it adds no document to what a request carries;
  * a pure "documents by kind / by role" question (a chart of it, a breakdown) is answered by code before any model, on Local too
    (`answer`), exactly as a pure count question is (`chat_counts`).

THE BOUNDARY (CLAUDE.md rules 4 and 5): the counts are over the documents the caller may open, the SAME set and the SAME count by kind
as GET /api/classification/coverage (`document_register_list.kind_counts` over the caller's `allowed_document_ids`: their grants, an
intersection, never a union). A document outside it is not counted. Every answer states it: "documents you can open: N".

"COUNTED BY CODE" COMES FROM THE SERVER, NEVER FROM THE AI'S TEXT (REVIEW.md, 7 Dec 2026, #2194). The turn keeps every count the tool
gave (`result["library_counts"]`, server-side; never stored, never shown); the one final step of every chat answer
(`chat_visual_blocks.finalize`) compares each chart with them (`counted_check`): every stated value of every row equals the count of
that row's label(s), and every other number the chart writes is one of those counts. Then the block's out-of-band record (keyed by the
block's hash) says state "counted"; any other chart keeps the ordinary number check ("AI-made, to be checked" when not found).
"""

from __future__ import annotations

import json
import re

from .db import connect

NAME = "library_counts"
TOOL = {
    "name": NAME,
    "description": (
        "Count the documents in the library that the user may open, by kind (contract, standard, datasheet, ...), by role "
        "(contractor submittal, company standard, ...), by kind and role together, by discipline and by issue status. Counted by code from the app's own records: "
        "numbers only, no titles and no document text. Use it for any question about how many documents of each kind or role the "
        "library holds, and for a chart of that."
    ),
    "input_schema": {"type": "object", "properties": {}},
}
#: Said in the Claude chat's system prompt and the investigation's (one line each).
PROMPT_LINE = ("For how many documents the library holds by kind, role, discipline or issue status (or a chart of that), call "
               "library_counts: code counts them; never count from search results.")
REASON = "counted from the app's own records, not from document text"
NO_ROLE = "no role recorded"
#: What a document with no recorded discipline or status is counted under (`document_register_list.NO_VALUE`).
L_NO_VALUE = {"discipline": "no discipline recorded", "status": "no status recorded"}


def _role_words(role: str | None) -> str:
    return NO_ROLE if not role else role.replace("_", " ").lower()


def counts(allowed_document_ids) -> dict:
    """{"documents", "boundary", "by_kind" [{kind, label, count}] (the coverage's own rows, zeros included), "by_role" [{role, label,
    count}], "by_kind_role" [{kind, kind_label, role, role_label, count}] (non-zero), "by_discipline" / "by_status" [{value, label,
    count}] (the register's recorded values, `document_register_list.tally`), "awaiting_type", "kind_note"}. Only documents in
    `allowed_document_ids` (the caller's read set), the same boundary as `document_register_list.kind_counts`."""
    from . import document_register as R
    from . import document_register_list as L

    allowed = frozenset(str(d) for d in (allowed_document_ids or ()))
    counted = L.kind_counts(allowed)
    per_kind = L.kinds(allowed)  # the same documents, the same kind decision, as the count by kind
    ids = sorted(per_kind)
    roles: dict[str, str | None] = {}
    if ids:
        marks = ",".join("?" for _ in ids)
        roles = {r[0]: r[1] for r in connect().execute(
            f"SELECT document_id, document_role FROM document_classification WHERE document_id IN ({marks})", ids)}
    kind_label = dict(R.BUTTONS)
    by_role: dict[str | None, int] = {}
    pairs: dict[tuple[str, str | None], int] = {}
    for doc, kind in per_kind.items():
        kind = R.SHOWN_AS.get(kind, kind)  # one "Type unclear", as in the count by kind
        role = roles.get(doc) or None
        by_role[role] = by_role.get(role, 0) + 1
        pairs[(kind, role)] = pairs.get((kind, role), 0) + 1
    order = {k: i for i, k in enumerate(R.BUTTON_IDS)}
    total = int(counted["documents"])
    left_out = L.kept_words(int(counted["merged_files_kept"]), int(counted["copies_set_aside"]))
    fields = L.recorded_fields(allowed)  # the same documents again: the Documents page's Discipline and Status columns
    return {
        "documents": total,
        # rule 4: the boundary, and the merged copies it leaves out (the Documents page's own count, `document_register_list.total`)
        "boundary": f"documents you can open: {total}" + (f", {left_out}" if left_out else ""),
        "by_discipline": L.tally(fields, "discipline"),
        "by_status": L.tally(fields, "status"),
        "by_kind": [dict(row) for row in counted["by_kind"]],
        "by_role": [{"role": role, "label": _role_words(role), "count": n}
                    for role, n in sorted(by_role.items(), key=lambda kv: (kv[0] is None, -kv[1], kv[0] or ""))],
        "by_kind_role": [{"kind": k, "kind_label": kind_label.get(k, k), "role": r, "role_label": _role_words(r), "count": n}
                         for (k, r), n in sorted(pairs.items(), key=lambda kv: (order.get(kv[0][0], 99), kv[0][1] is None, kv[0][1] or ""))],
        "awaiting_type": int(counted["awaiting_type"]),
        "kind_note": counted["boundary"],
    }  # fmt: skip


def tool_text(c: dict) -> str:
    """The tool's answer to the model: the counts and how to chart them (numbers and fixed words only)."""
    kinds = "; ".join(f"{r['label']} {r['count']}" for r in c["by_kind"])
    roles = "; ".join(f"{r['label']} {r['count']}" for r in c["by_role"])
    both = "; ".join(f"{r['kind_label']} / {r['role_label']} {r['count']}" for r in c["by_kind_role"])
    disciplines = "; ".join(f"{r['label']} {r['count']}" for r in c["by_discipline"])
    statuses = "; ".join(f"{r['label']} {r['count']}" for r in c["by_status"])
    return (
        f"COUNTED BY CODE from the app's own records (no document text). {c['boundary'][0].upper()}{c['boundary'][1:]}.\n"
        f"By kind: {kinds}.\nBy role: {roles}.\nBy kind and role: {both or 'none'}.\n"
        f"By discipline (as the register records it): {disciplines or 'none'}.\n"
        f"By issue status (as the register records it): {statuses or 'none'}.\n"
        f"{c['kind_note']} Documents with no recorded kind yet: {c['awaiting_type']}.\n"
        "To chart these, copy every number exactly with its kind or role written as here (one row per kind or role, or per kind "
        "and role), and name no source: code compares the chart with these counts and marks it counted by code. Say in the "
        f"answer that the counts cover the {c['boundary']}."
    )


# --------------------------------------------------------------------------------------- the chart check


def _norm(s) -> str:
    s = re.sub(r"[\s_\-]+", " ", str(s or "").strip().lower())
    return s.strip()


def _forms(s: str) -> set[str]:
    """A label and its singular (contracts -> contract, studies -> study, P&IDs -> p&id)."""
    n = _norm(s)
    out = {n}
    if n.endswith("ies") and len(n) > 4:
        out.add(n[:-3] + "y")
    if n.endswith("s") and len(n) > 3:
        out.add(n[:-1])
    return out


def _table(c: dict) -> tuple[dict[str, int], dict[tuple[str, str], int], set[int]]:
    """(one label -> count, (label, label) -> count, every count) of one tool result. Ambiguous labels are left out."""
    one: dict[str, int] = {}
    clash: set[str] = set()

    def put(names, n: int) -> None:
        for name in names:
            for f in _forms(name):
                if f in one and one[f] != n:
                    clash.add(f)
                one[f] = n

    for r in c["by_kind"]:
        put([r["kind"], r["label"]], r["count"])
    for r in c["by_role"]:
        put([r["role"] or NO_ROLE, r["label"]], r["count"])
    for r in (*c.get("by_discipline", ()), *c.get("by_status", ())):
        put([r["label"]], r["count"])
    put(["total", "all documents", "documents", "all"], c["documents"])
    for f in clash:
        one.pop(f, None)
    two: dict[tuple[str, str], int] = {}
    for r in c["by_kind_role"]:
        for k in {*_forms(r["kind"]), *_forms(r["kind_label"])}:
            for ro in {*_forms(r["role"] or NO_ROLE), *_forms(r["role_label"])}:
                two[(k, ro)] = r["count"]
                two[(ro, k)] = r["count"]
    every = {r["count"] for r in c["by_kind"]} | {r["count"] for r in c["by_role"]} | {r["count"] for r in c["by_kind_role"]}
    every |= {r["count"] for r in (*c.get("by_discipline", ()), *c.get("by_status", ()))}
    return one, two, every | {c["documents"]}


def _lookup(labels: list[str], one: dict, two: dict) -> int | None:
    if len(labels) == 1:
        return next((one[f] for f in _forms(labels[0]) if f in one), None)
    if len(labels) == 2:
        return next((two[(a, b)] for a in _forms(labels[0]) for b in _forms(labels[1]) if (a, b) in two), None)
    return None


def _v1_rows(spec: dict) -> list[tuple[list[str], list[float]]] | None:
    """(labels, stated values) per row of a v1 chart, or None when its drawn numbers are not the rows' own values (a temporal or
    assumed field, a bin, an aggregation other than a plain sum, a normalised stack)."""
    if spec.get("kind") != "chart":
        return None
    fields = spec["data"]["fields"]
    for ly in spec.get("layers") or []:
        if ly.get("stack") == "normalize":
            return None
        for ch in (ly.get("encode") or {}).values():
            if ch.get("bin") is not None or ch.get("agg") not in (None, "sum"):
                return None
    if any(f["type"] == "temporal" or (f["type"] == "quantitative" and f.get("basis") == "assumed") for f in fields):
        return None
    if any(f.get("formula") for f in fields):
        return None
    rows = []
    for r in spec["data"]["rows"]:
        labels = [str(v) for f, v in zip(fields, r, strict=True) if f["type"] in ("nominal", "ordinal") and v is not None]
        values = [v for f, v in zip(fields, r, strict=True) if f["type"] == "quantitative" and v is not None]
        rows.append((labels, values))
    return rows


def _v1_words(spec: dict) -> list[str]:
    return [spec.get("title") or "", *(spec.get("notes") or []), *(f["name"] for f in spec["data"]["fields"])]


#: A chart is counted only when it says it is about the library's documents (its title, when it has one): values that equal the
#: counts under another subject's title ("pumps by kind") are not the library's counts.
_ABOUT_LIBRARY = re.compile(r"\b(?:documents?|library|files?|papers?)\b", re.IGNORECASE)


def counted_check(spec: dict, results: list[dict] | None) -> dict | None:
    """The record of a v1 chart (`visual_spec` canonical spec) whose every stated value equals the code count of its row's label(s)
    in ONE of this turn's tool results: {"state": "counted", "checked", "missing": [], "sources": [], "ignored", "boundary"};
    None otherwise (the ordinary number check then decides)."""
    if not results:
        return None
    rows = _v1_rows(spec)
    if not rows or not any(values for _labels, values in rows):
        return None
    if spec.get("title") and not _ABOUT_LIBRARY.search(str(spec["title"])):
        return None
    from .chat_visual_blocks import _same, numbers_in, trivial

    for c in results:
        one, two, every = _table(c)
        ok = True
        seen: list[float] = []
        for labels, values in rows:
            want = _lookup(labels, one, two)
            if want is None and values:
                ok = False
                break
            for v in values:
                if not _same(float(v), float(want)):
                    ok = False
                    break
                seen.append(v)
            if not ok:
                break
        if not ok:
            continue
        stray = [n for w in _v1_words(spec) for n in numbers_in(w) if not trivial(abs(n)) and not any(_same(n, e) for e in every)]
        if stray:
            continue
        distinct = sorted({v for v in seen})
        shown = [int(v) if float(v).is_integer() else v for v in distinct]
        return {"state": "counted", "checked": shown, "missing": [], "sources": [], "ignored": 0, "boundary": c["boundary"]}
    return None


# --------------------------------------------------------------------------------------- a pure breakdown question, by code

_AXIS_KIND = r"(?:kinds?|types?|categor(?:y|ies)|document\s+types?)"
_AXIS_ROLE = r"roles?"
_AXIS_DISCIPLINE = r"disciplines?"
_AXIS_STATUS = r"(?:issue\s+)?status(?:es)?"
_ASKS = re.compile(r"\b(?:chart|graph|plot|breakdown|break\s+down|split|distribution|bar|pie)\b|\bhow\s+many\b|\bcount\b|\bnumber\s+of\b",
                   re.IGNORECASE)
_AXES = rf"{_AXIS_KIND}|{_AXIS_ROLE}|{_AXIS_DISCIPLINE}|{_AXIS_STATUS}"
_BY = re.compile(rf"\b(?:by|per|each|every|of\s+each|across)\s+(?:document\s+)?({_AXES})\b", re.IGNORECASE)
_AND_AXIS = re.compile(rf"\b(?:and|&)\s+({_AXES})\b", re.IGNORECASE)
_SUBJECT = re.compile(r"\b(?:documents?|library|files?|papers?|collection)\b", re.IGNORECASE)
#: Words that only frame the request; any other word left makes it a question about content (the normal answer handles it).
_FRAME = frozenset(
    re.findall(
        r"\w+",
        """chart charts graph graphs plot plots breakdown break down split distribution bar bars pie column columns draw make show
        give create produce display render visualise visualize kind kinds type types category categories role roles document
        discipline disciplines status statuses issue
        documents library files file papers paper collection held hold holds each every per by across and with of as in on the a an
        my our me us we you your i please can could would will do does is are there how many much number count counts total totals
        all what which whats chart from app database records record system stored loaded uploaded together also both plus""",
    )
)


def _axis(word: str) -> str:
    w = word.lower()
    if w.startswith("role"):
        return "role"
    if w.startswith("discipline"):
        return "discipline"
    if "status" in w:
        return "status"
    return "kind"


def asks(question: str) -> tuple[str, ...] | None:
    """The axes ("kind", "role", "discipline", "status", in the order asked) when the question asks ONLY for the library's
    documents by them (a chart or a breakdown); None for anything else (content, a narrowing word, one paper)."""
    q = (question or "").strip()
    if not q or not _ASKS.search(q) or not _SUBJECT.search(q):
        return None
    axes = [m.group(1).lower() for m in _BY.finditer(q)]
    if not axes:
        return None
    axes += [m.group(1).lower() for m in _AND_AXIS.finditer(q)]  # "by kind and role"
    from . import corpus

    if corpus.narrowed(q):
        return None
    words = re.findall(r"[a-z']+|\d+", q.lower())
    if any(w.strip("'") not in _FRAME for w in words):
        return None
    return tuple(dict.fromkeys(_axis(a) for a in axes))


def _field_chart(c: dict, field: str) -> str:
    """One register field's counts as a chart block (every value, "no ... recorded" included: the bars add up to the total)."""
    from . import chat_visual_blocks, visual_spec

    name = "Discipline" if field == "discipline" else "Status"
    rows = [[r["label"], r["count"]] for r in c[f"by_{field}"] if r["count"]]
    title = f"Documents by {'discipline' if field == 'discipline' else 'issue status'}"
    if chat_visual_blocks.grammar_on() and visual_spec.enabled():
        fields = [{"name": name, "type": "nominal"}, {"name": "Documents", "type": "quantitative", "basis": "stated"}]
        block = {"v": 1, "kind": "chart", "title": title, "sources": [], "data": {"fields": fields, "rows": rows},
                 "layers": [{"mark": "bar", "encode": {"x": {"field": name}, "y": {"field": "Documents"}}}]}
        return f"```visual\n{json.dumps(block, ensure_ascii=False)}\n```"
    old = {"type": "bar", "title": title, "x_label": name, "y_label": "Documents", "labels": [r[0] for r in rows],
           "series": [{"name": "Documents", "values": [r[1] for r in rows]}], "sources": []}
    return f"```chart\n{json.dumps(old, ensure_ascii=False)}\n```"


def _chart(c: dict, by_kind: bool, by_role: bool) -> str:
    """The chart block code writes from the counts: a ```visual block (the grammar on) or an older ```chart block."""
    from . import chat_visual_blocks, visual_spec

    if by_kind and by_role:
        rows = [[r["kind_label"], r["role_label"], r["count"]] for r in c["by_kind_role"]]
        title = "Documents by kind and role"
    elif by_role:
        rows = [[r["label"], r["count"]] for r in c["by_role"] if r["count"]]
        title = "Documents by role"
    else:
        rows = [[r["label"], r["count"]] for r in c["by_kind"] if r["count"]]
        title = "Documents by kind"
    if chat_visual_blocks.grammar_on() and visual_spec.enabled():
        label_fields = [{"name": "Kind", "type": "nominal"}] if (by_kind or not by_role) else []
        if by_role:
            label_fields.append({"name": "Role", "type": "nominal"})
        fields = [*label_fields, {"name": "Documents", "type": "quantitative", "basis": "stated"}]
        enc = {"x": {"field": label_fields[0]["name"]}, "y": {"field": "Documents"}}
        layer: dict = {"mark": "bar", "encode": enc}
        if len(label_fields) == 2:
            enc["color"] = {"field": "Role"}
            layer["stack"] = "zero"
        block = {"v": 1, "kind": "chart", "title": title, "sources": [], "data": {"fields": fields, "rows": rows}, "layers": [layer]}
        return f"```visual\n{json.dumps(block, ensure_ascii=False)}\n```"
    if len(rows) and len(rows[0]) == 3:
        kinds = list(dict.fromkeys(r[0] for r in rows))
        roles = list(dict.fromkeys(r[1] for r in rows))
        at = {(r[0], r[1]): r[2] for r in rows}
        series = [{"name": ro, "values": [at.get((k, ro)) for k in kinds]} for ro in roles]
        old = {"type": "bar", "title": title, "x_label": "Kind", "y_label": "Documents", "labels": kinds, "series": series,
               "stacked": True, "sources": []}
    else:
        old = {"type": "bar", "title": title, "x_label": "Role" if by_role else "Kind", "y_label": "Documents",
               "labels": [r[0] for r in rows], "series": [{"name": "Documents", "values": [r[1] for r in rows]}], "sources": []}
    return f"```chart\n{json.dumps(old, ensure_ascii=False)}\n```"


def answer(question: str, *, allowed_document_ids: frozenset[str]) -> dict | None:
    """The chat answer to a pure "documents by kind / by role" question, written by code from the counts, with its chart (None: not
    such a question). Nothing is sent anywhere, on any engine."""
    got = asks(question)
    if got is None:
        return None
    by_kind, by_role = "kind" in got, "role" in got
    c = counts(allowed_document_ids)
    none = [r["label"] for r in c["by_kind"] if not r["count"]] if by_kind and not by_role else []
    lines = [f"Counted by code from the app's own records ({c['boundary']}; no document text was read)."]
    if c["documents"]:
        if by_kind or by_role:
            lines += ["", _chart(c, by_kind, by_role), ""]
        for field in ("discipline", "status"):
            if field in got:
                lines += ["", _field_chart(c, field), ""]
    for field, words in (("discipline", "discipline"), ("status", "issue status")):
        if field in got:
            lines.append(f"The {words} is counted as the register records it (the Documents page's "
                         f"{'Discipline' if field == 'discipline' else 'Status'} column); documents with none are counted under "
                         f"\"{L_NO_VALUE[field]}\", so the bars add up to {c['documents']}.")
    if none:
        lines.append(f"Kinds with no document you can open are not drawn: {', '.join(none)}.")
    if by_kind:
        lines.append(c["kind_note"])
        if c["awaiting_type"]:
            lines.append(f"{c['awaiting_type']} of them have no recorded kind yet.")
    if by_role and any(r["role"] is None for r in c["by_role"]):
        lines.append("Documents with no recorded role are counted under \"no role recorded\".")
    return {
        "question": question, "retrieval_mode": "metadata", "reranked": False, "timings": {}, "candidates_considered": 0,
        "answer_type": "metadata", "answer": "\n".join(lines).strip(), "reason": REASON, "input_kind": "corpus_question",
        "examples": [], "passages": [], "seconds": 0.0, "library_counts": [c],
    }  # fmt: skip
