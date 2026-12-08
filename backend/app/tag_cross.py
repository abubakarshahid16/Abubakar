"""THE CROSS-DOCUMENT CHECK BY EQUIPMENT TAG (planner 25 Nov 2026 19:15, item 2; order 14 builder C). Code only: no model, no
network, no write.

THE TAG INDEX (`index`). A paper NAMES a tag when its own tag line says so ("Tag No.: 99-P-901 A/B", read by the app's one tag
reader, `classification._tag_hits`), when one of its field readings carries the tag (`submittal_facts.equipment_tag`), or when
a tag some held paper names that way stands in its page text as a whole token. Each
tag maps to the papers that name it, with the page and the line. Company standards are not read (they name no plant item).

THE VALUES (`values`). What a paper STATES for a tag is its stored field readings (`submittal_facts`, current rows: the
reading's own tag, else the paper's tag when its tag lines name exactly one), and, for a paper whose tag lines name ONE tag or
one group of identical items on one line (`_one_group`), each line of its text that is a label, a number and a unit the app's unit table knows (`text_readings`). A reading counts
only when its line is found by code on its page (a verified quote) and it is not left open (blank, TBA, By Vendor ...).

THE CHECK (`lines`). For the paper under review: each field it states for a tag that another readable held paper states for
the same tag. Numbers are compared by code after the app's unit conversion (`claims.normalise`; gauge against absolute is never
compared), within ROUND_OFF; words by their set of words. A difference is a QUESTION naming both papers and pages; never
Pass or Fail; an agreement is no line. Classification is not access control (rule 5): only papers the review's starter may read
are compared; a paper outside that set is counted ("N more papers you may not open"), never named or quoted. Each line names
the other paper in `named_books`, so a viewer who may not open it sees neither its name nor its value (`aim_review_view`).
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field

from .aim_review_gate import AI_MARK

ITEM_ID = "X1"
TOPIC = "cross-document check by tag"
SOURCE = "the held papers against each other (by tag)"
#: The code note of a cross-document line (`aim_review_view` hides the comment from a viewer who may not open the other paper).
NOTE = "cross_document"
#: Two readings of one quantity agree within this share (printed rounding: "10 barg" and "145 psig").
ROUND_OFF = 0.005
HIDDEN_COMMENT = (
    "Compared with another held paper that names the same tag, which you may not open."
)
_STANDARD_ROLE = "COMPANY_STANDARD"


@dataclass
class Mention:
    doc_id: str
    page: int
    line: str
    labelled: bool  # its own tag line names the tag


@dataclass
class Reading:
    doc_id: str
    tag: str
    field: str
    value: str
    unit: str
    page: int
    quote: str


@dataclass
class Index:
    tags: dict[str, list[Mention]] = field(default_factory=dict)

    def papers(self, tag: str) -> list[str]:
        return list(dict.fromkeys(m.doc_id for m in self.tags.get(tag, [])))

    def shared(self, least: int = 2) -> dict[str, list[str]]:
        """{tag: paper ids} for every tag that `least` or more papers name."""
        return {t: p for t in self.tags if len(p := self.papers(t)) >= least}


def _pages(conn, doc_ids: list[str]) -> dict[str, dict[int, str]]:
    out: dict[str, dict[int, str]] = {}
    marks = ",".join("?" for _ in doc_ids)
    if not doc_ids:
        return out
    for r in conn.execute(
        f"SELECT document_id, page_no, text FROM pages WHERE document_id IN ({marks})",
        doc_ids,
    ):
        out.setdefault(str(r[0]), {})[int(r[1])] = str(r[2] or "")
    return out


def _papers(conn) -> list[str]:
    """Every held paper that may name a plant item: every document except a company standard, the client's register and a file
    on the block list (`chat_db_tools.withheld_ids`): a withheld paper is never compared, so its name and values never enter a
    comment, which goes on to the review's later model steps and to Chat (fresh review of #1926)."""
    from . import chat_db_tools

    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT d.id, d.filename, d.sha256 FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id"
            " WHERE COALESCE(c.document_role, '') != ? ORDER BY d.id",
            (_STANDARD_ROLE,),
        )
    ]
    gone = chat_db_tools.withheld_ids(rows)
    return [str(r["id"]) for r in rows if r["id"] not in gone]


def _line_at(text: str, start: int, end: int) -> str:
    a = text.rfind("\n", 0, start) + 1
    b = text.find("\n", end)
    return " ".join(text[a : b if b >= 0 else len(text)].split())


def index(conn, pages: dict[str, dict[int, str]] | None = None) -> Index:
    """The tag index over the held papers (see the module note). `pages`: {doc id: {page: text}} (read from the database when
    None)."""
    from .classification import _tag_hits

    pages = pages if pages is not None else _pages(conn, _papers(conn))
    idx = Index()
    labelled: dict[str, set[tuple[str, int]]] = {}
    for doc_id, by_page in pages.items():
        for page, text in sorted(by_page.items()):
            for tags, quote in _tag_hits(page, text):
                for tag in tags:
                    if (doc_id, page) not in labelled.setdefault(tag, set()):
                        labelled[tag].add((doc_id, page))
                        idx.tags.setdefault(tag, []).append(
                            Mention(doc_id, page, quote, True)
                        )
    # a field reading's own tag is the paper naming it too (the reading's page and line)
    try:
        rows = conn.execute(
            "SELECT submittal_document_id, equipment_tag, page, source_text FROM submittal_facts"
            " WHERE superseded_at IS NULL AND COALESCE(equipment_tag, '') != ''"
        ).fetchall()
    except (
        sqlite3.OperationalError
    ):  # no readings table (a fresh library): only the tag lines
        rows = []
    for doc_id, tag, page, quote in rows:
        doc_id, tag = str(doc_id), " ".join(str(tag).split())
        if (
            doc_id in pages
            and isinstance(page, int)
            and (doc_id, page) not in labelled.setdefault(tag, set())
        ):
            labelled[tag].add((doc_id, page))
            idx.tags.setdefault(tag, []).append(
                Mention(doc_id, page, " ".join(str(quote or "").split()), True)
            )
    if not labelled:
        return idx
    rx = re.compile(
        r"(?<![A-Za-z0-9-])("
        + "|".join(re.escape(t) for t in sorted(labelled, key=len, reverse=True))
        + r")(?![A-Za-z0-9]|-[A-Za-z0-9])"
    )
    for doc_id, by_page in pages.items():
        for page, text in sorted(by_page.items()):
            for m in rx.finditer(text):
                tag = m.group(1)
                if (doc_id, page) in labelled[tag]:
                    continue
                labelled[tag].add((doc_id, page))
                idx.tags[tag].append(
                    Mention(doc_id, page, _line_at(text, m.start(), m.end()), False)
                )
    return idx


