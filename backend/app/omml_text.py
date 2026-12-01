"""An equation of an Office file (Office Math, `m:oMath`) written as ONE LINE of plain text, by code.

No model: the file stores an equation as a tree (fraction, power, index, root, sum, brackets, matrix) and this walks that tree.
The line keeps every symbol and number the equation holds, in reading order, with the structure made explicit:

    fraction        (numerator)/(denominator)
    power, index    base^(power)   base_(index)   base_(index)^(power)
    root            sqrt(x)   root(n)(x)
    sum, integral   sum_(from)^(to)(body)        (the operator's own sign is kept as the file writes it)
    brackets        the file's own opening and closing signs
    matrix          [row; row] with cells split by ", "

A part of the tree this does not know is never dropped: its text is kept in order. The line is a READING AID for a person and for
an AI reader (a formula's variables, numbers and units); it is not a checked calculation, and code never computes from it.
"""

from __future__ import annotations

from xml.etree import ElementTree as ET

_M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
#: Longest line kept for one equation: a longer one is cut WITH a mark (never silently).
MAX_CHARS = 2000
CUT_MARK = " [equation cut here: longer than 2000 characters]"


def _kids(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el if c.tag == _M + name]


def _part(el: ET.Element, name: str) -> str:
    """The text of the first child `name` ("" when the file gives none)."""
    found = _kids(el, name)
    return _walk(found[0]).strip() if found else ""


def _val(el: ET.Element | None, name: str, default: str) -> str:
    """`m:<name> m:val` under the element's properties, or `default`."""
    if el is None:
        return default
    for props in el:
        if props.tag.endswith("Pr"):
            for c in props:
                if c.tag == _M + name:
                    return c.get(_M + "val", default)
    return default


def _wrap(text: str) -> str:
    """Brackets round a part of more than one symbol, so the line reads one way only."""
    return text if len(text) <= 1 or text.isalnum() else f"({text})"


def _fraction(el: ET.Element) -> str:
    return f"({_part(el, 'num')})/({_part(el, 'den')})"


def _script(el: ET.Element) -> str:
    base = _wrap(_part(el, "e"))
    sub, sup = _part(el, "sub"), _part(el, "sup")
    return base + (f"_({sub})" if sub else "") + (f"^({sup})" if sup else "")


def _root(el: ET.Element) -> str:
    degree, body = _part(el, "deg"), _part(el, "e")
    return f"root({degree})({body})" if degree else f"sqrt({body})"


def _nary(el: ET.Element) -> str:
    sign = _val(
        el, "chr", "∫"
    )  # the file leaves the integral sign out: it is the default
    sub, sup = _part(el, "sub"), _part(el, "sup")
    return (
        sign
        + (f"_({sub})" if sub else "")
        + (f"^({sup})" if sup else "")
        + f"({_part(el, 'e')})"
    )


def _delimited(el: ET.Element) -> str:
    opening, closing = _val(el, "begChr", "("), _val(el, "endChr", ")")
    sep = _val(el, "sepChr", "|")
    return opening + f" {sep} ".join(_walk(e).strip() for e in _kids(el, "e")) + closing


def _matrix(el: ET.Element) -> str:
    rows = [", ".join(_walk(e).strip() for e in _kids(r, "e")) for r in _kids(el, "mr")]
    return "[" + "; ".join(rows) + "]"


def _function(el: ET.Element) -> str:
    return f"{_part(el, 'fName')}({_part(el, 'e')})"


def _limit(el: ET.Element) -> str:
    return f"{_part(el, 'e')}_({_part(el, 'lim')})"


_SHAPES = {
    "f": _fraction,
    "sSup": _script,
    "sSub": _script,
    "sSubSup": _script,
    "sPre": _script,
    "rad": _root,
    "nary": _nary,
    "d": _delimited,
    "m": _matrix,
    "func": _function,
    "limLow": _limit,
    "limUpp": _limit,
}


def _walk(el: ET.Element) -> str:
    out: list[str] = []
    for child in el:
        tag = child.tag
        if not tag.startswith(_M):
            out.append(
                _walk(child)
            )  # a run of ordinary text inside the equation: its words are kept
            continue
        name = tag[len(_M) :]
        if name == "t":
            out.append(child.text or "")
        elif name.endswith("Pr"):
            continue  # how it looks, not what it says
        elif name in _SHAPES:
            out.append(_SHAPES[name](child))
        else:
            out.append(
                _walk(child)
            )  # a shape this does not know: its text in order, never dropped
    return "".join(out)


def line(equation: ET.Element) -> str:
    """The equation (`m:oMath`) as one line; "" when it holds nothing. Cut with a visible mark past `MAX_CHARS`."""
    text = " ".join(_walk(equation).split())
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + CUT_MARK
