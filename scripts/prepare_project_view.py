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

    python scripts/prepare_project_view.py --name "PROJECT NAME" --data-dir /path/to/data

puts the project's name on that page and above the view. It is shown before sign-in too.
An earlier prepared file is kept beside the new one, with its time in its name.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from PIL import Image, ImageCms, ImageOps

from app.project_view import (
    CARD_PICTURE,
    FILE,
    JPEG,
    MARK,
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
    ask.add_argument("--name")
    ask.add_argument("--data-dir", type=Path, required=True)
    said = ask.parse_args(argv)
    if not (said.visual or said.sign_in_picture or said.card_picture or said.name):
        ask.error("give a visual, a picture or a name")
    try:
        # both are read and checked before anything is put
        ready = [(FILE, prepared(said.visual.read_text(encoding="utf-8")).encode("utf-8"))] if said.visual else []
        ready += [(SIGN_IN_PICTURE, picture(said.sign_in_picture))] if said.sign_in_picture else []
        ready += [(CARD_PICTURE, picture(said.card_picture))] if said.card_picture else []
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
