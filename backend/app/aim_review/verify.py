"""Code checks of the general review: every quote is found in the stored text; every number and unit comparison is made here,
never by the model.

No second number reader (CLAUDE.md, `scripts/check_second_number_reader.py`): a number is read only by `numparse`; a unit is read,
converted and compared only by the app's unit code (`claims.normalise`, `claims.compare_across_units`, `claims._compatible`, the
same calls `conditions.py` makes). Look-alike characters are folded by `word_fold.fold_compat`, never by a fold of our own.
"""

from __future__ import annotations

import re
from functools import lru_cache

#: Typography folded before a quote is looked for (by code point): curly quotes, dashes, the minus sign, no-break space, bullet.
_SUBS = {
    chr(0x2018): "'",
    chr(0x2019): "'",
    chr(0x201C): '"',
    chr(0x201D): '"',
    chr(0x2013): "-",
    chr(0x2014): "-",
    chr(0x2212): "-",
    chr(0x00A0): " ",
    chr(0x2022): " ",
}
MIN_QUOTE = 8


@lru_cache(maxsize=8192)
def norm(text: str) -> str:
    """Whitespace, case and typography folded; look-alike letters folded by the app's one word fold."""
    from app import word_fold

    s = word_fold.fold_compat(str(text or ""), lower=False, decompose=False)
    for a, b in _SUBS.items():
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip().casefold()


def _squeeze(s: str) -> str:
    """No spaces at all: survives a table cell split over two lines or a hyphen break."""
    return re.sub(r"[\s\-]", "", s)


@lru_cache(maxsize=4096)
def _hay(text: str) -> tuple[str, str]:
    h = norm(text)
    return h, _squeeze(h)


def quote_in(quote: str, text: str, loose: bool | None = None) -> bool:
    """True when `quote` (whitespace/case/typography folded; '...' allowed between parts, each part found in order) appears in
    `text`. A part shorter than MIN_QUOTE characters proves nothing and fails. On the local model (`loose` None) a quote not found
    so is found by its words and numbers in order (`_loose`); `loose=False` asks the word-for-word check alone."""
    q = norm(quote)
    if len(q) < MIN_QUOTE:
        return False
    hay, hay_sq = _hay(str(text or ""))
    parts = [p.strip() for p in re.split(r"\.\.\.|\u2026|\[\.\.\.\]", q) if p.strip()]
    if not parts:
        return False
    pos, pos_sq = 0, 0
    for p in parts:
        if len(p) < MIN_QUOTE and len(parts) > 1:
            continue
        i = hay.find(p, pos)
        if i >= 0:
            pos = i + len(p)
            continue
        j = hay_sq.find(_squeeze(p), pos_sq)
        if j < 0:
            return (
                _loose(q, hay)
                if loose is None
                else bool(loose) and _bare(hay).find(_bare(q)) >= 0
            )
        pos_sq = j + len(_squeeze(p))
    return True


#: The local model's note on a quote code found only with spacing, line breaks and punctuation ignored (`quote_in`).
LOOSE_NOTE = "paper quote found by its words and numbers in order (spacing, line breaks and punctuation ignored)"


def _bare(s: str) -> str:
    """Only the words and numbers, in order: a field's label and its value on two lines read as one ("Invented field" /
    "7.25 units" against "Invented field: 7.25 units"). The decimal point, "/", "%" and a sign stay (they change a value)."""
    return re.sub(r"[^\w./%+\u00b1-]|_|-(?!\d)", "", s)


def _loose(q: str, hay: str) -> bool:
    """On the local model only (26 Nov 2026: the 14B joins a label and its value with a colon, and 17 of 52 quotes failed, so
    no value was ever compared): the quote's words and numbers in order on the page."""
    from .budget import is_local

    return is_local() and len(_bare(q)) >= MIN_QUOTE and _bare(hay).find(_bare(q)) >= 0


def loose_note(quote: str, page_text: str | None) -> list[str]:
    """[LOOSE_NOTE] when the quote stands on the page only by its words and numbers in order; [] when word for word."""
    if not quote or page_text is None or quote_in(quote, page_text, loose=False):
        return []
    return [LOOSE_NOTE] if quote_in(quote, page_text) else []


