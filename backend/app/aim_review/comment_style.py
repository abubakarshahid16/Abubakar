"""THE SHAPE OF ONE COMMENT (owner, 17 Dec 2026: comments were long paragraphs joining two issues, the action buried at the end).

The AI writes each comment as ONE issue: "finding" (one sentence, at most 30 words), optional "evidence" (at most 25 words) and
"action" (one imperative sentence, at most 20 words) (`focused_prompts.COMMENT_SHAPE`). Code never rewrites, cuts or drops the AI's
words (AI-first, code labels):

  * `compose` puts the three texts one per line, in that order (a text already inside the finding is not said twice, as before).
    The CRS file's cells wrap and the cards show each line on its own; an older run's comment is one block and reads as before.
  * `parts` is the ONE reader of that layout for any screen or file that wants the lines apart (an old one-block comment: one part).
  * `long_note` LABELS a comment that breaks the shape (more than `LONG_WORDS` words, or more than one action) in the team note:
    `LONG_NOTE`. The comment is kept whole and sent as written; the label is for the engineer only.

The action count is a heuristic (a sentence or an "and"/";" clause that opens with an imperative verb of `ACTION_VERBS`): it only
labels "may hold two issues", never decides anything. Generic words only: no paper, kind, client or project is named.
"""

from __future__ import annotations

import re

FINDING_MAX, EVIDENCE_MAX, ACTION_MAX = 30, 25, 20
#: A comment longer than this many words is labelled `LONG_NOTE` (the three parts together: 30 + 25 + 20 = 75 is the most the
#: shape allows; past 70 it is almost always a second issue or a list).
LONG_WORDS = 70
#: The team-note label (never in the comment, never in the contractor copy).
LONG_NOTE = "long / may hold two issues"

#: The verbs an action opens with (lower case). Only a label reads them (`action_count`).
ACTION_VERBS = frozenset(
    [
        "add",
        "align",
        "amend",
        "attach",
        "check",
        "clarify",
        "complete",
        "confirm",
        "correct",
        "define",
        "delete",
        "demonstrate",
        "ensure",
        "explain",
        "fill",
        "give",
        "identify",
        "include",
        "indicate",
        "justify",
        "list",
        "mark",
        "provide",
        "reconcile",
        "remove",
        "replace",
        "resolve",
        "revise",
        "review",
        "sign",
        "show",
        "specify",
        "state",
        "submit",
        "update",
        "verify",
        "please",
    ]
)
_OPENERS = re.compile(
    r"(?:^|[.;!?:]\s+|\band\s+(?:also\s+)?|\bthen\s+)([A-Za-z]+)\b", re.IGNORECASE
)


def _text(value) -> str:
    """A part as plain text. A list the AI returned (several quotes) is joined with "; "; a dict as "key: value; key: value" so it
    stays clear which value is the paper's and which the rule's. Never a Python repr. 0 and False are kept, only None is empty."""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(p for p in (_text(v) for v in value) if p)
    if isinstance(value, dict):
        return "; ".join(
            p
            for p in (f"{k}: {_text(v)}" if _text(v) else "" for k, v in value.items())
            if p
        )
    return str(value).strip()


def compose(finding, evidence=None, action=None) -> str:
    """The comment's text: the finding, its evidence, its action, one per line; empty parts left out; a part already inside the
    finding is not said again (the old join's own rule)."""
    first = _text(finding)
    rest = [p for p in (_text(evidence), _text(action)) if p and p not in first]
    return "\n".join([p for p in (first, *rest) if p])


def merged(finding: str, decision: dict) -> dict:
    """The fields of a comment after an accepted merge (`focused._merge`): the writer's merged finding with its own evidence and
    action, when it gave them; none given: empty (as before, no stale action of the target is kept)."""
    return {
        "finding": finding,
        "evidence": _text(decision.get("evidence")),
        "action": _text(decision.get("action")),
    }


def parts(text) -> list[str]:
    """The lines of a comment as `compose` laid them out; an older one-block comment is one part. Empty lines are skipped."""
    return [p.strip() for p in str(text or "").split("\n") if p.strip()]


def words(text) -> int:
    return len(str(text or "").split())


def action_count(text) -> int:
    """How many actions the text asks for (heuristic, for a label only)."""
    return sum(
        1
        for m in _OPENERS.finditer(str(text or ""))
        if m.group(1).lower() in ACTION_VERBS
    )


def long_note(text, action=None) -> str:
    """`LONG_NOTE` when the comment breaks the shape: more than `LONG_WORDS` words, or more than one action (counted in its own
    "action" when the AI gave one, else in the whole text); otherwise ""."""
    acts = action_count(action) if _text(action) else action_count(text)
    return LONG_NOTE if words(text) > LONG_WORDS or acts > 1 else ""
