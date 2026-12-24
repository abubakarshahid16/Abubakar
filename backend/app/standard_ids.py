"""ONE matcher for standard identifiers (W3, #452; audit A02, A03).

Every place that asks "is the standard a document cites the same standard as
this library document?" asks it here: review scope (`applicability`), the
"cited but not in your library" lists, the chat named-standard lookup
(`understanding`, `answerability`, `chat_comparison`, `chat_tools`) and the
Claude selection gate. Before this module each of them compared identifiers its
own way, and two of the ways were wrong in opposite directions:

- A02/A03: a PREFIX match (`"API650".startswith("API65")`, or a substring test)
  made "API 65" and "API 6500" the same standard as "API 650".
- The live check of 2026-10-08: a datasheet citing "API RP 520 Pt-1" was not
  matched to the API 520 Part I document in the library, because one key kept
  "RP" and the other did not, so neither key was a prefix of the other. The
  review never used API 520.

So an identifier is PARSED into (family, number, part) instead of compared as a
string. HOW: one GENERAL shape - issuing body (ANSI/ISA allowed), optional
series letters, a whole number, an optional part or division, any year
ignored - reads every body it has never seen (IEC 61511-1, EN 13445 Part 3,
ISA 84.00.01, ...). Six families whose layout differs (API, ASME B, ASME BPVC
sections, ISO, NACE, and the SAES/SAMSS company series) have their own SHAPE.
No equivalence is written in code: which names are one standard (NACE MR0175 =
ISO 15156), which body prefixes adopt another's standard (BS EN = EN) and which
words after "API" are not identity all live in the editable file
`reference/standard_identifiers.json`.

- the family absorbs the ways engineers write it: "API RP 520", "API Std 520",
  "API-520" are API 520; "Section VIII Div 1", "Sec VIII Div. 1", "BPVC VIII-1"
  are ASME BPVC VIII division 1; NACE MR0175 and ISO 15156 are one standard
  (from the file); BS EN 13445-3 is EN 13445 Part 3 (from the file);
- the number is compared WHOLE: 65, 650 and 6500 are three standards;
- a part or division must agree when BOTH sides state one (Part I is not
  Part II); when only one side states it, a citation of part of a standard is
  a citation of that standard, which is what the old prefix rule was for.

A string that parses as nothing falls back to an exact comparison of its
punctuation-free key - never a prefix.
"""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

_DASHES = re.compile(r"[‐-―−]")
#: A number ends here: no more digits, and no decimal point followed by a digit
#: ("650.pdf" ends at 650; "16.5" does not end at 16).
_END = r"(?!\d|\.\d)"
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8,
          "IX": 9, "X": 10, "XI": 11, "XII": 12}

#: "Part I", "Pt-1", "Pt 2", ", Part 1" after the number, or a bare "-1" / "-I".
#: One or two digits only, so an edition year ("API 610-2010") is never a part.
_PART = (r"(?:\s*,?\s*(?:PART|PT)\.?\s*-?\s*(?P<part>\d{1,2}|[IVX]{1,4})\b"
         r"|-(?P<dpart>\d{1,2}|[IVX]{1,4})\b)?")


#: THE EDITABLE PART: which names are one standard, which body prefixes adopt
#: another body's standard, and which words after "API" are not identity. Code
#: below holds only shapes; an equivalence lives in this file (#452).
VOCABULARY_PATH = Path(__file__).parent / "reference" / "standard_identifiers.json"


@lru_cache(maxsize=1)
def vocabulary() -> dict:
    """The editable vocabulary, read once. Keys upper-cased; see the file's _comment."""
    data = json.loads(VOCABULARY_PATH.read_text(encoding="utf-8"))
    return {
        "equivalent": [list(group) for group in data.get("equivalent") or []],
        "body_aliases": {k.upper(): v.upper() for k, v in (data.get("body_aliases") or {}).items()},
        "api_document_words": [w.upper() for w in data.get("api_document_words") or []],
        "citation_bodies": [b.upper() for b in data.get("citation_bodies") or []],
        "class_designations": {k.upper(): [x.upper() for x in v]
                               for k, v in (data.get("class_designations") or {}).items()},
    }


# TEST HOOK (#661): called by the tests to start from a clean state; the app does not call it.
def reload_vocabulary() -> None:
    """Forget the cached vocabulary and every parse made with it. A test (or a
    future admin edit) that rewrites the file calls this."""
    for cached in (vocabulary, _specific, _equivalences, parse_all, _citation_patterns):
        cached.cache_clear()


@dataclass(frozen=True)
class StandardId:
    """A parsed standard identifier. `part` is a part or division number, or None."""
    family: str
    number: str
    part: str | None = None
    #: The number read with a short trailing group as its decimal ("ASME-B16-47"
    #: is B16.47, not B16 Part 47). Not part of equality: it is an ALTERNATIVE
    #: reading `same_identifier` also tries, never a second identity.
    alt: str | None = field(default=None, compare=False)

    def readings(self) -> tuple["StandardId", ...]:
        """This identifier, and its alternative reading when it has one."""
        return (self,) if self.alt is None else (self, StandardId(self.family, self.alt))

    @property
    def identity(self) -> tuple[str, str]:
        """(family, number), after the equivalences in the vocabulary file."""
        return _equivalences().get((self.family, self.number), (self.family, self.number))

    def key(self) -> str:
        """One stable comparison key, for de-duplicating and sorting."""
        family, number = self.identity
        return f"{family} {number}" + (f" PART {self.part}" if self.part else "")

    def literal_key(self) -> str:
        """The key WITHOUT the vocabulary's equivalences: two spellings of one
        identifier meet ("API 610", "API-610"), two equivalent standards do not
        ("NACE MR0175" and "ISO 15156" are both cited, so both are listed)."""
        return f"{self.family} {self.number}" + (f" PART {self.part}" if self.part else "")


