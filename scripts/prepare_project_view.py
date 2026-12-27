"""Puts a 3D visual of the project into the app's data folder, ready to be shown (`app/project_view.py`).

    python scripts/prepare_project_view.py VISUAL.html --data-dir /path/to/data

The visual is client material: it goes from one place on this computer to the data folder, never into the repository. What is changed:
  * a film inside the file is left out (it can be most of its size);
  * the rules are added that let the visual load nothing from, and send nothing to, any address;
  * buttons that would mislead or do nothing in the app are hidden (`HIDDEN`): the film, the invented order of construction, full screen,
    the clock and the download.
The original is not touched. An earlier prepared file is kept beside the new one, with its time in its name.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.project_view import FILE, MARK, RULES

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


def put(source: Path, data_dir: Path) -> tuple[Path, int, int]:
    if not data_dir.is_dir():
        raise NotAVisual(f"there is no folder {data_dir}")
    html = source.read_text(encoding="utf-8")
    ready = prepared(html).encode("utf-8")
    target = data_dir.joinpath(*FILE)
    target.parent.mkdir(exist_ok=True)
    new = target.with_suffix(".new")
    new.write_bytes(ready)
    if target.exists():
        os.link(target, target.with_name(f"view-before-{time.strftime('%Y%m%d-%H%M%S')}.html"))
    new.replace(target)
    return target, source.stat().st_size, len(ready)


def main(argv: list[str] | None = None) -> int:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("visual", type=Path)
    ask.add_argument("--data-dir", type=Path, required=True)
    said = ask.parse_args(argv)
    try:
        target, before, after = put(said.visual, said.data_dir)
    except (NotAVisual, OSError, UnicodeDecodeError) as exc:
        print(f"NOT DONE: {exc}", file=sys.stderr)
        return 1
    print(f"Ready: {target} ({after / 1e6:.1f} MB, from {before / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
