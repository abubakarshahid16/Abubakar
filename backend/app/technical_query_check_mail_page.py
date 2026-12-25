"""THE LOOK OF THE CHECK E-MAIL (owner, 25 Dec 2026: "it can be far improved"): a manager sees at once what is asked of them, what the reply
decides and why, what the contractor does next, and what is said on cost and time.

Drawn from the same parts as the plain text of the mail (`technical_query_check_mail.sections`): no word of the letter is changed or left
out; its own headings are said in a manager's words and its basis stands last. A long question is shortened, and that is said: the engineer
has two minutes (seven real replies looked at on 25 Dec 2026: the decision stood on the second to the fifth screen). Tables and inline styles only, because mail programs drop everything else; no picture is loaded and
no link is given. Every word is escaped.
"""

from __future__ import annotations

import html
import re
from typing import Any

from .sentence_guard import NOT_AN_ABBREVIATION

_INK, _SOFT, _LINE, _NAVY, _QUIET = "#17242f", "#51606d", "#dfe5ea", "#12324a", "#f3f6f8"
#: The titles over the parts of the reply, for the letter's own headings.
DECISION, NEXT, INFO, BASIS = "What we decide and why", "What the contractor does next", "What the contractor must send", "What it rests on"
COST = "Cost or time is named here"
#: Per kind: the colour, its light ground, the words on top.
_TONE = {"decide": ("#a14300", "#fff5ea"), "ready": ("#0f6b4f", "#ebf7f2")}
_FONT = "font-family:'Segoe UI',Arial,Helvetica,sans-serif"
#: Every table says its own text style: older mail programs do not pass it on to a table inside a table.
_TEXT = f"{_FONT};font-size:15px;line-height:1.55;color:{_INK};overflow-wrap:anywhere;word-break:break-word"
#: A name that ends with a point inside a sentence: such an opening is not drawn strong, it may stop before its condition.
_CUT_SHORT = re.compile(r"\b(?:incl|excl|min|max|approx|co|ltd|dr|mr|ms|eng|[a-z])\.$", re.IGNORECASE)
_MARK = re.compile(r"\bS\d{1,3}\b")
#: How a listed line opens when it is a position on cost or time and no action that names a cost.
_COST_LINE = re.compile(r"(?:no|there (?:is|are) no|(?:the |any |this )?(?:added |extra |additional )?(?:costs?|time|schedule|contract price|change order))\b", re.IGNORECASE)
_LIMITS = re.compile(r"(?:however|but|only|unless|except|provided|this (?:applies|holds)|if|where)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])" + NOT_AN_ABBREVIATION + r"[ \t]+(?=[A-Z\u201c\"(])")
#: "Decide first:" goes, a value's own minus sign stays ("Decide first -5 or -10").
_DECIDE_FIRST = re.compile(r"^\s*decide(?: this)?,? first(?:,? before the (?:letter|reply) (?:is approved|is sent|goes))?(?:\s*[:.](?!\d)\s*|\s*[,\u2013-]\s+)(?=\S)", re.IGNORECASE)
#: A small first word that is no word of a sentence: it never gets a capital.
_OPENS = re.compile(r"(?:do|is|if|a|an|in|on|to|it)\b")
_NO_CAPITAL = frozenset({"bar", "psi", "rpm", "ppm", "barg", "psig", "kpa", "mpa", "wt", "vol"})
#: The app's own labels inside a quoted sentence, said for a person who does not know them.
_LABELS = ((re.compile(r"\(COMPANY position with no source: an engineer confirms or removes it - to be checked\)", re.IGNORECASE), "(no source stands behind this: confirm it or take it out)"),
           (re.compile(r"\(quote not in the source - to be checked\)", re.IGNORECASE), "(these words were not found in the source)"),
           (re.compile(r"\u201c[-\u2022*][ ]+(?!\d)"), "\u201c"))
_PAGE_LINE = re.compile(r"\W*page\s+\d+\s+of\s+\d+\W*", re.IGNORECASE)
_KIND = {"TQ": "TECHNICAL QUERY", "CFC": "CONFLICT FINDING CLARIFICATION", "LETTER": "LETTER FROM THE CONTRACTOR"}
FORM = "The filled form is attached. This reply is an AI draft, to be checked by an engineer."


def _e(text: str) -> str:
    return html.escape(text)


