"""A TECHNICAL QUERY REPLY FROM THE CONNECTED CLAUDE APP, AS NAMED FIELDS (#2294 review B, 16 Dec 2026).

The app answers in its own way: often a sentence before ("I have drafted the reply below."), the answer, and a line after ("Let me
know if you want changes."). Read as free text, those words reached the reply and its Word file; read as free text with a fence, a
reply in that form was refused as "evidence insufficient". Guessing which lines are chatter is never done.

At the source instead: on the app lane a query reply is ASKED for as ONE JSON object with named fields (`SCHEMA`), the answer is
decoded by the lane's own reader (`aim_review.prompts.parse_json`, the one every review step uses: the fenced block when there is
one, else the first object holding the step's keys), and ONLY the fields are taken. Code then writes the reply's headings and puts
COMPANY's position (when there is one) into the reply under the
resolution (`assemble`; owner, 16 Dec 2026). Text outside the object never reaches the draft. An answer with no such
object is a format failure (`Unreadable`), said as `WORDS`; it is never blamed on the evidence.

THE FRAME (`technical_query_direction`, 16 Dec 2026): a contractor's TQ / CFC to COMPANY is written under "Company evaluation /
Resolution / instruction / Basis" as before; another party's interface query under "Interface reply / Next steps / Basis". In both,
the information the asking party must give before a proposal can be judged (`information_required`) is a numbered list under
"Information required from <party>" (`info_heading`).

Only the app lane uses this. The Claude API and the local model (both behind the way-back switch) keep their free-text reply.
"""

from __future__ import annotations

import re

#: Said when the app's answer holds no reply object (the person presses again; the line waits and tries again).
WORDS = "The Claude app's answer could not be read; press again."

#: The fields, each as the reply rules ask for its content (citations such as [S1] and exact quotes inside the strings).
SCHEMA = {
    "type": "object",
    "required": ["evaluation", "resolution", "basis"],
    "properties": {
        "evaluation": {"type": "array", "items": {"type": "string"},
                       "description": "The Company evaluation, one paragraph per item, opening with the answer in two or three "
                                      "short sentences; a 'Numbers compared: ...' line is an item of its own."},
        "resolution": {"type": "array", "items": {"type": "string"},
                       "description": "Resolution / instruction: what the contractor shall do next, one to four short lines "
                                      "(an interface reply: the next steps between the two parties, never an instruction to our "
                                      "own contractor about the other party's proposal)."},
        "next_step": {"type": ["string", "null"],
                      "description": "The 'Next step: ...' line when a value or document is missing, else null."},
        "basis": {"type": "array", "items": {"type": "string"},
                  "description": "Basis: one item per source relied on, most important first, with its citation."},
        "position": {"type": ["object", "null"],
                     "properties": {"proposal": {"type": "string"}, "basis": {"type": "string"}},
                     "description": "Only when the contractor raises a concession, deviation, waiver, extra cost or time, or a "
                                    "change: COMPANY's position on it as one or two sentences of the reply (code puts them IN the "
                                    "reply, under the resolution) and the clause it rests on with its citation; else null."},
        "information_required": {"type": "array", "items": {"type": "string"},
                                 "description": "The information the ASKING PARTY must give before a proposal, deviation or "
                                                "relocation can be judged: one request per item, each a question or a request "
                                                "for a document or value (never a verdict), from what the query's own "
                                                "attachments show and general engineering knowledge; [] when nothing is needed."},
    },
}
KEYS = frozenset(SCHEMA["required"])

#: Told to the app with the schema: the content rules stay the reply rules above; code writes the headings and marker lines.
INSTRUCTION = (
    "\n\nREPLY FIELDS: give the reply as the JSON object below, nothing else. Write each field's content exactly as the rules above "
    "ask (its citations, exact quotes and 'AI recommendation, to be checked:' openings included), but do NOT write the bold "
    "headings yourself: code adds them from the fields, and keeps every citation and check beside the letter, not in it."
)


class Unreadable(Exception):
    """The app's answer holds no reply object with the named fields."""


#: A list mark the app may have written itself ("1.", "2)", "- "): code numbers the list. Bounded, anchored.
_LIST_PREFIX = re.compile(r"^[ \t]{0,8}(?:[-*•][ \t]{1,8}|\(?\d{1,3}[.)][ \t]{1,8})")

#: The headings of each frame (`technical_query_direction`): COMPANY's ruling on its contractor's query, or the receiving side's reply
#: to another party's interface query (no "instruction": the other party is not our contractor).
HEADINGS = {
    "contractor": ("**Company evaluation**", "**Resolution / instruction**", "**Basis**"),
    "interface": ("**Interface reply**", "**Next steps**", "**Basis**"),
}


def info_heading(party: str) -> str:
    """The heading of the information-required list (`technical_query_direction.INFO_HEAD` finds it)."""
    return f"**Information required from {party}**"


def _lines(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, (str, int, float)) and str(v).strip()]


def _bullet(line: str) -> str:
    return line if line.lstrip().startswith(("- ", "* ", "• ")) else f"- {line}"


def assemble(text: str, direction: dict | None = None) -> str:
    """The reply written from the fields of the app's answer object, under the headings of the query's frame (`direction`, from
    `technical_query_direction`; None: the contractor frame). The information the asking party must give is a numbered list under
    its own heading (the clean letter shows it as such). Raises `Unreadable` when there is no object, or it has no evaluation."""
    from . import technical_query_direction as D
    from .aim_review.prompts import parse_json

    obj = parse_json(text or "", KEYS)
    if not isinstance(obj, dict):
        raise Unreadable("no reply object")
    evaluation = _lines(obj.get("evaluation"))
    if not evaluation:
        raise Unreadable("no evaluation")
    interface = D.is_interface(direction)
    head_eval, head_res, head_basis = HEADINGS["interface" if interface else "contractor"]
    out = [head_eval, *(p for para in evaluation for p in (para, ""))]
    # COMPANY's position on cost, schedule or a concession is part of the REPLY, under the resolution (owner, 16 Dec 2026: it appeared
    # only beside the reply as a proposal); what it rests on joins the basis. Code never writes it: these are the AI's own sentences,
    # checked like every other sentence (an unsourced one is labelled and highlighted, `technical_query_letter`)
    position = obj.get("position")
    proposal, why = ([], [])
    if isinstance(position, dict):
        proposal, why = _lines(position.get("proposal")), _lines(position.get("basis"))
    resolution = _lines(obj.get("resolution"))
    step = _lines(obj.get("next_step"))
    if resolution or step or proposal:
        out += [head_res, *(_bullet(r) for r in resolution), *proposal]
        out += [s if s.lower().startswith("next step:") else f"Next step: {s}" for s in step]
        out.append("")
    # the information the asking party must give before its proposal can be judged: requests, never verdicts; numbered by code
    info = [i for i in (_LIST_PREFIX.sub("", line, count=1).strip() for line in _lines(obj.get("information_required"))) if i]
    if info:
        out += [info_heading(D.party_words(direction) if interface else "the contractor"),
                *(f"{n}. {i}" for n, i in enumerate(info, start=1)), ""]
    basis = _lines(obj.get("basis")) + ([w[len("basis:"):].strip() if w.lower().startswith("basis:") else w for w in why] if proposal else [])
    if basis:
        out += [head_basis, *(_bullet(b) for b in basis), ""]
    return "\n".join(out).strip()
