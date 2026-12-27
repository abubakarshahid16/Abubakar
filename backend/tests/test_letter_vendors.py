"""The companies of a letter in the vendor lists held (28 Dec 2026). Every name and number is invented."""

from __future__ import annotations

import pytest

from app import db, letter_reply, letter_reply_checks, letters
from app import letter_vendors as V
from tests.test_letter_reader import _in, _out
from tests.test_letter_reply import (  # noqa: F401 - the fixtures
    KEY,
    OURS,
    _said,
    _write,
    ai,
    ready,
)
from tests.test_letters import _paper
from tests.test_tq_g_feature_off import storage  # noqa: F401 - the database fixture

ITEM, ELSE = "6000009999", "6000001111"
TABLE = """9COM/KM: 6000009999/24.99
| mfr ID/Supplier id | Manufacturer Name | Country | LIMITATIONS |
| 30009999 / 4321 | NORTHLAKE HEATERS CO., LTD | GB |  |
| 4322 | BLUE RIDGE HEAT TRANSFER , B.V | NL | RVL OTHER |
|  | GREENFIELD | FR |  |
| 30007777 | OLD MILL S.p.A | IT |  |"""


def _behind(rows):  # vendor, name, ..., item
    return "\n".join(f"{n}\n{name}\n0.0\nGB\nCITY\n{item}\nHEATER; SAMPLE\nYes" for n, name, item in rows)


def _before(rows):  # item, vendor, name
    return "\n".join(f"00000000{item} HEATER; SAMPLE\n9COM\n{n}\n{name}\n+44 1234 5678" for n, name, item in rows)


BEHIND = _behind([("30000001", "ALPHA PUMPS LTD", ELSE), ("30009999", "NORTHLAKE HEATERS LTD", ITEM), ("30000002", "BETA VALVES", ELSE),
                  ("30005555", "BLUE RIDGE HEAT TRANSFER B.V.", ITEM), ("30000003", "SOUTH COAST BURNERS", ITEM), ("30007777", "NEW TOWN BOILERS", ITEM)])  # fmt: skip
BEFORE = _before([("30000001", "ALPHA PUMPS LTD", ELSE), ("30009999", "NORTHLAKE HEATERS LTD", ITEM), ("30000002", "BETA VALVES", ELSE),
                  ("30000004", "GREENFIELD PROCESS SYSTEMS", ITEM), ("30000005", "GAMMA TUBES", ELSE)])  # fmt: skip
SHORT = "\n".join(f"{n} {name},\nB.V., NETHERLANDS.,\nKM {code}\nFIRED HEATERS\nPQ" for n, name, code in [
    ("4320", "ALPHA PUMPS", "11.11"), ("4322", "BLUE RIDGE HEAT TRANSFER", "24.99"), ("4323", "BETA VALVES", "11.11"), ("4324", "GAMMA TUBES", "11.12"), ("4325", "DELTA FANS", "11.13")])  # fmt: skip


@pytest.fixture
def lists(ready):  # noqa: F811, ARG001 - the database first
    for name, text in (("newer", BEHIND), ("tender", BEFORE), ("other", SHORT), ("spec", f"The heater {ITEM} KM 24.99 is painted grey. NORTHLAKE HEATERS")):
        _paper(name, f"Invented {name}.pdf", text)


def _look(letter=TABLE, gate=lambda ids: ids, readable=frozenset({"newer", "tender", "other", "spec"}), **more):
    with db.connect() as conn:
        return V.look(conn, letter, readable, gate, **more)


def _line(told, name):
    return [x for x in told.split("\n") if name in x and x.startswith("- page")]


