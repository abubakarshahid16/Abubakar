"""A form's logo stays off the number beside it in the app's own picture of the Word file. Invented form only."""

from __future__ import annotations

import io
import shutil
import struct
import zipfile
import zlib

import fitz
import pytest

from app import technical_query_return as R
from app import word_header_picture as H

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = (f'xmlns:w="{W}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')  # fmt: skip
ROW = 900  # twips


def _png() -> bytes:
    def part(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(b"\0\xff\0\0")) + part(b"IEND", b"")


def _header(tall: int, align='<w:vAlign w:val="center"/>', words="", place="paragraph", top=20_000) -> str:
    size = f'cx="900000" cy="{tall}"'
    logo = (f'<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="1" behindDoc="1" locked="0" layoutInCell="1" allowOverlap="1">'
            f'<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column"><wp:posOffset>0</wp:posOffset></wp:positionH><wp:positionV relativeFrom="{place}"><wp:posOffset>{top}</wp:posOffset></wp:positionV>'
            f'<wp:extent {size}/><wp:wrapNone/><wp:docPr id="1" name="logo"/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
            f'<pic:nvPicPr><pic:cNvPr id="1" name="l"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="rId1"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext {size}/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>')  # fmt: skip

    def row(inner, height):
        return (f'<w:tr><w:trPr><w:trHeight w:hRule="exact" w:val="{height}"/></w:trPr><w:tc><w:tcPr><w:tcW w:w="5000" w:type="dxa"/>{align}</w:tcPr><w:p>{inner}</w:p></w:tc></w:tr>')

    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr {NS}><w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="5000"/></w:tblGrid>'
            + row(logo + (f"<w:r><w:t>{words}</w:t></w:r>" if words else ""), ROW) + row("<w:r><w:t>Code: INVENTED-CFC-00901</w:t></w:r>", 400) + "</w:tbl><w:p/></w:hdr>")  # fmt: skip


def _docx(header: str) -> bytes:
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    kind = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   f'<Default Extension="png" ContentType="image/png"/><Override PartName="/word/document.xml" ContentType="{kind}.document.main+xml"/><Override PartName="/word/header1.xml" ContentType="{kind}.header+xml"/></Types>')
        z.writestr("_rels/.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId9" Type="{rel}/header" Target="header1.xml"/></Relationships>')
        z.writestr("word/_rels/header1.xml.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/image" Target="media/l.png"/></Relationships>')
        z.writestr("word/media/l.png", _png())
        z.writestr("word/header1.xml", header)
        z.writestr("word/document.xml", f'<w:document {NS}><w:body><w:p><w:r><w:t>Body</w:t></w:r></w:p><w:sectPr><w:headerReference w:type="default" r:id="rId9"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="2500" w:right="900" w:bottom="900" w:left="900" w:header="500" w:footer="500" w:gutter="0"/></w:sectPr></w:body></w:document>')
    return out.getvalue()


TALL = 660_000  # taller than the row (571500)


@pytest.mark.skipif(shutil.which("soffice") is None, reason="needs LibreOffice")
@pytest.mark.parametrize("top", [20_000, -30_000])
def test_the_number_is_free_of_the_logo_in_the_drawn_page(top):
    def covered(data):
        with fitz.open(stream=R._word_to_pdf(data), filetype="pdf") as pdf:
            page = pdf[0]
            number, logo = page.search_for("INVENTED-CFC-00901")[0], fitz.Rect(page.get_image_info()[0]["bbox"])
            return logo.y1 - number.y0

    assert covered(_docx(_header(TALL, top=top))) <= 1


def test_only_such_a_cell_is_put_right_and_nothing_else_of_the_file():
    data = _docx(_header(TALL))
    made = H.for_converter(data)
    before, after = zipfile.ZipFile(io.BytesIO(data)), zipfile.ZipFile(io.BytesIO(made))
    assert before.namelist() == after.namelist()
    assert [n for n in before.namelist() if before.read(n) != after.read(n)] == ["word/header1.xml"]
    header = after.read("word/header1.xml").decode()
    assert header.count("vAlign") == 1 and 'cy="551500"' in header and f'cy="{TALL}"' not in header
    for same in (_header(200_000), _header(TALL, align=""), _header(TALL, words="COMPANY"), _header(TALL, place="page"), _header(TALL * 2), _header(TALL, align='<w:vMerge w:val="restart"/><w:vAlign w:val="center"/>'),
                 "<w:tbl>".join(_header(TALL).split("<w:tbl>", 1)).replace("<w:p/>", "<w:tbl><w:tr><w:tc>" * 8 + "<w:p/>" + "</w:tc></w:tr></w:tbl>" * 8)):  # fmt: skip
        assert H.for_converter(_docx(same)) == _docx(same) or H.for_converter(d := _docx(same)) is d


def test_a_header_that_cannot_be_read_is_drawn_as_it_is():
    for bad in (b"no zip", _docx("<w:hdr anchor vAlign"), _docx('<!DOCTYPE x [<!ENTITY a "b">]>' + _header(TALL).split("?>", 1)[1])):
        assert H.for_converter(bad) is bad


def _label(place="page") -> str:
    wps = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
    return (f'<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="2" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
            f'<wp:positionH relativeFrom="page"><wp:align>left</wp:align></wp:positionH><wp:positionV relativeFrom="{place}"><wp:align>top</wp:align></wp:positionV><wp:extent cx="1170305" cy="400000"/><wp:wrapNone/>'
            f'<wp:docPr id="7" name="label"/><a:graphic><a:graphicData uri="{wps}"><wps:wsp xmlns:wps="{wps}"><wps:cNvSpPr txBox="1"/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1170305" cy="400000"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></wps:spPr><wps:txbx><w:txbxContent><w:p><w:r><w:t>Inventedlabel</w:t></w:r></w:p></w:txbxContent></wps:txbx><wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>')  # fmt: skip


def _with_label(label: str) -> str:
    return _header(100_000).replace("<w:r><w:t>Code:", f"{label}<w:r><w:t>Code:", 1)


def test_a_label_placed_on_the_page_hangs_outside_the_headers_table():
    """Owner's picture, 27 Dec 2026: the label of the contractor's file lay over the first lines of the reply."""
    made = H._header(_with_label(_label()).encode()).decode()
    assert made.count("Inventedlabel") == 1 and made.index("</w:tbl>") < made.index("Inventedlabel") and "INVENTED-CFC-00901" in made
    assert H._header(made.encode()) is None  # once is enough
    assert H._header(_with_label(_label("paragraph")).encode()) is None  # its place is counted from the cell: it stays there
    assert H._header(_with_label(_label()).replace("</w:tbl><w:p/>", "</w:tbl>").encode()) is None  # no paragraph of its own to hang in
    assert H._header(_with_label(_label()).replace("</w:tbl><w:p/>", "</w:tbl><w:p><w:pPr><w:rPr><w:vanish/></w:rPr></w:pPr></w:p>").encode()) is None  # it is hidden


@pytest.mark.skipif(shutil.which("soffice") is None, reason="needs LibreOffice")
def test_the_label_is_drawn_at_the_top_of_the_page_and_the_download_stays():
    data = _docx(_with_label(_label()))
    with fitz.open(stream=R._word_to_pdf(data), filetype="pdf") as pdf:
        assert len(pdf) == 1 and pdf[0].search_for("Inventedlabel")[0].y1 < 40 and pdf[0].search_for("INVENTED-CFC-00901")
    assert H.for_converter(data) != data and zipfile.ZipFile(io.BytesIO(data)).read("word/header1.xml") == _with_label(_label()).encode()
