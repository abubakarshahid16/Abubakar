"""The one wording of WHICH AI wrote a text, for chat answers and reviews (owner, 16 Dec 2026: "it should show which model generated each
answer"). Pure words from a stored record (the model name the call reported); never from a setting; no network, no document text.

  Claude (<model>) through the Claude app      the Claude app connected to this computer (USD 0)
  Claude (<model>) through the Claude API      the paid API
  the AI on this computer (<model>)            the local model
  "(model not recorded)" stands in for a name the record does not hold (an older record, or a host that did not report one).
"""

from __future__ import annotations

import re

NOT_RECORDED = "model not recorded"
APP, API, LOCAL = "claude_app", "claude_api", "local"
_APP_MARK = "(through MCP"  # `claude_host.MODEL_PREFIX` ("claude (through MCP)") and `host_model.UNNAMED_HOST` ("... ; model not reported)")


def app_model_name(tag: str | None) -> str | None:
    """The model name inside a connected-app tag ("claude (through MCP) <name>"), or None when the tag carries none."""
    text = str(tag or "").strip()
    if _APP_MARK in text:
        rest = (
            text.split(")", 1)[1].strip()
            if text.startswith("claude (through MCP)")
            else ""
        )
        text = rest
    elif text.lower() in ("", "unknown"):
        return None
    return (
        None if not text or "not reported" in text or "not recorded" in text else text
    )


_SAFE_NAME = re.compile(r"[A-Za-z0-9._:-]+(?: [A-Za-z0-9._:-]+)*")
MAX_NAME = 60


def safe_name(model: str | None) -> str:
    """The model name as shown: only letters, digits and . _ : - (single spaces between such parts), at most 60 characters.
    Anything else (a path, an address, markup, a formula, a newline, a very long text) is not a model name: "model not recorded"."""
    name = str(model or "").strip()
    if (
        not name
        or len(name) > MAX_NAME
        or not _SAFE_NAME.fullmatch(name)
        or name[0] in "=+-@"
    ):
        return NOT_RECORDED
    return name


def words(kind: str, model: str | None) -> str:
    name = safe_name(model)
    if kind == APP:
        return f"Claude ({name}) through the Claude app"
    if kind == API:
        return f"Claude ({name}) through the Claude API"
    return f"the AI on this computer ({name})"


def kind_of_call(call: dict) -> str:
    """The lane a stored review call went through: the engine it recorded ("claude_mcp", "local"), else the Claude API."""
    engine = str(call.get("engine") or "")
    if engine == "claude_mcp":
        return APP
    if engine == "local":
        return LOCAL
    return API
