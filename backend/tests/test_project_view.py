"""The project in 3D (`project_view`, `scripts/prepare_project_view.py`): an invented small visual; who may open it, what the prepared file may do."""

from __future__ import annotations

import io
import struct
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import access, project_view
from app.config import settings
from app.db import connect
from app.main import app
from tests.test_chat_queries import (
    storage,  # noqa: F401 - the empty app of its fixture
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import prepare_project_view as tool

VISUAL = (
    '<!DOCTYPE html>\n<html><head lang="en"><title>Zorvo</title></head><body><video src="data:video/mp4;base64,' + "QUJD" * 500 + '"></video>'
    '<button id="vFilm">Film</button><p><b>Film</b> runs.</p><p>Kept.</p><img src="data:image/png;base64,QUJD"><script>1</script></body></html>'
)


def person(user_id: str | None, *more: str) -> access.AccessScope:
    return access.AccessScope(user_id=user_id, allowed_document_ids=frozenset(), unrestricted=False, capabilities=frozenset(more))


@pytest.fixture
def visual(storage, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    source = tmp_path / "visual.html"
    source.write_text(VISUAL, encoding="utf-8")
    assert tool.main([str(source), "--data-dir", str(tmp_path)]) == 0
    with connect() as conn:
        conn.execute("UPDATE users SET is_active = 0")  # those of the fixture
        for uid, name, active in (("p1", "Bina", 1), ("p2", "Amos", 1), ("p3", "Gone", 0)):
            conn.execute("INSERT INTO users(id,email,display_name,password_hash,is_active,created_at) VALUES (?,?,?,?,?,'2030-01-01')", (uid, f"{uid}@zorvo.com", name, "x", active))
    return tmp_path


@pytest.fixture
def ask():
    def go(scope, method="GET", path="", **kw):
        app.dependency_overrides[access.current_scope] = lambda: scope
        return TestClient(app).request(method, f"/api/project-view{path}", **kw)

    yield go
    app.dependency_overrides.pop(access.current_scope, None)


ADMIN = person("boss", access.ADMIN_CAPABILITY)


def test_the_prepared_file_has_no_film_and_may_load_nothing(visual):
    ready = project_view.path().read_text(encoding="utf-8")
    assert "QUJDQUJD" not in ready and tool.NO_FILM in ready and "runs." not in ready and "Kept." in ready
    assert ready.startswith(project_view.MARK.decode()) and 'src="data:image/png;base64,QUJD"' in ready
    assert ready[len(project_view.MARK) :].startswith('<meta http-equiv="Content-Security-Policy" content="default-src \'none\';')  # before anything it must hold for
    assert "http" not in project_view.RULES and "connect-src 'none'" in project_view.RULES
    assert "#vFilm" in ready and (visual / "visual.html").read_text(encoding="utf-8") == VISUAL


def test_the_rules_stand_before_everything_whatever_the_file_looks_like():
    for start in ("<html><script>1</script><header>", "<!-- <head> --><head><script>1</script>", "<html><head><script>1</script>"):
        ready = tool.prepared("<!doctype html>" + start)
        assert ready.startswith(project_view.MARK.decode() + '<meta http-equiv="Content-Security-Policy"') and ready.endswith(start)


def test_a_second_visual_keeps_the_first_and_a_bad_file_changes_nothing(visual):
    first = project_view.path().read_bytes()
    other = visual / "other.html"
    other.write_text(VISUAL.replace("Kept.", "New."), encoding="utf-8")
    assert tool.main([str(other), "--data-dir", str(visual)]) == 0
    assert [p.read_bytes() for p in project_view.path().parent.glob("view-before-*.html")] == [first]
    now = project_view.path().read_bytes()
    assert b"New." in now
    other.write_text("no page", encoding="utf-8")
    assert tool.main([str(other), "--data-dir", str(visual)]) == 1
    other.write_text(VISUAL.replace("<script>1", "<script>new RTCPeerConnection()"), encoding="utf-8")
    assert tool.main([str(other), "--data-dir", str(visual)]) == 1 == tool.main([str(other), "--data-dir", str(visual / "nowhere")])
    assert project_view.path().read_bytes() == now


def test_the_sign_in_page_gets_its_picture_before_sign_in_and_nothing_else(visual, ask, monkeypatch):
    nobody = person(None)
    assert ask(nobody, path="/sign-in-picture").status_code == 204  # none was put: the page looks as before
    good, bad, big, cut = (visual / f"{n}.jpg" for n in "abcd")
    turned = Image.Exif()
    turned[0x0112], turned[0x010E] = 6, "Zorvo"  # lying on its side, with words in the file
    Image.new("RGB", (40, 20), "navy").save(good, exif=turned, comment=b"Zorvo", progressive=True)
    good.write_bytes(good.read_bytes() + b"Zorvo")
    bad.write_bytes(b"<svg onload=1>")
    Image.effect_noise((1400, 1400), 90).save(big, quality=95)
    cut.write_bytes(good.read_bytes()[:-60])
    before = project_view.path().read_bytes()
    assert [tool.main(["--sign-in-picture", str(p), "--data-dir", str(visual)]) for p in (bad, big, cut, good)] == [1, 1, 1, 0]
    assert tool.main([str(visual / "visual.html"), "--sign-in-picture", str(bad), "--data-dir", str(visual)]) == 1  # neither is put
    got = ask(nobody, path="/sign-in-picture")
    assert got.status_code == 200 and b"Zorvo" not in got.content and b"Exif" not in got.content and got.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(got.content)).size == (20, 40)  # upright
    assert project_view.path().read_bytes() == before and ask(nobody, path="/page").status_code == 401
    assert tool.main(["--sign-in-picture", str(good), "--data-dir", str(visual)]) == 0
    assert [p.read_bytes() for p in project_view.path().parent.glob("sign-in-before-*.jpg")] == [got.content]
    monkeypatch.setattr(settings, "project_3d_view_enabled", False)
    assert ask(nobody, path="/sign-in-picture").status_code == 204


def test_the_card_has_its_picture_only_for_who_may_open_the_view(visual, ask, monkeypatch):
    assert ask(ADMIN, path="/card-picture").status_code == 404
    Image.new("RGB", (220, 64), "teal").save(visual / "wide.jpg")
    assert tool.main(["--card-picture", str(visual / "wide.jpg"), "--data-dir", str(visual)]) == 0
    got = ask(ADMIN, path="/card-picture")
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg" and "private" in got.headers["cache-control"]
    assert ask(person("p1"), path="/card-picture").status_code == 404 and ask(person(None), path="/card-picture").status_code == 401
    assert ask(ADMIN, "PUT", "/people/p1", json={"allowed": True}).status_code == 200
    assert ask(person("p1"), path="/card-picture").status_code == 200
    assert ask(person(None), path="/sign-in-picture").status_code == 204  # the other picture is another file
    monkeypatch.setattr(settings, "project_3d_view_enabled", False)
    assert ask(ADMIN, path="/card-picture").status_code == 404


def test_the_name_is_one_plain_line_from_the_data_folder(visual, ask, monkeypatch):
    nobody = person(None)
    said = lambda: ask(nobody, path="/name").json()  # noqa: E731
    assert said() == {"name": None}
    put = lambda text: tool.main(["--name", text, "--data-dir", str(visual)])  # noqa: E731
    assert put(" Zorvo Field ") == 0 and said() == {"name": "Zorvo Field"}
    assert [put(bad) for bad in ("x" * 41, "two\nlines")] == [1, 1] and said() == {"name": "Zorvo Field"}
    for bad in (b"two\nlines", b"\xff\xfe", b"y" * 500, b" "):
        settings.data_dir.joinpath(*project_view.NAME).write_bytes(bad)
        assert said() == {"name": None}
    settings.data_dir.joinpath(*project_view.NAME).write_bytes(b"\xef\xbb\xbfZorvo\r\n")  # written with an editor
    assert said() == {"name": "Zorvo"}
    monkeypatch.setattr(settings, "project_3d_view_enabled", False)
    assert said() == {"name": None}


def test_only_an_administrator_and_the_people_ticked_may_open_it(visual, ask):
    assert ask(ADMIN).json() == {"open": True, "may_set": True, "people": [{"id": "p2", "name": "Amos", "allowed": False}, {"id": "p1", "name": "Bina", "allowed": False}]}
    bina = person("p1")
    closed = {"open": False, "may_set": False, "people": []}
    assert ask(bina).json() == closed and ask(bina, path="/page").status_code == 404
    assert ask(bina, "PUT", "/people/p1", json={"allowed": True}).status_code == 403
    assert ask(ADMIN, "PUT", "/people/p1", json={"allowed": True}).json()["people"][1]["allowed"] is True
    assert ask(bina).json() == closed | {"open": True}  # and never the list of people
    got = ask(bina, path="/page")
    assert got.status_code == 200 and got.content == project_view.path().read_bytes()
    assert got.headers["content-type"].startswith("text/plain") and got.headers["x-content-type-options"] == "nosniff" and got.headers["cache-control"] == "no-store"
    assert ask(person("p2"), path="/page").status_code == 404
    ask(ADMIN, "PUT", "/people/p1", json={"allowed": False})
    assert ask(bina, path="/page").status_code == 404
    assert ask(ADMIN, "PUT", "/people/nobody", json={"allowed": True}).status_code == 404
    assert ask(person(None)).status_code == 401 == ask(person(None), path="/page").status_code


def test_without_the_file_with_an_unprepared_one_or_switched_off_there_is_none(visual, ask, monkeypatch):
    monkeypatch.setattr(settings, "project_3d_view_enabled", False)
    assert ask(ADMIN).json()["open"] is False and ask(ADMIN, path="/page").status_code == 404
    monkeypatch.setattr(settings, "project_3d_view_enabled", True)
    assert ask(ADMIN).json()["open"] is True
    project_view.path().write_text(VISUAL, encoding="utf-8")
    assert ask(ADMIN).json()["open"] is False and ask(ADMIN, path="/page").status_code == 404
    project_view.path().unlink()
    assert ask(ADMIN).json()["open"] is False


def box(kind: bytes, inside: bytes) -> bytes:
    return struct.pack(">I4s", len(inside) + 8, kind) + inside


def a_film(*kinds: bytes) -> bytes:
    """The parts of a film in the right order, with a word written beside it in three places; its pictures are invented bytes."""
    note = box(b"udta", b"made by Zorvo")
    tracks = b"".join(box(b"trak", box(b"tkhd", bytes(4)) + note + box(b"mdia", box(b"hdlr", bytes(8) + k + bytes(12) + b"Zorvo camera") + box(b"minf", note + box(b"stbl", box(b"stsd", bytes(58) + b"Zorvo packer".ljust(32)) + note)))) for k in kinds)
    return box(b"ftyp", b"isom") + box(b"moov", box(b"mvhd", bytes(4)) + tracks + note) + box(b"uuid", b"Zorvo") + box(b"mdat", b"0123456789")


def test_the_film_is_silent_says_nothing_beside_its_pictures_and_comes_in_parts_before_sign_in(visual, ask, monkeypatch):
    nobody = person(None)
    assert ask(nobody, path="/film").status_code == 204
    given = {"sound": a_film(b"vide", b"soun"), "none": a_film(), "cut": a_film(b"vide")[:-4], "pieces": a_film(b"vide") + box(b"moof", b""), "page": b"<!doctype html>", "good": a_film(b"vide")}
    for name, content in given.items():
        (visual / name).write_bytes(content)
        assert tool.main(["--film", str(visual / name), "--data-dir", str(visual)]) == (0 if name == "good" else 1), name
    got = ask(nobody, path="/film")
    assert (got.status_code, got.headers["content-type"], len(got.content)) == (200, "video/mp4", len(given["good"]))
    assert b"Zorvo" not in got.content and got.content.endswith(b"0123456789")
    part = ask(nobody, path="/film", headers={"Range": "bytes=-4"})
    assert (part.status_code, part.content) == (206, b"6789")
    kept = ask(nobody, path="/film", headers={"If-None-Match": f'"another", W/{got.headers["etag"]}'})
    assert (kept.status_code, kept.content, kept.headers["etag"], kept.headers["cache-control"]) == (304, b"", got.headers["etag"], "no-cache")
    assert ask(nobody, path="/film", headers={"If-None-Match": '"another"'}).status_code == 200
    monkeypatch.setattr(settings, "project_3d_view_enabled", False)
    assert ask(nobody, path="/film").status_code == 204
