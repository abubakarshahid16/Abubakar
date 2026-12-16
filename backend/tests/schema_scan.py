"""Every table the app's SOURCE declares, with its columns, read from the code itself (not from a schema a test happened to build).

`CREATE TABLE` statements (a literal name, a module constant, or `{CONSTANT}` inside an f-string), `ALTER TABLE ... ADD COLUMN`
and `add_column_if_missing(...)` calls, over every module under `backend/app`. A table made lazily by a module no test builds is
still found, so a new table naming a document cannot ship unfiled in `app/document_refs.py` (`test_o14_sealed_records.py`).
"""

from __future__ import annotations

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

_NAME = r"[\"'`]?(\{?[A-Za-z_][A-Za-z_0-9.]*\}?)[\"'`]?"
_CREATE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?" + _NAME + r"\s*\(", re.I
)
_ALTER = re.compile(
    r"ALTER\s+TABLE\s+"
    + _NAME
    + r"\s+ADD\s+(?:COLUMN\s+)?[\"'`]?([A-Za-z_][A-Za-z_0-9]*)",
    re.I,
)
_ADD = re.compile(
    r"add_column_if_missing\(\s*(?:\w+\s*,\s*)?([A-Za-z_\"'][A-Za-z_0-9\"']*)\s*,\s*[\"']([a-z_][a-z_0-9]*)[\"']"
)
_CONST = re.compile(
    r"^([A-Z_][A-Z_0-9]*)\s*(?::\s*\w+\s*)?=\s*[\"']([a-z_][a-z_0-9]*)[\"']\s*$", re.M
)
_TUPLE = re.compile(
    r"^((?:[A-Z_][A-Z_0-9]*\s*,\s*)+[A-Z_][A-Z_0-9]*)\s*=\s*\(([^)]*)\)", re.M
)
_IMPORT = re.compile(r"^\s*from\s+(\.+)([\w.]*)\s+import\s+(\([^)]*\)|[^\n]+)", re.M)
_NOT_COLUMN = {"primary", "unique", "foreign", "check", "constraint"}


def _constants(text: str) -> dict[str, str]:
    out = dict(_CONST.findall(text))
    for names, values in _TUPLE.findall(text):
        keys = [n.strip() for n in names.split(",")]
        vals = re.findall(r"[\"']([a-z_][a-z_0-9]*)[\"']", values)
        if len(keys) == len(vals):
            out.update(zip(keys, vals, strict=True))
    return out


def _body(text: str, start: int) -> str:
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i]
    return ""


def _columns(body: str) -> list[str]:
    out, depth, item = [], 0, ""
    for ch in body + ",":
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            m = re.match(r"\s*[\"'`]?([A-Za-z_][A-Za-z_0-9]*)", item)
            if m and m.group(1).lower() not in _NOT_COLUMN:
                out.append(m.group(1))
            item = ""
        else:
            item += ch
    return out


def scan(sources: dict[str, str]) -> tuple[dict[str, set[str]], list[tuple[str, str]]]:
    """({table: columns}, [(module, name the scan could not resolve)]). A lower-case `{placeholder}` is a generic helper's own
    parameter (a column adder), not a table, and is skipped."""
    tables: dict[str, set[str]] = {}
    unresolved: list[tuple[str, str]] = []
    own = {module: _constants(text) for module, text in sources.items()}
    for module, text in sources.items():
        consts = dict(own[module])
        for dots, name, names in _IMPORT.findall(
            text
        ):  # `from .aim_review_store import RUNS`: the other module's constant
            base = Path(module).parent
            for _ in range(len(dots) - 1):
                base = base.parent
            other = str(base / (name.replace(".", "/") + ".py")) if name else ""
            for item in re.findall(
                r"([A-Z_][A-Z_0-9]*)(?:\s+as\s+([A-Z_][A-Z_0-9]*))?", names
            ):
                if item[0] in own.get(other.removeprefix("./"), {}):
                    consts.setdefault(
                        item[1] or item[0], own[other.removeprefix("./")][item[0]]
                    )

        def resolve(
            raw: str, module: str = module, consts: dict = consts
        ) -> str | None:
            raw = raw.strip("\"'")
            name = raw.strip("{}")
            if raw.startswith("{") or name.isupper():
                if name.islower():
                    return ""  # a helper's parameter
                if name not in consts:
                    unresolved.append((module, raw))
                    return None
                return consts[name]
            return raw

        for m in _CREATE.finditer(text):
            if t := resolve(m.group(1)):
                tables.setdefault(t, set()).update(_columns(_body(text, m.end() - 1)))
        for m in _ALTER.finditer(text):
            if t := resolve(m.group(1)):
                tables.setdefault(t, set()).add(m.group(2))
        for m in _ADD.finditer(text):
            if t := resolve(m.group(1)):
                tables.setdefault(t, set()).add(m.group(2))
    return tables, unresolved


def app_sources() -> dict[str, str]:
    return {
        str(p.relative_to(APP)): p.read_text(encoding="utf-8")
        for p in sorted(APP.rglob("*.py"))
    }


#: Document-naming columns of tables made lazily by modules the registry test's schema never built, found by the SOURCE scan
#: (`tests/schema_scan.py`) on 16 Dec 2026. They predate that scan and still need their delete action decided; this list may
#: only SHRINK (`test_o14_sealed_records.py` fails on a new unfiled column and on an entry here that is now filed).
NOT_YET_FILED = frozenset(
    {
        ("agent_review_answer", "submittal_document_id"),
        ("agent_review_rule", "standard_document_id"),
        ("agent_review_role_read", "document_id"),
        ("agent_review_run", "submittal_document_id"),
        ("compile_runs", "standard_document_id"),
        ("compiled_rules", "standard_document_id"),
        ("correspondence_items", "document_id"),
        ("datasheet_reader_runs", "document_id"),
        ("index_docs", "document_id"),
        ("ocr_box", "document_id"),
        ("ocr_box_page", "document_id"),
        ("page_picture_reads", "document_id"),
        ("picture_reading_consent", "document_id"),
        ("picture_reading_passes", "document_id"),
        ("pid_drawing_readings", "document_id"),
        ("project_specification_mark", "spec_document_id"),
        ("project_specification_mark", "submittal_document_id"),
        ("project_specification_run", "spec_document_id"),
        ("review_point_added", "paper_document_id"),
        ("review_point_decision", "paper_document_id"),
        ("review_point_undo", "paper_document_id"),
        ("rulebook_provenance", "standard_document_id"),
        ("rulebook_snapshot", "standard_document_id"),
        ("standard_edition", "document_id"),
    }
)
