"""The waiting time of a chat answer the connected Claude app investigates (`chat_agentic`), owner, 24 and 25 Dec 2026.

Measured on the live app, 25 Dec 2026: half of the answers took longer than 90 seconds and nothing was shown before the end. Three things
here, behind one way-back switch (CHAT_FIRST_ANSWER_ENABLED):

  * SEARCH AHEAD (`search_ahead`): code searches the question's own words and opens the best clauses whole BEFORE the app's first request,
    with the investigation's own tools (the same access, the same numbered sources). It saves the requests in which the app only chose them.
  * THE FIRST ANSWER (`show`): the written answer is on the screen while the app still challenges it. Only an answer whose every quote code
    has found on its page, and always under the words that it is still being checked.
  * THE CORRECTION (`corrections`): what the check changed is said beside the finished answer, old words and new, never slipped in.
"""

from __future__ import annotations

import difflib
import logging
import re
from dataclasses import dataclass

log = logging.getLogger(__name__)

#: The step and the line above the text while the second look goes on.
STEP_WORDS = "First answer, being checked"
SHOWN_WORDS = "*First answer, still being checked. It may change.*"
STOPPED_NOTE = (
    "You stopped before the second check. Every quote was found on its page, but exceptions and later revisions were not looked for again."
)
UNFINISHED_NOTE = "The second check of this answer did not finish. Look at its sources before you use it."
#: How many clauses are opened ahead, and from how many of the best passages they are taken.
CLAUSES = 2
BEST = 4
AHEAD_WORDS = (
    "CODE HAS ALREADY SEARCHED the question's own words and opened the clauses of the best passages, so you need not repeat these two steps. "
    "What it found is in SOURCES. Everything else you are told to look for stays your work: the exception, the option or the figure in "
    "another schedule, the later revision, the other words a document may use. That this one search missed something is no proof that the "
    "documents do not say it.\n{found}"
)
#: At most this many changes are written out; the rest are counted.
TOLD = 5
WORDS_MAX = 220
#: Words told on each side of a change inside a long sentence.
AROUND = 6
MORE_IN_IT = " (and further changes in it)"
BLOCK_CHANGED = "A chart or diagram of the first answer changed after the check."
REWRITTEN = "The check changed most of the first answer. Use this one, not the one shown before it."

#: A clause number at the head of a passage or of its section: "7.3.2 Testing". Two levels at least: "7" alone may be any number.
_CLAUSE = re.compile(r"\s*(?:clause\s+|section\s+)?(\d{1,3}(?:\.\d{1,3}){1,6})(?![\d.]*\d)", re.IGNORECASE)
_BOLD = re.compile(r"(\*\*|__|`)(?=\S)(.+?)(?<=\S)\1|(?<![\w*])([*_])(?=[^\s*_])(.+?)(?<=[^\s*_])\3(?![\w*])")
#: What stands before a line and is no word of it: a heading's marks, a bullet, an item's number (a sign before a figure is not one).
_LEAD = re.compile(r"\s*(?:#{1,6}\s+)?(?:(?:[-*\u2022]|\d{1,3}[.)])\s+)?")
_RULE = re.compile(r"[\s|:-]*\|[\s|:-]*")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\"'\u201c])")
_QUOTES = str.maketrans({"\u201c": "'", "\u201d": "'", '"': "'", "\u2018": "'", "\u2019": "'"})
_UNVERIFIED = "unverified, needs confirmation"
#: What each part of the first answer rests on, in the screen's own words (`evidenceLabel.tsx`, PLAIN_BASIS). A part that is not confirmed
#: is not here: such an answer is not shown before its check has ended.
BASIS = {
    "verified contract fact": "From the contract, words found on the page",
    "verified standard requirement": "From the standard, words found on the page",
    "source-supported AI interpretation": "AI reading of the papers, to be checked",
    "general engineering knowledge": "General engineering knowledge, not from your papers",
    "AI recommendation/opinion": "AI advice",
    "calculated by code": "Worked out by the app",
    "owner assumption": "Your assumption",
}


@dataclass(frozen=True)
class First:
    """The first answer: its text, the same with its labels written in, and the check it passed."""

    clean: str
    labelled: str
    verification: dict
    claims: list


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "chat_first_answer_enabled", True))


# ------------------------------------------------------------------ search ahead


def _clause_of(source: dict, passage: dict) -> str | None:
    for words in (source.get("locator"), passage.get("section"), passage.get("text")):
        found = _CLAUSE.match(str(words or ""))
        if found:
            return found.group(1)
    return None