def find_page(quote: str, pages: dict[int, str], hint: int | None = None) -> int | None:
    """The page that holds `quote`: the hinted page first, then any page. None when no page does."""
    order = ([hint] if hint in pages else []) + [n for n in sorted(pages) if n != hint]
    for n in order:
        if quote_in(quote, pages[n]):
            return n
    return None


# ------------------------------------------------------------------ numbers

OPS = ("<=", ">=", "<", ">", "==", "!=")
#: Two numbers with NO unit on either side (a count, a ratio): compared as numbers. Any unit goes through `claims`.
_PLAIN = {
    "<=": lambda a, b: a <= b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    ">": lambda a, b: a > b,
    "==": lambda a, b: abs(a - b) <= 1e-9 * max(1.0, abs(b)),
    "!=": lambda a, b: abs(a - b) > 1e-9 * max(1.0, abs(b)),
}
NOT_COMPARED = (
    "the units cannot be compared by the app's unit table; no conversion is guessed"
)


def _cannot(why: str) -> dict:
    return {"result": "cannot", "why": why}


def compare(
    paper_value: str, paper_unit: str, op: str, rule_value: str, rule_unit: str
) -> dict:
    """Code's comparison: {"result": "pass"|"fail"|"cannot", "why", "paper", "rule"}.

    Numbers by `numparse`; units by the app's unit code: two units of one quantity are converted by `claims.compare_across_units`
    (it holds a value whose answer the units leave open); one unit, or a unit that code does not convert, by `claims._compatible`
    (a length is never compared with a temperature; gauge against absolute is never compared). Anything else: "cannot"."""
    from app import claims, numparse

    if op not in OPS:
        return _cannot(f"operator {op!r} is not one code compares")
    pv, rv = (
        numparse.parse_value(str(paper_value)),
        numparse.parse_value(str(rule_value)),
    )
    if pv is None or rv is None:
        return _cannot("a value is not a number")
    pu, ru = str(paper_unit or "").strip(), str(rule_unit or "").strip()
    note = ""
    if not pu and not ru:
        ok = _PLAIN[op](pv, rv)
    elif not pu or not ru:
        return _cannot("one value has a unit and the other has none")
    else:
        equality = op in ("==", "!=")
        observed = claims.normalise(str(paper_value), pu)
        limit = claims.normalise(str(rule_value), ru, None if equality else op)
        crossed = claims.compare_across_units(observed, limit)
        if crossed is not None:
            verdict, note = crossed.verdict, str(crossed.note or "")
            if verdict is None:
                return _cannot(str(crossed.obstacle or NOT_COMPARED))
        else:
            verdict = claims._compatible(observed, limit)
            if verdict is None:
                return _cannot(f"unit {pu} or {ru}: {NOT_COMPARED}")
        ok = (not verdict) if op == "!=" else bool(verdict)
    shown = f"{paper_value} {pu}".strip() + f" {op} " + f"{rule_value} {ru}".strip()
    converted = (
        _converted(paper_value, pu, rule_value, ru)
        if pu and ru and pu != ru and not note
        else ""
    )
    note = "; ".join(
        x
        for x in (note or converted, _read_as_gauge(paper_value, pu, rule_value, ru))
        if x
    )
    why = f"{shown}: {'true' if ok else 'false'}" + (f" ({note})" if note else "")
    return {
        "result": "pass" if ok else "fail",
        "why": why,
        "paper": [pv, pu],
        "rule": [rv, ru],
        **({"converted": converted} if converted else {}),
    }


APPROXIMATE = "the paper's figure is written as approximate; code does not compare a value the paper does not state"
UNIT_WORDS = "the figures are written in unit words code does not know, not the same on both sides; no conversion is guessed"
_UPPER, _LOWER = ("<=", "<"), (">=", ">")