def _own_tags(idx: Index, doc_id: str) -> list[str]:
    return [
        t
        for t, ms in idx.tags.items()
        if any(m.doc_id == doc_id and m.labelled for m in ms)
    ]


def _one_group(idx: Index, pages: dict[int, str]) -> list[str]:
    """The paper's tags when its tag lines name ONE group ("Tag No.: 99-P-901 A/B, 99-P-902 A/B": one sheet for identical items,
    every value applies to each); [] when its tag lines name different groups (a list of items: no value is assigned)."""
    from .classification import _tag_hits

    groups = {
        frozenset(tags)
        for page, text in pages.items()
        for tags, _q in _tag_hits(page, text)
    }
    if len(groups) != 1:
        return []
    return [t for t in next(iter(groups)) if t in idx.tags]


def values(conn, idx: Index, doc_id: str, pages: dict[int, str]) -> list[Reading]:
    """What `doc_id` states for its tags: its current field readings with a verified source line and a stated value."""
    from . import blank_markers
    from .aim_review.verify import quote_in

    own = _own_tags(idx, doc_id)
    out: list[Reading] = []
    try:
        rows = conn.execute(
            "SELECT field_name, field_value, raw_value, raw_unit, unit, page, source_text, equipment_tag, is_blank"
            " FROM submittal_facts WHERE submittal_document_id = ? AND superseded_at IS NULL",
            (doc_id,),
        ).fetchall()
    except (
        sqlite3.OperationalError
    ):  # no readings table (a fresh library): nothing stated
        return out
    for r in rows:
        name, value, raw, raw_unit, unit, page, quote, tag, blank = (
            r[i] for i in range(9)
        )
        tag = str(tag or "").strip() or (own[0] if len(own) == 1 else "")
        value = str(raw if raw not in (None, "") else value or "").strip()
        if not tag or tag not in idx.tags or not name or not value or blank:
            continue
        if blank_markers.classify(value)[0] or blank_markers.value_left_open(value):
            continue  # a value left open (blank, TBA, By Vendor ...) is never compared
        page = int(page) if isinstance(page, int) else None
        if page is None or not quote or not quote_in(str(quote), pages.get(page, "")):
            continue  # a reading whose line code cannot find on its page proves nothing
        out.append(Reading(doc_id, tag, str(name).strip().lower(), value, str(raw_unit or unit or "").strip(), page,
                           " ".join(str(quote).split())))  # fmt: skip
    have = {(r.tag, r.field) for r in out}
    group = _one_group(idx, pages)
    if group:  # a paper about ONE item or one group of identical items: its own lines and printed pairs too
        extra = text_readings(doc_id, "", pages) + pdf_readings(conn, doc_id, pages)
        for tag in group:
            for r in extra:
                if (tag, r.field) not in have:
                    have.add((tag, r.field))
                    out.append(
                        Reading(doc_id, tag, r.field, r.value, r.unit, r.page, r.quote)
                    )
    return _unambiguous(out, extra if group else [])


def _unambiguous(readings: list[Reading], printed: list[Reading]) -> list[Reading]:
    """A label the paper states with two different values (a shell side and a tube side, two operating cases) names no ONE value:
    it is never compared (code cannot tell which of the other paper's values it pairs with)."""
    seen: dict[str, set[tuple[str, str]]] = {}
    for r in [*readings, *printed]:
        seen.setdefault(r.field, set()).add((r.value.casefold(), r.unit.casefold()))
    return [r for r in readings if len(seen.get(r.field, ())) == 1]


_VALUE = re.compile(
    r"^\s*(?P<value>-?\d+(?:[.,]\d+)?)\s*(?P<unit>[^\d\s][^\n]{0,14}?)?\s*$"
)


def _grade(m: re.Match) -> bool:
    """A whole number with ONE capital letter glued to it ("316L", "304H", "410S") is a grade or a designation, never a value with a unit
    (builder H, 26 Nov 2026: "stainless steel 316L" was read as 316 litres). A one-letter unit counts when it stands apart ("10 L") or is
    a small letter ("6m"), and a decimal keeps its unit ("1.5V")."""
    unit = (m.group("unit") or "").strip()
    return (
        m.end("value") == m.start("unit")
        and len(unit) == 1
        and unit.isupper()
        and re.fullmatch(r"-?\d+", m.group("value")) is not None
    )


def _on_page(words: str, text: str) -> bool:
    """`words` stand on the page (case, spaces and typography folded): the quote check for a printed pair, whose two halves
    are two cells of the page, not one line."""
    from .aim_review.verify import norm

    w = re.sub(r"\s", "", norm(words))
    return len(w) >= 2 and w in re.sub(r"\s", "", norm(text))