@lru_cache(maxsize=1)
def _equivalences() -> dict[tuple[str, str], tuple[str, str]]:
    """(family, number) -> the canonical (family, number), from `equivalent`.
    Each name in the file is read by this module's own parser, so the file is
    written the way engineers write identifiers, not in an internal format."""
    out: dict[tuple[str, str], tuple[str, str]] = {}
    for group in vocabulary()["equivalent"]:
        idents = [parse(name) for name in group]
        if not idents or idents[0] is None:
            continue
        canonical = (idents[0].family, idents[0].number)
        for ident in idents[1:]:
            if ident is not None:
                out[(ident.family, ident.number)] = canonical
    return out


def _arabic(token: str | None) -> str | None:
    if not token:
        return None
    token = token.upper()
    if token in _ROMAN:
        return str(_ROMAN[token])
    # a part that is neither a listed Roman numeral nor a number ("Part XX" as a placeholder, "Part A"): no part is read; it
    # never raises (1 Dec 2026: one such citation emptied a paper's whole list of documents before a review)
    return str(int(token)) if token.isdigit() else None


def _part(m: re.Match) -> str | None:
    groups = m.groupdict()
    return _arabic(groups.get("part") or groups.get("dpart"))


def _api(m: re.Match) -> StandardId:
    return StandardId("API", m.group("num"), _part(m))


def _asme_b(m: re.Match) -> StandardId:
    # "B16-47", "B16_47" and "B16 47" are B16.47: the separator between the
    # number groups is spelling, the digits are the identity.
    return StandardId("ASME B", re.sub(r"[-_ ]", ".", m.group("num")))


def _asme_section(m: re.Match) -> StandardId:
    return StandardId("ASME BPVC", _arabic(m.group("sec")), _arabic(m.group("div") or m.group("ddiv")))


def _iso(m: re.Match) -> StandardId:
    return StandardId("ISO", str(int(m.group("num"))), _part(m))


def _nace(m: re.Match) -> StandardId:
    return StandardId("NACE", f"{m.group('series') or m.group('series_bare')}{m.group('num')}")


def _saes(m: re.Match) -> StandardId:
    # SAES-B-14 (a filename with the zero dropped) is SAES-B-014 (the citation).
    return StandardId("SAES", f"{m.group('letter')}-{int(m.group('num')):03d}")


def _samss(m: re.Match) -> StandardId:
    return StandardId("SAMSS", f"{int(m.group('cat')):02d}-{int(m.group('num')):03d}")


def _saip(m: re.Match) -> StandardId:
    # "00-SAIP-74" and "0-SAIP-74" are one (the category's zero is often dropped); the number is not padded to three digits.
    return StandardId("SAIP", f"{int(m.group('cat')):02d}-{int(m.group('num')):02d}")


def _gb(m: re.Match) -> StandardId:
    # GB/T 150 and GB-T-150 are one; a bare GB number stays "GB".
    return StandardId("GB T" if m.group("t") else "GB", str(int(m.group("num"))))


@lru_cache(maxsize=1)
def _specific() -> list[tuple[re.Pattern, object]]:
    """Families whose SHAPE differs from the general one, found ANYWHERE in the
    text: where their section, division or company series sits. Shapes only -
    no equivalence and no word list is written here (API's document words come
    from the vocabulary file). A number is read whole: it must not run on into
    more digits or a decimal point."""
    api_words = "|".join(re.escape(w) for w in vocabulary()["api_document_words"]) or "(?!)"
    return [
        (re.compile(r"\b(?P<cat>\d{1,2})[-\s]*SAMSS[-\s]*(?P<num>\d{1,4})(?!\d)"), _samss),
        # GB/T takes any number; a bare GB needs 4-5 digits, and a number right before it is a size ("64 GB 2400") or a tag, never GB.
        (re.compile(r"(?<![\d.])(?<!\d\s)\bGB(?:[-\s]*/?[-\s]*(?P<t>T)[-\s]*|[-\s]*(?=\d{4,5}(?!\d)))(?P<num>\d{1,5})(?!\d)"), _gb),
        (re.compile(r"\b(?P<cat>\d{1,2})[-\s]*SAIP[-\s]*(?P<num>\d{1,4})(?!\d)"), _saip),
        (re.compile(r"\bSAES[-\s]*(?P<letter>[A-Z])[-\s]*(?P<num>\d{1,4})(?!\d)"), _saes),
        (re.compile(r"\b(?:NACE[-\s]*(?:STANDARD|STD\.?)?[-\s]*(?P<series>MR|TM|SP|RP)|(?P<series_bare>MR))"
                    r"[-\s]?(?P<num>\d{4})(?!\d)"), _nace),
        (re.compile(r"\bISO[-\s]*(?P<num>\d{3,5})" + _END + _PART), _iso),
        (re.compile(r"\b(?:ASME|ANSI)(?:\s*/\s*ANSI)?[-\s]*B[-\s]*(?P<num>\d{1,2}(?:(?:\.\d{1,3}){1,2}|[-_ ]\d{1,3}(?![\d.])))" + _END),
         _asme_b),
        (re.compile(r"\bASME[-\s]*(?:BPVC[-\s]*)?,?\s*(?:SEC(?:TION)?\.?[-\s]*)?"
                    r"(?P<sec>XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I)\b"
                    r"(?:\s*,?\s*DIV(?:ISION)?\.?[-\s]*(?P<div>\d)\b|-(?P<ddiv>\d)\b)?"), _asme_section),
        (re.compile(r"\bAPI[-\s]*(?:(?:" + api_words + r")\.?[-\s]*)?"
                    r"(?P<num>\d{1,4}[A-Z]{0,2})" + _END + _PART), _api),
    ]