@pytest.mark.usefixtures("lists")
def test_every_list_is_read_in_the_row_of_the_item_in_both_orders():
    told = _look().told
    assert len(_line(told, "NORTHLAKE")) == 2 and all(V.NAMED in x for x in _line(told, "NORTHLAKE"))
    blue = _line(told, "BLUE RIDGE")  # the letter gives its short number only; the other list has it under another number
    assert len(blue) == 2 and all(V.NAMED in x for x in blue) and {"30005555", "4322"} == {x.split(" | ")[1] for x in blue}
    assert V.SHORTER in _line(told, "GREENFIELD")[0] and V.NUMBER in _line(told, "NEW TOWN")[0]
    assert not any(x in told for x in ("ALPHA", "BETA", "GAMMA", "SOUTH COAST")) and "other(s) whose name code did not find" in told
    assert "Invented spec" not in told  # it names the item, and is no list


@pytest.mark.usefixtures("lists")
def test_a_letter_without_an_item_a_letters_own_paper_and_a_closed_list_give_nothing():
    assert _look("Please accept NORTHLAKE HEATERS.") == V.Found("", {})
    assert "Invented newer" not in _look(leave_out=frozenset({"newer"})).told
    shut = _look(gate=lambda ids: ids - {"tender"})
    assert "tender" not in shut.told and all(d != "tender" for d, _n in shut.pages)


@pytest.mark.parametrize("said,items", [("9COM/KM: 6000009999/24.99", ([ITEM], ["24.99"])), ("6000009999/KM 24.99", ([ITEM], ["24.99"])), ("9COM/KM: NA/24.99", ([], ["24.99"])), ("at KM 3 on 24.10.2031", ([], []))])
def test_the_item_is_read_in_each_writing(said, items):
    assert V.items(said) == items


@pytest.mark.usefixtures("lists")
def test_the_writer_gets_the_rows_and_a_person_the_pages_nobody_opened(ai):  # noqa: F811
    _paper("table", "Attachment.docx", TABLE)
    with db.connect() as conn:
        conn.execute("INSERT INTO letter_files (document_id, letter, is_letter, reader, read_at) VALUES ('table', ?, 0, ?, '2031-11-04')", (KEY, letters.READER))
        conn.commit()
    faults = " ".join(_write()["text"]["faults"])
    assert "WHERE THE VENDOR LISTS HELD" in ai[0][0][1] and "BLUE RIDGE" in ai[0][0][1]
    assert "the AI did not open them: " in faults and "Invented newer.pdf, page 1" in faults

    def opens(reader, _stop):
        for d in ("newer", "tender", "other"):
            reader.call("read_pages", {"document_id": d, "first_page": 1})
        return _said()

    ai[1][:] = [opens]
    ai[0].clear()
    assert "the AI did not open them" not in " ".join(_write()["text"]["faults"])


def test_a_new_version_says_which_letters_and_dates_of_the_old_one_it_lost(ai):  # noqa: F811
    _paper("d12", "99001-ABCDE-XYZ-L-00012.pdf", _in().replace("00015", "00012"))
    letters.read_files()
    ai[1][:] = [_said("The letter 99001-ABCDE-XYZ-L-00012 stands, 99001-ABCDE-XYZ-L-00099 is not held, nor is 77001-OTHER-ABC-L-00015. CONTRACTOR begins on 8 January 2032. [S1] It ends [COMPANY to confirm: 9 March 2032]."), _said()]
    assert "The version before" not in " ".join(_write()["text"]["faults"])
    faults = " ".join(_write(remark="Shorter.")["text"]["faults"])
    assert "The version before named these letters or dates" in faults and "00012" in faults and "00099" not in faults and "9 March" not in faults and "8 January 2032" in faults


@pytest.mark.parametrize("sentence,said", [
    ("COMPANY keeps its rights under the CONTRACT, including those under Sub-Article 9.9.", False), ("COMPANY waives none of its rights under clause 9.9.", False),
    ("CONTRACTOR keeps its rights under the CONTRACT.", True), ("COMPANY keeps its rights under clause 9.9 and CONTRACTOR may notify within 10 days.", True),
    ("COMPANY reserves its rights under clause 9.9 and will consider a later submission.", True),
    ("COMPANY keeps its rights under clause 9.9 and looks at the costs later.", True)])  # fmt: skip
