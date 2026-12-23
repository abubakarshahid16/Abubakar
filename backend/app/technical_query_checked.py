"""AN ENGINEER'S OWN "I CHECKED THIS" FOR ONE HELD SENTENCE OF A REPLY (scoring of 23 Dec 2026: ten of ten replies, good ones included, were
held from approval, and the only way on was to type the letter again without its labels).

A label says that code could not confirm a sentence. A person can: the reviewer reads the sentence beside its source and says so, one
sentence at a time. Then its label leaves the sentence, in a NEW version of the reply (the version before stays in the history), and the
sentence is written down as checked, with who and when (`query_drafts.created_by`, the event). Not one word of the reply changes, no
sentence is checked by code, and every other hold stands. Never for a quotation that is not in its source, nor for a source the AI was not
given: those are wrong as they stand, and are corrected or written again. Approving stays its own step.
"""

from __future__ import annotations

import json
from typing import Any

#: Opens the record beside the reply, one per sentence (read back by its start).
CHECKED = "Checked by an engineer: "
#: Why a sentence is held, for the person who checks it; the first that fits.
_WHY = (
    ("source_missing", "It names a source the AI was not given."),
    ("quote", "The words it quotes were not found in the source."),
    ("unsupported", "The source it names may not say this."),
    ("position", "It gives COMPANY's position without a source."),
    ("abbreviation", "The meaning of an abbreviation was written by the AI."),
    ("no_source", "No source is given for it."),
    ("unconfirmed", "It was not confirmed in the sources."),
    ("clause", "Its clause number was not checked."),
    ("part", "Statements of this part have no source of their own."),
    ("recommendation", "It is a recommendation of the AI."),
    ("cost", "It speaks of cost or schedule without a source."),
    ("marked", "It is marked to be checked."),
)
#: Wrong as they stand: no tick, the sentence is corrected or the reply is written again.
NEVER = frozenset({"quote", "source_missing"})


def _patterns() -> dict[str, Any]:
    from . import technical_query_auto as A
    from . import technical_query_unsupported as US

    return {"source_missing": A._SOURCE_LABEL_LOOSE, "quote": A._QUOTE_LABEL_LOOSE, **US.LOOSE, "no_source": A._NO_SOURCE_LABEL_LOOSE,
            "unconfirmed": A._UNCONFIRMED_LABEL_LOOSE, "clause": A._CLAUSE_LABEL_LOOSE, "part": A._PART_LABEL_LOOSE}  # fmt: skip


def _without_labels(text: str) -> str:
    """The sentence with its check labels out and every other character as it was."""
    from .technical_query_letter import _BARE_LABEL, _LABEL, _RECOMMENDATION

    return _RECOMMENDATION.sub("", _BARE_LABEL.sub("", _LABEL.sub("", text)))


def _found(answer: str, checked: set[str], by_ai: bool) -> list[dict[str, Any]]:
    """Every held sentence of the letter, in order, with where it stands (its labels included)."""
    from . import technical_query_reply_checks as RC
    from . import technical_query_unsupported as US
    from .answer import _AI_RECOMMENDATION_LOOSE
    from .technical_query_auto import _TO_BE_CHECKED
    from .technical_query_letter import _LABEL
    from .technical_query_reply_format import notes_span

    lines = answer.split("\n")
    first, last = notes_span(lines)  # the notes for the engineer never leave with the letter: nothing in them is held
    notes = range(len("\n".join(lines[:first])), len("\n".join(lines[:last])) + 1) if first != last else range(0)
    out: list[dict[str, Any]] = []
    past = 0
    for start, end in US.sentences(answer):
        start = max(start, past)  # a label that opens this piece belongs to the sentence before it
        start += len(answer[start:end]) - len(answer[start:end].lstrip(" \t"))
        if start in notes or start >= end:
            continue
        while (label := US._LABEL_AT.match(answer, end) or _LABEL.match(answer, end)) is not None:
            end = label.end()
        past = end
        text = answer[start:end]
        kinds = [kind for kind, pattern in _patterns().items() if pattern.search(text)]
        if _AI_RECOMMENDATION_LOOSE.search(text):
            kinds.append("recommendation")
        bare = _without_labels(text).strip()
        if by_ai and bare not in checked and RC.split_unsourced_cost(bare)[1]:
            kinds.append("cost")
        if not kinds and _TO_BE_CHECKED.search(text):
            kinds.append("marked")
        if kinds:
            out.append({"kinds": kinds, "text": text, "bare": bare, "start": start, "end": end})
    return out