def _label_line(label: str, text: str) -> str:
    """The page's own line that prints the label (the quote a person can find on the page; the value is a cell beside it)."""
    from .aim_review.verify import norm

    want = re.sub(r"\s", "", norm(label))
    for line in text.splitlines():
        if want and want in re.sub(r"\s", "", norm(line)):
            return " ".join(line.split())
    return ""


def pdf_readings(conn, doc_id: str, pages: dict[int, str]) -> list[Reading]:
    """The label-value pairs the app's datasheet reader prints from the paper's stored PDF (`datasheets._pairs_from_pdf_page`,
    by layout, under pdf_guard; no model). A pair counts when both its label and its value stand on the page's stored text and
    the value is a number with a unit the app's unit table knows. Nothing for a paper with no stored PDF."""
    from . import blank_markers, claims, stored_paths
    from .datasheets import _pairs_from_pdf_page

    row = conn.execute(
        "SELECT stored_path FROM documents WHERE id = ?", (doc_id,)
    ).fetchone()
    path = stored_paths.local(str(row[0])) if row and row[0] else None
    if not path or not str(path).lower().endswith(".pdf"):
        return []
    out = []
    for page in sorted(pages):
        for label, value in _pairs_from_pdf_page(str(path), page):
            label = " ".join(str(label or "").lower().strip(" :=-").split())
            value = " ".join(str(value or "").split())
            if len(label) < 3 or not re.search(r"[a-z]{3}", label) or not value:
                continue
            if blank_markers.classify(value)[0] or blank_markers.value_left_open(value):
                continue
            if not (_on_page(label, pages[page]) and _on_page(value, pages[page])):
                continue
            m = _VALUE.match(value)
            # a printed pair is paired by LAYOUT, which a shifted cell can pair wrongly: only a number with a unit the app's
            # unit table knows counts ("2 coats", "Group IIB", a label read as a value: never one); words come from readings
            if (
                not m
                or not m.group("unit")
                or not claims.is_unit(m.group("unit").strip())
                or _grade(m)
            ):
                continue
            out.append(Reading(doc_id, "", label, m.group("value").replace(",", "."), m.group("unit").strip(), page,
                               _label_line(label, pages[page])))  # fmt: skip
    return out


#: One line of a paper's text that states a value: its label, then a number and a unit the app's unit table knows ("Design
#: pressure 10 barg", "DESIGN TEMPERATURE: 120 °C"). The paper's own words; the unit decides, never a word list of labels.
_LINE_VALUE = re.compile(
    r"^[ \t]*(?P<label>[A-Za-z][A-Za-z .()/&-]{2,60}?)[ \t]*[:=]?[ \t]+(?P<value>-?\d+(?:[.,]\d+)?)[ \t]*"
    r"(?P<unit>[A-Za-z°%µ][A-Za-z0-9°%µ/.²³]{0,10}(?:[ \t][a-z]{1,2})?)[ \t]*$",
    re.M,
)


def text_readings(doc_id: str, tag: str, pages: dict[int, str]) -> list[Reading]:
    """What a paper's own text states for the ONE tag its tag lines name: each line that is a label, a number and a known unit
    (`_LINE_VALUE`, `claims.is_unit`). The line itself is the quote, on its page."""
    from . import claims

    out = []
    for page, text in sorted(pages.items()):
        for m in _LINE_VALUE.finditer(text):
            unit = m.group("unit").strip()
            if not claims.is_unit(unit) or _grade(m):
                continue
            label = " ".join(m.group("label").lower().strip(" :=-").split())
            if len(label) < 3 or not re.search(r"[a-z]{3}", label):
                continue
            out.append(
                Reading(
                    doc_id,
                    tag,
                    label,
                    m.group("value").replace(",", "."),
                    unit,
                    page,
                    " ".join(m.group(0).split()),
                )
            )
    return out


def _words(value: str) -> frozenset[str]:
    return frozenset(w.casefold() for w in re.findall(r"[A-Za-z0-9.]+", value))


def compare(a: Reading, b: Reading) -> str:
    """'agree' | 'differ' | 'cannot', by code: numbers after the app's unit conversion (within ROUND_OFF), words by their set."""
    from . import claims, numparse

    va, vb = numparse.parse_value(a.value), numparse.parse_value(b.value)
    if va is not None and vb is not None:
        if bool(a.unit) != bool(b.unit):
            return "cannot"
        if not a.unit:
            ma, mb = va, vb
        else:
            na, nb = (
                claims.normalise(a.value, a.unit),
                claims.normalise(b.value, b.unit),
            )
            if (
                na.normalized_value is None
                or nb.normalized_value is None
                or na.normalized_unit != nb.normalized_unit
                or (na.reference or "") != (nb.reference or "")
            ):
                return "cannot"
            ma, mb = na.normalized_value, nb.normalized_value
        return (
            "agree"
            if abs(ma - mb) <= ROUND_OFF * max(abs(ma), abs(mb), 1e-12)
            else "differ"
        )
    if (va is None) != (vb is None):
        return "cannot"
    return "agree" if _words(a.value) == _words(b.value) else "differ"


def _title(conn, doc_id: str) -> str:
    row = conn.execute(
        "SELECT COALESCE(NULLIF(c.document_number, ''), NULLIF(c.title, ''), d.filename) FROM documents d"
        " LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?",
        (doc_id,),
    ).fetchone()
    return str(row[0] or doc_id) if row else doc_id


