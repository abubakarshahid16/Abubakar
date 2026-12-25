"""THE LOOK OF THE CHECK E-MAIL (owner, 25 Dec 2026: "it can be far improved"): a manager sees at once what is asked of them, what the reply
decides and why, what the contractor does next, and what is said on cost and time.

Drawn from the same parts as the plain text of the mail (`technical_query_check_mail.sections`): no word is added to the letter, left out of
it or moved, code only titles its parts. Tables and inline styles only, because mail programs drop everything else; no picture is loaded and
no link is given. Every word is escaped.
"""

from __future__ import annotations

import html
import re
from typing import Any

from .sentence_guard import NOT_AN_ABBREVIATION

_INK, _SOFT, _LINE, _NAVY = "#17242f", "#51606d", "#dfe5ea", "#12324a"
#: Per kind: the colour, its light ground, the words on top.
_TONE = {"decide": ("#a14300", "#fff5ea"), "ready": ("#0f6b4f", "#ebf7f2")}
_FONT = "font-family:'Segoe UI',Arial,Helvetica,sans-serif"
#: Every table says its own text style: older mail programs do not pass it on to a table inside a table.
_TEXT = f"{_FONT};font-size:15px;line-height:1.55;color:{_INK}"
_SENTENCE = re.compile(r"(?<=[.!?])" + NOT_AN_ABBREVIATION + r"[ \t]+(?=[A-Z\u201c\"(])")
_DECIDE_FIRST = re.compile(r"^\s*decide first\s*[:.-]\s*", re.IGNORECASE)
_KIND = {"TQ": "TECHNICAL QUERY", "CFC": "CONFLICT FINDING CLARIFICATION"}


def _e(text: str) -> str:
    return html.escape(text)


def _lead(text: str, size: int = 15) -> str:
    """The first sentence strong, the rest as it is: a letter opens with its decision, a point with what is to be decided."""
    first, *rest = _SENTENCE.split(text, maxsplit=1)
    if not rest:
        return f'<span style="font-size:{size}px;font-weight:600">{_e(first)}</span>' if len(first) <= 220 else _e(first)
    return f'<span style="font-size:{size}px;font-weight:600">{_e(first)}</span> {_e(rest[0])}'


def _title(text: str) -> str:
    return f'<p style="margin:0 0 10px;font-size:18px;line-height:1.3;font-weight:600;color:{_NAVY}">{_e(text)}</p>'


def _label(text: str) -> str:
    return f'<p style="margin:0 0 4px;font-size:12px;font-weight:600;color:{_SOFT}">{_e(text)}</p>'


def _part(inner: str, top: int = 28) -> str:
    return f'<tr><td style="padding:{top}px 32px 0">{inner}</td></tr>'


def _numbered(lines: list[str], colour: str, ground: str) -> str:
    rows = "".join(
        f'<tr><td width="28" valign="top" style="padding:14px 0 14px 16px;font-size:16px;font-weight:700;color:{colour}">{n}</td>'
        f'<td valign="top" style="padding:14px 16px 14px 8px">{_lead(text[:1].upper() + text[1:])}</td></tr>'
        + ("" if n == len(lines) else f'<tr><td colspan="2" style="padding:0 16px"><div style="border-top:1px solid {_LINE}"></div></td></tr>')
        for n, text in enumerate((_DECIDE_FIRST.sub("", x) for x in lines), 1))  # fmt: skip
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="{_TEXT};background:{ground};border-radius:8px">{rows}</table>'


def _small(lines: list[str], numbered: bool) -> str:
    style = f"margin:0 0 7px;font-size:13px;line-height:1.5;color:{_SOFT}"
    if numbered:
        return f'<ol style="margin:0;padding-left:20px;color:{_SOFT};font-size:13px">' + "".join(f'<li style="{style}">{_e(x)}</li>' for x in lines) + "</ol>"
    return "".join(f'<p style="{style}">{_e(x)}</p>' for x in lines)