def _stored(draft: dict[str, Any]) -> list[str]:
    try:
        stored = json.loads(draft.get("unresolved_json") or "[]")
    except (TypeError, ValueError):
        return []
    return [m for m in stored if isinstance(m, str)] if isinstance(stored, list) else []


def _answer(draft: dict[str, Any]) -> str:
    return str(draft.get("answer") or "").replace("\r", "")


def checked_sentences(draft: dict[str, Any] | None) -> set[str]:
    return {m[len(CHECKED) :] for m in _stored(draft or {}) if m.startswith(CHECKED)}


def without_checked(draft: dict[str, Any], letter: str) -> str:
    """The letter without the sentences an engineer checked (for the one hold that has no label: an unsourced cost sentence)."""
    for sentence in checked_sentences(draft):
        letter = letter.replace(sentence, " ")
    return letter


def points(draft: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The held sentences as the page lists them: {"n", "kinds", "sentence" (labels and quotations out), "sources" (S numbers), "why",
    "can_check"}."""
    from .technical_query_letter import _MARK_LABELS, _OTHER_MARK
    from .technical_query_unsupported import named

    if not draft:
        return []
    out = []
    for n, held in enumerate(_found(_answer(draft), checked_sentences(draft), bool(draft.get("model"))), start=1):
        tags = [f"S{s}" for mark in _OTHER_MARK.findall(held["bare"]) for s in _MARK_LABELS.findall(mark)[:1]]
        out.append({"n": n, "kinds": held["kinds"], "sentence": named(_OTHER_MARK.sub(" ", held["bare"]).replace("*", ""), 600),
                    "sources": list(dict.fromkeys(tags)), "why": " ".join(words for kind, words in _WHY if kind in held["kinds"]),
                    "can_check": not NEVER & set(held["kinds"])})  # fmt: skip
    return out


def check(query_id: str, draft_id: str, n: int, sentence: str, actor: str | None, visible: tuple, *, reviewer: bool) -> dict[str, Any] | None:
    """One held sentence of the latest reply is checked by a reviewer: a new version of the reply without that sentence's labels.
    `sentence` is what the person read: another one there now means the page was old, and nothing is written."""
    from . import technical_queries as TQ

    TQ._require_reviewer(reviewer, visible[2], "check a sentence of a reply")
    current = TQ.get(query_id, *visible)
    if current is None:
        return None
    latest = current["drafts"][-1] if current.get("drafts") else None
    if latest is None or latest["id"] != draft_id or current["status"] != "awaiting_review":
        raise ValueError("this reply changed or was decided a moment ago; open it again")
    listed = points(latest)
    if not 0 < n <= len(listed) or listed[n - 1]["sentence"] != sentence:
        raise ValueError("this sentence changed a moment ago; open the query again")
    if not listed[n - 1]["can_check"]:
        raise ValueError(f"{listed[n - 1]['why']} Correct the sentence, or write the reply again.")
    answer = _answer(latest)
    held = _found(answer, checked_sentences(latest), bool(latest.get("model")))[n - 1]
    text = answer[: held["start"]] + _without_labels(held["text"]) + answer[held["end"] :]
    return TQ.add_draft(query_id, text, _list(latest.get("assumptions_json")), [*_stored(latest), CHECKED + held["bare"]], actor, *visible,
                        citations=_list(latest.get("citations_json")), model=latest.get("model"), prompt_version=latest.get("prompt_version"),
                        question=latest.get("question"), earlier_rulings=_loaded(latest.get("earlier_rulings_json"), dict),
                        direction=_loaded(latest.get("direction_json"), dict) or None, checked_from=draft_id)  # fmt: skip


def _loaded(raw: str | None, kind: type) -> Any:
    try:
        value = json.loads(raw or "null")
    except (TypeError, ValueError):
        value = None
    return value if isinstance(value, kind) else kind()


def _list(raw: str | None) -> list:
    return _loaded(raw, list)