def check(conn, paper_id: str, readable: frozenset[str]) -> dict:
    """{"differ": [(mine, other)], "agree": [(mine, other)], "hidden": {tag: count of papers outside `readable`}} for the paper."""
    pages = _pages(conn, _papers(conn))
    idx = index(conn, pages)
    mine = values(conn, idx, paper_id, pages.get(paper_id, {}))
    out: dict = {"differ": [], "agree": [], "hidden": {}}
    done: set[tuple[str, str]] = (
        set()
    )  # (other paper, field): one comparison, however many tags the two papers share
    cache: dict[str, list[Reading]] = {}
    for tag in dict.fromkeys(r.tag for r in mine):
        others = [d for d in idx.papers(tag) if d != paper_id]
        out["hidden"][tag] = sum(1 for d in others if d not in readable)
        for other in (d for d in others if d in readable):
            if other not in cache:
                cache[other] = values(conn, idx, other, pages.get(other, {}))
            theirs = {r.field: r for r in cache[other] if r.tag == tag}
            for r in mine:
                if r.tag == tag and r.field in theirs and (other, r.field) not in done:
                    done.add((other, r.field))
                    verdict = compare(r, theirs[r.field])
                    if verdict in ("agree", "differ"):
                        out[verdict].append((r, theirs[r.field]))
    return out


def lines(conn, paper_id: str, readable: frozenset[str], start: int = 0) -> list[dict]:
    """The check's Question lines for the paper, as stored line rows (`engine.to_line` columns), numbered from `start` + 1."""
    found = check(conn, paper_id, frozenset(readable))
    out = []
    for n, (a, b) in enumerate(found["differ"], 1):
        name = _title(conn, b.doc_id)
        hidden = found["hidden"].get(a.tag) or 0
        more = (
            f" {hidden} more held paper{'s' if hidden != 1 else ''} name this tag that you may not open; not compared."
            if hidden
            else ""
        )
        comment = (
            f"For {a.tag}, this paper states {a.field} {a.value} {a.unit} (page {a.page}), but {name} states "
            f"{b.value} {b.unit} (page {b.page}); please confirm which value is right.{more}"
        )
        out.append(
            {
                "line_no": start + n,
                "item_id": ITEM_ID,
                "finding_no": n,
                "label": "Question",
                "field": a.field,
                "page": a.page,
                "quote": a.quote,
                "quote_unverified": "",
                "comment": " ".join(comment.split()),
                "standard": "",
                "book_document_id": "",
                "clause": "",
                "source": SOURCE,
                "topic": TOPIC,
                "code_note": f"{NOTE}: {a.tag}",
                "numbers_json": None,
                "named_books_json": json.dumps(
                    [{"id": b.doc_id, "name": name}], ensure_ascii=False
                ),
                "code_compare_json": json.dumps(
                    {
                        "read_from": "verified quotes",
                        "result": "differs",
                        "other_page": b.page,
                    },
                    ensure_ascii=False,
                ),
                "deferred": False,
                "ask": "concern",
            }
        )
    return out


# ------------------------------------------------------------------ the paper against the held drawings (P&ID build list item 4)
#
# A datasheet or specification under review, against the held drawings (P&IDs and other drawings) the review's starter may open that
# share its equipment tags. What a drawing holds is read from what is STORED, nothing is read here: the structured P&ID readings
# (`pid_index._collect`, `pid_reading`) and the drawing's text-layer tags (`drawing_tags.tags_of`, labelled "text layer only").
#   * a tag the paper names that no such drawing shows (`MISSING_ON_DRAWING`), and a drawing tag of the same item (the same tag
#     with another train letter) that the paper does not name (`MISSING_ON_PAPER`): the AI mark (a reading can miss a tag);
#   * a line number, line size, size or piping class the paper states for a tag that differs from the drawing's (`DIFFERS`): "code
#     compared" (two stored values; the drawing's value is itself a reading, to be checked).
# Each is a Question naming both pages, never Pass or Fail. A drawing page with neither a structured reading nor text is "not read
# yet" and disclosed: a tag there is never the contractor's omission. A drawing outside the starter's read set is counted, never
# named (rule 5). No model, no network, no write. The way-back switch: PID_TAG_CROSS_ENABLED.

SOURCE_DRAWING = "the paper against the held drawings (by tag)"
TOPIC_DRAWING = "datasheet or specification against the drawings (by tag)"
NOTE_DRAWING = f"{NOTE}: drawing"
LABEL_AI = AI_MARK  # the AI mark; its one home is `aim_review_gate`
LABEL_CODE = "code compared"
TEXT_LAYER_ONLY = "text layer only"
ITEM_ID_DRAWING = "X4"  # its own item: the drawing lines never group with the paper-to-paper lines (X1)
MISSING_ON_DRAWING = "not found on the drawings"
MISSING_ON_PAPER = "not named on the paper"
DIFFERS = "differs"
NOT_OPENED = "drawings not opened"
_PAPER_KINDS = frozenset({"datasheet", "specification"})
_PAPER_CLASSES = frozenset({"DATASHEET", "SPECIFICATION"})
_NOT_A_SHEET_KINDS = frozenset(
    {"drawing", "contract", "standard", "procedure", "letter", "transmittal", "study"}
)
_MOST_PAGES = 12  # page numbers listed in one comment; the rest are counted
MOST_DIFFERENCES = 5  # value differences raised one by one per drawing; the rest are listed, every tag named, in one more line


def drawings_on() -> bool:
    from .config import settings

    return bool(getattr(settings, "pid_tag_cross_enabled", True))


