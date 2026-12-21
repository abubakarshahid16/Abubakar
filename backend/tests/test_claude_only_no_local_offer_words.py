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
    rf"|\bswitch\b[^.!?]{{0,30}}\bto\s+{LOCAL}"
    rf"|\b(?:or|then)\s+(?:choose|use)\s+local\b"
    rf"|\bchoose\s+the\s+(?:local|AI\s+on\s+this)"
    rf"|\bfall\s+back\s+to\s+{LOCAL}"
    r"|\b(?:retry|run|answer|write|review)\b[^.!?]{0,30}\blocally\b"
    r"|\bon\s+this\s+computer\s+instead\b"
    r"|\b(?:start|run|begin|make|do)\s+(?:a|an|the)?\s*Local\s+only\s+review\b"
    r"|\bAI\s+on\s+this\s+computer\s*\(free\)"
    r"|\blabel\s*[:=]\s*[\"'`]Local only"
    r"|\bvalue\s*[:=]\s*[\"'`]local[\"'`]\s*,\s*label"
    r"|\bvalue\s*=\s*[\"'{]*\s*[\"']local[\"']"
    r"|[\"']local[\"']\s*\]"
    r"|\blocal\s*:\s*[\"'][^\"'\n]*(?:Local|AI on this)",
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
    """The words a string expression shows: constants, f-strings (the inside of {...} read too), "a" + "b", "..." % x,
    "...".format(...), " ".join([...])."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        out = []
        for v in node.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                out.append(v.value)
            elif isinstance(v, ast.FormattedValue):
                inner = _py_text(v.value)
                out.append(" " + (inner if inner is not None else "") + " ")
        return "".join(out)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        left = _py_text(node.left)
        if left is None:
            return None
        right = _py_text(node.right)
        return left + (right or "") if isinstance(node.op, ast.Add) else left
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "format":
            return _py_text(node.func.value)
        if node.func.attr == "join" and node.args and isinstance(node.args[0], (ast.List, ast.Tuple)):
            sep = _py_text(node.func.value) or " "
            parts = [_py_text(e) for e in node.args[0].elts]
            return sep.join(t if t is not None else " " for t in parts)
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


def ts_flat(source: str, drop_placeholders: bool = False) -> str:
    """The words a TS/TSX file shows, in one line: comments dropped, joins merged, each JSX tag reduced to its value= and quoted
    strings (so props are read), braces turned into spaces WITHOUT blanking what is inside them, white space folded."""
    text = re.sub(r"/\*.*?\*/", " ", source, flags=re.S)  # block comments, JSX {/* */} ones too
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
    text = re.sub(r"([\"'`])\s*\+\s*[\"'`]", "", text)  # "a" + "b"
    # template placeholders: what is inside stays readable, or (second reading) the placeholder is cut out of the sentence
    text = re.sub(r"\$\{([^{}]*)\}", " " if drop_placeholders else r" \1 ", text)
    text = text.replace("&nbsp;", " ").replace("\\u00a0", " ")

    def tag(m: re.Match) -> str:
        t = m.group(0)
        keep = re.findall(r"""value\s*=\s*["'][^"']*["']""", t) + re.findall(r'"([^"\n]*)"', t) + re.findall(r"'([^'\n]*)'", t)
        return " " + " . ".join(keep) + " "

    text = re.sub(r"</?[A-Za-z][^<>]*>", tag, text)
    text = re.sub(r"\{\s*[\"'`]", " ", text)
    text = re.sub(r"[\"'`]\s*\}", " ", text)
    text = text.replace("{", " { ").replace("}", " } ")
    return _clean(text)


def ts_offers(source: str) -> list[str]:
    found: list[str] = []
    for flat in (ts_flat(source), ts_flat(source, drop_placeholders=True)):
        found.extend(flat[max(0, m.start() - 30): m.end() + 30] for m in OFFER.finditer(flat))
    return found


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
    "template_inner.ts": "export const X = `Please ${'choose the AI on this computer'}`;",
    "run_instead.tsx": "<p>Run it on this computer instead.</p>",
    "locally.tsx": "<p>Answer it locally.</p>",
    "picker.ts": "export const C = [{ value: 'local', label: 'Local only' }];",
    "picker_label.ts": "const C = { label: 'Local only' };",
    "star_line.tsx": "<p>\n* Choose Local only to review here.\n</p>",
    "earlier_not_exempt.tsx": "<p>Choose the AI on this computer (earlier version).</p>",
    "old_tq_radio.tsx": '<label><input type="radio" name="tq-engine" value="local" checked={engine === "local"} onChange={() => setEngine("local")} />The AI on this computer (free)</label>',
    "option_local.tsx": '<select><option value="local">Local only</option></select>',
    "engine_choices.ts": 'export const ENGINE_CHOICES: readonly EngineChoice[] = ["automatic", "claude", "local"];',
    "nbsp.tsx": "<p>Try again, or choose the AI on&nbsp;this computer.</p>",
    "inner_strong.tsx": "<p>Try again, or choose <strong>the AI on this computer</strong>.</p>",
    "jsx_string.tsx": '<p>{"Try again, or choose the AI on this computer."}</p>',
    "prop_brace.tsx": '<Notice title={"Try again, or choose the AI on this computer"} />',
    "prop_string.tsx": '<Notice title="Try again, or choose the AI on this computer" />',
    "ternary.tsx": '<p>{away ? "Open the app, or choose the AI on this computer." : null}</p>',
    "nested_object.ts": 'const M = { a: { b: { text: "Or choose the AI on this computer" } } };',
    "fall_back.tsx": "<p>The app is away, so fall back to the local model.</p>",
    "start_local_review.tsx": "<p>Start a Local only review of this paper.</p>",
    "switch_to.tsx": "<p>Switch the engine to the AI on this computer.</p>",
    "join.ts": 'const X = ["Try again, or", "choose the AI on this computer"].join(" ");',
    "labels_map.ts": 'const LABELS = { automatic: "Automatic", local: "Local only" };',
}
PLANTED_PY = {
    "plain.py": 'X = "Try again, or write it with the local model"',
    "implicit.py": 'X = ("Try again, or choose "\n     "the AI on this computer")',
    "plus.py": 'X = "Choose the AI on " + "this computer"',
    "fstring.py": 'X = f"Please choose {a} the AI on this computer"',
    "fstring_split.py": 'X = f"Please choose the AI {x}" f" on this computer"',
    "fstring_expr.py": "X = f\"Please {'choose the AI on this computer'}\"",
    "locally.py": 'X = "Retry locally or shorten the request."',
    "instead.py": 'X = "Run it on this computer instead."',
    "percent.py": 'X = "Try again, or choose the AI on this computer (%s)" % why',
    "format.py": 'X = "Try again, or choose the AI on this computer ({})".format(why)',
    "join.py": 'X = " ".join(["Try again, or choose", "the AI on this computer"])',
    "fall_back.py": 'X = "The app is away, so fall back to the local model."',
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


def test_the_scan_reads_nearly_all_the_words_the_screens_show():
    """Sanity: the preprocessing must not hide screen text. Every sentence-like double-quoted string and every JSX text line in
    frontend/src must still be present in what the scan reads (at least 90 percent of them)."""
    total = seen = 0
    for path in _files(ROOT / "frontend" / "src", (".tsx",)):
        source = path.read_text(encoding="utf-8")
        flat = ts_flat(source)
        quoted = re.findall(r'"([A-Z][^"\n<>{}\\]{25,})"', re.sub(r"/\*.*?\*/", " ", source, flags=re.S))
        jsx = re.findall(r">\s*([A-Z][A-Za-z ,.'\u2019-]{25,})\s*<", source)
        for sentence in quoted + jsx:
            words = _clean(sentence)
            total += 1
            seen += words in flat
    assert total > 200, total  # the sample itself is big enough to mean something
    assert seen / total >= 0.9, f"the scan read only {seen} of {total} sentence-like strings"