def _letter(paras: list[Any]) -> str:
    """The reply as the contractor will read it, in its own order, under the titles a manager looks for."""
    from .technical_query_cost import states
    from .tq_form_boxes import EVALUATION, RESOLUTION, split_parts

    parts, blocks = split_parts(paras), []
    for kind, title in ((EVALUATION, "What we decide and why"), (RESOLUTION, "What the contractor does next")):
        lines = [t for p in parts[kind] if (t := p.text().strip())]
        said, body = False, ""
        for n, text in enumerate(lines):
            cost = not said and n > 0 and states(text)
            said = said or cost
            words = _lead(text, 16) if kind == EVALUATION and not cost else _e(text)
            body += (f'<div style="margin-top:16px">{_label("Cost and time")}</div>' if cost else "") + f'<p style="margin:0 0 9px">{words}</p>'
        if body:
            blocks.append(f'<tr><td style="padding:18px 20px 11px;{f"border-top:1px solid {_LINE}" if blocks else ""}">{_label(title)}{body}</td></tr>')
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="{_TEXT};border:1px solid {_LINE};border-radius:8px">{"".join(blocks)}</table>'


def page(*, above: str, kind: str, name: str, ref_type: str, about: str, due: str | None, how: list[str], points: list[str], check: list[str], question: list[str],
         paras: list[Any], version: int, notes: list[str], papers: list[str]) -> str:  # fmt: skip
    colour, ground = _TONE[kind]
    n = len(points)
    head = (f"{n} point{'s' if n != 1 else ''} need{'s' if n == 1 else ''} your decision" if n else "Ready for your check")
    when = (f'<td valign="top" align="right" style="padding:26px 32px 24px 0;color:#ffffff;white-space:nowrap"><span style="font-size:12px;color:#c3d3df">Answer due</span><br>'
            f'<span style="font-size:16px;font-weight:600">{_e(due)}</span></td>') if due else ""  # fmt: skip
    body = (f'<tr><td style="padding:0"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{_NAVY}" style="{_TEXT};background:{_NAVY};border-radius:10px 10px 0 0"><tr>'
            f'<td style="padding:26px 16px 24px 32px;color:#ffffff"><span style="font-size:12px;color:#c3d3df">{_KIND.get(ref_type, "QUERY").capitalize()}</span><br>'
            f'<span style="font-size:26px;line-height:1.25;font-weight:700">{_e(name)}</span>{f"""<br><span style="font-size:15px;color:#e6eef4">{_e(about)}</span>""" if about else ""}</td>{when}</tr></table></td></tr>'
            f'<tr><td bgcolor="{ground}" style="background:{ground};padding:18px 32px"><p style="margin:0 0 4px;font-size:18px;font-weight:700;color:{colour}">{head}</p>'
            f'<p style="margin:0">{_e(how[0])}</p></td></tr>')  # fmt: skip
    if points:
        body += _part(_title("Decide these points") + _numbered(points, colour, ground))
    if check:
        body += _part(_title("Look at these sentences first") + _numbered(check, _NAVY, "#f3f6f8"))
    body += _part(_title("The question") + "".join(f'<p style="margin:0 0 8px">{_e(x)}</p>' for x in question))
    body += _part(_title(f"The reply (version {version})") + _letter(paras))
    if notes:
        body += _part(_title("Notes for you, not for the contractor") + _small(notes, True))
    if papers:
        body += _part(_title("The papers behind the marks") + _small(papers, False))
    body += _part(f'<div style="border-top:1px solid {_LINE};padding:16px 0 26px">{_small(["The filled form is attached. This reply is an AI draft, to be checked by an engineer.", *how[1:]], False)}</div>', 24)
    return (f'<!doctype html><html><body style="margin:0;padding:0;background:#eef2f5"><p style="{_FONT};color:{_SOFT};font-size:12px;margin:14px 16px">--- {above} ---</p>'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:0 10px 28px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:700px;background:#ffffff;border-radius:10px;text-align:left;{_TEXT}">'
            f"{body}</table></td></tr></table></body></html>")  # fmt: skip