def _datasheet_or_spec(conn, doc_id: str) -> bool:
    """The paper is a datasheet or a specification: by the kind router's stored kind, its recorded class or its role; a paper of no
    kind yet that holds field readings (the datasheet reader's) counts too. A drawing, a contract or a standard never."""
    from .drawing_tags import _DRAWING_CLASSES

    row = conn.execute(
        "SELECT c.document_role, c.doc_class FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id"
        " WHERE d.id = ?", (doc_id,),
    ).fetchone()  # fmt: skip
    if row is None:
        return False
    role, cls = str(row[0] or "").upper(), str(row[1] or "").upper()
    try:
        got = conn.execute(
            "SELECT kind FROM document_kinds WHERE document_id = ?", (doc_id,)
        ).fetchone()
    except sqlite3.Error:  # no kind table (a fresh library): the class and role decide
        got = None
    kind = str(got[0] or "").lower() if got else ""
    if (
        kind in _NOT_A_SHEET_KINDS
        or cls in _DRAWING_CLASSES
        or role in ("CONTRACT_DOCUMENT", _STANDARD_ROLE)
    ):
        return False
    if kind in _PAPER_KINDS or cls in _PAPER_CLASSES or role == "SPECIFICATION":
        return True
    try:
        return conn.execute(
            "SELECT 1 FROM submittal_facts WHERE submittal_document_id = ? AND superseded_at IS NULL LIMIT 1", (doc_id,)
        ).fetchone() is not None  # fmt: skip
    except sqlite3.Error:
        return False


def _drawing_ids(conn, held: list[str], paper_id: str) -> list[str]:
    """The held papers that are drawings: a stored structured P&ID reading of the current file, a text-layer read that found a
    drawing, a drawing class recorded, or the kind router's "drawing". Never the paper itself, a standard or a withheld file."""
    from .drawing_tags import _DRAWING_CLASSES

    classes = sorted(_DRAWING_CLASSES)
    asks = (
        ("SELECT DISTINCT r.document_id FROM pid_drawing_readings r JOIN documents d ON d.id = r.document_id"
         " WHERE r.file_sha256 = d.sha256 AND COALESCE(d.sha256, '') != ''", ()),
        ("SELECT r.document_id FROM drawing_tag_reads r JOIN documents d ON d.id = r.document_id"
         " WHERE r.drawing = 1 AND r.file_sha256 = d.sha256", ()),
        (f"SELECT document_id FROM document_classification WHERE UPPER(COALESCE(doc_class, '')) IN ({','.join('?' * len(classes))})",
         tuple(classes)),
        ("SELECT document_id FROM document_kinds WHERE kind = 'drawing'", ()),
    )  # fmt: skip
    ids: set[str] = set()
    for sql, args in asks:
        try:
            ids |= {str(r[0]) for r in conn.execute(sql, args)}
        except sqlite3.Error:  # a table not made yet (no reading of that kind was ever stored): nothing from it
            continue
    try:  # an older revision (another document records that it replaces it) is never compared: its values are out of date
        old = {str(r[0]) for r in conn.execute(
            "SELECT document_id FROM document_classification WHERE COALESCE(superseded_by, '') != ''")}  # fmt: skip
    except sqlite3.Error:
        old = set()
    return sorted((ids - old) & (set(held) - {paper_id}))


@dataclass
class _Drawing:
    doc_id: str
    tags: dict  # normalised tag -> {"tag", "pages": set, "text_only": bool}
    items: dict  # `pid_index._collect`'s items (list, normalised tag) -> attributes
    structured: set
    read: set
    unread: list
    unknown: (
        bool  # the app cannot tell which P&ID pages still lack a structured reading
    )
    text: str  # the stored page text, normalised as tags are, page by page


def _load_drawing(conn, doc_id: str, page_text: dict[int, str]) -> _Drawing:
    from . import drawing_tags, pid_index

    items, structured = pid_index._collect(conn, doc_id)
    tags: dict[str, dict] = {}
    for (_list, key), it in items.items():
        t = tags.setdefault(key, {"tag": it["tag"], "pages": set(), "text_only": False})
        t["pages"] |= set(it["pages"])
    text_pages: set[int] = set()
    try:
        hits = drawing_tags.tags_of(conn, doc_id)
    except sqlite3.Error:  # the text-layer tables are a help; they may not exist
        hits = []
    for h in hits:
        key, n = drawing_tags.norm(h["tag"]), int(h["page_no"])
        text_pages.add(n)
        t = tags.setdefault(
            key, {"tag": str(h["tag"]), "pages": set(), "text_only": True}
        )
        t["pages"].add(n)
    try:
        owed = pid_index._pid_pages_without_reading(conn, doc_id, set(structured))
    except sqlite3.Error:
        owed = None
    texted = {n for n, t in page_text.items() if t.strip()}
    read = set(structured) | text_pages | texted
    unread = sorted((set(page_text) | set(owed or [])) - read)
    text = "|".join(drawing_tags.norm(t) for _, t in sorted(page_text.items()))
    return _Drawing(
        doc_id, tags, items, set(structured), read, unread, owed is None, text
    )


#: A tag token with a spaced or joined train suffix ("ZQ-P-9001 A/B", "ZQ-P-9001A/B"): read as its members FOR MATCHING against a
#: drawing only (the paper's token is quoted as printed). Its input is one tag token, capped.
_TRAIN = re.compile(
    r"^(?P<base>[A-Za-z0-9][A-Za-z0-9-]{0,40}?\d)[ \t]?(?P<letters>[A-Z](?:[ \t]?/[ \t]?[A-Z]){1,8})$"
)


def _expand(tag: str) -> list[str]:
    t = " ".join(str(tag or "").split())[:80]
    m = _TRAIN.match(t)
    if not m:
        return [t] if t else []
    return [m.group("base") + c for c in re.findall(r"[A-Z]", m.group("letters"))]