#: THE GENERAL SHAPE, for every other body (IEC 61511-1, EN 13445 Part 3,
#: ISA 84.00.01, NFPA 20, IEEE 1584, MSS SP 58, PIP VEFV1100, AGA-ME-003, the
#: invented STD-A-001): issuing body (one word, or two joined by "/" as in
#: ANSI/ISA), optional series letters (BS EN, MSS SP), a whole number (dotted
#: allowed: 84.00.01), optional part or division; a trailing year (":2019",
#: "-2022", " 2021") is not part of the identity and is ignored. Read only at
#: the START of the text, where a citation or a library filename puts the
#: identifier, so a number later in a title is never taken.
#: Letters and digits that go on in turn ("ZN01CS1B01") are ONE code, compared whole: its first digits are no number of their own. "A193B7M"
#: is a number with a grade and stays readable
#: (25 Dec 2026: ZN09SD0S01 and ZN09SA0S01 were both read as "ZN 09S", so a review opened the one for the other).
_NOT_IN_A_CODE = r"(?![A-Z]{1,3}\d+[A-Z]+\d)"
_GENERIC = re.compile(
    r"^\s*(?P<fam>[A-Z]{2,6}(?:/[A-Z]{2,6})?)(?P<series>(?:[-\s]*[A-Z]{1,4}(?=[-\s]*\d))?)[-\s]*"
    r"(?P<num>\d{1,5}(?:\.\d{1,3})*[A-Z]?)" + _END + _NOT_IN_A_CODE + _PART)


def _clean(text: str) -> str:
    # An underscore is a space: library filenames use it between words and
    # between number groups ("asme_b16_47").
    return _DASHES.sub("-", " ".join((text or "").replace("_", " ").split())).upper()


#: Short digit groups right after a general-shape number, joined by a hyphen or
#: a space: "-47" of "ASME-B16-47", "-00-01" of "ISA-84-00-01". Each group at
#: most three digits and complete, so an edition year ("-2011") is never one.
_NUMBER_TAIL = re.compile(r"(?:[-\s]\d{1,3}(?![\d.]))+")


@lru_cache(maxsize=4096)
def parse_all(text: str) -> tuple[StandardId, ...]:
    """Every standard identifier in `text`, in reading order."""
    clean = _clean(text)
    found: list[tuple[int, StandardId]] = []
    taken: list[tuple[int, int]] = []
    for pattern, build in _specific():
        for m in pattern.finditer(clean):
            if any(s < m.end() and m.start() < e for s, e in taken):
                continue  # already read by a more specific family
            found.append((m.start(), build(m)))
            taken.append((m.start(), m.end()))
    if not found:
        m = _GENERIC.match(clean)
        if m:
            family = m.group("fam") + (" " + re.sub(r"[-\s]", "", m.group("series")) if m.group("series").strip("- ") else "")
            # A national adoption is the adopted standard (BS EN 13445 = EN 13445):
            # the vocabulary file's body_aliases, never a list in code.
            family = vocabulary()["body_aliases"].get(family, family)
            number = m.group("num")
            number = str(int(number)) if number.isdigit() else number
            # "ASME-B16-47" is read as B16 Part 47 by the part rule; the same
            # digits may equally be B16.47. Both readings are kept (`alt`).
            tail = _NUMBER_TAIL.match(clean, m.end("num"))
            alt = (number + "." + ".".join(re.findall(r"\d+", tail.group(0)))) if tail else None
            found.append((m.start(), StandardId(family, number, _part(m), alt)))
    return tuple(ident for _, ident in sorted(found, key=lambda pair: pair[0]))


def parse(text: str) -> StandardId | None:
    """The first standard identifier in `text`, or None."""
    every = parse_all(text or "")
    return every[0] if every else None


def flat_key(text: str) -> str:
    """Punctuation and spacing dropped, upper-cased: the exact-match fallback."""
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def key(text: str) -> str:
    """A comparison key for de-duplicating: the parsed key, else the flat key."""
    ident = parse(text)
    return ident.key() if ident else flat_key(text)


def same_identifier(a: StandardId, b: StandardId) -> bool:
    """Same standard; a part or division must agree only when both state one.
    Each side's alternative reading is tried too ("ASME-B16-47" = "ASME B16.47");
    numbers are still whole, so API 65 is never API 650."""
    return any(x.identity == y.identity and (x.part is None or y.part is None or x.part == y.part)
               for x in a.readings() for y in b.readings())


def same_standard(cited: str, other: str) -> bool:
    """Is `cited` the same standard as `other`? THE rule; see the module docstring."""
    a, b = parse(cited), parse(other)
    if a is not None and b is not None:
        return same_identifier(a, b)
    fa, fb = flat_key(cited), flat_key(other)
    return bool(fa) and fa == fb


#: Families `_SPECIFIC` can find anywhere in running text.
SPECIFIC_FAMILIES = frozenset({"API", "ASME B", "ASME BPVC", "ISO", "NACE", "SAES", "SAMSS", "SAIP", "GB", "GB T"})


def _token_pattern(identifier: str) -> re.Pattern | None:
    """`identifier` as a boundary-safe pattern: its letter and digit runs in order,
    any dash or space between them, each number whole ("STD-A-001" finds
    "STD A 1" but never "STD-A-0012" or "XSTD-A-001")."""
    tokens = re.findall(r"[A-Z]+|\d+", _clean(identifier))
    if not tokens or not any(t.isdigit() for t in tokens):
        return None
    parts = [rf"0*{int(t)}(?!\d)" if t.isdigit() else re.escape(t) for t in tokens]
    return re.compile(r"(?<![A-Z0-9])" + r"[-\s]*".join(parts) + r"(?![A-Z0-9])")


