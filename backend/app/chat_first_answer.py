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
    "CODE HAS ALREADY SEARCHED the question's own words and opened the clauses of the best passages, to save you those steps. What it found is "
    "in SOURCES. When it holds the whole answer, call finish now. Otherwise go on with other words, other clauses or other documents. That "
    "this one search missed something is no proof that the documents do not say it.\n{found}"
)
#: At most this many changes are written out; the rest are counted.
TOLD = 3
WORDS_MAX = 220
REWRITTEN = "The check changed most of the first answer. Use this one, not the one shown before it."

#: A clause number at the head of a passage or of its section: "7.3.2 Testing". Two levels at least: "7" alone may be any number.
_CLAUSE = re.compile(r"\s*(?:clause\s+|section\s+)?(\d{1,3}(?:\.\d{1,3}){1,6})(?![\d.]*\d)", re.IGNORECASE)
_MARKS = re.compile(r"[*_`#>|]+")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\"'])")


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

    try:
        run.on_step(agentic_rag.doing(agentic_rag.SEARCH_LIBRARY, {}))
        said = [run.run_tool(agentic_rag.SEARCH_LIBRARY, {"query": run.question})]
        opened: set[tuple[str, str]] = set()
        for source in list(run.sources[:BEST]):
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
    if not run.sources and not run.context:
        return ""
    return AHEAD_WORDS.format(found="\n".join(s for s in said if isinstance(s, str)))


# ------------------------------------------------------------------ the first answer


def show(turn, clean: str) -> None:
    """The written answer on the screen, under the words that it is still being checked. It takes the place of any text shown before."""
    turn.shown = [clean]
    turn.emit("step", {"label": STEP_WORDS, "count": None, "done": False})
    turn.emit("delta", {"text": f"{SHOWN_WORDS}\n\n{clean}", "replace": True})


def withdraw(turn) -> None:
    """The first answer taken off the screen: the check left nothing of it, and another way answers."""
    turn.shown = []
    turn.emit("delta", {"text": "", "replace": True})


# ------------------------------------------------------------------ the correction


def _statements(text: str) -> list[str]:
    """The answer's sentences, lines and table rows as a person reads them: no citation, no mark of layout."""
    from . import answer as answer_mod

    out = []
    for line in str(text or "").splitlines():
        plain = " ".join(_MARKS.sub(" ", answer_mod.drop_citations(line)).split()).strip("- •")
        out += [s.strip() for s in _SENTENCE.split(plain) if re.search(r"\w", s)]
    return out


def _told(statements: list[str]) -> str:
    words = " ".join(statements).replace('"', "'")
    return words if len(words) <= WORDS_MAX else words[:WORDS_MAX].rsplit(" ", 1)[0] + " ..."


def _key(statement: str) -> str:
    return re.sub(r"[\s.,;:]+", " ", statement).strip().lower()


def corrections(before: str, after: str) -> list[str]:
    """What changed between the first answer the person was shown and the finished one, in plain sentences; [] when they say the same
    (a changed citation alone changes nothing a person has read)."""
    old, new = _statements(before), _statements(after)
    match = difflib.SequenceMatcher(None, [_key(s) for s in old], [_key(s) for s in new], autojunk=False)
    changes = [(old[a:b], new[c:d]) for kind, a, b, c, d in match.get_opcodes() if kind != "equal"]
    if not changes:
        return []
    if len(old) > TOLD and match.ratio() < 0.5:
        return [REWRITTEN]
    said = []
    for was, now in changes[:TOLD]:
        if was and now:
            said.append(f'Corrected after the check. First shown: "{_told(was)}" Now: "{_told(now)}"')
        elif was:
            said.append(f'Taken out after the check: "{_told(was)}"')
        else:
            said.append(f'Added after the check: "{_told(now)}"')
    more = len(changes) - TOLD
    if more > 0:
        said.append(f"{more} more part(s) of the first answer changed after the check.")
    return said