def compare_quoted(paper: dict, rule: dict, rule_quote: str = "") -> dict:
    """Code's comparison of the figure read from the verified paper quote with the limit read from the verified rule quote (both
    `quoted_value`): Pass or Fail ONLY when it is sound, else "cannot" (a Question). Not sound, so "cannot": a paper figure
    written as approximate; two figures in unit words code does not know and not the same on both sides ("30 HRB" against "22
    HRC"; the same word on both sides is compared as written); a rule quote holding more than one limit of that quantity
    (`code_numbers.several_limits`: code never passes or fails from one side). A paper figure with its own bound ("> 20 bar") is
    decided only when every value that bound allows gives the same answer (`_bounded`)."""
    from .code_numbers import SEVERAL_LIMITS, several_limits

    if paper.get("approx"):
        return _cannot(APPROXIMATE)
    words = {str(x.get("word") or "").casefold() for x in (paper, rule)}
    if not paper["unit"] and not rule["unit"] and len(words) > 1:
        return _cannot(UNIT_WORDS)
    if rule_quote and several_limits(rule_quote, rule):
        return _cannot(SEVERAL_LIMITS)
    if paper.get("op") in _UPPER + _LOWER:
        return _bounded(paper, rule)
    return compare(
        paper["value"], paper["unit"], rule["op"], rule["value"], rule["unit"]
    )


def decide_quoted(
    nums: dict, paper: dict, rule: dict, rule_quote: str, notes: list[str]
) -> tuple[str, dict]:
    """The label of a held item's numbers once code read the paper figure and the rule's limit from the verified quotes
    (`steps._numbers`): code compares (`compare_quoted`) and its result decides; "cannot" is a Question, its reason in the
    code note. (label, comparison)."""
    told = tuple(
        str(nums.get(k) or "") for k in ("paper_unit", "operator", "rule_unit")
    )
    if told != (paper["unit"], rule["op"], rule["unit"]):
        notes.append(
            "units and operator read from the quotes, not from the AI's answer"
        )
    code_cmp = compare_quoted(paper, rule, rule_quote)
    code_cmp.update(read_from="verified quotes", op=rule["op"])
    done = code_cmp["result"] != "cannot"
    notes.append(
        f"code {'compared' if done else 'could not compare'}: {code_cmp['why']}"
    )
    label = {"pass": "Met", "fail": "Not met"}.get(code_cmp["result"], "Question")
    return label, code_cmp


def _bounded(paper: dict, rule: dict) -> dict:
    """A paper figure stated as a bound ("< 10 bar", ">= 10 bar", "> 20 bar"): the paper allows a whole range of values. Pass
    when EVERY value it allows is within the rule's limit (bound and limit the same way: "< 10" within "at most 20"); Fail when
    NONE is (opposite ways: "> 20" against "at most 20"); else "cannot". Code's one comparison (`compare`) decides each, at the
    bound, with the operator that makes the boundary exact."""
    pop, rop = paper["op"], rule["op"]
    if rop not in _UPPER + _LOWER:
        return _cannot(
            f"the paper states a bound ({pop}) and the rule an exact value; code does not compare them"
        )
    up = pop in _UPPER
    if up == (
        rop in _UPPER
    ):  # pass only when the paper's whole range is inside the rule's
        strict = pop in ("<=", ">=") and rop in ("<", ">")
        op, proves = (
            (("<" if up else ">") if strict else ("<=" if up else ">=")),
            "pass",
        )
    else:  # fail only when the paper's range and the rule's do not meet at all
        closed = pop in ("<=", ">=") and rop in ("<=", ">=")
        op, proves = (
            (("<" if up else ">") if closed else ("<=" if up else ">=")),
            "fail",
        )
    got = compare(paper["value"], paper["unit"], op, rule["value"], rule["unit"])
    if got["result"] == "cannot":
        return got
    stated = f"{pop} {paper['value']} {paper['unit']}".strip()
    limit = f"{rop} {rule['value']} {rule['unit']}".strip()
    if got["result"] != "pass":
        return _cannot(
            f"the paper states only a bound ({stated}): it allows values on both sides of the rule's {limit}"
        )
    said = "within" if proves == "pass" else "outside"
    return {
        **got,
        "result": proves,
        "why": f"the paper states a bound ({stated}): every value it allows is {said} the rule's {limit} "
        f"(at the bound, {got['why']})",
        "paper_op": pop,
    }


def _read_as_gauge(paper_value: str, pu: str, rule_value: str, ru: str) -> str:
    """The app's unit code reads a pressure with no gauge or absolute mark as gauge when the other side is gauge (`claims`); the
    stored reason says so ("150 psi has no gauge or absolute mark and was read as gauge"), never silently. "" otherwise."""
    from app import claims

    try:
        p, r = (
            claims.normalise(str(paper_value), pu),
            claims.normalise(str(rule_value), ru),
        )
    except (TypeError, ValueError, AttributeError):
        return ""
    if p.dimension != "pressure" or r.dimension != "pressure":
        return ""
    if {p.reference, r.reference} != {"gauge", None}:
        return ""
    value, unit = (paper_value, pu) if p.reference is None else (rule_value, ru)
    return f"{value} {unit} has no gauge or absolute mark and was read as gauge"