def names_standard(text: str, identifier: str) -> bool:
    """Does `text` (a question, a sentence) name the standard `identifier` anywhere?

    Specific families are parsed out of the text and compared; any other
    identifier is looked for as a boundary-safe token pattern. Never a substring:
    that is how "API 65" was found inside "API 650"."""
    want = parse(identifier)
    if want is not None and want.family in SPECIFIC_FAMILIES:
        return any(same_identifier(want, found) for found in parse_all(text or ""))
    pattern = _token_pattern(identifier)
    return pattern is not None and pattern.search(_clean(text)) is not None


# ------------------------------------------------------------ the citation reader
#
# THE SAME GRAMMAR, used to FIND identifiers in running text (a datasheet, a
# requirement) instead of reading one identifier (#623). The matcher above was
# only as good as what the reader handed it: the old reader in `datasheets` was
# a list of families, and an IEC, EN, ISA or ISO-with-a-part citation never
# reached the matcher, so it was neither matched nor listed missing.

#: "Part 1" / "Pt-1" in any case: running text is not upper-cased for the
#: general shape, so the part word must not need to be.
_PART_ANY_CASE = _PART.replace("(?:PART|PT)", "(?i:PART|PT)")

#: In running text a short API, SAES or SAMSS number is far more often a
#: quantity or a truncation than a citation - the reader's long-standing rule,
#: kept: API needs 3-4 digits, or 1-2 digits with a letter suffix (6D, 5L);
#: SAES and SAMSS need a 3-4 digit series number as written ("SAES-B-14" in
#: prose is not read; the forgiving padded read is for FILENAMES only).
_API_IN_TEXT = re.compile(r"\d{3,4}[A-Z]{0,2}|\d{1,2}[A-Z]{1,2}")
#: #664: in a question the reader TYPED ("compare API 65 and API 650") a
#: standard is named on purpose, so 1-2 digits are read too. Only callers that
#: hold a typed question ask for this (`chat_comparison`); document text keeps
#: `_API_IN_TEXT`.
_API_IN_QUESTION = re.compile(r"\d{1,4}[A-Z]{0,2}")
#: #664 review (cloud-2): even in a typed question a short API number is a
#: QUANTITY when a unit follows ("API 65 psi") or the words of API gravity
#: ("oil of API 35 crude", "API 35 gravity"), and never a standard at 0 / 00.
_API_QUANTITY_WORDS = frozenset({"gravity", "crude"})
_NEXT_WORD = re.compile(r"\s*([^\s,;:()]+)")


def _short_api_is_a_quantity(text: str, m: re.Match) -> bool:
    """A 1-2 digit API number read in a typed question that is really a
    quantity: 0 or 00, or followed by a unit (`claims.is_unit`) or a word of
    API gravity. Longer numbers keep the reader's normal rule."""
    num = re.match(r"\d+", m.group("num")).group(0)
    if len(num) > 2:
        return False
    if int(num) == 0:
        return True
    nxt = _NEXT_WORD.match(text, m.end())
    if nxt is None:
        return False
    word = nxt.group(1)
    from .claims import is_unit
    return word.lower() in _API_QUANTITY_WORDS or is_unit(word)
_FOUR_DIGIT_YEAR_AFTER = re.compile(r"-\d{4}(?![\dA-Za-z])")
#: One more level of part after a part: the "-1" of "IEC 60534-2-1".
_SUB_PART = re.compile(r"-\d{1,2}(?![\dA-Za-z])")
#: A company standard number on ONE line: FAMILY [one or two words] STD number ("XY STD 104", "XY-MECH-STD-104"). Read ONLY by
#: `company_citations`, and only for a FAMILY the app's own library holds (review of update 6a, B1: datasheets are written in
#: upper case, where "STD" means a standard size, weight or a maker's own standard; "PIPE SCH STD 40" is a schedule).
_COMPANY_STD = re.compile(
    r"(?P<family>[A-Z][A-Z0-9]{1,11})(?P<mid>(?:[- \t]+[A-Z][A-Z0-9]{0,11}){0,2})"
    r"[- \t]+STD[- \t]+(?P<num>\d{2,8}(?:-\d{1,3})?)(?![\dA-Za-z]|-[A-Za-z0-9])"
)
#: Words AFTER the number that make it a size, a unit or a material ("XY STD 316 SS", "VENDOR STD 2 COATS"): the number is
#: then no standard. ONLY these: a joining word after a true citation ("XY STD 104 and XY STD 105", "XY-MECH-STD-104 of latest
#: revision") leaves it a citation (review of 7a, M1). "IN" is not here: after a number it is as often "in accordance" as inches.
_NOT_A_STANDARD_AFTER = frozenset({
    "SS", "CS", "MM", "INCH", "INCHES", "COAT", "COATS", "POLE", "POLES", "KW", "HP", "RPM", "BAR", "PSI", "PSIG", "LB",
})  # fmt: skip
#: Words BETWEEN the family and "STD" that make "STD" a size, a schedule or a maker's own standard ("PIPE SCH STD 40",
#: "XY MFR STD 104", "MOTOR IS STD 4 POLE"): the joining words count here, and so do the words after a number.
_NOT_A_STANDARD_WORDS = frozenset({
    "SCH", "SCHED", "SCHEDULE", "PIPE", "TUBE", "WT", "WALL", "WEIGHT", "SIZE", "NPS", "DN", "BORE", "CLASS", "RATING",
    "MFR", "MFG", "MAKER", "MAKERS", "MANUFACTURER", "MANUFACTURERS", "VENDOR", "VENDORS", "SUPPLIER", "SUPPLIERS",
    "OEM", "IS", "AS", "ARE", "PER", "TO", "AND", "OR", "OF", "THE", "IN",
}) | _NOT_A_STANDARD_AFTER  # fmt: skip


