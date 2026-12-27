"""The publisher's own list in the register (`app/document_issuer_list.py`). Invented numbers and titles only."""

import importlib.util
import json
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest

from app import document_issuer_list as I
from app import document_register_shown as S
from app.config import settings

PAPERS = [
    [
        "ZZ-000001-002",
        "Fence Post Details",
        "SASD-Standard Drawings",
        "Civil",
        "2020-01-31",
    ],
    ["ZY-000005-001", "Gate Details", "SASD-Standard Drawings", "Civil", "2020-01-31"],
    ["ZY-000006-001", "Latch", "SASD-Standard Drawings", "Civil", "2020-01-31"],
    ["ZX-000006-001", "Hinge", "SASD-Standard Drawings", "Civil", "2020-01-31"],
    ["PIP QQQXX001", "Practice of Posts", "Process Industry Practices", "", ""],
    [
        "IR990100",
        "Inspection of Posts",
        "Inspection Requirements",
        "Inspection",
        "2021-02-03",
    ],
    ["SAES-Z-999", "Title in the List", "SAES-Standards", "Posts", "2022-05-06"],
]


@pytest.fixture()
def listed(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    (tmp_path / I.FILE).write_text(
        json.dumps({"name": "of an invented day", "papers": PAPERS}), encoding="utf-8"
    )


@pytest.mark.parametrize(
    ("filename", "number"),
    [
        ("ZZ-000001-002.PDF", "ZZ-000001-002"),
        ("ZZ-000001002_1_.pdf", "ZZ-000001-002"),
        ("Z000001002X00.pdf", "ZZ-000001-002"),
        ("ZZ-000001-002 REVIEWED.pdf", "ZZ-000001-002"),
        ("QQQXX001.PDF", "PIP QQQXX001"),
        ("175-990100.pdf", "IR990100"),
        ("990100-0516 review.PDF", "IR990100"),
        ("IR990100 updated.PDF", "IR990100"),
        (
            "ZZ-000001-003.pdf",
            "ZZ-000001-003",
        ),  # not in the list: its own file name says it
        (
            "Z000001003V00.pdf",
            None,
        ),  # one letter of the number is missing: never guessed
        ("Z000005001X00.pdf", "ZY-000005-001"),  # the only entry with all the rest
        ("Z000006001X00.pdf", None),  # two entries have it
        ("ZZ-000001-0021.pdf", None),
        ("QQQXX0011.PDF", None),
        ("9901000.pdf", None),
        ("175-99010.pdf", None),
    ],
)
def test_a_paper_is_matched_by_its_whole_number_only(listed, filename, number):
    got = I.add({}, filename)
    assert got.get("number", (None,))[0] == number


def test_the_list_says_what_the_paper_does_not_print_and_the_register_says_who_said_it(
    listed,
):
    got = I.add({}, "ZZ-000001-002.PDF")
    where = "publisher's list of an invented day (shown only, not stored)"
    assert got == {
        "number": ("ZZ-000001-002", where),
        "title": ("Fence Post Details", where),
        "date": ("2020-01-31", where),
        "discipline": ("Civil", where),
        "issuer_type": ("Standard drawing", where),
    }
    printed = {
        "title": ("As Printed", S.WHERE_PAGE.format(n=1)),
        "date": ("2024-01-01", "x"),
    }
    assert (
        I.from_list(where) and not I.from_list(S.WHERE_NAME) and not I.from_list(None)
    )
    kept = I.add(printed, "SAES-Z-999.pdf")
    assert kept["title"] == printed["title"] and kept["date"] == printed["date"]
    assert (
        I.add({"title": ("some words", S.WHERE_NAME)}, "SAES-Z-999.pdf")["title"][0]
        == "Title in the List"
    )
    assert (
        "issuer_type" not in kept
    )  # "SAES-Standards" is what the register says already


def test_a_misnamed_drawing_goes_by_the_number_it_prints(listed):
    row = "STD. DWG.\n990\nM\nZY-000005 001 04\nABC\n"
    got = I.add(S.read("ZZ-000001-002.pdf", [(1, row)]), "ZZ-000001-002.pdf")
    assert (got["number"][0], got["title"][0]) == ("ZY-000005-001", "Gate Details")


def test_a_drawing_block_with_its_number_in_one_row_gives_the_revision():
    row = "NOTES\nSTD. DWG.\n990\nM\nZZ-000001 002 04 \nABC\n11/30/21\nVECTOR\n"
    assert S.drawing_block([(1, row)]) == {"number": "ZZ-000001-002", "revision": "04"}
    assert (
        S.drawing_block([(1, row * 2)]) is None
        and S.drawing_block([(1, row.replace("STD. DWG.", "SEE"))]) is None
    )
    assert (
        S.drawing_block(
            [
                (
                    1,
                    BLOCK.replace("000001 002", "000001\n002").replace(
                        "12345678\n", "123456\n", 1
                    ),
                )
            ]
        )["revision"]
        == "03"
    )
    assert S.drawing_block([(1, BLOCK + row)])["revision"] == "03"


def test_an_inspection_form_says_its_code_and_scope_itself(listed):
    page = "INSPECTION & TESTING\nREVISION:   04/27/2021\nREPLACES: 12/31/2018\nCODE NUMBER:\n   IR990200\nPAGE:\n  1 of  1\nSCOPE:\nPosts and\nfences\nTEST AND INSPECTION PER: the order\n"
    got = I.add(S.read("990200.pdf", [(1, page)]), "990200.pdf")
    assert (got["number"][0], got["title"][0]) == ("IR990200", "Posts and fences")
    assert "own heading on page 1" in got["title"][1] and got["date"][0] == "2021-04-27"
    assert "date" not in S.read(
        "990200.pdf", [(1, page.replace("04/27/2021", "27/04/2021"))]
    )
    assert (
        S.form_lines([(1, "SCOPE: x\nTEST AND INSPECTION PER y")]) is None
        and S.form_lines([]) is None
    )
    in_list = page.replace("IR990200", "IR990100").replace("04/27/2021", "02/03/2021")
    older = page.replace(
        "IR990200", "IR990100"
    )  # the form prints another edition's date: its own words stay
    assert (
        I.add(S.read("990100.pdf", [(1, older)]), "990100.pdf")["title"][0]
        == "Posts and fences"
    )
    assert (
        I.add(S.read("990100.pdf", [(1, in_list)]), "990100.pdf")["title"][0]
        == "Inspection of Posts"
    )


BLOCK = "12\nZZ-000001 002\nM\nSTD\n03\n09/30/20\nGENERAL REVISION\nFENCE POST\nDETAILS\n12345678\n12345678-0001-001\nVECTOR\n"


def test_a_drawing_says_its_number_title_revision_and_date_in_its_own_block(listed):
    got = I.add(S.read("ZZ-000001-002.PDF", [(1, BLOCK)]), "ZZ-000001-002.PDF")
    assert {f: v for f, (v, _) in got.items() if f in S.FIELDS} == {
        "number": "ZZ-000001-002", "title": "FENCE POST DETAILS", "revision": "03", "date": "2020-09-30",
    }  # fmt: skip
    assert "title block on page 1" in got["revision"][1]
    shorter = BLOCK.replace("FENCE POST\nDETAILS", "FENCE POST").replace(
        "09/30/20", "01/31/20"
    )
    assert (
        I.add(S.read("ZZ-000001-002.PDF", [(1, shorter)]), "ZZ-000001-002.PDF")[
            "title"
        ][0]
        == "Fence Post Details"
    )
    other_day = BLOCK.replace(
        "FENCE POST\nDETAILS", "FENCE POST"
    )  # printed 30 Sep, listed 31 Jan: maybe another edition
    assert (
        I.add(S.read("ZZ-000001-002.PDF", [(1, other_day)]), "ZZ-000001-002.PDF")[
            "title"
        ][0]
        == "FENCE POST"
    )
    assert S.drawing_block([(1, BLOCK * 2)]) is None and S.drawing_block([]) is None
    assert S.drawing_block([(1, BLOCK.replace("STD", "REF"))]) is None
    assert "date" not in S.drawing_block([(1, BLOCK.replace("09/30/20", "19/30/20"))])
    assert (
        S.drawing_block([(1, BLOCK.replace("09/30/20", "09/30/97"))])["date"]
        == "1997-09-30"
    )


@pytest.mark.parametrize(
    ("printed", "date"),
    [("4/5/2024", "2024-04-05"), ("May 2024", "2024-05"), ("09/21", None)],
)
def test_an_inspection_form_dates_itself_in_more_than_one_way(printed, date):
    got = S.read(
        "990200.pdf",
        [(1, f"REVISION:   {printed}\nREPLACES: April 2019\nCODE NUMBER:\nIR990200\n")],
    )
    assert got.get("date", (None,))[0] == date


def test_a_practice_is_dated_by_the_one_month_on_its_cover():
    cover = (
        "COMPLETE REVISION \n \nAugust 2006  \n \nProcess Industry Practices \nPosts\n"
    )
    assert S.read("QQQXX001.PDF", [(1, cover)])["date"] == (
        "2006-08",
        S.WHERE_ISSUE.format(n=1),
    )
    assert S.practice_month([(1, cover + "May 2001\n")]) is None
    assert S.practice_month([(1, "August 2006\nAnother publisher\n")]) is None
    assert S.practice_month([(2, cover)]) is None and S.practice_month([]) is None


def test_without_the_file_or_with_a_damaged_one_nothing_is_added(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    assert I.add({"number": ("1", "x")}, "ZZ-000001-002.PDF") == {"number": ("1", "x")}
    (tmp_path / I.FILE).write_text("{", encoding="utf-8")
    assert I.add({}, "ZZ-000001-002.PDF") == {}


def _script():
    path = Path(__file__).resolve().parents[2] / "scripts" / "issuer_list.py"
    spec = importlib.util.spec_from_file_location("issuer_list", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sheet(
    path,
    *rows,
    head=(
        "Document Type",
        "Document No",
        "Document Name",
        "Committee Name",
        "Issue Date",
        "Status",
    ),
):
    book = openpyxl.Workbook()
    for row in (head, *rows):
        book.active.append(row)
    book.save(path)
    return ["--xlsx", str(path), "--name", "a list", "--out", str(path.parent)]


def test_the_script_writes_the_list_the_register_reads(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    args = _sheet(
        tmp_path / "a.xlsx",
        (
            "SALD-Library Drawings",
            "ZZ-000002-001",
            "Posts â€“ Large",
            "Civil",
            datetime(2023, 4, 5),
            "Active",
        ),
    )
    assert (
        _script().main(args) == 0
        and "1 papers written, 0 of them" in capsys.readouterr().out
    )
    got = I.add({}, "ZZ-000002-001.pdf")
    assert (
        got["title"][0] == "Posts – Large"
        and got["date"][0] == "2023-04-05"
        and got["issuer_type"][0] == "Library drawing"
    )


def test_a_sheet_with_a_number_twice_or_without_a_column_is_refused(tmp_path):
    row = ("T", "ZZ-000002-001", "Posts", "", None, "")
    with pytest.raises(SystemExit, match="stand twice"):
        _script().main(
            _sheet(
                tmp_path / "a.xlsx", row, ("T", "ZZ 000002 001", "Other", "", None, "")
            )
        )
    with pytest.raises(SystemExit, match="no column Issue Date"):
        _script().main(
            _sheet(
                tmp_path / "b.xlsx",
                row[:4],
                head=(
                    "Document Type",
                    "Document No",
                    "Document Name",
                    "Committee Name",
                ),
            )
        )
    assert not (tmp_path / I.FILE).exists()


def test_a_drawing_and_a_form_are_told_from_a_standard_to_read(monkeypatch):
    from app import document_issuer_list as I

    monkeypatch.setattr(I, "held", lambda: ("", {}))
    assert [I.kind_of(n) for n in ("AB-123456-001.pdf", "175-123456.docx", "IR123456.pdf", "Pump standard 12.pdf")] == [
        "Standard drawing", "Inspection requirement form", "Inspection requirement form", None]
    monkeypatch.setattr(I, "held", lambda: ("L", {"PUMPS1": I.Entry("PUMPS-1", "Pumps", "Material Specifications", "", ""), "IR123456": I.Entry("IR123456", "Pumps", "Nonmaterial Requirements", "", "")}))
    assert I.kind_of("PUMPS-1.pdf") is None and I.kind_of("175-123456.pdf") == "Documents-to-submit form"