def _converted(paper_value: str, pu: str, rule_value: str, ru: str) -> str:
    """The limit in the paper value's unit, as code converted it ("22.2 barg is 322 psig"), for two units of one quantity on
    ONE scale (both gauge, both absolute, or neither: a linear factor); "" otherwise (temperatures carry the unit code's own
    note). Said, so a comparison across units is never silent."""
    from app import claims

    try:
        p, r = (
            claims.normalise(str(paper_value), pu),
            claims.normalise(str(rule_value), ru),
        )
        if (
            p.normalized_unit != r.normalized_unit
            or p.reference != r.reference
            or not p.normalized_value
        ):
            return ""
        per_unit = float(p.normalized_value) / float(str(paper_value).replace(",", ""))
        if per_unit <= 0 or "deg" in pu.lower() or "°" in pu:
            return ""
        return f"{rule_value} {ru} is {float(r.normalized_value) / per_unit:.4g} {pu}"
    except (TypeError, ValueError, ZeroDivisionError, AttributeError):
        return ""


#: The comparison words of the app's one comparator vocabulary (`claims`), as the operators `compare` takes.
_OP_OF = {
    "max": "<=",
    "min": ">=",
    "<=": "<=",
    ">=": ">=",
    "<": "<",
    ">": ">",
    "==": "==",
}


#: A limit written AFTER its number: "300 psig or less", "5 mm and above", "40 C max." (the words before a number are read by the
#: app's comparator vocabulary; this reads the few words straight after it, so a plain "<value> <unit> or less" is a limit too). A
#: trailing max / min counts only when it ENDS the value phrase (end of text, punctuation, a closing bracket or a conjunction): a word
#: after it makes it part of a noun phrase ("Class 150 maximum allowable pressure").
_AFTER = re.compile(
    r"^[\s,()]*(?:(?:or|and)\s+(?:(?P<low>less|lower|below|under|smaller|fewer)|(?P<high>more|greater|higher|above|over|larger))"
    r"\b(?!\s+(?:than|often|frequent))|(?P<max>max(?:imum)?)(?=\s*(?:$|[.,;:)\]]|(?:and|or|but)\b))|(?P<min>min(?:imum)?)(?=\s*(?:$|[.,;:)\]]|(?:and|or|but)\b)))",
    re.IGNORECASE,
)


def op_after(quote: str, end: int) -> str | None:
    """The operator the few words right after position `end` of `quote` give ("or less" -> "<=", "or more" -> ">="), else None."""
    m = _AFTER.match(quote[end:])
    if not m:
        return None
    return "<=" if (m.group("low") or m.group("max")) else ">="


def _span(quote: str, raw_value: str, raw_unit: str) -> tuple[int, int] | None:
    """Where the number as written (with its unit) stands in the quote; None when it is not found as written."""
    pat = re.escape(str(raw_value)) + (
        r"\s?" + re.escape(str(raw_unit)) if raw_unit else ""
    )
    m = re.search(r"(?<![\w.,/])" + pat + r"(?![\w])", quote)
    return m.span() if m else None