def company_family(identifier: str | None) -> str | None:
    """The family of a held company standard's identifier: its first word when the identifier is a FAMILY ... STD number
    ("XY-MECH-STD-102" -> "XY"); None for any other identifier."""
    m = _COMPANY_STD.fullmatch(" ".join(_DASHES.sub("-", str(identifier or "")).upper().split()))
    return m.group("family") if m else None


def company_citations(text: str, families: frozenset[str]) -> list[tuple[str, int, int]]:
    """(name, start, end) of each company standard number the text cites whose FAMILY is in `families` (the families of the
    company standards the library holds, `company_family`), in reading order. A bare "STD" next to a size, schedule, material
    or maker word is never one; an unknown family is never one (it stays with the AI-read, quote-verified route)."""
    text = text or ""
    folded = _DASHES.sub("-", text)
    out: list[tuple[str, int, int]] = []
    pos = 0
    for start in re.finditer(r"(?<![A-Za-z0-9-])[A-Z]", folded):  # never inside a dash-joined tag ("21-XY-STD-104-X")
        if start.start() < pos:
            continue
        m = _COMPANY_STD.match(folded, start.start())
        if m is None or m.group("family") not in families:
            continue
        mid = set(re.findall(r"[A-Z0-9]+", m.group("mid")))
        after = re.match(r"[- \t]+([A-Za-z]+)", folded[m.end():])  # the next word on the SAME line
        if mid & _NOT_A_STANDARD_WORDS or (after and after.group(1).upper() in _NOT_A_STANDARD_AFTER):
            continue
        out.append((" ".join(text[m.start():m.end()].split()), m.start(), m.end()))
        pos = m.end()
    return out


@lru_cache(maxsize=1)
def _citation_patterns() -> tuple[re.Pattern, list[re.Pattern]]:
    """The general shape for the vocabulary's `citation_bodies`, and the
    class-letter shapes for its `class_designations`. Bodies, never standards,
    and both from the editable file."""
    v = vocabulary()
    general = _general_shape(tuple(sorted({b.upper() for b in v.get("citation_bodies") or []})))
    classes = [re.compile(re.escape(body.upper()) + r"[-\s]+(?:(?i:CLASS)[-\s]*)?(?:"
                          + "|".join(re.escape(letter) for letter in letters) + r")\b")
               for body, letters in (v.get("class_designations") or {}).items()]
    return general, classes


@lru_cache(maxsize=64)
def _general_shape(bodies: tuple[str, ...]) -> re.Pattern:
    """THE general shape (issuing body, optional series letters, a whole number, an optional part, a year) for these bodies."""
    alt = "|".join(re.escape(b) for b in sorted(bodies, key=len, reverse=True)) or "(?!)"
    return re.compile(
        r"(?P<body>(?:" + alt + r")(?:/(?:" + alt + r"))?)"
        r"(?P<series>(?:[-\s]+[A-Z]{1,4}(?=[-\s]*\d))?)[-\s]*"
        r"(?P<num>\d{2,5}(?:\.\d{1,3})*[A-Z]?)" + _END + _PART_ANY_CASE
        + r"(?P<year>:\d{4}(?!\d))?")


#: The letters an identifier opens with: the candidate issuing family of a HELD book (`held_family`). Four or more: a two- or
#: three-letter prefix with a number is the shape of an equipment or instrument tag ("QXV-12", "FCV-12").
_LEADING_LETTERS = re.compile(r"[A-Z]{4,10}")


def held_family(identifier: str | None) -> str | None:
    """The issuing FAMILY of a held rule book's identifier when the whole identifier reads in the general shape with its own leading
    letters as the body ("ZQEP-1142" -> "ZQEP"), else None: a family the vocabulary or the special shapes already read, three letters
    or fewer, or any other shape. Only the families of books the library HOLDS are read in a paper this way (`find_citations`'s
    `bodies`), the same rule as `company_citations`: a citation of another number of a held family ("ZQEP-316") is then read, and
    listed as not held when no book answers it."""
    ident = " ".join(_DASHES.sub("-", str(identifier or "")).upper().split())
    head = _LEADING_LETTERS.match(ident)
    if head is None or find_citations(ident):  # a family the reader already reads in running text needs nothing more
        return None
    return head.group(0) if _general_shape((head.group(0),)).fullmatch(ident) else None


#: The ids of the held books the CALLER may read (rule 5), set by the plan (`readable_books`); empty by default, so a path that sets
#: nothing reads no held family at all (`aim_review.book_names.held_identifiers`).
_READABLE: ContextVar[frozenset[str]] = ContextVar("held_books_readable", default=frozenset())


@contextmanager
def readable_books(ids):
    """Within this block, the held families are read only from these books (the caller's readable ids)."""
    token = _READABLE.set(frozenset(ids or ()))
    try:
        yield
    finally:
        _READABLE.reset(token)


def readable() -> frozenset[str]:
    """The ids `readable_books` set for this call (empty outside one)."""
    return _READABLE.get()


def cited_with_held(text: str, held_identifiers) -> list[str]:
    """`cited_standards`, with the families of the HELD books (`held_family` of each identifier given) read too."""
    families = frozenset(f for i in held_identifiers if (f := held_family(i)))
    return cited_standards(text, families) if families else cited_standards(text)


#: The letters whose capital form is longer than one letter ("\u00df" becomes "SS"): `_same_length_upper` leaves them as they are.
_GROWING = re.compile("([" + "".join(c for c in map(chr, range(0x10000)) if len(c.upper()) > 1) + "])")


