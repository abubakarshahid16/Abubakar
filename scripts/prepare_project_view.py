"""Puts a 3D visual of the project into the app's data folder, ready to be shown (`app/project_view.py`).

    python scripts/prepare_project_view.py VISUAL.html --data-dir /path/to/data

The visual is client material: it goes from one place on this computer to the data folder, never into the repository. What is changed:
  * a film inside the file is left out (it can be most of its size);
  * the rules are added that let the visual load nothing from, and send nothing to, any address;
  * buttons that would mislead or do nothing in the app are hidden (`HIDDEN`): the film, the invented order of construction, full screen,
    the clock and the download.
The original is not touched.

    python scripts/prepare_project_view.py --sign-in-picture PICTURE.jpg --data-dir /path/to/data

puts one still picture behind the sign-in page. Everybody who opens the app sees it before signing in: it must hold no name, label,
number or logo. What a camera or a program wrote into the file (place, names, a small copy) is left out. Both can be put with one command.

    python scripts/prepare_project_view.py --card-picture PICTURE.jpg --data-dir /path/to/data

puts a wide picture on the Dashboard card (about 2200 by 640 dots, what matters right of the middle: the words stand at the left).

    python scripts/prepare_project_view.py --film FILM.mp4 --data-dir /path/to/data

lets a short film run over both pictures, again and again. It is seen before sign-in too: no name, label, number or logo in it. A film with
sound is refused; what a program wrote into the file beside the film is blanked out. Cut one with, for example:
    ffmpeg -i LONG.mp4 -ss 30 -t 5 -an -vf scale=1440:-2 -c:v libx264 -crf 30 -pix_fmt yuv420p -movflags +faststart FILM.mp4

    python scripts/prepare_project_view.py --name "PROJECT NAME" --data-dir /path/to/data

puts the project's name on that page and above the view. It is shown before sign-in too.
An earlier prepared file is kept beside the new one, with its time in its name.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from PIL import Image, ImageCms, ImageOps

from app.project_view import (
    CARD_PICTURE,
    FILE,
    FILM,
    FILM_MOST,
    JPEG,
    MARK,
    MP4,
    NAME,
    NAME_MOST,
    PICTURE_MOST,
    RULES,
    SIGN_IN_PICTURE,
    a_name,
)

#: An empty film: the visual asks for the address of its film and must find one.
NO_FILM = 'src="data:video/mp4;base64,AAAA"'
_FILM = re.compile(r'src="data:video/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=\s]*"')
_FILM_WORDS = re.compile(r"<p><b>Film</b>.*?</p>", re.S)
_DOCTYPE = re.compile(r"\s*<!doctype html[^>]*>", re.I)
#: A way out that the rules of a page do not cover; no visual needs it.
_CALLS = re.compile(r"RTCPeerConnection|RTCDataChannel", re.I)
HIDDEN = ("#vFilm", "#movieHome", "#fallbackFilm", '#modes button[data-i="1"]', "#play", "#vMax", "#full", "#download", ".localTime")


class NotAVisual(ValueError):
    """The file cannot be prepared; the words say why."""


def prepared(html: str) -> str:
    if not _DOCTYPE.match(html):
        raise NotAVisual("this is not a whole web page")
    if _CALLS.search(html):
        raise NotAVisual("it can open a call to another computer")
    body = _FILM_WORDS.sub("", _FILM.sub(NO_FILM, _DOCTYPE.sub("", html, count=1)))
    added = f'<meta http-equiv="Content-Security-Policy" content="{RULES}"><style>{",".join(HIDDEN)}{{display:none!important}}</style>'
    # before anything else, never at a "<head>" that is searched for (it can stand in a comment): the browser begins the head here by itself,
    # and rules hold only for what stands after them
    return MARK.decode() + added + body


def picture(source: Path) -> bytes:
    """The picture drawn anew: before sign-in anybody can read the file, so nothing that was written into it beside the picture may stay."""
    if not source.read_bytes().startswith(JPEG):
        raise NotAVisual("the picture is not a JPEG")
    with Image.open(source) as opened:
        upright, colours = ImageOps.exif_transpose(opened), opened.info.get("icc_profile")
        if colours:
            upright = ImageCms.profileToProfile(upright, ImageCms.ImageCmsProfile(io.BytesIO(colours)), ImageCms.createProfile("sRGB"), outputMode="RGB")
        clean = Image.new("RGB", upright.size)
        clean.paste(upright.convert("RGB"))
    out = io.BytesIO()
    clean.save(out, "JPEG", quality=88, progressive=True)
    if out.tell() > PICTURE_MOST:
        raise NotAVisual(f"the picture is larger than {PICTURE_MOST // 1000} KB")
    return out.getvalue()


def _boxes(whole: bytearray, start: int, end: int):
    """The parts of an MP4 file between two places: kind, where it stands, where its content begins, where it ends."""
    at = start
    while at < end:
        if end - at < 8:
            raise NotAVisual("the film is damaged")
        size, kind = struct.unpack(">I4s", whole[at : at + 8])
        inside = at + 8
        if size == 1 and end - at >= 16:
            size, inside = struct.unpack(">Q", whole[at + 8 : at + 16])[0], at + 16
        elif size == 0:
            size = end - at
        if size < inside - at or at + size > end:
            raise NotAVisual("the film is damaged")
        yield kind, at, inside, at + size
        at += size


#: What a film needs, level by level; every other part is blanked.
_KEPT = {
    None: (b"ftyp", b"moov", b"mdat"),
    b"moov": (b"mvhd", b"trak"),
    b"trak": (b"tkhd", b"edts", b"mdia"),
    b"edts": (b"elst",),
    b"mdia": (b"mdhd", b"hdlr", b"minf"),
    b"minf": (b"vmhd", b"dinf", b"stbl"),
    b"stbl": (b"stsd", b"stts", b"stss", b"ctts", b"cslg", b"stsc", b"stsz", b"stz2", b"stco", b"co64", b"sdtp", b"sgpd", b"sbgp"),
}


def _blank(whole: bytearray, start: int, end: int, stop: int) -> None:
    end = min(end, stop)
    if start < end:
        whole[start:end] = bytes(end - start)


def film(source: Path) -> bytes:
    """The film without sound, and without what was written into the file beside it: such a part is blanked where it stands, so the film stays whole."""
    whole = bytearray(source.read_bytes())
    if whole[4:8] != MP4:
        raise NotAVisual("the film is not an MP4")
    if len(whole) > FILM_MOST:
        raise NotAVisual(f"the film is larger than {FILM_MOST // 1_000_000} MB")
    tracks = []

    def clean(within: bytes | None, start: int, end: int) -> None:
        for kind, at, inside, stop in _boxes(whole, start, end):
            if kind in (b"moof", b"mvex"):
                raise NotAVisual("the film is kept in pieces; save it as one whole MP4")
            if kind not in _KEPT[within]:
                whole[at + 4 : at + 8] = b"free"
                whole[inside:stop] = bytes(stop - inside)
            elif kind in _KEPT:
                clean(kind, inside, stop)
            elif kind == b"hdlr":
                tracks.append(bytes(whole[inside + 8 : inside + 12]))
                _blank(whole, inside + 24, stop, stop)  # the name of the program or camera
            elif kind == b"stsd":
                _blank(whole, inside + 58, inside + 90, stop)  # the name of the packer

    clean(None, 0, len(whole))
    if tracks != [b"vide"]:
        raise NotAVisual("the film must hold one picture track and no sound")
    return bytes(whole)


def put(ready: bytes, data_dir: Path, name: tuple[str, str]) -> Path:
    if not data_dir.is_dir():
        raise NotAVisual(f"there is no folder {data_dir}")
    target = data_dir.joinpath(*name)
    target.parent.mkdir(exist_ok=True)
    new = target.with_suffix(".new")
    new.write_bytes(ready)
    if target.exists():
        os.link(target, target.with_name(f"{target.stem}-before-{time.strftime('%Y%m%d-%H%M%S')}{target.suffix}"))
    new.replace(target)
    return target


def main(argv: list[str] | None = None) -> int:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("visual", type=Path, nargs="?")
    ask.add_argument("--sign-in-picture", type=Path)
    ask.add_argument("--card-picture", type=Path)
    ask.add_argument("--film", type=Path)
    ask.add_argument("--name")
    ask.add_argument("--data-dir", type=Path, required=True)
    said = ask.parse_args(argv)
    if not (said.visual or said.sign_in_picture or said.card_picture or said.film or said.name):
        ask.error("give a visual, a picture, a film or a name")
    try:
        # both are read and checked before anything is put
        ready = [(FILE, prepared(said.visual.read_text(encoding="utf-8")).encode("utf-8"))] if said.visual else []
        ready += [(SIGN_IN_PICTURE, picture(said.sign_in_picture))] if said.sign_in_picture else []
        ready += [(CARD_PICTURE, picture(said.card_picture))] if said.card_picture else []
        ready += [(FILM, film(said.film))] if said.film else []
        if said.name:
            line = a_name(said.name)
            if line is None:
                raise NotAVisual(f"the name is no plain line of at most {NAME_MOST} letters")
            ready.append((NAME, line.encode("utf-8")))
        for name, content in ready:
            print(f"Ready: {put(content, said.data_dir, name)} ({len(content) / 1e6:.1f} MB)")
    except (NotAVisual, OSError, UnicodeDecodeError, ImageCms.PyCMSError) as exc:
        print(f"NOT DONE: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