#: An approximation written right before a figure ("approx. 20", "about 20", "~20", "ca. 20", "+/- 2") or right after it
#: ("20 bar approx.", "20 +/- 2 bar"): the true value is not stated, so code never compares the figure.
#: The approximation signs, by code point: tilde, almost equal, tilde operator, plus-minus.
_APPROX_SIGNS = "~" + chr(0x2248) + chr(0x223C) + chr(0x00B1)
_APPROX_BEFORE = re.compile(
    r"(?:\b(?:approx(?:imately)?|about|around|circa|ca|roughly)\.?|["
    + _APPROX_SIGNS
    + r"]|\+/-|\+-)\s*$",
    re.IGNORECASE,
)
_APPROX_AFTER = re.compile(
    r"^\s*(?:\(?\s*approx(?:imately)?\b|[" + _APPROX_SIGNS + r"]|\+/-|\+-)",
    re.IGNORECASE,
)
#: The inch mark straight after a number (2" is two inches): the straight mark, the double prime, the closing curly quote. A
#: figure in quotation marks ("2") or a fraction (1/2") is not inches.
_INCH_MARKS = ('"', chr(0x2033), chr(0x201D))
_NOT_BEFORE_INCH = ('"', chr(0x201C), chr(0x201D), "/", "-", ".", ",")
#: The word straight after a bare number: a unit word code does not know ("30 HRB") unless it is plain English.
_WORD_AFTER = re.compile(r"^[ \t]?([A-Za-z][A-Za-z0-9]*)")
# fmt: off
_PLAIN_WORDS = frozenset({
    "a", "an", "the", "at", "in", "on", "of", "to", "for", "per", "by", "and", "or", "nor", "is", "are", "was", "be",
    "been", "shall", "must", "should", "will", "may", "with", "from", "as", "each", "than", "when", "where", "if",
    "under", "over", "above", "below", "max", "min", "maximum", "minimum", "not", "no", "see", "note", "notes",
    "approx", "approximately", "x", "times",
})
# fmt: on


def _approx(quote: str, start: int | None, ends: tuple[int, ...]) -> bool:
    """Is the figure at `start` (its number ending, and its unit ending, at `ends`) written as an approximation?"""
    if start is not None and _APPROX_BEFORE.search(quote[:start]):
        return True
    return any(_APPROX_AFTER.match(quote[e:]) for e in ends if e is not None)


def _bare_number(quote: str, n) -> dict:
    """A number with no unit the app's unit code reads: an inch mark straight after it is inches (2" is 2 in); else the word
    straight after it is kept (a unit word code does not know, "30 HRB"), so two figures in different such words are never
    compared as plain numbers."""
    from app import claims

    words = claims.comparator_ending(quote[: n.start]) or ""
    inch = (
        quote[n.end : n.end + 1] in _INCH_MARKS
        and quote[n.start - 1 : n.start] not in _NOT_BEFORE_INCH
    )
    after = _WORD_AFTER.match(quote[n.end :])
    word = after.group(1) if after and not inch else ""
    return {
        "value": quote[n.start : n.end].strip(),
        "unit": "in" if inch else "",
        "op": _OP_OF.get(words) or op_after(quote, n.end + (1 if inch else 0)),
        "approx": _approx(quote, n.start, (n.end,)),
        "word": "" if word.casefold() in _PLAIN_WORDS else word,
    }


def quoted_value(value, quote: str) -> dict | None:
    """The number `value` as the verified `quote` itself states it: {"value", "unit", "op", "approx", "word"} read by code from
    the quote's own words (`claims.extract_measurements` for a number with its unit, else `numparse.find_numbers` for a bare
    number, `_bare_number`; the operator from the words before it, `claims.comparator_ending`, else the few words right after it,
    `op_after`; "approx" when an approximation word or sign stands beside it). None when the quote does not state that number.
    Nothing is taken from the model here: a code stamp rests only on what the quotes say."""
    from app import claims, numparse

    target = numparse.parse_value(str(value if value is not None else ""))
    if target is None or not quote:
        return None
    for m in claims.extract_measurements(quote):
        got = numparse.parse_value(str(m.raw_value))
        if got is not None and abs(got - target) < 1e-9:
            span = _span(quote, m.raw_value, m.raw_unit or "")
            end = span[1] if span else None
            return {
                "value": str(m.raw_value),
                "unit": str(m.raw_unit or ""),
                "op": _OP_OF.get(str(m.comparator or ""))
                or (op_after(quote, end) if end is not None else None),
                "approx": bool(span)
                and _approx(quote, span[0], (span[0] + len(str(m.raw_value)), end)),
                "word": "",
            }
    for n in numparse.find_numbers(quote):
        if n.value is not None and abs(n.value - target) < 1e-9 and n.sign != "-":
            return _bare_number(quote, n)
    return None


def rule_operator(rule_quote: str) -> str | None:
    """The ONE comparison the rule's verified words name, with no number needed ("shall not exceed the allowed pressure" -> "<="),
    read by the app's one comparator vocabulary (`claims.comparator_ending`, at every word end). None when the words name none,
    or name two different ones (ambiguous: never guessed)."""
    from app import claims

    text = str(rule_quote or "")
    found = set()
    for m in re.finditer(r"\S+", text):
        words = claims.comparator_ending(text[: m.end()])
        op = _OP_OF.get(str(words or ""))
        if op:
            found.add(op)
    return found.pop() if len(found) == 1 else None