def _same_length_upper(text: str) -> str:
    """`text` upper-cased and dashes folded, character for character, so a match
    position in it is the same position in `text`."""
    folded = _DASHES.sub("-", text)
    upper = folded.upper()
    if len(upper) == len(folded):  # no letter grew ("\u00df" becomes "SS"): the same answer at once, for whole papers
        return upper
    # Every second piece of the split is one growing letter; the text between them is raised in one go, never letter by letter.
    return "".join(piece if i % 2 else piece.upper() for i, piece in enumerate(_GROWING.split(folded)))


def _standalone(text: str, start: int, end: int) -> bool:
    """A citation stands on its own: it is not the middle of a hyphen-joined
    code (a tag "21-PV-1234", a document number "P-1234-0001-SP-9999") and
    nothing alphanumeric is glued to either end. A four-digit edition year after
    a dash ("API 610-2010") is allowed; any other "-X" continuation is not."""
    if start > 0:
        before = text[start - 1]
        if before.isalnum():
            return False
        if before == "-" and start > 1 and text[start - 2].isalnum():
            return False
    if end < len(text):
        after = text[end]
        if after.isalnum():
            return False
        if after == "-" and end + 1 < len(text) and text[end + 1].isalnum() \
                and not _FOUR_DIGIT_YEAR_AFTER.match(text, end):
            return False
    return True


def _strict_enough(build, m: re.Match, typed_question: bool = False) -> bool:
    if build is _api:
        return bool((_API_IN_QUESTION if typed_question else _API_IN_TEXT).fullmatch(m.group("num")))
    if build in (_saes, _samss):
        return len(m.group("num")) >= 3
    return True


def find_citations(text: str, *, typed_question: bool = False,
                   bodies: frozenset[str] = frozenset()) -> list[tuple[str, int, int]]:
    """Every standard identifier cited in running `text`: (spelling as printed,
    start, end), in reading order, never overlapping. The special shapes are
    read in any case; the general shape and class letters only for a body
    written in upper case, so ordinary words never become citations. Plain
    numbers, tags, line numbers and document numbers are not read: a citation
    needs an issuing body, and must stand on its own (`_standalone`).
    `typed_question=True` (#664) is for a question a person typed: a short API
    number ("API 65") is read there; never for document text. `bodies`: more
    issuing families read in the general shape, the families of the books the
    library holds (`held_family`); none by default."""
    text = text or ""
    upper = _same_length_upper(text)
    folded = _DASHES.sub("-", text)
    found: list[tuple[int, int]] = []
    for pattern, build in _specific():
        for m in pattern.finditer(upper):
            if _strict_enough(build, m, typed_question) and not (
                    typed_question and build is _api and _short_api_is_a_quantity(text, m)):
                found.append((m.start(), m.end()))
    general, classes = _citation_patterns()
    held = [_general_shape(tuple(sorted(bodies)))] if bodies else []
    for pattern in [general, *held, *classes]:
        for m in pattern.finditer(folded):
            found.append((m.start(), m.end()))
    out: list[tuple[str, int, int]] = []
    taken_until = -1
    # Reading order; at one start the longer reading wins ("BS EN 13445-3", not "BS").
    for start, end in sorted(found, key=lambda span: (span[0], -span[1])):
        # A sub-part chain belongs to the citation: "IEC 60534-2-1" is part 2-1,
        # not "IEC 60534-2" followed by a stray "-1" (which `_standalone` would
        # then reject as a glued-on code).
        while (sub := _SUB_PART.match(text, end)) is not None:
            end = sub.end()
        if start < taken_until or not _standalone(text, start, end):
            continue
        out.append((" ".join(text[start:end].split()), start, end))
        taken_until = end
    return out


#: "Pt-1&2", "Part 1 and 2", "Part I / II": a citation that names several parts of one standard.
_PART_HEAD = re.compile(r"^(?P<head>.*?(?i:PART|PT)\.?\s*-?\s*)(?:\d{1,2}|[IVX]{1,4})$")
#: A count noun, or a unit, right after the number means it is a QUANTITY ("API 520 Part 1 and 2 valves",
#: "Part 1 and 3 bar"), not a part. A plain noun not listed here is a known residual: the list cannot be complete.
_COUNT_NOUNS = frozenset(
    {
        "unit",
        "units",
        "valve",
        "valves",
        "pump",
        "pumps",
        "set",
        "sets",
        "off",
        "no",
        "nos",
        "pcs",
        "piece",
        "pieces",
        "copy",
        "copies",
        "item",
        "items",
        "device",
        "devices",
        "vessel",
        "vessels",
        "number",
        "numbers",
    }
)
_PART_NEXT = re.compile(
    r"\s*(?:&|(?i:AND)|/)\s*(?:(?i:PART|PT)\.?\s*-?\s*)?(\d{1,2}|[IVX]{1,4})\b"
)


def _is_quantity(text: str, pos: int) -> bool:
    """Is the word right after a number a unit or a count noun, so the number counts or measures something?"""
    word = _NEXT_WORD.match(text, pos)
    if word is None:
        return False
    from .claims import is_unit

    token = word.group(1)
    return token.lower().rstrip(".") in _COUNT_NOUNS or is_unit(token)


def _further_parts(text: str, raw: str, end: int) -> list[str]:
    """The spellings of the parts a citation names AFTER the first ("API RP 520 Pt-1&2" cites Part 2 too), so
    `same_standard` finds either part. A citation that names no part adds none; a number followed by a unit or a
    count noun is a quantity, not a part."""
    head = _PART_HEAD.match(raw)
    out: list[str] = []
    while head is not None and (more := _PART_NEXT.match(text, end)):
        if _is_quantity(text, more.end()):
            break
        out.append(head.group("head") + more.group(1))
        end = more.end()
    return out