def test_company_keeping_its_own_rights_is_no_way_to_a_claim(sentence, said):
    assert bool(letter_reply_checks.ways_to_a_claim(sentence)) is said


def test_a_note_that_asks_to_check_first_is_named(ai):  # noqa: F811
    ai[1][:] = [_said(notes=["The paper is not held. [S1] Check whether it came later."])]
    assert any(x.startswith(letter_reply_checks.NOTE_DECIDES) for x in _write()["text"]["faults"])
    assert letter_reply_checks._DECIDES.search("It is old, so check whether it stands.")
    assert letter_reply_checks._DECIDES.search("Check that no unsent letter already answers this.") and letter_reply_checks._DECIDES.search("Check first in the log whether it went out.") and not letter_reply_checks._DECIDES.search("The check of the log shows that it went out.")


@pytest.mark.parametrize("number,name,line,said", [
    ("30001111", "NORTH HEAVY INDUSTRIES CO", "| 30002222 | SOUTH HEAVY MACHINES |", ("", False)),
    ("30001111", "FACTORY OF GULF INTERNATIONAL", "| 30001111 | FACTORY OF GULF INTERNATIONAL |", (V.NAMED, True)),
    ("30001111", "BLUERIDGE PROCESS CO", "| 30001111 | BLUERIDGE STEEL |", (V.NUMBER, True)),
    ("30001111", "BLUERlDGE PROCESS CO", "| 30001111 | BLUERIDGE PROCESS |", (V.NUMBER, True)), ("30001111", "ACME PUMPS", "| 30001111 | OLD MILL |", (V.NUMBER, True)),
    ("45", "ACME PUMPS", "ACME PUMPS replies within 45 days", (V.NAMED, False)), ("30001111", "ABB LTD", "| 30002222 | ABB |", (V.NAMED, False)), ("4400", "ACMEWERK AG", "30001111 Acmewerk AG Germany", (V.NAMED, False)), ("30001111", "STEEL CO LTD", "the pipe is steel", ("", False)),
    ("30001111", "VALVE WORLD", "a valve is late", ("", False)),
    ("30001111", "ACME ENGINEERING N.V., BELGIUM", "| 30009998 | ACME ENGINEERING NV |", (V.NAMED, False)),
    ("2031", "ACME ENGINEERING", "dated 4 November 2031", ("", False))])  # fmt: skip
def test_only_the_same_company_is_named(number, name, line, said):
    rows = [(line, V._in_a_row(line))]
    assert V._how(number, name, rows, V._cells(rows)) == said


def test_a_row_that_was_not_seen_never_gives_its_item_to_the_company_above():
    page = "4320 ALPHA PUMPS,\nKM 11.11\nPQ\n4321 3-D heaters of Milan\nKM 24.99\nPQ"
    assert V.rows_of(page, ([], ["24.99"]), False) == ([("4321", "3-D heaters of Milan")], False)
    assert V.rows_of("4320 ALPHA PUMPS,\n" + "x\n" * 9 + "KM 24.99", ([], ["24.99"]), False) == ([], True)


@pytest.mark.usefixtures("ready")
def test_a_list_that_came_with_a_letter_of_ours_is_read_and_one_of_the_contractor_is_not(ai):  # noqa: F811
    _paper("table", "Attachment.docx", TABLE)
    _paper("ours", "Attachment 1.pdf", BEHIND)
    _paper("theirs", "Attachment 2.pdf", BEHIND)
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    with db.connect() as conn:
        for d, letter in (("table", KEY), ("theirs", KEY), ("ours", letters.key(OURS))):
            conn.execute("INSERT OR REPLACE INTO letter_files (document_id, letter, is_letter, reader, read_at) VALUES (?, ?, 0, ?, '2031-11-04')", (d, letter, letters.READER))
        conn.commit()
    _write()
    told = ai[0][0][1].partition("WHERE THE VENDOR LISTS HELD")[2]
    assert "Attachment 1.pdf (came with" in told and "not shown as sent" in told and "Attachment 2.pdf | document theirs | " not in told