def paper_relation(check: str, value_quote: str, limit_quote: str) -> str | None:
    """Orient a checklist relationship using the two quoted field names.

    These remain AI-selected paper pairs. A different clause about another
    limit must not reverse the relationship this checklist item asks to check.
    """
    from app import claims

    reverse = {"<=": ">=", ">=": "<=", "<": ">", ">": "<", "==": "==", "!=": "!="}
    first, second = norm(value_quote), norm(limit_quote)
    found = set()
    comparator_re = (
        claims._COMPARATOR_RE
        + r"|(?:no|not)\s+(?:be\s+)?(?:below|lower\s+than|above|higher\s+than)"
    )
    for sentence in re.split(r"[.;\n]", norm(check)):
        for match in re.finditer(comparator_re, sentence, re.IGNORECASE):
            phrase = match.group()
            op = (
                ">="
                if re.search(r"(?:below|lower)", phrase, re.IGNORECASE)
                else "<="
                if re.search(r"(?:above|higher)", phrase, re.IGNORECASE)
                else claims.parse_comparator(phrase)
            )
            if op not in reverse:
                continue
            left = re.sub(
                r"\s+(?:(?:shall|must|should|is|be)\s*)+$",
                "",
                sentence[: match.start()],
            ).strip()
            right = re.sub(r"^(?:the|a|an)\s+", "", sentence[match.end() :].strip())
            left = re.sub(r"^(?:the|a|an)\s+", "", left)
            if len(left) < MIN_QUOTE or len(right) < MIN_QUOTE:
                continue
            if (
                left in first
                and right in second
                and left not in second
                and right not in first
            ):
                found.add(op)
            if (
                left in second
                and right in first
                and left not in first
                and right not in second
            ):
                found.add(reverse[op])
    return found.pop() if len(found) == 1 else None


# ------------------------------------------------------------------ a clause number is shown only if the book prints it

CLAUSE_NOT_FOUND = "clause number not confirmed in the book"
_CLAUSE_WORDS = r"(?:clause|section|sec\.?|paragraph|para\.?|\u00a7|annex|appendix)"
#: A clause word written before the number in the line's clause ("Clause 4.2", "Section 5", "\u00a74.2"): not part of the number.
_LEAD_WORD = re.compile(r"^\s*" + _CLAUSE_WORDS + r"\s*", re.IGNORECASE)
_NUMBER = re.compile(r"^\d+(?:\.\d+)*")


def clause_in_book(clause: str, pages: dict[int, str]) -> bool:
    """Does the book print `clause` as a clause, anywhere in the WHOLE book?
    A clause word before the number is set aside ("Clause 4.2", "Section 5", "\u00a74.2" -> "4.2", "5"); a sub-item is looked for
    by its base ("4.2.1 (a)" -> "4.2.1"). A dotted number must start a line or follow a clause word, and not run on into more
    digits ("4.2" is not "4.21"). A bare single number ("5") must start a line and be followed by a capitalised word (a heading,
    not "5 valves shall"), or follow a clause word. A clause with no number (a heading word) is found when its words stand in the
    book. Empty: nothing to check."""
    c = " ".join(str(clause or "").split())
    if not c:
        return True
    texts = [t or "" for t in pages.values()]
    number = _NUMBER.match(_LEAD_WORD.sub("", c))
    if not number:
        return any(norm(c) in norm(t) for t in texts)
    num, tail = re.escape(number.group(0)), r"(?![0-9]|\.[0-9])"
    after_word = r"\b(?i:" + _CLAUSE_WORDS + r")\s*" + num + tail
    if "." in number.group(0):
        pat = (
            r"(?:^[ \t]*(?:(?i:"
            + _CLAUSE_WORDS
            + r")[ \t]*)?"
            + num
            + tail
            + "|"
            + after_word
            + ")"
        )
    else:
        pat = r"(?:^[ \t]*" + num + tail + r"\.?[ \t]+[A-Z]|" + after_word + ")"
    found = re.compile(pat, re.MULTILINE)
    return any(found.search(t) for t in texts)


