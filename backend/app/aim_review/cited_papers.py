"""THE PAPERS A PAPER CITES THAT THE LIBRARY HOLDS (16 Dec 2026, an owner's live review of a contract schedule's attachment: the
first sheet said cited papers were "not held" while the library held them; the plan never offered them).

ONE RULE, BY CODE (lead's decision of 22 Dec 2026 on review A2 of #2315, after three rounds of label-chain and near-match rules each
let a different paper count as held and hid a real gap): a cited paper is HELD only when its WHOLE name, normalised, EQUALS a held
document's whole name, normalised (its recorded title, its file name, or its file name without the extension). Normalised is
the app's one compatibility fold, `word_fold.fold_compat` (NFKC character by character, which also maps look-alike Greek and
Cyrillic letters to Latin, drops combining marks and invisible characters, and joins "(x)" runs), then casefold and whitespace
collapsed. No label chain, no short forms, no words allowed on either side, no near match. Anything else is "cited, not held",
and no other paper's title is ever shown beside it.

A BARE LABEL (a label word and its label, three words at most, nothing naming a project or a contract: "Attachment III") held
under exactly that name may be ANOTHER contract's paper of the same name: the plan still offers it, with a warning
(`WHY_SAME_NAME`, `warn`), never as a plain match (lead, 22 Dec 2026).

PRIVACY (CLAUDE.md rules 1 and 5). `Held` reads the WHOLE library and answers yes or no only: an unreadable held paper is never
named by it. `offers` names only documents in the caller's readable set (`allowed`, intersection only); the rest are counted,
never named. An offer is unticked: it reaches the run only when the engineer ticks it, through the same send gate as every
contract paper.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app import contract_checks as CC
from app.word_fold import fold_compat

#: A name longer than this is never matched (no comparison here ever reads more).
CAP = 200
#: A file's extension (a letter first, at most five characters): a file name without it is also the document's whole name.
_EXTENSION = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,4}$")
#: Every pattern of this module (the timing test runs each on long texts).
PATTERNS = (_EXTENSION,)
#: Why a held paper the paper cites is offered on the plan (unticked; ticking it puts it on the list shown).
WHY_OFFER = "cited by this paper; held in the library; tick to compare it"
#: Why a held paper with a BARE label-only name is offered: the same name may be another contract's paper (a warning).
WHY_SAME_NAME = (
    "held under the same name; check it is this contract's; tick to compare it"
)
#: The words an offer carries when several held documents have that one whole name.
SEVERAL = "held more than once: choose the copy that governs"


def norm(text) -> str:
    """The whole name as compared: the app's fold (word_fold.fold_compat), casefold, spaces collapsed; "" if empty or over-long."""
    raw = str(text or "")
    if len(raw) > CAP:
        return ""
    # the app's one compatibility fold (NFKC character by character, invisible characters dropped; the package never
    # calls NFKC itself, `test_aim_method_general`), then casefold and single spaces
    return " ".join(fold_compat(raw, lower=False, decompose=False).casefold().split())


def _names(title, filename) -> set[str]:
    out = {norm(title), norm(filename)}
    name = str(filename or "")
    if len(name) <= CAP:
        out.add(norm(_EXTENSION.sub("", name)))
    return out - {""}


class Held:
    """Answers "does the library hold the paper this name cites?" for one paper (the library read once). It reads the WHOLE
    library and answers yes or no only (`__call__`); the ids it gives are narrowed by the caller to its readable set before any
    is named (`offers`), so an unreadable held paper is never named (rule 5). The paper itself and contractor submittals are
    never a held cited paper."""

    def __init__(self, conn, paper_id: str) -> None:
        from . import kept_out_books as KO
        from . import library as L

        rows = conn.execute(
            "SELECT d.id AS id, d.filename AS filename, c.title AS title, c.document_role AS role FROM documents d"
            " LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id <> ?",
            (str(paper_id),),
        ).fetchall()
        self._by: dict[str, list[str]] = {}
        # waiting for confirmation or replaced: never offered. A kept-out rule book gets its own line (`kept_out_books.say_kept_out`);
        # a replaced project document still counts as held, so nobody is asked for a paper the library has
        self._out_of_use = KO.kept_out(conn)
        for r in rows:
            if (r["role"] or "") == L.SUBMITTAL_ROLE:
                continue
            if r["id"] in self._out_of_use and L.is_rule_book({"document_role": r["role"], "filename": r["filename"]}):  # fmt: skip
                continue
            for n in _names(r["title"], r["filename"]):
                self._by.setdefault(n, []).append(str(r["id"]))

    def ids(self, name: str) -> list[str]:
        """The held documents whose whole name IS the cited name (see the module) and that may be offered, each once."""
        key = norm(name)
        return [i for i in dict.fromkeys(self._by.get(key, [])) if i not in self._out_of_use] if key else []  # fmt: skip

    def __call__(self, name: str) -> bool:
        return bool(self._by.get(norm(name)))


def bare(name) -> bool:
    """A label word and its label only, three words at most ("Attachment III", "Schedule B"): nothing names the contract."""
    words = norm(name).split()
    return 0 < len(words) <= 3 and words[0] in CC.LABEL_WORDS and len(words) >= 2


@dataclass(frozen=True)
class Offer:
    doc_id: str
    name: str
    why: str = WHY_OFFER

    @property
    def warn(self) -> bool:
        return self.why == WHY_SAME_NAME


def offers(conn, paper_id: str, names: list[str], allowed) -> tuple[list[Offer], int]:
    """(the held documents the paper cites by `names` that the caller may read, each once, with the cited name (marked when
    several copies answer it); how many such held documents the caller may not read: counted, never named)."""
    held = Held(conn, paper_id)
    mine = {str(a) for a in allowed or ()}
    out: list[Offer] = []
    hidden: set[str] = set()
    seen: set[str] = set()
    for name in names:
        ids = held.ids(name)
        label = " ".join(str(name).split())
        said = f"{label} ({SEVERAL})" if len(ids) > 1 else label
        hidden |= {i for i in ids if i not in mine}
        for i in ids:
            if i in mine and i not in seen:
                seen.add(i)
                out.append(Offer(i, said, WHY_SAME_NAME if bare(name) else WHY_OFFER))
    return out, len(hidden - seen)


def cited_names(conn, paper_id: str) -> list[str]:
    """The labelled parts the paper names in its text, as the label reader reads them ("Attachment III"), each once."""
    from app import agent_review_standards

    pages = agent_review_standards.read_book(conn, str(paper_id)).pages
    out: list[str] = []
    for _page, line in CC.lines_of(sorted(pages.items())):
        for (key, _parent), _at in CC.parts(line):
            name = f"{key[0].capitalize()} {key[1]}"
            if name not in out:
                out.append(name)
    return out