def _fam(key: str) -> str:
    """The item a normalised tag belongs to: its last train letter dropped ("ZQP9001A" -> "ZQP9001")."""
    return key[:-1] if len(key) > 2 and key[-1].isalpha() and key[-2].isdigit() else key


#: The paper's field names that a drawing reading can answer (the field name as read, folded; capped).
_CATEGORY = (
    ("line size", re.compile(r"^(?:process |pipe )?line (?:size|nps|diameter)$")),
    (
        "line number",
        re.compile(r"^(?:process |pipe )?line (?:no\.?|number|num\.?|tag)$"),
    ),
    (
        "piping class",
        re.compile(
            r"^(?:piping|pipe|line) (?:class|spec|specification|material class)$"
        ),
    ),
    ("size", re.compile(r"^(?:valve |nominal |body |nominal pipe )?size$|^nps$")),
)


def _category(field_name: str) -> str:
    f = " ".join(str(field_name or "").lower().split())[:60]
    return next((c for c, rx in _CATEGORY if rx.match(f)), "")


_INCH_UNITS = frozenset({"", "in", "in.", "inch", "inches", '"', "”", "″", "nps"})
_SIZE = re.compile(
    r'^(?:NPS ?)?(\d{1,3}(?:\.\d{1,3})?)(?:[ -](\d{1,2})/(\d{1,2}))?(?: ?(?:"|”|″|in\.?|inch(?:es)?))?$',
    re.I,
)
_FRACTION = re.compile(r'^(\d{1,2})/(\d{1,2})(?: ?(?:"|”|″|in\.?|inch(?:es)?))?$', re.I)


def _inches(value: str, unit: str) -> float | None:
    """A nominal size in inches, or None (another unit family such as DN or mm, a figure that is no size, or a bare number over 48
    that may be a DN): never converted between families."""
    u = " ".join(str(unit or "").split()).lower()[:20]
    if u not in _INCH_UNITS:
        return None
    v = " ".join(str(value or "").split())[:30]
    m = _SIZE.match(v)
    if m:
        n = float(m.group(1)) + (
            int(m.group(2)) / int(m.group(3)) if m.group(2) and int(m.group(3)) else 0.0
        )
    else:
        f = _FRACTION.match(v)
        if not f or not int(f.group(2)):
            return None
        n = int(f.group(1)) / int(f.group(2))
    marked = bool(u) or bool(re.search(r'["”″]|in', v, re.I))
    return n if marked or n <= 48 else None


def _drawing_values(dr: _Drawing, key: str, cat: str) -> dict[str, set[int]]:
    """{value as read: pages} the drawing's structured reading holds for the tag and the paper's field category."""
    from . import pid_reading

    out: dict[str, set[int]] = {}
    for name in pid_reading.LISTS:
        attrs = (dr.items.get((name, key)) or {}).get("attrs", {})
        if cat in ("size", "line number"):
            for v in (attrs.get("size" if cat == "size" else "line") or {}).values():
                out.setdefault(v["as_read"], set()).update(v["pages"])
        elif cat in ("line size", "piping class"):
            for v in (attrs.get("line") or {}).values():
                if cat == "line size":
                    size = pid_reading.line_size(v["as_read"])
                    if size:
                        out.setdefault(size, set()).update(v["pages"])
                    continue
                line = dr.items.get(("lines", pid_reading.norm(v["as_read"]))) or {}
                for s in (line.get("attrs", {}).get("spec") or {}).values():
                    out.setdefault(s["as_read"], set()).update(s["pages"])
    return out


def _agrees(cat: str, value: str, unit: str, theirs: str) -> bool | None:
    """True / False by code, None when the two cannot be compared."""
    from .drawing_tags import norm

    if cat in ("size", "line size"):
        a, b = _inches(value, unit), _inches(theirs, "")
        return (
            None
            if a is None or b is None
            else abs(a - b) <= ROUND_OFF * max(a, b, 1e-12)
        )
    a, b = norm(value), norm(theirs)
    if not (a and b and re.search(r"\d", a + b)):
        return None
    if cat == "line number":
        return (
            None
            if not (re.search(r"\d", a) and re.search(r"\d", b))
            else (a in b or b in a)
        )
    return a == b


def _page_words(pages) -> str:
    ns = sorted(set(pages))
    if not ns:
        return "no page"
    if len(ns) == 1:
        return f"page {ns[0]}"
    shown = ", ".join(str(n) for n in ns[:_MOST_PAGES])
    return f"pages {shown}" + (
        f" and {len(ns) - _MOST_PAGES} more" if len(ns) > _MOST_PAGES else ""
    )