def search_ahead(run) -> str:
    """The question searched and its best clauses opened, as the first message says it; "" when nothing was found or it could not be done
    (the app then searches by itself, as before)."""
    from . import agentic_rag

    sources, context = len(run.sources), len(run.context)
    try:
        run.on_step(agentic_rag.doing(agentic_rag.SEARCH_LIBRARY, {}))
        said = [run.run_tool(agentic_rag.SEARCH_LIBRARY, {"query": run.question})]
        opened: set[tuple[str, str]] = set()
        for source in list(run.sources[sources : sources + BEST]):
            if len(opened) >= CLAUSES or run.cancel.is_set():
                break
            number = _clause_of(source, run.passages.get(source["evidence_id"]) or {})
            place = (source["document_id"], number or "")
            if number is None or place in opened:
                continue
            opened.add(place)
            asked = {"document_id": source["document_id"], "clause": number}
            run.on_step(agentic_rag.doing(agentic_rag.READ_CLAUSE, asked))
            said.append(run.run_tool(agentic_rag.READ_CLAUSE, asked))
    except Exception as exc:  # noqa: BLE001 - a saved step, never a condition: the app searches by itself
        log.info("chat investigation: not searched ahead (%s)", type(exc).__name__)
        return ""
    finally:
        run.ahead = {f"S{n}" for n in range(sources + 1, len(run.sources) + 1)} | {
            f"C{n}" for n in range(context + 1, len(run.context) + 1)
        }
    if not run.ahead:
        return ""
    return AHEAD_WORDS.format(found="\n".join(s for s in said if isinstance(s, str)))


# ------------------------------------------------------------------ the first answer


def first(clean: str, verification: dict | None, claims: list) -> First | None:
    """The answer as it may be shown before its second check: every point of it checked, each part under its label. None: a part of it is
    not confirmed, or nothing of it is quoted from a document, so the person waits for the finished one."""
    labels = (verification or {}).get("evidence_labels") or {}
    sections = labels.get("sections") or []
    if not claims or not clean.strip() or labels.get("not_checked") or labels.get("unconfirmed"):
        return None
    if any(s.get("label") not in BASIS for s in sections):
        return None
    basis = {s["until"]: BASIS[s["label"]] for s in sections}
    out: list[str] = []
    for n, line in enumerate(clean.splitlines()):
        out.append(line)
        if n in basis:
            out += ["", f"*{basis[n]}*", ""]
    return First(clean, "\n".join(out).strip(), dict(verification or {}), list(claims))


def show(turn, answer: First) -> None:
    """The written answer on the screen, under the words that it is still being checked. It takes the place of any text shown before."""
    turn.shown = [answer.labelled]
    turn.emit("step", {"label": STEP_WORDS, "count": None, "done": False})
    turn.emit("delta", {"text": f"{SHOWN_WORDS}\n\n{answer.labelled}", "replace": True})


def withdraw(turn) -> None:
    """The first answer taken off the screen: the check left nothing of it, and another way answers."""
    turn.shown = []
    turn.emit("delta", {"text": "", "replace": True})


# ------------------------------------------------------------------ the correction


@dataclass(frozen=True)
class _Said:
    key: str  # what is compared
    words: str | None  # what is told; None: a chart or a diagram, which is named, not written out


def _statements(text: str) -> list[_Said]:
    """The answer's sentences, table rows and drawn blocks. Only citations, bold and the marks before a line are left out: a sign, a
    comparison mark, a comma inside a number, a capital letter of a unit and a cell's place are what a correction may be about."""
    from . import answer as answer_mod

    out: list[_Said] = []
    block: list[str] | None = None
    for line in str(text or "").splitlines():
        if line.lstrip().startswith("```"):
            if block is not None:
                out.append(_Said("\n".join(block), None))
            block = [line.strip()] if block is None else None
            continue
        if block is not None:
            block.append(line.strip())
            continue
        plain = _BOLD.sub(lambda m: m.group(2) or m.group(4), answer_mod.drop_citations(line).translate(_QUOTES))
        if plain.lstrip().startswith("|"):
            if not _RULE.fullmatch(plain):
                row = " | ".join(" ".join(cell.split()) for cell in plain.strip().strip("|").split("|"))
                out.append(_Said("|" + row, row))
            continue
        plain = " ".join(plain[_LEAD.match(plain).end() :].split())
        out += [_Said(s.strip().rstrip(" .;:,"), s.strip()) for s in _SENTENCE.split(plain) if re.search(r"\w", s)]
    if block is not None:
        out.append(_Said("\n".join(block), None))
    return out