def cited_standards(text: str, bodies: frozenset[str] = frozenset()) -> list[str]:
    """The standards cited in `text`, one per identifier, as first printed.
    Two spellings of one identifier are one entry; two EQUIVALENT standards
    (NACE MR0175, ISO 15156) are two, because both were cited. A citation of
    several parts ("Pt-1&2") is one entry per part. `bodies`: the held families
    read too (`find_citations`)."""
    seen: dict[str, str] = {}
    for raw, _, end in find_citations(text, bodies=bodies):
        for spelling in [raw, *_further_parts(text, raw, end)]:
            ident = parse(spelling)
            seen.setdefault(
                ident.literal_key() if ident else flat_key(spelling), spelling
            )
    return list(seen.values())


# ---------------------------------------- #139: the clauses a citation names
#
# A datasheet that cites a code FOR ONE ITEM ("<code>, AB-12 (for spot
# radiography)", "XYZ-100 Section 4", "clause 4.2 of XYZ-100") applies that
# part of the code, not every requirement in it. The grammar is generic: clause
# identifiers printed NEXT TO the standard's identifier, with an optional
# keyword, a list joined by "," / "and", a range ("AB-20 to AB-25", "4.1-4.5"),
# and an optional parenthesised purpose. Nothing here names a standard, a
# datasheet or a layout. A bare number with no keyword ("API 610 (6.12.1.1)",
# "NACE MR 0175 11") is never read as a clause: datasheets print form-item
# numbers and editions there. A list that cannot be read for certain (a range
# whose two ends are not of one numbering) reads as None: the citation is then
# taken to cite the WHOLE standard - never narrowed on a guess.

#: The kind of clause each keyword introduces. "clause", "paragraph", "§" and
#: "article" can only name a clause: SURE. "section", "annex", "appendix" and
#: "cl" can also name a part of the code's structure, a datasheet's own
#: heading ("SECTION 3 MATERIALS") or a rating ("CL 150"): UNSURE - read,
#: but never used alone to rule a requirement out (`CitedClause.sure`).
_CLAUSE_KEYWORD = re.compile(
    r"(?P<appendix>(?:(?:non-?)?mandatory\s+|normative\s+|informative\s+)?"
    r"(?:appendix|appendices|annex(?:es)?))\b\.?"
    r"|(?P<article>articles?)\b\.?"
    r"|(?P<number>paragraphs?|paras?|clauses?|§{1,2})(?:\b\.?|(?<=§))"
    r"|(?P<section>sections?|sec|cl)\b\.?",
    re.IGNORECASE,
)
#: Keyword group -> (kind of id it takes, sure).
_KEYWORD_KIND = {
    "appendix": ("appendix", False),
    "article": ("article", True),
    "number": ("number", True),
    "section": ("number", False),
}
_CLAUSE_ID = {
    "appendix": re.compile(r"(?:[A-Z]{1,3}|\d{1,3})(?![A-Za-z0-9])"),
    "article": re.compile(r"\d{1,3}(?![\d.])"),
    "number": re.compile(r"\d{1,3}(?:\.\d{1,3}){0,5}(?![\d])"),
}
#: A lettered paragraph id that needs no keyword ("AB-12", "AB-19(b)"):
#: letters, a dash, a number; any "(b)(1)" sub-paragraph marks are read and
#: the paragraph itself is what is cited (the wider, safer reading).
_LETTERED_ID = re.compile(
    r"(?P<id>[A-Z]{1,4}-\d{1,4}[A-Z]?)(?:\([a-z0-9]{1,3}\))*(?![A-Za-z0-9-])"
)
#: "(for spot radiography)" - what the clause is cited for; read past, kept as words.
_PURPOSE = re.compile(r"\s*\((?P<purpose>[^()]{1,80})\)")
_LIST_JOIN = re.compile(r"\s*(?:,|;|&|/|\band\b|\bor\b)\s*", re.IGNORECASE)
#: Between the two ends of a range: "to", "through", "thru", a dash.
_RANGE_JOIN = re.compile(
    r"\s*(?:\bto\b|\bthrough\b|\bthru\b|[-\u2013\u2014])\s*", re.IGNORECASE
)
#: The most clauses one range is read as; a longer one is not a citation of
#: "one item" and is not narrowed on.
_RANGE_MAX = 60
_LEAD = re.compile(r"[\s,;:]*")
#: "<clause> of <standard>": the joining word before a citation.
_BEFORE_JOIN = re.compile(r"\s*\b(?:of|in)\s+(?:the\s+)?\Z", re.IGNORECASE)


class CitedClause(tuple):
    """A cited clause, (kind, id) - equal to the plain pair - that knows
    whether the datasheet printed it or it lies INSIDE a printed range
    ("AB-21" of "AB-20 to AB-25"): a numbering may skip an id inside a range,
    so only the printed ends must exist in the standard - and whether its
    keyword can only name a clause (`sure`; see `_CLAUSE_KEYWORD`)."""

    def __new__(cls, kind: str, ident: str, in_range: bool = False, sure: bool = True):
        clause = super().__new__(cls, (kind, ident))
        clause.in_range = in_range
        clause.sure = sure
        return clause


