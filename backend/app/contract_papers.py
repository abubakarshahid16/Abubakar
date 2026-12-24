"""THE PARTS OF ONE CONTRACT, IN THE CONTRACT'S OWN ORDER (walk as a manager, 25 Dec 2026: 103 files under Contract, many a part held
twice, an older revision first with no mark, six papers all titled with the project's name).

  * `part_of` reads which part a file is: "Schedule C, Attachment III C", from its file name, else its title, else the head of its first page.
  * `index_names` reads the names the contract itself gives its parts, from its own index, when that paper is held and may be opened.
  * `mark` gives each row its part, the part's name as its title, `older_than` (a higher revision of the same part is held) and `also_held`
    (other files of the same part and revision), and the order to list them in.

Which revision governs is a person's decision, never said here: "older" compares two printed revision numbers and nothing more. Pure over the
rows the person may open (CLAUDE.md rule 5); nothing is stored."""

from __future__ import annotations

import re
from typing import NamedTuple

_ROMAN = {tens + one: 10 * t + n for t, tens in enumerate(("", "X", "XX", "XXX"))
          for n, one in enumerate(("", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX")) if tens + one}
_BY_NUMBER = {n: roman for roman, n in _ROMAN.items()}
_NUM = "|".join(sorted(_ROMAN, key=len, reverse=True))
#: "III C" and "IIIC", and one paper that holds two attachments ("I & II").
#: A label's own number: "III", "3", "No. 3", "1.2" or a capital letter.
_NO = r"(?:no\.?\s*)?"
_ID = rf"(?:{_NUM}|\d{{1,2}}(?:\.\d{{1,2}})*|(?-i:[A-Z]))"
_ATT_NO = rf"{_NO}(?P<att>{_ID})(?:(?P<near>(?-i:[A-H]))|\s+(?P<sub>(?-i:[A-H]))|-(?P<dashed>(?-i:[A-H]))(?![\w-])|\s*(?:&|and|\s)\s*(?P<second>{_NUM}))?\b(?!\.\d)"
_SCHEDULE = re.compile(r"\bschedule\s*-?\s*(?P<letter>(?-i:[A-Z]))\b(?![-']\w)", re.IGNORECASE)
_ATTACHMENT = re.compile(rf"\bATT(?:A?CHMENT|\.)?\s*-?\s*{_ATT_NO}", re.IGNORECASE)
_EXHIBIT = re.compile(rf"\bexhibit\s*-?\s*{_NO}(?P<n>{_ID})\b", re.IGNORECASE)
_APPENDIX = re.compile(rf"\b(?P<what>appendix|annexure)\s*-?\s*{_NO}(?P<n>{_ID})\b", re.IGNORECASE)
#: A schedule and its attachment named together, in either order.
_TOGETHER = (
    re.compile(rf"\bschedule\s*-?\s*(?P<letter>(?-i:[A-Z]))[\s,.:-]{{1,5}}ATT(?:A?CHMENT|\.)?\s*-?\s*{_ATT_NO}", re.IGNORECASE),
    re.compile(rf"\bATT(?:A?CHMENT|\.)?\s*-?\s*{_ATT_NO}\s*(?:of|to|-|,)?\s*schedule\s*-?\s*(?P<letter>(?-i:[A-Z]))\b", re.IGNORECASE),
)
#: A label whose number could not be read: which paper it is stays open.
_UNREAD = re.compile(r"\b(?:att(?:a?chments?)?|exhibits?|appendi(?:x|ces)|annex(?:ure)?s?)\b", re.IGNORECASE)
#: A piece of a part, or a change to it: a paper of its own, never the part itself nor another revision of it.
_PIECE = re.compile(rf"\b(?P<what>part|section|enclosure|book|volume|vol\.?|amendment|addendum|annex|supplement)\s*-?\s*(?:no\.?\s*)?(?P<n>\d{{1,3}}(?:\.\d{{1,2}})*|{_NUM}|(?-i:[A-Z]))\b|\b(?P<alone>amendment|addendum)\b", re.IGNORECASE)
_LABELS = (_SCHEDULE, _ATTACHMENT, _EXHIBIT, _APPENDIX, _PIECE)
#: The head of a page: a running title, the contract's number and the part's label.
_HEAD = 300
_CONTRACT_NO = re.compile(r"\b(?:contract|tender)\s+no\.?\s*:?\s*([A-Z0-9]*\d[A-Z0-9-]{3,})", re.IGNORECASE)
#: A contract's number standing in a file name: letters and at least four digits run together ("AB001CD24").
_NUMBER_IN_NAME = re.compile(r"(?<![A-Za-z0-9-])(?=[A-Z0-9]*\d[A-Z]+\d)(?=(?:[A-Z]*\d){4})[A-Z]{2}[A-Z0-9]{5,}(?![A-Za-z0-9-])")
_INDEX = re.compile(r"\bcontract index\b", re.IGNORECASE)
_INDEX_ENTRY = re.compile(
    rf"\bSchedule\s+(?P<letter>[A-Z])\b(?!\s*,)|\bAttachment\s+{_ATT_NO}(?:\s+Exhibit\s+(?P<exh>{_NUM})\b)?|\bAppendix\s+(?P<app>\d{{1,2}})\b|\bAnnexure\s+(?P<ann>\d{{1,2}})\s+to\s+Att\.?\s+(?P<to>{_NUM})\b"
)
WHERE_INDEX = "the contract's own index (shown only, not stored)"
INDEX_PAGES = 5


def _place(n: str) -> str:
    """Where a label stands among its kind: "IV" is 04, "4.2" is 04.2, "B" is 02."""
    head, dot, rest = n.partition(".")
    place = _ROMAN.get(head) or (int(head) if head.isdigit() else ord(head) - 64 if len(head) == 1 else 0)
    return f"{place:02d}{dot}{rest}"


class Part(NamedTuple):
    letter: str
    attachment: str = ""  #: "III C", "I & II"
    exhibit: str = ""
    appendix: str = ""  #: "Appendix 1"
    piece: str = ""  #: "Part 2", "Amendment 1"

    @property
    def words(self) -> str:
        return ", ".join(p for p in (f"Schedule {self.letter}", self.attachment and f"Attachment {self.attachment}", self.exhibit and f"Exhibit {self.exhibit}", self.appendix, self.piece) if p)

    @property
    def order(self) -> str:
        """Sorts as text the way the contract lists its parts."""
        first, _, rest = self.attachment.partition(" ")
        return f"schedule {self.letter.casefold()} {_place(first)}{rest.casefold():5}{_place(self.exhibit)}{self.appendix.casefold():12}{self.piece.casefold()}"


def _clean(text: str) -> str:
    return " ".join(re.sub(r"[\"\u201c\u201d_]", " ", text or "").replace("\u2019", "'").replace("\u2013", "-").split())


def _roman(n: str) -> str:
    """"Attachment 2" and "Attachment II" are one part."""
    return _BY_NUMBER.get(int(n), n) if n.isdigit() else n.upper()


def _attachment(m: re.Match) -> str:
    first = _roman(m["att"])
    if sub := m["near"] or m["sub"] or m["dashed"]:
        return f"{first} {sub.upper()}"
    return f"{first} & {m['second'].upper()}" if m["second"] else first


def _numbered(m: re.Match) -> str:
    """"ANNEXURE I" and "Annexure 1" are one paper."""
    n = m["n"].upper()
    return f"{m['what'].capitalize()} {_ROMAN.get(n, n)}"


def _read(text: str) -> Part | None:
    schedule = _SCHEDULE.search(text)
    if not schedule:
        return None
    attachment, exhibit, appendix = _ATTACHMENT.search(text), _EXHIBIT.search(text), _APPENDIX.search(text)
    piece = _PIECE.search(text)
    if _UNREAD.search(own_words(text)):
        return None
    return Part(schedule["letter"].upper(), _attachment(attachment) if attachment else "", _roman(exhibit["n"]) if exhibit else "",
                _numbered(appendix) if appendix else "", " ".join(filter(None, ((piece["what"] or piece["alone"]).capitalize(), piece["n"] and piece["n"].upper()))) if piece else "")


def _running_label(pages: list[str]) -> Part | None:
    """The part named at the head or foot of the first pages ("Attachment III C to Schedule K"): one label only, on at least half of them.
    A clause that points to another part names several, or stands on one page."""
    seen = [{Part(m["letter"].upper(), _attachment(m)) for rx in _TOGETHER for m in rx.finditer(_clean(page))} for page in pages]
    every = set().union(*seen) if seen else set()
    return every.pop() if len(every) == 1 and 2 * sum(bool(s) for s in seen) >= len(seen) else None


def part_of(names: list[str], title: str | None, first_page: str | None, pages: list[str] | None = None) -> Part | None:
    """Which part of the contract a file is, from the name it is shown by, its file name, its title, its first page; None when nothing on it says so. On a page only a label with its attachment counts: a
    schedule alone is named in many sentences. `pages`: the first pages, whose running head or foot may name the part."""
    for text in (*(re.sub(r"\.[A-Za-z]{3,4}$", "", name or "") for name in names), title or ""):
        if part := _read(_clean(text)):
            return part
    head = _clean(first_page or "")[:_HEAD]
    schedule = _SCHEDULE.search(head)
    attachment = schedule and _ATTACHMENT.search(head, schedule.end())
    if not attachment or attachment.start() - schedule.end() > 5:
        return _running_label(pages or [])
    before = _APPENDIX.match(head)
    return Part(schedule["letter"].upper(), _attachment(attachment), "", _numbered(before) if before else "")


def number_of(first_page: str | None, name: str | None = None) -> str | None:
    """The contract's number in the head of a page ("CONTRACT No. AB001CD24"), else in the file's name; None when neither says one."""
    if m := _CONTRACT_NO.search(_clean(first_page or "")[:_HEAD]):
        return m[1].upper()
    m = _NUMBER_IN_NAME.search(_clean(name or ""))
    return m[0] if m else None


def own_words(title: str | None) -> str:
    """What a title says beside its part's label: "09 SCHEDULE B Job Specification" gives "Job Specification"."""
    text = _clean(title or "")
    start = _SCHEDULE.search(text)
    text = text[start.start():] if start else text
    for label in _LABELS:
        text = label.sub(" ", text, count=1)
    text = re.sub(r"\brev(?:ision)?\.?\s*[A-Z]?\d{0,2}\s*$", " ", text, flags=re.IGNORECASE)
    return " ".join(text.split()).strip(" -.,:&")


def index_names(pages: list[str]) -> dict[Part, str]:
    """{part: its name} from the contract's own index; empty when the pages are no index. A line that stands on two pages is a running head."""
    if not pages or not _INDEX.search(pages[0] or ""):
        return {}
    lines = [[_clean(line) for line in page.splitlines() if line.strip()] for page in pages]
    alike = [re.sub(r"\d+", "#", line) for page in lines for line in dict.fromkeys(page)]
    text = " ".join(line for page in lines for line in page if alike.count(re.sub(r"\d+", "#", line)) < 2)
    found = list(_INDEX_ENTRY.finditer(text))
    out: dict[Part, str] = {}
    letter = attachment = ""
    for m, after in zip(found, [*found[1:], None], strict=True):
        if m["letter"]:
            letter, attachment = m["letter"], ""
            part = Part(letter)
        elif not letter:
            continue
        elif m["att"]:
            attachment = _attachment(m)
            part = Part(letter, attachment, m["exh"] or "")
        elif m["app"]:
            part = Part(letter, attachment, "", f"Appendix {m['app']}")
        else:
            part = Part(letter, m["to"], "", f"Annexure {m['ann']}")
        name = text[m.end() : after.start() if after else len(text)].strip(" -.,:")
        name = re.sub(r"\s+and its attachments$", "", name, flags=re.IGNORECASE)
        if 3 <= len(name) <= 120:
            out.setdefault(part, name)
    return out


def _number(revision: str | None) -> int | None:
    return int(revision) if re.fullmatch(r"\d{1,2}", str(revision or "")) else None


#: Words that stand on papers of every kind.
_NO_PAPER = frozenset("and the for attachment part exhibit appendix schedule contract project rev".split())


def _same_paper(a: str, b: str) -> bool:
    """Do two titles of one schedule speak of the same paper? One without words of its own does not say otherwise."""
    x, y = ({w for w in re.findall(r"[a-z]{3,}", t.casefold()) if w not in _NO_PAPER} for t in (a, b))
    return not x or not y or any(v.startswith(w) or w.startswith(v) for v in x for w in y)  # "Furn_r Boats", "Furniture and Boats"


def mark(rows: list[dict], parts: dict[str, Part | None], names: dict[Part, str], revisions: dict[str, str | None],
         numbers: dict[str, str] | None = None, index_number: str | None = None, cleared: frozenset[str] = frozenset()) -> None:
    """Fill in `part`, `older_than` and `also_held` of every row, and the title of a contract part. `revisions`: what a file name says when
    the row has none. `numbers`: the contract's number printed on a paper: papers of two contracts are never compared, and where two contracts hold
    the same part, a paper without a number is compared with none and not named. An index (`index_number`: its contract) names only its own.
    `cleared`: papers whose title a person took away; it stays away."""
    numbers = numbers or {}

    def one_contract(x: str | None, y: str | None) -> bool:
        return not x or not y or x.startswith(y) or y.startswith(x)

    held: dict[Part, list[dict]] = {}
    said: dict[str, str] = {}
    for row in rows:
        row["part"], row["older_than"], row["also_held"] = None, None, []
        part = parts.get(row["document_id"])
        if part is None:
            continue
        row["part"] = part.words
        said_by_name = revisions.get(row["document_id"])
        if not row["revision"] and said_by_name and row["flags"].get("revision", {}).get("state") != "not_read":  # a value taken away or doubted stays so
            row["revision"], row["where"]["revision"] = said_by_name, "file name (shown only, not stored)"
            row["flags"].pop("revision", None)
        said[row["document_id"]] = own_words(own) if _SCHEDULE.search(_clean(own := row["title"] or re.sub(r"\.[A-Za-z]{3,4}$", "", row["name"]))) else ""  # a project's name says nothing of the part
        held.setdefault(part, []).append(row)
    for part, group in held.items():
        rev = {r["document_id"]: _number(r["revision"] or revisions.get(r["document_id"])) for r in group}
        of_group = sorted({n for r in group if (n := numbers.get(r["document_id"]))} | ({index_number} if index_number else set()))
        one_held = all(n.startswith(of_group[0]) for n in of_group)  # sorted: the shortest form of one number stands first

        def one_paper(a: str, b: str, one_held: bool = one_held) -> bool:
            x, y = numbers.get(a), numbers.get(b)
            return (one_held or bool(x and y)) and one_contract(x, y) and _same_paper(said[a], said[b])

        for row in group:
            mine = rev[row["document_id"]]
            alike = [o for o in group if o is not row and one_paper(row["document_id"], o["document_id"])]
            newer = [o for o in alike if mine is not None and (rev[o["document_id"]] or 0) > mine]
            if newer:
                best = min(newer, key=lambda o: (-rev[o["document_id"]], o["document_id"]))  # the one that stands first in the list
                row["older_than"] = {"document_id": best["document_id"], "revision": best["revision"] or revisions.get(best["document_id"])}
            row["also_held"] = [o["document_id"] for o in alike if mine is not None and rev[o["document_id"]] == mine]
            row["contract_order"] = f"{part.order}{99 - (mine if mine is not None else -1):03d}"
            # a paper with a number of its own is titled by its own title block; every other part by the contract's index, else its own words
            if (row["title"] is None and row["document_id"] not in cleared) or (not row["number"] and row["where"].get("title", "").startswith("file name")):
                listed = names.get(part) if (one_held or numbers.get(row["document_id"])) and one_contract(numbers.get(row["document_id"]), index_number) else None
                if listed and not _same_paper(said[row["document_id"]], listed):
                    listed = None  # the file's own words say another thing
                name = listed or ("" if said[row["document_id"]].casefold() in ("", "none") else said[row["document_id"]])
                row["title"] = f"{part.words}: {name}" if name else part.words
                row["where"]["title"] = WHERE_INDEX if listed else row["where"].get("title", "file name (shown only, not stored)")
                row["flags"].pop("title", None)
