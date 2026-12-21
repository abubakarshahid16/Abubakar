"""SOURCE GUARD (owner, 16 Dec 2026: every AI reasoning step runs on the Claude app; the AI on this computer is never offered).

No user-facing string in backend/app or frontend/src may OFFER the local model as a way to reason: "choose the AI on this
computer", "write it with the local model", "Choose Local only", "retry locally", "run it on this computer instead", or a picker
entry `{ value: 'local', label: 'Local only' }`. Allowed: statements about extraction, search or storage, and an old result labelled
"(earlier version)" (only that exact label text is removed before the scan; the words around it are still read).

How it reads (so a phrase split over lines, pieces, a template or an f-string is still seen):
- Python: every string expression that is not a docstring, with "a" + "b" joins, implicit joins and f-string pieces merged
  (each {value} read as a space).
- TypeScript / TSX: the whole file text with comments dropped, "a" + "b" joins merged, `${...}` and JSX `{...}` read as a space, and
  all white space (line breaks too) folded to one space.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

LOCAL = r"(?:the\s+)?(?:local\s+model|AI\s+on\s+this\s+computer|Local\s+only|local\s+AI|Local\s+model)"
OFFER = re.compile(
    rf"\b(?:choose|pick|select|switch\s+to|try|use|write\s+(?:it|this|the\s+reply|them)\b[a-z\s]{{0,12}}with|answer\s+(?:it\s+)?with|review\s+(?:it\s+)?with)\s+{LOCAL}"
    rf"|\b(?:or|then)\s+(?:choose|use)\s+local\b"
    rf"|\bchoose\s+the\s+(?:local|AI\s+on\s+this)"
    r"|\b(?:retry|run|answer|write|review)\b[^.!?]{0,30}\blocally\b"
    r"|\bon\s+this\s+computer\s+instead\b"
    r"|\blabel\s*[:=]\s*[\"'`]Local only[\"'`]"
    r"|\bvalue\s*[:=]\s*[\"'`]local[\"'`]\s*,\s*label",
    re.IGNORECASE,
)
EARLIER = re.compile(r"\(earlier version[^)]*\)", re.IGNORECASE)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", EARLIER.sub(" ", text))


def offers_in(text: str) -> list[str]:
    """The offers found in one piece of already-joined text (a few words around each, for the message)."""
    flat = _clean(text)
    return [flat[max(0, m.start() - 30): m.end() + 30] for m in OFFER.finditer(flat)]


def _py_text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else " " for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _py_text(node.left), _py_text(node.right)
        return left + right if left is not None and right is not None else None
    return None


def python_offers(source: str) -> list[str]:
    tree = ast.parse(source)
    skip: set[int] = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
            skip.add(id(n.body[0].value))
    found: list[str] = []

    def visit(node: ast.AST) -> None:
        if id(node) in skip:
            return
        text = _py_text(node)
        if text is not None:
            found.extend(offers_in(text))
            return  # a maximal string expression: its children are part of it
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return found


def ts_offers(source: str) -> list[str]:
    text = re.sub(r"/\*.*?\*/", " ", source, flags=re.S)  # block comments, JSX {/* */} ones too
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
    text = re.sub(r"([\"'`])\s*\+\s*[\"'`]", "", text)  # "a" + "b"
    text = re.sub(r"\$\{[^{}]*\}", " ", text)  # template placeholders
    text = re.sub(r"\{[^{}]*\}", lambda m: " " if "label" not in m.group(0) and "value" not in m.group(0) else m.group(0), text)
    return offers_in(text)


def _files(base: Path, suffixes: tuple[str, ...]):
    for path in sorted(base.rglob("*")):
        if path.suffix in suffixes and ".test." not in path.name and not path.name.startswith("test_") \
                and "node_modules" not in path.parts and "tests" not in path.parts:
            yield path


def test_no_backend_string_offers_the_local_model_for_reasoning():
    hits = [f"{p.relative_to(ROOT)}: ...{h}..." for p in _files(ROOT / "backend" / "app", (".py",))
            for h in python_offers(p.read_text(encoding="utf-8"))]
    assert not hits, "a user-facing string offers the AI on this computer:\n" + "\n".join(hits)


def test_no_screen_string_offers_the_local_model_for_reasoning():
    hits = [f"{p.relative_to(ROOT)}: ...{h}..." for p in _files(ROOT / "frontend" / "src", (".ts", ".tsx"))
            for h in ts_offers(p.read_text(encoding="utf-8"))]
    assert not hits, "a screen string offers the AI on this computer:\n" + "\n".join(hits)


# The guard itself, proven on planted shapes written to real files and read through the real scan functions.
PLANTED_TS = {
    "one_line.tsx": '<p>Try again, or write it with the local model.</p>',
    "jsx_wrapped.tsx": "<p>\n  Try again, or choose\n  the AI on this computer.\n</p>",
    "verb_then_phrase.tsx": "<p>\n  You can use\n  the local model\n</p>",
    "plus_join.ts": 'export const X = "Choose the AI on " + "this computer";',
    "template.ts": "export const X = `Please choose the AI on ${where} this computer`;",
    "run_instead.tsx": "<p>Run it on this computer instead.</p>",
    "locally.tsx": "<p>Answer it locally.</p>",
    "picker.ts": "export const C = [{ value: 'local', label: 'Local only' }];",
    "picker_label.ts": "const C = { label: 'Local only' };",
    "star_line.tsx": "<p>\n* Choose Local only to review here.\n</p>",
    "earlier_not_exempt.tsx": "<p>Choose the AI on this computer (earlier version).</p>",
}
PLANTED_PY = {
    "plain.py": 'X = "Try again, or write it with the local model"',
    "implicit.py": 'X = ("Try again, or choose "\n     "the AI on this computer")',
    "plus.py": 'X = "Choose the AI on " + "this computer"',
    "fstring.py": 'X = f"Please choose {a} the AI on this computer"',
    "fstring_split.py": 'X = f"Please choose the AI {x}" f" on this computer"',
    "locally.py": 'X = "Retry locally or shorten the request."',
    "instead.py": 'X = "Run it on this computer instead."',
}
ALLOWED = {
    "label.tsx": "<p>Written by the AI on this computer (earlier version, invented-small:9b).</p>",
    "extraction.tsx": "<p>The AI on this computer only reads and searches.</p>",
    "comment.tsx": "// choose the AI on this computer\n/* choose the local model */\n<p>Fine</p>",
}


def test_the_guard_sees_every_planted_shape_through_the_real_scan(tmp_path):
    missed = []
    for name, body in PLANTED_TS.items():
        path = tmp_path / name
        path.write_text(body, encoding="utf-8")
        if not ts_offers(path.read_text(encoding="utf-8")):
            missed.append(name)
    for name, body in PLANTED_PY.items():
        path = tmp_path / name
        path.write_text(body, encoding="utf-8")
        if not python_offers(path.read_text(encoding="utf-8")):
            missed.append(name)
    assert not missed, f"the guard missed: {missed}"


def test_the_guard_leaves_allowed_statements_alone(tmp_path):
    for name, body in ALLOWED.items():
        path = tmp_path / name
        path.write_text(body, encoding="utf-8")
        assert ts_offers(path.read_text(encoding="utf-8")) == [], name
    assert python_offers('"""Choose the local model (docstring)."""\nX = "The AI on this computer reads pages."') == []