def _lead(text: str) -> str:
    """The first sentence strong, the rest as it is: a point opens with what is to be decided."""
    first, *rest = _SENTENCE.split(text, maxsplit=1)
    if len(first) > 220 or (rest and _CUT_SHORT.search(first)):
        return _e(text)
    return f'<span style="font-weight:600">{_e(first)}</span>{" " + _e(rest[0]) if rest else ""}'


def _point(text: str) -> str:
    """A point as a sentence of its own: without its opening words "Decide first", with a capital."""
    bare = _DECIDE_FIRST.sub("", text)
    for label, plain in _LABELS:
        bare = label.sub(plain, bare)
    first = re.match(r"[a-z]{3,}(?![\w-])", bare)
    return bare[:1].upper() + bare[1:] if first and first[0] not in _NO_CAPITAL or _OPENS.match(bare) else bare


def _title(text: str) -> str:
    return f'<p style="margin:0 0 10px;font-size:18px;line-height:1.3;font-weight:600;color:{_NAVY}">{_e(text)}</p>'


def _label(text: str) -> str:
    return f'<p style="margin:0 0 4px;font-size:12px;font-weight:600;color:{_SOFT}">{_e(text)}</p>'


def _heading(text: str) -> str:
    return f'<p style="margin:0 0 6px;font-size:15px;font-weight:700;color:{_NAVY}">{_e(text)}</p>'


def _part(inner: str, top: int = 28) -> str:
    return f'<tr><td style="padding:{top}px 24px 0">{inner}</td></tr>'


def _sourced(text: str, papers: list[str], answers: bool = False) -> str:
    """A point, and under it the papers its marks mean: nobody knows a mark that is explained a page later. The marks stay in the sentence, they tie a value to
    its paper."""
    used = {m[0] for m in _MARK.finditer(text)}
    said = [x for x in papers if x.startswith("[") and x[1:].split("]")[0] in used]
    first, *lines = re.split(r"\n(?=(?:Yes|No): )", text) if answers else [text]  # a letter's point: its lines for yes and no
    text = _lead(first) + "".join(f'<div style="margin-top:6px"><b>{_e(x.partition(":")[0])}:</b>{_e(x.partition(":")[2])}</div>' for x in lines)
    return text + "".join(f' <div style="margin-top:4px;font-size:13px;line-height:1.45;color:{_SOFT}">{_e(x)}</div>' for x in said)


def _short_question(lines: list[str], most: int = 220) -> list[str]:
    """The question without the page counts and signature stamps of its form. A very long one (a table poured out) ends after a whole sentence, and that is said."""
    from .technical_query_about import _E_SIGN

    kept = [x for line in lines if re.search(r"\w", x := " ".join((_E_SIGN.sub(" ", line) if re.search(r"\d", line) else line).split())) and not _PAGE_LINE.fullmatch(x)] or lines
    out, words = [], 0
    for line in kept:
        for n, sentence in enumerate(_SENTENCE.split(line)):
            words += len(sentence.split())
            if words > most and out:
                return [*out, "\u2026 It goes on. The whole question stands in the contractor's own paper."]
            if n:
                out[-1] += " " + sentence
            else:
                out.append(sentence)
    return out


def _numbered(lines: list[str], colour: str, ground: str, papers: list[str], answers: bool = False) -> str:
    rows = "".join(
        f'<tr><td width="28" valign="top" style="padding:14px 0 14px 16px;font-size:16px;font-weight:700;color:{colour}">{n}</td>'
        f'<td valign="top" style="padding:14px 16px 14px 8px">{_sourced(text, papers, answers)}</td></tr>'
        + ("" if n == len(lines) else f'<tr><td colspan="2" style="padding:0 16px"><div style="border-top:1px solid {_LINE}"></div></td></tr>')
        for n, text in enumerate(map(_point, lines), 1))  # fmt: skip
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="{_TEXT};background:{ground};border-radius:8px">{rows}</table>'


def _small(lines: list[str], numbered: bool) -> str:
    style = f"margin:0 0 7px;font-size:13px;line-height:1.5;color:{_SOFT}"
    if numbered:
        return f'<ol style="margin:0;padding-left:20px;color:{_SOFT};font-size:13px">' + "".join(f'<li style="{style}">{_e(x)}</li>' for x in lines) + "</ol>"
    return "".join(f'<p style="{style}">{_e(x)}</p>' for x in lines)


