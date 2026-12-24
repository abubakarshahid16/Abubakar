"""The names of the missing standards list: which are standards at all, and which two are one standard.

The citation reader (`standard_ids`) takes whatever has the shape of a standard's name, which is right for a review: nothing cited is lost.
A list a manager buys standards from needs more care. On the real papers (24 Dec 2026) five of its 25 most cited names were the line
numbers of a pump form ("ASTM", an empty box, then the next line's number), and one standard stood there under two or three spellings.

`read(name)` answers the name to list, or None and why it is not one. It only ever serves that list: matching a paper's citation to a held
standard, and every review, still use the name exactly as cited.
"""

from __future__ import annotations

import re

NO_NUMBER = "only a family name, no number"
OWN_PAPER = "one of the project's own papers"
NOT_COMPLETE = "a piece of a name or of another number"
PRESSURE_CLASS = "a pressure class of a flange or a pipe"
CLAUSE = "a clause inside a standard"
YEAR = "a year, not a number"

_OWN_PAPER = re.compile(r"^(?:SCHEDULE|ATTACHMENT|APPENDIX|ANNEX|EXHIBIT)\b|\bJOB SPEC|\bPLOT PLAN\b|\b\d{6}[A-Z]-\d{4}\b")
#: ASTM gives every standard a letter (A steel, B other metals, C, D, E, F, G) or it is a special publication; a bare number is not one.
_ASTM = re.compile(r"^(?:ASTM[- ]*)?(?P<letter>[A-G])[- ]?(?P<num>\d{1,5})(?P<suffix>[MN]{0,2})(?![A-Z0-9])")
_ASTM_BOOK = re.compile(r"^ASTM[- ]*(?:STP|MNL|DS)[- ]*\d")
#: Steels named without their family ("A312", "A105N"). Only the A series: "F316" and "C276" are grades of a metal, "E7018" is a welding rod.
_BARE_ASTM = re.compile(r"^A\d{3,4}[MN]{0,2}(?:-\d{2,4}[A-Z]?)?$")
_CLASS = re.compile(r"^(?:(?:ASME|ANSI)[- ]*(?:(?:FF|RF|RTJ|CLASS|CL)[- ]*)?(?:150|300|400|600|900|1500|2500)|API[- ]*(?:3000|5000|10000|15000|20000))$")
_CLAUSE = re.compile(r"^NFPA[- ]*\d+(?:\.\d+){2,}$")
#: NFPA 2001, 2010 and 2112 are standards; the years a paper of this project can carry begin after them. Not ISO: ISO 2016 is one.
_YEAR = re.compile(r"^(?:IEC|NFPA)[- ]*20(?:1[1-9]|2\d)$")
#: The few European standards with a number below 100 that a plant cites (extinguishers, valves, fire alarms, lifts).
_SHORT_EN = {3, 19, 54, 81}
_EN = re.compile(r"^EN(?P<gap>[- ]*)(?P<num>\d+)(?P<rest>.*)$")
#: A family and nothing else ("ASTM", "API Standards"). "TEMA Class R" and "ASME BPE" have no number and are standards.
_FAMILY_ONLY = re.compile(r"^[A-Z]+(?:/[A-Z]+)*(?: (?:STANDARDS?|STDS?|CODES?|SPECIFICATIONS?|SPECS?))?$")
_ASME_NUMBER = re.compile(r"^(?:ASME|ANSI|ASME/ANSI|ANSI/ASME)[- ]*(?P<b>B(?![A-Z]))?[- ]*(?P<num>.*)$")
#: The B standards usually written without their B ("ASME 31.3").
_WITHOUT_B = re.compile(r"^(?:16|18|31|36|46|73)\.\d{1,3}\b")
_B_NUMBER = re.compile(r"^[1-9]\d?(?:[. ]\d{1,3})?(?!\d)")
_BARE_B = re.compile(r"^B(?:16|18|31|36|46|73)\.\d{1,3}\b")