@pytest.mark.usefixtures("ready")
def test_a_letter_of_the_contractor_written_short_beside_one_of_ours_is_missed_too(ai):  # noqa: F811
    _paper("d12", "99001-ABCDE-XYZ-L-00012.pdf", _in().replace("00015", "00012"))
    letters.read_files()
    ai[1][:] = [_said(decide=["Is XYZ-AB-PKG9-L-0014-31 sent, and L-00012 answered?"]), _said()]
    _write()
    assert "99001-ABCDE-XYZ-L-00012" in next(x for x in _write(remark="Shorter.")["text"]["faults"] if x.startswith("The version before"))


@pytest.mark.usefixtures("ready")
def test_the_short_last_page_of_a_list_is_read():
    _paper("newer", "Invented list.pdf", BEHIND)
    last = ("30007000\nLAST PAGE HEATERS LTD\n0.0\nGB\nCITY\n6000009999\nHEATER\nYes")
    with db.connect() as conn:
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('newer',2,?,?,0)", (last, len(last)))
        conn.commit()
    found = _look("| 30008888 | LAST PAGE HEATERS |\n6000009999", readable=frozenset({"newer"}))
    assert "page 2 | 30007000 | LAST PAGE HEATERS LTD | named in the letter, which does not give this number" in found.told and ("newer", 2) in found.pages


@pytest.mark.usefixtures("lists")
def test_a_fault_in_the_look_never_costs_the_letter(ai, monkeypatch):  # noqa: F811
    def broken(*_a, **_k):
        raise ValueError("invented")

    monkeypatch.setattr(V, "look", broken)
    got = _write()["text"]
    assert got["letter"] and V.FAILED in got["faults"] and "WHERE THE VENDOR" not in ai[0][0][1]


@pytest.mark.usefixtures("ready")
def test_the_number_of_a_letter_that_may_not_go_out_stays_out(ai, monkeypatch):  # noqa: F811
    _paper("table", "Attachment.docx", TABLE)
    _paper("ours", "Attachment 1.pdf", BEHIND)
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    with db.connect() as conn:
        for d, letter in (("table", KEY), ("ours", letters.key(OURS))):
            conn.execute("INSERT OR REPLACE INTO letter_files (document_id, letter, is_letter, reader, read_at) VALUES (?, ?, 0, ?, '2031-11-04')", (d, letter, letters.READER))
        conn.commit()
    asked = letter_reply.Gate.__call__
    monkeypatch.setattr(letter_reply.Gate, "__call__", lambda self, ids: asked(self, ids - {"o14"}))
    _write()
    assert "came with a letter of COMPANY that cannot be read now, not shown as sent" in ai[0][0][1] and "0014-31" not in ai[0][0][1]


def test_a_list_whose_order_nothing_shows_guesses_no_company():
    assert V.rows_of(BEFORE, ([ITEM], []), None) == ([], True)


@pytest.mark.usefixtures("lists")
def test_items_beyond_the_most_are_said():
    many = " ".join(f"60001{n:05d}" for n in range(V._ITEMS + 1))
    assert "NOT looked up" in _look(many).told and f"60001{V._ITEMS:05d}" in _look(many).told


@pytest.mark.usefixtures("lists")
def test_items_beyond_the_most_are_told_to_the_person_when_the_letter_asks_about_companies():
    many = " ".join(f"60001{n:05d}" for n in range(V._ITEMS + 1))
    assert f"60001{V._ITEMS:05d}" in V.unopened(_look(f"Please accept these vendors: {many}"), set())
    assert V.unopened(_look(f"The items {many} arrived."), set()) == ""
