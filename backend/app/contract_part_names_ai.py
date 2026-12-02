"""A short title for a contract part the code could not name, asked of the connected Claude app (owner's corrective action 4,
2 Dec 2026; CLAUDE.md rule 1, WORK PACKAGE 007 AUTHORIZATION purpose 5).

Only for a part whose every code source (`contract_part_names`: a printed label, the merged file's bookmarks and contents, a
heading line, a title block) found nothing. The request goes through `claude_host.HostProvider` ONLY (the Claude app connected to
this computer, USD 0, never the Claude API), behind the way-back switch `CONTRACT_PART_NAMES_AI_ENABLED` (off by default) and
`AIM_MCP_HOST_ENABLED`. It carries the text of the part's first 3 pages and nothing else; the document is declared to the send gate
(`claude_approved.carrying`, with its OWN per-request consent for that one document, "document names, owner order": `claude_app_lane.document_names`, never chat's) so the block list,
Local only, contracts and the person's access are asked exactly as for any other request to the app, and the call is refused, not
made, when the gate says no. The answer is a PROPOSAL, labelled as the AI's: `contract_part_names` keeps it "for review" and it is
renamed only when an engineer names its id. Nothing here writes a name.
"""

from __future__ import annotations

import json
import logging
import re

from . import claude_app_lane, claude_approved, claude_host
from . import reasoning_provider as rp
from .config import settings

log = logging.getLogger(__name__)

STEP = "contract_part_title"
PAGES = 3
MAX_PAGE_CHARS = 3000
MAX_WORDS = 14
LABEL = "AI proposal (the connected Claude app), to be checked"
SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}},
    "required": ["title"],
}
SYSTEM = (
    "You name one part of a contract package. Below is the text of the first pages of the part. Give the short title this part "
    "gives itself or clearly is (for example a schedule, an appendix, a procedure, a form), in at most 14 words, in the words of "
    "the text, without quotes. If the text does not make its title clear, answer an empty title. Never invent: no names of "
    "companies or people, no numbers that are not in the text."
)


def on() -> bool:
    """The way-back switch and the host lane are both on."""
    return bool(getattr(settings, "contract_part_names_ai_enabled", False)) and claude_host.lane_on(claude_host.DOCUMENT_NAMES)


def _pages(conn, document_id: str) -> list[str]:
    out = []
    for r in conn.execute("SELECT text FROM pages WHERE document_id = ? ORDER BY page_no LIMIT ?", (document_id, PAGES)):
        text = (r["text"] or "").strip()
        if text:
            out.append(text[:MAX_PAGE_CHARS])
    return out


def clean(raw) -> str | None:
    """The title the app gave, as a name the app accepts, or None (empty, too long, a generic form heading)."""
    from . import contract_part_names as N
    from . import document_names

    if not isinstance(raw, str):
        return None
    text = N._clean(raw.replace("\n", " "))
    if not text or len(text.split()) > MAX_WORDS or N._generic(text):
        return None
    try:
        return document_names.validate(text)
    except document_names.InvalidName:
        return None


def ask(conn, document_id: str, *, provider=None, root=None) -> dict | None:
    """The app's proposed title for this part, `{"title", "label", "pages"}`, or None (switched off, no text, refused by the gate, not
    answered, or no clear title). Never raises for the app's own refusals; never writes a name."""
    if provider is None and not on():
        return None
    texts = _pages(conn, document_id)
    if not texts:
        return None
    material = "\n\n".join(f"--- page {i} ---\n{t}" for i, t in enumerate(texts, start=1))
    packet = rp.Packet(prompt=material, system=SYSTEM, num_ctx=8192, num_predict=200, step=STEP, json_schema=SCHEMA)
    provider = provider or claude_host.HostProvider(claude_host.DOCUMENT_NAMES, step=STEP, root=root)
    try:
        with claude_approved.carrying({document_id}), claude_app_lane.document_names({document_id}):
            response = provider.reason(packet)
    except (claude_host.HostRefused, claude_spend_refusal()) as exc:
        log.info("contract part title: not asked or not answered (%s)", type(exc).__name__)
        return None
    if getattr(response, "finish_reason", "") == "cancelled":
        return None
    try:
        body = json.loads(response.text)
    except (TypeError, ValueError):
        return None
    title = clean(body.get("title") if isinstance(body, dict) else None)
    if not title or not re.search(r"[A-Za-z]{3,}", title):
        return None
    return {"title": title, "label": LABEL, "pages": len(texts)}


def claude_spend_refusal():
    """The send gate's refusal (a blocked file, Local only, a document the person may not open): the part simply gets no proposal."""
    from . import claude_spend

    return claude_spend.DocumentNotApproved