_ELECTRICAL_CODE = re.compile(r"^(?:NEC$|NATIONAL ELECTRIC(?:AL)? CODES?\b)")
#: IEC added 60000 to its old numbers in 1997: IEC 228 is IEC 60228.
_OLD_IEC = re.compile(r"^IEC[- ]?(?P<num>\d{2,3})(?![\d.])")
_IEC_UNDER_EN = re.compile(r"^(?:IEC[- ]+EN|(?:BS[- ]+)?EN(?:[- ]+IEC)?|ISA/IEC|ANSI/ISA/IEC)[- ]*(?P<num>6\d{4})(?!\d)")


def _clean(name: str) -> str:
    return re.sub(r"[‐-―−]", "-", " ".join((name or "").replace("_", " ").split())).upper()


def _one_spelling(name: str) -> str:
    """The name in the spelling its publisher uses, where the paper used another; else as it is."""
    if _ELECTRICAL_CODE.match(name):
        return "NFPA 70"
    if _BARE_ASTM.match(name):
        name = f"ASTM {name}"
    if name.startswith("ASTM") and (m := _ASTM.match(name)):
        return f"ASTM {m['letter']}{int(m['num'])}"  # its year, its metric twin (M) and its heat treatment (N) are one standard
    if _BARE_B.match(name):
        return f"ASME {name}"
    if (m := _ASME_NUMBER.match(name)) and not m["b"] and _WITHOUT_B.match(m["num"]):
        return f"ASME B{m['num']}"
    if m := _IEC_UNDER_EN.match(name):
        return f"IEC {m['num']}{name[m.end():]}"
    if m := _OLD_IEC.match(name):
        return f"IEC {60000 + int(m['num'])}{name[m.end():]}"
    if m := re.match(r"^SAEP[- ]*([A-Z])[- ]*(\d{3})(?!\d)", name):
        return f"SAES-{m[1]}-{m[2]}"  # a SAEP procedure has no letter: the engineering standard was meant
    if m := re.match(r"^IOGP[- ]*(\d{3})(?!\d)", name):
        return f"IOGP S-{m[1]}"
    if m := re.match(r"^NACE[- ]*RP[- ]*(\d{4})(?!\d)", name):
        return f"NACE SP{m[1]}"  # NACE renamed its recommended practices "standard practice"
    if m := re.match(r"^IEEE[- ]*C(\d{2})[-. ](\d{1,3})(?!\d|[-. ]\d)", name):
        return f"IEEE C{m[1]}.{m[2]}"
    if m := re.match(r"^V[A-Z]{3}\d{3,4}M?\b", name):
        return f"PIP {name}"
    return name


def _why_not(name: str) -> str | None:
    if _OWN_PAPER.search(name):
        return OWN_PAPER
    if _FAMILY_ONLY.match(name):
        return NO_NUMBER
    if _CLASS.match(name):
        return PRESSURE_CLASS
    if _CLAUSE.match(name):
        return CLAUSE
    if _YEAR.match(name):
        return YEAR
    if name.startswith("ASTM") and not (_ASTM.match(name) or _ASTM_BOOK.match(name)):
        return NOT_COMPLETE
    if m := _EN.match(name):
        short = int(m["num"]) < 100 and (int(m["num"]) not in _SHORT_EN or (not m["gap"] and not re.match(r"-\d", m["rest"])) or m["rest"].startswith("."))
        if short or m["num"].startswith("0"):
            return NOT_COMPLETE
    if (m := _ASME_NUMBER.match(name)) and (_B_NUMBER.match(m["num"]) is None if m["b"] else re.match(r"^(?:0|\d+\.\d)", m["num"])):
        return NOT_COMPLETE
    if re.match(r"^(?:ISO|IEC|ISO/IEC)(?:[- ]*0| - )", name):
        return NOT_COMPLETE
    if re.match(r"^MR[- ]*[1-9]", name):  # NACE's own begin with 0: MR0175
        return NOT_COMPLETE
    return None


def read(name: str) -> tuple[str | None, str | None]:
    """(the name to list, None), or (None, why it is not a standard's name). A name that needs no change is given back as it was cited."""
    clean = _clean(name)
    one = _one_spelling(clean)
    why = _why_not(one)
    if why:
        return None, why
    return (name if one == clean else one), None
