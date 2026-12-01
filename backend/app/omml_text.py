"""An equation of an Office file (Office Math, `m:oMath`) written as ONE LINE of plain text, by code.

No model: the file stores an equation as a tree (fraction, power, index, root, sum, brackets, matrix) and this walks that tree.
The line keeps every symbol and number the equation holds, in reading order, with the structure made explicit:

    fraction        (numerator)/(denominator)
    power, index    base^(power)   base_(index)   base_(index)^(power)      (a mark written before its symbol stays before it)
    no-bar stack    stack(upper; lower)                                       (one over the other, not a division)
    signs           accent[sign](x)   bar[sign](x)   group[sign](x)           (an arrow, a hat, a bar, a brace: kept by name)
    several rows    each equation on its own, split by "; "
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
    if (
        _val(el, "type", "bar") == "noBar"
    ):  # one over the other with no bar: not a division
        return f"stack({_part(el, 'num')}; {_part(el, 'den')})"
    return f"({_part(el, 'num')})/({_part(el, 'den')})"


def _script(el: ET.Element) -> str:
    base = _wrap(_part(el, "e"))
    sub, sup = _part(el, "sub"), _part(el, "sup")
    marks = (f"_({sub})" if sub else "") + (f"^({sup})" if sup else "")
    return (
        marks + base if el.tag == _M + "sPre" else base + marks
    )  # a mark written BEFORE its symbol stays before it


def _marked(name: str, default: str):
    """A symbol with a sign over, under or round it (an arrow, a hat, a bar, a brace): the sign is kept, by name."""

    def write(el: ET.Element) -> str:
        return f"{name}[{_val(el, 'chr', default)}]({_part(el, 'e')})"

    return write


def _rows(el: ET.Element) -> str:
    """Equations set one under another: each on its own, split by "; " (never run together)."""
    return "; ".join(_walk(e).strip() for e in _kids(el, "e"))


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
    "acc": _marked("accent", "\u0302"),
    "bar": _marked("bar", "\u00af"),
    "groupChr": _marked("group", "\u23df"),
    "eqArr": _rows,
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
    """The equation (`m:oMath`) as one line, whole (never cut: the file's own size limit bounds it); "" when it holds nothing."""
    return " ".join(_walk(equation).split())