def _cost_part(para: Any) -> tuple[str, str]:
    """(the sentences on cost or time that open the paragraph, the rest of it). A listed action that names a cost stays an action."""
    from .technical_query_cost import is_open, states

    if any(r[1] for r in para.runs) or (para.prefix.strip() and not _COST_LINE.match("".join(r[0] for r in para.runs).strip())):
        return "", para.text().strip()
    said = _SENTENCE.split("".join(r[0] for r in para.runs).strip())
    n = next((k for k, x in enumerate(said) if not (is_open(x) or states(x))), len(said))
    if n and n < len(said) and (_CUT_SHORT.search(said[n - 1]) or _LIMITS.match(said[n])):
        n = 0  # cut inside a name, or before the condition of the same position: the paragraph stays whole
    return " ".join(said[:n]), " ".join(said[n:])


def _words(para: Any) -> str:
    """The paragraph with the letter's own bold words. No sentence is made larger: a condition or a refusal after it would look weaker."""
    return _e(para.prefix) + "".join(f"<b>{_e(r[0])}</b>" if r[1] and r[0].strip() else _e(r[0]) for r in para.runs)


def _blocks(paras: list[Any]) -> list[tuple[str, list[Any]]]:
    """The letter in its own order, cut at its own headings, each under the title a manager looks for."""
    from .technical_query_reply_format import HEADINGS, info_heading

    def plain(text: str) -> str:
        return " ".join(text.replace("*", "").split()).rstrip(":").lower()

    titles = {plain(h): title for h, title in zip(HEADINGS["contractor"], (DECISION, NEXT, BASIS), strict=True)} | {plain(info_heading("the contractor")): INFO}
    out: list[tuple[str, list[Any]]] = [("", [])]
    for para in paras:
        text = para.text()
        said = plain(text) if not para.prefix and all(r[1] for r in para.runs if r[0].strip()) else ""
        if title := titles.get(said):  # any other bold line, a heading with words of its own too, stays a line of the letter
            out.append((title, []))
        elif text.strip():
            out[-1][1].append(para)
    return sorted(((title, body) for title, body in out if body), key=lambda x: x[0] == BASIS)  # what it rests on comes last, wherever the letter has it


def _letter(paras: list[Any]) -> str:
    """The reply as the contractor will read it: no word of it changed or left out; its headings are said in a manager's words, its basis stands last."""
    rows = ""
    for title, body in _blocks(paras):
        inner = ""
        for para in body:
            cost, rest = _cost_part(para) if title == NEXT else ("", "")
            if cost:
                inner += (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="{_TEXT};margin:4px 0 12px"><tr><td bgcolor="{_QUIET}" style="background:{_QUIET};'
                          f'border-radius:8px;padding:12px 14px">{_label(COST)}{_e(para.prefix if re.search(r"[0-9]", para.prefix) else "")}{_e(cost)}</td></tr></table>')  # fmt: skip
            small = f"margin:0 0 6px;font-size:13px;line-height:1.5;color:{_SOFT}" if title == BASIS else "margin:0 0 10px"
            if rest or not cost:
                inner += f'<p style="{small}">{_e(rest) if cost else _words(para)}</p>'
        rows += f'<tr><td style="padding:18px 20px 10px;{f"border-top:1px solid {_LINE}" if rows else ""}">{_heading(title) if title else ""}{inner}</td></tr>'
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="{_TEXT};border:1px solid {_LINE};border-radius:8px">{rows}</table>'


def _opening(paras: list[Any], most: int = 60) -> str:
    """How the decision opens: its first paragraph, cut with a mark when it is long. Nothing of the reply is judged here."""
    said = next((" ".join(p.text().split()) for title, body in _blocks(paras) if title in ("", DECISION) for p in body if p.prefix or not all(r[1] for r in p.runs if r[0].strip())), "")  # a line that is only a heading says nothing
    words = said.split()
    return said if len(words) <= most else " ".join(words[:most]) + " \u2026"