def _clause_item(
    text: str, pos: int, ctx: tuple[str, bool] | None
) -> tuple[list[CitedClause], int, tuple[str, bool] | None]:
    """One clause reference at `pos`: (clauses, end, (kind, sure)). A keyword
    sets the kind and whether it is sure; a list after it ("Articles 2 and
    22") keeps them. `ctx` is carried from the item before, for a bare id in
    a list."""
    keyword = _CLAUSE_KEYWORD.match(text, pos)
    if keyword is not None:
        ctx = next(_KEYWORD_KIND[g] for g in _KEYWORD_KIND if keyword.group(g))
        at = keyword.end()
        while at < len(text) and text[at] in " \t":
            at += 1
        found = _CLAUSE_ID[ctx[0]].match(text, at)
        if found is None:
            return [], pos, None
        return (
            [CitedClause(ctx[0], found.group(0).upper(), sure=ctx[1])],
            found.end(),
            ctx,
        )
    lettered = _LETTERED_ID.match(text, pos)
    if lettered is not None:
        return (
            [CitedClause("lettered", lettered.group("id"))],
            lettered.end(),
            ("lettered", True),
        )
    if ctx and ctx[0] in _CLAUSE_ID:
        found = _CLAUSE_ID[ctx[0]].match(text, pos)
        if found is not None:
            return (
                [CitedClause(ctx[0], found.group(0).upper(), sure=ctx[1])],
                found.end(),
                ctx,
            )
    return [], pos, None


def _range(
    first: tuple[str, str], last: tuple[str, str]
) -> list[tuple[str, str]] | None:
    """Every clause from `first` to `last`, or None when the two ends are not
    of one numbering (another kind, another letter prefix, another parent
    clause, another depth), run backwards, or span more than `_RANGE_MAX`."""
    kind, a = first
    if last[0] != kind:
        return None
    b = last[1]
    if kind == "lettered":
        (pa, na), (pb, nb) = a.split("-", 1), b.split("-", 1)
        if pa != pb or not (na.isdigit() and nb.isdigit()):
            return None
        make, lo, hi = (lambda n: f"{pa}-{n}"), int(na), int(nb)
    elif kind == "number":
        ha, _, ta = a.rpartition(".")
        hb, _, tb = b.rpartition(".")
        if ha != hb:
            return None
        make, lo, hi = (lambda n: f"{ha}.{n}" if ha else str(n)), int(ta), int(tb)
    elif a.isdigit() and b.isdigit():
        make, lo, hi = str, int(a), int(b)
    elif len(a) == len(b) == 1 and a.isalpha() and b.isalpha():
        make, lo, hi = chr, ord(a), ord(b)
    else:
        return None
    if not 0 <= hi - lo < _RANGE_MAX:
        return None
    sure = getattr(first, "sure", True) and getattr(last, "sure", True)
    return [CitedClause(kind, make(n), lo < n < hi, sure) for n in range(lo, hi + 1)]


def _clause_list(text: str, pos: int) -> tuple[list[tuple[str, str]] | None, int]:
    """Clause references from `pos` on, joined by "," / "and", each a clause
    or a range, with an optional purpose in brackets. ([], pos) when none
    starts there; (None, pos) when a range cannot be read for certain."""
    clauses: list[tuple[str, str]] = []
    kind: str | None = None
    end = pos
    at = pos
    while True:
        found, stop, kind = _clause_item(text, at, kind if clauses else None)
        if not found:
            break
        dash = _RANGE_JOIN.match(text, stop)
        last, after, _ = (
            _clause_item(text, dash.end(), kind)
            if dash and dash.end() > stop
            else ([], stop, None)
        )
        if last:
            found = _range(found[0], last[0])
            if found is None:
                return None, pos
            stop = after
        clauses.extend(found)
        purpose = _PURPOSE.match(text, stop)
        end = purpose.end() if purpose else stop
        join = _LIST_JOIN.match(text, end)
        if join is None or join.end() == end:
            break
        at = join.end()
    return clauses, end


def clause_qualifiers(text: str, start: int, stop: int) -> list[tuple[str, str]] | None:
    """The clauses a citation at `text[start:stop]` names, in order: after it
    ("<code>, AB-11 and AB-12 (for spot radiography)", "XYZ-100 Section 4") or
    before it with "of" / "in" ("clause 4.2 of XYZ-100"). [] when the citation
    names the standard alone - then the WHOLE standard is what is cited - and
    None when the clauses cannot be read for certain (treated the same way).
    Each clause is (kind, id): kind is "lettered", "number", "appendix" or
    "article"."""
    lead = _LEAD.match(text, stop)
    after, _ = _clause_list(text, lead.end() if lead else stop)
    if after is None or after:
        return after
    window = text[max(0, start - 160) : start]
    join = _BEFORE_JOIN.search(window)
    if join is None:
        return []
    head = window[: join.start()]
    for at in range(len(head)):
        if at and head[at - 1].isalnum():
            continue
        found, end = _clause_list(head, at)
        if found is None or (found and not head[end:].strip()):
            return found
    return []


def clause_label(clause: tuple[str, str]) -> str:
    """A cited clause as an engineer writes it."""
    kind, ident = clause
    return {
        "appendix": f"Appendix {ident}",
        "article": f"Article {ident}",
        "number": f"clause {ident}",
    }.get(kind, ident)


# ------------------------------------------------------------------ the edition

#: A four-digit year in a filename or a title: the edition it is a copy of.
#: Not part of the number ("B16.47" has no four-digit group), not a longer
#: number ("API 12345"), not glued to letters.
_EDITION_YEAR = re.compile(r"(?<![\dA-Za-z.])((?:19[5-9]|20[0-4])\d)(?![\dA-Za-z])")


def edition_of(text: str) -> str | None:
    """The edition year printed in `text` ("ASME B16.5-2020.pdf" -> "2020"), or
    None when none is printed. The LAST year wins: a title that names an older
    standard it replaces ends with its own year. Never guessed from nothing."""
    years = _EDITION_YEAR.findall((text or "").replace("_", " "))
    return years[-1] if years else None