def _whole(words: str) -> str:
    return words if len(words) <= WORDS_MAX else words[:WORDS_MAX].rsplit(" ", 1)[0] + " ..."


def _both(was: str, now: str) -> tuple[str, str]:
    """Both texts as they are told: whole when short, else every place in which they differ with the words around it, so that no change
    is cut away; what is left out is marked, and when even that is too long it is said that more of it changed."""
    if max(len(was), len(now)) <= WORDS_MAX:
        return was, now
    a, b = was.split(), now.split()
    places: list[list[int]] = []
    for kind, i, j, k, m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if kind == "equal":
            continue
        if places and i - places[-1][1] <= 2 * AROUND:
            places[-1][1], places[-1][3] = j, m
        else:
            places.append([i, j, k, m])

    def told(words: list[str], spans: list[tuple[int, int]]) -> str:
        parts = [" ".join(words[max(0, start - AROUND) : end + AROUND]) for start, end in spans]
        head = "... " if spans[0][0] > AROUND else ""
        return head + " ... ".join(parts) + (" ..." if spans[-1][1] + AROUND < len(words) else "")

    one, two = told(a, [(p[0], p[1]) for p in places]), told(b, [(p[2], p[3]) for p in places])
    if max(len(one), len(two)) <= 2 * WORDS_MAX:
        return one, two
    first = places[0]
    return tuple(_whole(told(w, [span])) + MORE_IN_IT for w, span in ((a, (first[0], first[1])), (b, (first[2], first[3]))))  # type: ignore[return-value]


def _aligned(was: list[_Said], now: list[_Said]) -> list[tuple[_Said | None, _Said | None]]:
    """Which statement became which: one by one when there are as many, else by likeness and in order; the rest left or came."""
    if len(was) == len(now):
        return list(zip(was, now, strict=True))
    out: list[tuple[_Said | None, _Said | None]] = []
    at = 0
    for old in was:
        alike = [
            (difflib.SequenceMatcher(None, old.key.split(), n.key.split(), autojunk=False).ratio(), -k) for k, n in enumerate(now[at:])
        ]
        best = max(alike, default=(0.0, 0))
        if best[0] < 0.5:
            out.append((old, None))
            continue
        out += [(None, n) for n in now[at : at - best[1]]]
        out.append((old, now[at - best[1]]))
        at += 1 - best[1]
    return out + [(None, n) for n in now[at:]]


def _told(was: _Said | None, now: _Said | None) -> str:
    if (was or now).words is None or (now or was).words is None:
        return BLOCK_CHANGED
    if was and now:
        return 'Corrected after the check. First shown: "{}" Now: "{}"'.format(*_both(was.words, now.words))
    return f'Taken out after the check: "{_whole(was.words)}"' if was else f'Added after the check: "{_whole(now.words)}"'


def downgraded(verification: dict | None) -> list[str]:
    """Parts the check left unconfirmed, though the first answer had none."""
    sections = ((verification or {}).get("evidence_labels") or {}).get("sections") or []
    n = sum(1 for s in sections if s.get("label") == _UNVERIFIED)
    return [f'After the check, {n} part{" is" if n == 1 else "s are"} marked "Not confirmed: check before using".'] if n else []


def corrections(before: str, after: str) -> list[str]:
    """What changed between the first answer the person was shown and the finished one, in plain sentences; [] when they say the same
    (a changed citation alone changes nothing a person has read)."""
    old, new = _statements(before), _statements(after)
    match = difflib.SequenceMatcher(None, [s.key for s in old], [s.key for s in new], autojunk=False)
    changes = [pair for kind, a, b, c, d in match.get_opcodes() if kind != "equal" for pair in _aligned(old[a:b], new[c:d])]
    if not changes:
        return []
    if len(old) > TOLD and match.ratio() < 0.5 and len(changes) > TOLD:
        return [REWRITTEN]
    # a changed figure is told before a changed word
    changes.sort(key=lambda c: _figures(c[0]) == _figures(c[1]))
    said = [_told(was, now) for was, now in changes[:TOLD]]
    if len(changes) > TOLD:
        said.append(f"{len(changes) - TOLD} more statement(s) of the first answer changed after the check: read the whole answer again.")
    return list(dict.fromkeys(said))


def _figures(statement: _Said | None) -> list[str]:
    return re.findall(r"[-+]?\d[\d.,:/]*", statement.key) if statement else []