def keep_clause_if_found(line: dict, text) -> None:
    """A line's clause is kept only when its book prints it (`clause_in_book`); else the standard stays, the clause is blank and
    the code note says CLAUSE_NOT_FOUND ("not confirmed": never a claim that the book lacks it)."""
    book = line.get("book_document_id")
    if not book or not line.get("clause"):
        return
    if not clause_in_book(str(line["clause"]), text.pages(str(book))):
        line["clause"] = ""
        if (
            line.get("code") not in _whole_notes()
        ):  # a line never judged keeps its one note (it is no finding)
            line["code"] = "; ".join(
                x for x in (line.get("code"), CLAUSE_NOT_FOUND) if x
            )


def _whole_notes() -> tuple[str, ...]:
    """The notes that are a line's whole content (not judged, not on any page, does not apply): never extended. Read from their
    one home each."""
    from . import NOT_JUDGED
    from .engine import NOT_CITED
    from .steps import NOT_ON_ANY_PAGE

    return (NOT_JUDGED, NOT_ON_ANY_PAGE, NOT_CITED)


#: How close a figure the judge converted must come to the quote's own figure after code's conversion (rounding of the judge).
CONVERTED_WITHIN = 0.005


def converted_value(value, unit, quote: str) -> dict | None:
    """The ONE figure the verified `quote` prints that equals `value unit` once the app's unit code converts both (the judge
    converted it: "10.34 barg" for a printed "150 psig"), as `quoted_value` gives a figure: {"value", "unit", "op"}, read from
    the quote's own words, plus "converted" (what code matched). Same quantity and the same gauge or absolute reference only,
    within CONVERTED_WITHIN; none, two such figures or a unit code does not convert: None. Code then compares the PRINTED figure."""
    from app import claims, numparse

    if not unit or not quote:
        return None
    want = claims.normalise(str(value if value is not None else ""), str(unit))
    if want.normalized_value is None:
        return None
    hits = []
    for m in claims.extract_measurements(quote):
        if (
            not m.raw_unit
            or m.raw_unit.strip().casefold() == str(unit).strip().casefold()
        ):
            continue
        got = claims.normalise(str(m.raw_value), m.raw_unit)
        same = (
            got.normalized_unit == want.normalized_unit
            and got.reference == want.reference
        )
        if (
            same
            and got.normalized_value is not None
            and abs(got.normalized_value - want.normalized_value)
            <= (CONVERTED_WITHIN * max(abs(want.normalized_value), 1e-12))
        ):
            hits.append(m)
    if len(hits) != 1:
        return None
    m = hits[0]
    found = quoted_value(numparse.parse_value(str(m.raw_value)), quote) or {
        "value": str(m.raw_value),
        "op": None,
    }
    return {
        **found,
        "unit": str(m.raw_unit),
        "converted": f"{value} {unit} is the quote's {m.raw_value} {m.raw_unit}",
    }


def met_unproven(said, label: str, nums, deferred: bool, code_cmp) -> list[str]:
    """[AI_MET_UNPROVEN] when the judge itself said Met, with numbers, and code could not prove them (no pass or fail on the
    verified quotes, so the line fell back to a Question): an AI verdict of a pass is internal only (owner, 12 Nov 2026: "proven
    by code: Pass" only when code compared), kept on All points, never sent as a concern. Decided by the judge's own label and
    code's result, never by the comment's words. A value left open, or anything else: []."""
    from . import AI_MET_UNPROVEN
    from .budget import is_local
    from .updates import u7b

    if (
        not (u7b() or is_local())
        or said != "Met"
        or label != "Question"
        or deferred
        or not isinstance(nums, dict)
    ):
        return []
    if isinstance(code_cmp, dict) and code_cmp.get("result") in ("pass", "fail"):
        return []
    return [AI_MET_UNPROVEN]


def value_in(value, unit, quote: str) -> dict | None:
    """The figure as the quote prints it (`quoted_value`), else the one printed figure the judge's converted `value unit` matches
    (`converted_value`). 7b switched off (`updates.u7b`): the printed figure only, as main."""
    from .updates import u7b

    found = quoted_value(value, quote)
    return (
        found if found is not None or not u7b() else converted_value(value, unit, quote)
    )