def _listed(words: list[str]) -> str:
    """Every item named, none cut: "a", "a and b", "a, b and c"."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _more_drawings(hidden: int) -> str:
    if not hidden:
        return ""
    one = hidden == 1
    return (f" {hidden} more drawing{'' if one else 's'} with these tags {'is' if one else 'are'} closed to you, so "
            f"{'it was' if one else 'they were'} not checked.")  # fmt: skip


def _unread_words(dr: _Drawing, name: str) -> str:
    if dr.unknown and not dr.unread:
        return f" The app cannot tell which pages of {name} are still unread."
    if not dr.unread:
        return ""
    verb = "is" if len(dr.unread) == 1 else "are"
    return f" On {name}, {_page_words(dr.unread)} {verb} not read yet. A tag there is not seen, and that is not the contractor's omission."


def _text_only_pages(dr: _Drawing) -> list[int]:
    return sorted(dr.read - dr.structured)


def _typed_words(dr: _Drawing, name: str) -> str:
    ns = _text_only_pages(dr)
    if not ns:
        return ""
    return f" On {name}, {_page_words(ns)} {'was' if len(ns) == 1 else 'were'} read from typed text only; a tag drawn as a picture is not seen there."


def _drawing_line(n: int, start: int, *, field: str, page: int, quote: str, comment: str, tag: str, books: list[dict],
                  compare: dict) -> dict:  # fmt: skip
    return {
        "line_no": start + n,
        "item_id": ITEM_ID_DRAWING,
        "finding_no": n,
        "label": "Question",
        "field": field,
        "page": page,
        "quote": quote,
        "quote_unverified": "",
        "comment": " ".join(comment.split()),
        "standard": "",
        "book_document_id": "",
        "clause": "",
        "source": SOURCE_DRAWING,
        "topic": TOPIC_DRAWING,
        "code_note": f"{NOTE_DRAWING} {tag}",
        "numbers_json": None,
        "named_books_json": json.dumps(books, ensure_ascii=False),
        "code_compare_json": json.dumps(compare, ensure_ascii=False),
        "deferred": False,
        "ask": "concern",
    }


def drawing_lines(
    conn,
    paper_id: str,
    readable: frozenset[str],
    start: int = 0,
    calls: list | None = None,
) -> list[dict]:
    """The Question lines of a datasheet or specification against the held drawings that share its tags (see the note above),
    as stored line rows (`engine.to_line` columns), numbered from `start` + 1. [] with the switch off or for any other paper.
    A fault of this check adds no line, never takes away the check by tag's lines and never stops the review: the run's `calls`
    record it (D2)."""
    if not drawings_on():
        return []
    try:
        return _drawing_lines(conn, paper_id, frozenset(readable), start)
    except Exception as exc:  # noqa: BLE001 - an addition: the review stands without it, and its run says so
        from .aim_review import faults

        with faults.recording(calls if calls is not None else []):
            faults.record(
                "aim_cross_document",
                "the check of the paper against the held drawings",
                exc,
            )
        return []


def _drawing_lines(
    conn, paper_id: str, readable: frozenset[str], start: int
) -> list[dict]:
    from . import drawing_tags

    if not _datasheet_or_spec(conn, paper_id):
        return []
    pages_p = _pages(conn, [paper_id]).get(paper_id, {})
    idx = index(conn, {paper_id: pages_p})
    mine: dict[
        str, tuple[str, str, int, str]
    ] = {}  # normalised member -> (member, token as printed, page, quote)
    for token in _own_tags(idx, paper_id):
        m = next(x for x in idx.tags[token] if x.doc_id == paper_id and x.labelled)
        for one in _expand(token):
            mine.setdefault(drawing_tags.norm(one), (one, token, m.page, m.line))
    mine.pop("", None)
    if not mine:
        return []
    fams = {_fam(k) for k in mine}
    shown: list[_Drawing] = []
    hidden = 0
    for d in _drawing_ids(conn, _papers(conn), paper_id):
        dr = _load_drawing(conn, d, _pages(conn, [d]).get(d, {}))
        if not fams & {_fam(k) for k in dr.tags}:
            continue
        if d in readable:
            shown.append(dr)
        else:
            hidden += 1  # counted, never named (rule 5)
    if not shown:
        if not hidden:
            return []
        first = next(iter(mine.values()))
        tokens = _listed(list(dict.fromkeys(v[1] for v in mine.values())))
        one = hidden == 1
        comment = (f"{hidden} held drawing{'' if one else 's'} show{'s' if one else ''} {tokens}, but {'it is' if one else 'they are'} "
                   f"closed to you, so {'it was' if one else 'they were'} not checked. Ask someone who can open "
                   f"{'it' if one else 'them'} to check this document against {'it' if one else 'them'}.")  # fmt: skip
        return [_drawing_line(1, start, field="equipment tag", page=first[2], quote=first[3], comment=comment, tag=first[1],
                              books=[], compare={"read_from": "drawing readings", "result": NOT_OPENED, "basis": LABEL_AI,
                                                 "drawings_not_opened": hidden})]  # fmt: skip
    names = {dr.doc_id: _title(conn, dr.doc_id) for dr in shown}
    paper_text = "|".join(drawing_tags.norm(t) for _, t in sorted(pages_p.items()))
    paper_unread = sorted(n for n, t in pages_p.items() if not t.strip())
    more = _more_drawings(hidden)
    out: list[dict] = []

    def add(**kw) -> None:
        out.append(_drawing_line(len(out) + 1, start, **kw))

    # 1. the tags the paper names that no drawing it shares tags with shows: ONE Question, every tag named
    gone = [
        (key, v) for key, v in mine.items()
        if not any(key in dr.tags or key in dr.text or (key == _fam(key) and any(_fam(k) == key for k in dr.tags))
                   for dr in shown)
    ]  # fmt: skip
    if gone:
        listed = _listed(
            [f"{member} (page {page})" for _k, (member, _t, page, _q) in gone]
        )
        where = "; ".join(
            f"{names[dr.doc_id]} ({_page_words(dr.read)} read)" for dr in shown
        )
        unread = "".join(_unread_words(dr, names[dr.doc_id]) for dr in shown)
        typed = "".join(_typed_words(dr, names[dr.doc_id]) for dr in shown)
        it = "it" if len(gone) == 1 else "them"
        comment = (f"This document names {listed}, but the drawings with its other tags do not show {it}: {where}.{unread}{typed}"
                   f"{more} Please show where the drawings show {it}, or correct the tags. ({LABEL_AI}: a drawing reading can miss "
                   "a tag.)")  # fmt: skip
        first = gone[0][1]
        add(field="equipment tag", page=first[2], quote=first[3], comment=comment, tag=first[0],
            books=[{"id": dr.doc_id, "name": names[dr.doc_id]} for dr in shown],
            compare={"read_from": "drawing readings", "result": MISSING_ON_DRAWING, "basis": LABEL_AI,
                     "tags": [v[0] for _k, v in gone],
                     "drawing_pages": sorted(set().union(*(dr.read for dr in shown))),
                     "unread_drawing_pages": {dr.doc_id: dr.unread for dr in shown if dr.unread},
                     "text_layer_only": any(_text_only_pages(dr) for dr in shown)})  # fmt: skip

    # 2. a drawing tag of an item the paper names as a GROUP of trains (two or more members) that the paper leaves out: ONE
    #    Question per drawing. A paper naming one train only is a per-train sheet (normal): its siblings raise nothing.
    groups = {f for f in fams if sum(1 for k in mine if _fam(k) == f) >= 2}
    for dr in shown:
        name = names[dr.doc_id]
        extra = [k for k in sorted(dr.tags)
                 if _fam(k) in groups and k not in mine and _fam(k) not in mine and k not in paper_text]  # fmt: skip
        if not extra:
            continue
        sib = next(v for k, v in mine.items() if _fam(k) == _fam(extra[0]))
        listed = _listed(
            [f"{dr.tags[k]['tag']} ({_page_words(dr.tags[k]['pages'])})" for k in extra]
        )
        typed = [str(dr.tags[k]["tag"]) for k in extra if dr.tags[k]["text_only"]]
        typed_words = (f" {_listed(typed)} {'was' if len(typed) == 1 else 'were'} read from the drawing's typed text only."
                       if typed else "")  # fmt: skip
        gap = (f" On this document, {_page_words(paper_unread)} {'has' if len(paper_unread) == 1 else 'have'} no text, so the tag "
               "may stand there." if paper_unread else "")  # fmt: skip
        one = len(extra) == 1
        comment = (f"{name} also shows {listed} in the same group as {sib[1]}, which this document names on page {sib[2]}. "
                   f"This document does not name {'it' if one else 'them'}. Please confirm whether it covers "
                   f"{'it' if one else 'them'} too.{typed_words}{gap}{more} ({LABEL_AI}: a drawing reading can misread a tag.)")  # fmt: skip
        pages = sorted(set().union(*(dr.tags[k]["pages"] for k in extra)))
        add(field="equipment tag", page=sib[2], quote=sib[3], comment=comment, tag=str(dr.tags[extra[0]]["tag"]),
            books=[{"id": dr.doc_id, "name": name}],
            compare={"read_from": "drawing readings", "result": MISSING_ON_PAPER, "basis": LABEL_AI,
                     "tags": [str(dr.tags[k]["tag"]) for k in extra], "drawing_pages": pages, "other_page": pages[0],
                     "text_layer_only": bool(typed)})  # fmt: skip

    # 3. a line number, line size, size or piping class that differs, compared by code: at most MOST_DIFFERENCES lines per drawing,
    #    then ONE line that lists every other difference (nothing cut)
    readings = values(conn, idx, paper_id, pages_p)
    for dr in shown:
        name = names[dr.doc_id]
        done: set[tuple[str, str]] = set()
        found: list[tuple] = []
        for r in readings:
            cat = _category(r.field)
            if not cat:
                continue
            for key in dict.fromkeys(drawing_tags.norm(x) for x in _expand(r.tag)):
                if key not in mine or (key, cat) in done:
                    continue
                theirs = _drawing_values(dr, key, cat)
                said = {v: _agrees(cat, r.value, r.unit, v) for v in theirs}
                if not theirs or None in said.values() or any(said.values()):
                    continue  # not stated, not comparable, or one of the drawing's values agrees: nothing is raised
                done.add((key, cat))
                found.append(
                    (key, cat, r, theirs, sorted(set().union(*theirs.values())))
                )
        for key, cat, r, theirs, pages in found[:MOST_DIFFERENCES]:
            comment = (f"For {mine[key][0]}, this document gives {cat} {r.value} {r.unit} (page {r.page}), but {name} shows "
                       f"{' / '.join(sorted(theirs))} ({_page_words(pages)}). Please confirm which is right.{more} ({LABEL_CODE}; "
                       "the drawing value comes from a reading of the drawing and should be checked.)")  # fmt: skip
            add(field=cat, page=r.page, quote=r.quote, comment=comment, tag=mine[key][0],
                books=[{"id": dr.doc_id, "name": name}],
                compare={"read_from": "verified quote and drawing readings", "result": DIFFERS, "basis": LABEL_CODE,
                         "drawing_pages": pages, "other_page": pages[0] if pages else None})  # fmt: skip
        rest = found[MOST_DIFFERENCES:]
        if rest:
            listed = _listed([f"{mine[k][0]} {cat}: {r.value} {r.unit} (page {r.page}) against {' / '.join(sorted(t))} "
                              f"({_page_words(p)})" for k, cat, r, t, p in rest])  # fmt: skip
            comment = (f"{len(rest)} more value{'' if len(rest) == 1 else 's'} in this document differ from {name}: {listed}. "
                       f"Please confirm which are right.{more} ({LABEL_CODE}; the drawing values come from a reading of the "
                       "drawing and should be checked.)")  # fmt: skip
            k0, cat0, r0, _t0, p0 = rest[0]
            add(field=cat0, page=r0.page, quote=r0.quote, comment=comment, tag=mine[k0][0],
                books=[{"id": dr.doc_id, "name": name}],
                compare={"read_from": "verified quote and drawing readings", "result": DIFFERS, "basis": LABEL_CODE,
                         "tags": [mine[k][0] for k, *_x in rest],
                         "drawing_pages": sorted(set().union(*(p for *_x, p in rest))), "other_page": p0[0] if p0 else None})  # fmt: skip
    return out
