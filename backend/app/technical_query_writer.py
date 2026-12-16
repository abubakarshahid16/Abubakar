"""WHICH MODEL WROTE A QUERY REPLY, from the run record only (owner, 16 Dec 2026: "every answer must show which model generated it").

The words come from the draft's own stored `model` (what the step actually ran: the local model's name as the model server answered,
the Claude API's model id, or `claude_host.MODEL_PREFIX` plus the model name the connected Claude app reported). Never from a
setting: a draft written while the settings said "claude" but answered by the local model is labelled with the local model, and a
draft with no recorded model says its name was not recorded. The screen has the same rule (`frontend/src/views/technicalQueryEngine.ts`,
`draftEngine`); this home serves the team copy of the Word reply, never the contractor's text.
"""

from __future__ import annotations

from typing import Any

NOT_RECORDED = "its name was not recorded"
#: The Claude app gave no name for itself with its answer (owner's wording, 16 Dec 2026; the screen's `APP_NOT_RECORDED`).
APP_NOT_RECORDED = "model not recorded by the Claude app"


def _mcp_model(model: str) -> str | None:
    """The model name the Claude app reported, after `claude_host.MODEL_PREFIX` ("claude (through MCP) <name>"), or None."""
    from .claude_host import MODEL_PREFIX

    if not model.lower().startswith(MODEL_PREFIX.lower()):
        return None
    rest = model[len(MODEL_PREFIX):].strip()
    return rest or None


def written_by(draft: dict[str, Any] | None) -> str | None:
    """One plain sentence naming who wrote the draft, or None for no draft. `system` False (or no model and no `system`) is an
    engineer's own reply."""
    if not draft:
        return None
    model = str(draft.get("model") or "").strip()
    system = draft.get("system")
    if system is False or (system is None and not model):
        return "Written by an engineer."
    if not model:
        return f"Written by an AI ({NOT_RECORDED})."
    if "through mcp" in model.lower():
        name = _mcp_model(model)
        return f"Written by Claude ({name or APP_NOT_RECORDED}) through the Claude app connected to this computer (no API cost)."
    if "claude" in model.lower():
        return f"Written by Claude ({model}), through the Claude API (paid credit)."
    return f"Written by the AI on this computer, {model} (nothing was sent)."
