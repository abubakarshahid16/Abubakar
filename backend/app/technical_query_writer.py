"""WHICH MODEL WROTE A QUERY REPLY, from the run record only (owner, 16 Dec 2026: "every answer must show which model generated it").

The words come from the draft's own stored `model` (what the step actually ran: the local model's name as the model server answered,
the Claude API's model id, or `claude_host.MODEL_PREFIX` plus the model name the connected Claude app reported), in the one wording
reviews and chat use (`model_words`: "Claude (<model>) through the Claude app", "(model not recorded)" for a record without a name).
Never from a setting: a draft written while the settings said "claude" but answered by the local model is labelled with the local
model. The server sends each draft's sentence (`written_by`) to the screen; it is also printed in the team copy of the Word reply,
never in the contractor's text.
"""

from __future__ import annotations

from typing import Any

from . import model_words

NOT_RECORDED = model_words.NOT_RECORDED


def written_by(draft: dict[str, Any] | None) -> str | None:
    """One plain sentence naming who wrote the draft, or None for no draft. `system` False (or no model and no `system`) is an
    engineer's own reply."""
    if not draft:
        return None
    model = str(draft.get("model") or "").strip()
    if str(draft.get("prompt_version") or "").startswith("word-import-"):
        return "An AI draft, corrected in Word and loaded from that file."
    system = draft.get("system")
    if system is False or (system is None and not model):
        return "Written by an engineer."
    if not model:
        return f"Written by an AI ({NOT_RECORDED})."
    if "(through mcp" in model.lower():
        return f"Written by {model_words.words(model_words.APP, model_words.app_model_name(model))}."
    if "claude" in model.lower():
        return f"Written by {model_words.words(model_words.API, model)}."
    return f"Written by {model_words.words(model_words.LOCAL, model)}."
