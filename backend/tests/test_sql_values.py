"""NO VALUE IS WRITTEN INTO A QUERY'S TEXT (owner, 27 Dec 2026: stop SQL injection).

A value goes to the database beside the query, as `?` or `:name`: then no word a person types can change what the query does. Names of
tables and columns cannot travel that way, so the app writes them into the text from its own fixed lists; that is allowed.

This reads every query text in `app/` and fails where something that is not a fixed name stands in the place of a VALUE: between quote
marks, or right after `=`, `<`, `>`, LIKE, LIMIT or OFFSET. A place that is safe for a reason the code itself shows is listed in `KNOWN`.
It reads f-strings and texts joined by `+`, the two ways this app builds a query. It does NOT see `.format` and `%`, nor what is written
inside `IN (...)`, `VALUES (...)` or after BETWEEN: there the app writes its `?` marks, which look the same as a value from here.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

HOLE = "\0"
_QUERY = re.compile(
    r"\b(?:SELECT|INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM)\b.*\b(?:FROM|INTO|SET|WHERE|VALUES)\b"
    r"|\b(?:AND|OR|WHERE|LIKE)\b.*(?:[=<>]|\bLIKE\b|\bIN\b)|\bLIKE\b"
    r"|\b(?:LIMIT|OFFSET)\b"
    # in small letters only a text that begins as a query: anywhere else these are the words of a sentence
    r"|\A\s*(?i:select\b.*\bfrom|insert\s+into|update\b.*\bset|delete\s+from)\b",
    re.DOTALL,
)
_VALUE_NEXT = re.compile(r"(?:[=<>]|\bLIKE|\bLIMIT|\bOFFSET)\s*$", re.IGNORECASE)
#: A fixed name of the code: `FAILED`, `states.READY`, `ORDER[0]`.
_FIXED = re.compile(r"(?:\w+\.)*_?[A-Z][A-Z0-9_]*(?:\[\d+\])?")

#: (file, what is written in): why it is no value from outside.
KNOWN = {
    (
        "job_queue.py",
        "stage_param",
    ): "the NAME of a parameter (':stage'), given by the code",
    ("letters.py", "word"): "runs over three words written in the same line",
    (
        "rulebook_v2_schema.py",
        "table",
    ): "the app's own table names, while it makes its tables",
}


def _parts(node: ast.AST) -> list[ast.AST] | None:
    """The pieces of a text put together in the code: an f-string, or texts joined by `+`."""
    if isinstance(node, ast.JoinedStr):
        return [
            v.value if isinstance(v, ast.FormattedValue) else v for v in node.values
        ]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = (_parts(x) or [x] for x in (node.left, node.right))
        return [*left, *right]
    return None


def written_in(source: str) -> list[tuple[int, str]]:
    """(line, expression) of each thing written into a query where a value belongs."""
    tree = ast.parse(source)
    inside = {
        id(child)
        for node in ast.walk(tree)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
        for child in (node.left, node.right)
    }
    found = []
    for node in ast.walk(tree):
        parts = None if id(node) in inside else _parts(node)
        if not parts:
            continue
        holes, text = [], ""
        for part in parts:
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                text += part.value
            else:
                holes.append(part)
                text += HOLE
        if not _QUERY.search(text):
            continue
        for hole, at in zip(holes, re.finditer(HOLE, text), strict=True):
            before, after = text[: at.start()], text[at.end() :]
            quoted = before.count("'") % 2 == 1
            as_value = _VALUE_NEXT.search(before) and not after.startswith((".", "("))
            words = ast.unparse(hole)
            if (quoted or as_value) and not _FIXED.fullmatch(words):
                found.append((hole.lineno, words))
    return found


def test_no_value_is_written_into_a_query():
    found = {
        (path.name, words): f"{path.relative_to(APP)}:{line}: {words}"
        for path in sorted(APP.rglob("*.py"))
        for line, words in written_in(path.read_text(encoding="utf-8"))
    }
    new = [where for key, where in found.items() if key not in KNOWN]
    assert not new, (
        "hand these values over as ? or :name, never inside the query's text: "
        + "; ".join(new)
    )
    assert not set(KNOWN) - set(found), "no longer there: take it off KNOWN"


def test_the_check_finds_each_way_of_writing_a_value_in():
    for bad in (
        "f\"SELECT * FROM users WHERE name = '{name}'\"",
        "f\"SELECT * FROM users WHERE name LIKE '%{name}%'\"",
        'f"SELECT * FROM users WHERE id = {user_id}"',
        'f"SELECT * FROM users LIMIT {count}"',
        '"SELECT * FROM users WHERE name = \'" + name + "\'"',
        "f\" AND title LIKE '%{typed}%'\"",
        'f" ORDER BY id LIMIT {limit} OFFSET {offset}"',
        'f"select * from users where id = {user_id}"',
    ):
        assert written_in(f"x = {bad}"), bad


def test_the_check_leaves_names_and_parameters_alone():
    for good in (
        'f"SELECT {column} FROM {table} WHERE {column} = ? AND id IN ({marks})"',
        "f\"SELECT * FROM jobs WHERE state = '{QUEUED}' OR state = '{states.READY}'\"",
        'f"SELECT 1 FROM jobs j WHERE j.id = {alias}.job_id"',
        'f"Please select {count} papers from the list"',
    ):
        assert not written_in(f"x = {good}"), good
