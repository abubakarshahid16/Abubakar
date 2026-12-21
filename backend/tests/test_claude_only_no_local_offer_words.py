"""SOURCE GUARD (owner, 16 Dec 2026: every AI reasoning step runs on the Claude app; the AI on this computer is never offered).

No user-facing string in backend/app or frontend/src may OFFER the local model as a way to reason: "choose the AI on this
computer", "write it with the local model", "Choose Local only", "use the local model to answer". Allowed: statements about
extraction, search or storage, and old results labelled "(earlier version)". Comments and docstrings are not scanned by line
(a line that starts with #, //, * or /*), and test files are skipped.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

OFFER = re.compile(
    r"(choose|pick|select|switch to|try|use|write (it|this|the reply|them)\b[a-z ]*with|answer (it )?with|review (it )?with)"
    r"\s+(the\s+)?(local model|AI on this computer|Local only|local AI)"
    r"|(or|then)\s+(choose|use)\s+local"
    r"|choose the (local|AI on this)",
    re.IGNORECASE,
)


def _scan(base: Path, suffixes: tuple[str, ...]):
    for path in sorted(base.rglob("*")):
        if path.suffix not in suffixes or ".test." in path.name or "node_modules" in path.parts or "tests" in path.parts:
            continue
        if path.name.startswith("test_"):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith(("#", "//", "*", "/*", "#:")) or "earlier version" in line:
                continue
            if OFFER.search(line):
                yield f"{path.relative_to(ROOT)}:{number}: {stripped[:120]}"


def _python_strings():
    """Every string constant of backend/app that is not a docstring (a docstring is for a reader of the code, not of the screen)."""
    for path in sorted((ROOT / "backend" / "app").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                if OFFER.search(node.value) and "earlier version" not in node.value:
                    yield f"{path.relative_to(ROOT)}:{node.lineno}: {node.value[:120]!r}"


def test_no_backend_string_offers_the_local_model_for_reasoning():
    hits = list(_python_strings())
    assert not hits, "a user-facing string offers the AI on this computer:\n" + "\n".join(hits)


def test_no_screen_string_offers_the_local_model_for_reasoning():
    hits = list(_scan(ROOT / "frontend" / "src", (".ts", ".tsx")))
    assert not hits, "a screen string offers the AI on this computer:\n" + "\n".join(hits)


def test_the_guard_catches_a_planted_offer():
    assert OFFER.search('"Try again, or write it with the local model"')
    assert OFFER.search("Choose Local only to review on this computer.")
    assert not OFFER.search("The AI on this computer reads and searches")