def page(*, above: str, kind: str, name: str, ref_type: str, about: str, due: str | None, how: list[str], points: list[str], check: list[str], question: list[str],
         paras: list[Any], version: int, notes: list[str], papers: list[str], choices: list[tuple[str, list[tuple[str, list[str]]]]] = (),
         attached: str = FORM, behind: list[str] | None = None) -> str:  # fmt: skip
    """`behind`: a letter. The reply stands first, each point is a question with its lines for yes and no, and the reasons (`behind`) stand in the background."""
    colour, ground = _TONE[kind]
    n = len(points)
    head = f"{n} point{'s' if n != 1 else ''} need{'s' if n == 1 else ''} your decision" if n else "Ready for your check" if kind == "ready" else "Check this before it goes"
    if n and check:
        head += f", {len(check)} more to check"
    when = f'<p style="margin:12px 0 0;font-size:14px;color:#c3d3df">Answer due <span style="font-weight:600;color:#ffffff">{_e(due)}</span></p>' if due else ""
    body = (f'<tr><td style="padding:0"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{_NAVY}" style="{_TEXT};background:{_NAVY};border-radius:10px 10px 0 0"><tr>'
            f'<td style="padding:26px 24px 24px;color:#ffffff"><p style="margin:0;font-size:13px;color:#c3d3df">{_KIND.get(ref_type, "QUERY").capitalize()}</p>'
            f'<p style="margin:2px 0 0;font-size:19px;line-height:1.3;font-weight:700;word-break:break-word">{_e(name)}</p>'
            f'{f"""<p style="margin:4px 0 0;font-size:16px;line-height:1.4;color:#e6eef4;word-break:break-word">{_e(about)}</p>""" if about else ""}{when}</td></tr></table></td></tr>'
            f'<tr><td bgcolor="{ground}" style="background:{ground};padding:18px 24px"><p style="margin:0 0 4px;font-size:18px;font-weight:700;color:{colour}">{head}</p>'
            f'<p style="margin:0">{_e(how[0])}</p></td></tr>')  # fmt: skip
    whole = _part(_title(f"The reply (version {version})") + _letter(paras))
    if behind is not None:
        body += whole + (_part(_title("What KJO decides") + _numbered(points, colour, ground, papers, answers=True)) if points else "")
    elif points:
        if opening := _opening(paras):
            body += _part(_title("How our reply opens") + f'<p style="margin:0;padding-left:14px;border-left:3px solid {_LINE}">{_e(opening)}</p><p style="margin:6px 0 0;font-size:13px;color:{_SOFT}">The whole reply stands below.</p>')
        body += _part(_title("Decide these points") + _numbered(points, colour, ground, papers))
    for question_asked, texts in choices:  # both texts whole, one under the other: a phone shows them as well
        body += _part(_title(question_asked) + "".join(
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="{_TEXT};margin:0 0 12px;border:1px solid {_LINE};border-radius:8px"><tr><td style="padding:14px 18px 6px">'
            f'{_heading(f"Text {side}")}{"".join(f"""<p style="margin:0 0 8px">{_e(x.removeprefix(f"Text {side}: "))}</p>""" for x in lines)}</td></tr></table>' for side, lines in texts))  # fmt: skip
    if behind is None:
        body += whole
    if check:
        body += _part(_title("Check these in the reply") + _numbered(check, _NAVY, _QUIET, papers))
    body += _part(_title("What the contractor asked") + "".join(f'<p style="margin:0 0 8px">{_e(x)}</p>' for x in _short_question(question)))
    left = {m[0] for x in (*notes, *(behind or []), *(p.text() for p in paras)) for m in _MARK.finditer(x)}  # a paper named under its point is not named again at the end
    papers = [x for x in papers if not x.startswith("[S") or x[1:].split("]")[0] in left]
    if notes or papers or behind:  # in the replies of 25 Dec 2026 these were more than half of the mail: said to be background, and still all there
        body += _part(f'<div style="background:{_QUIET};border-radius:8px;padding:12px 16px;font-size:14px"><b>Background.</b> The notes and papers below are for you, when you want to check a point.</div>')
    if behind:
        body += _part(_title("Behind the points") + _small(behind, False))
    if notes:
        body += _part(_title("Notes for you, not for the contractor") + _small(notes, True))
    if papers:
        body += _part(_title("The papers behind the marks") + _small(papers, False))
    body += _part(f'<div style="border-top:1px solid {_LINE};padding:16px 0 26px">{_small([attached, *how[1:]], False)}</div>', 24)
    top = f'<p style="{_FONT};color:{_SOFT};font-size:12px;margin:14px 16px">--- {above} ---</p>'
    return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light"></head>'
            f'<body style="margin:0;padding:0;background:#eef2f5">{top}<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:0 10px 28px">'
            '<!--[if mso]><table role="presentation" width="700" cellpadding="0" cellspacing="0"><tr><td><![endif]-->'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:700px;background:#ffffff;border-radius:10px;text-align:left;{_TEXT}">{body}</table>'
            "<!--[if mso]></td></tr></table><![endif]--></td></tr></table></body></html>")  # fmt: skip
