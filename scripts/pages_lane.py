"""The fast lane of the installer (owner, 26 Dec 2026): does an update change ONLY files the pages are made of?

  python scripts/pages_lane.py decide <repo> <live commit> <new commit>      exit 0 PAGES ONLY, 10 FULL WAY, 1 error (= full way)

The page server gives out `frontend/` of the live folder as it stands, so such an update needs no stop of the app and no database backup. The
answer comes from the difference of the two commits and from nothing else: there is no switch, variable or list outside this file that turns a
FULL WAY into PAGES ONLY. Whatever is not known here to be a page file means the full way, and so does every doubt."""

from __future__ import annotations

import re
import subprocess
import sys

PAGES_ONLY, ERROR, FULL_WAY = 0, 1, 10
#: What the page server hands to the browser. Tests lie beside the pages and are handed to nobody.
PAGE_FILE = re.compile(r"frontend/(?:index\.html|(?:src|public)/[^\n]+\.(?:tsx?|css|json|svg|png|woff2|txt))")
#: Page files that are more than a page: how a tab learns that its pages are old, and lists the server writes for the pages.
NOT_ALONE = re.compile(r"frontend/src/(?:hooks/useFreshPages\.|(?:[^\n]*/)?generated/|[^\n]*\.generated\.)|[^\n]*package[^\n/]*\.json$|[^\n]*tsconfig[^\n/]*$")
FULL_HASH = re.compile(r"[0-9a-f]{40}")
PLAIN_FILE = {"100644", "000000"}  # 000000 = no file on that side: added or removed


def _git(repo: str, *args: str) -> bytes:
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, timeout=60).stdout


def reasons_for_the_full_way(repo: str, live: str, new: str) -> list[str]:
    """Empty only when every changed path is a plain page file; else one line for each thing that needs the full way."""
    if not (FULL_HASH.fullmatch(live) and FULL_HASH.fullmatch(new)):
        return ["both commits must be given as full hashes"]
    if live == new:
        return ["nothing to install: the two commits are the same"]
    if subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", live, new], capture_output=True, timeout=60).returncode != 0:
        return ["the new commit does not stand on the live one"]
    # No rename guessing: a moved file is one removed and one added path, and both are looked at.
    fields = _git(repo, "diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-ext-diff", live, new).decode("utf-8", "surrogateescape").split("\0")
    if len(fields) < 3 or len(fields) % 2 == 0:
        return ["the difference could not be read"]
    out = []
    for head, path in zip(fields[0:-1:2], fields[1:-1:2], strict=True):
        old_mode, new_mode, _old, _new, status = head.lstrip(":").split(" ")
        if status not in {"A", "M", "D"} or not {old_mode, new_mode} <= PLAIN_FILE:
            out.append(f"not a plain change of a plain file: {path!a}")
        elif not PAGE_FILE.fullmatch(path) or ".." in path.split("/"):
            out.append(f"not a page file: {path!a}")
        elif NOT_ALONE.match(path):
            out.append(f"more than a page: {path!a}")
        elif status == "D" and path == "frontend/index.html":
            out.append("the start page is removed")
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[0] != "decide":
        print(__doc__)
        return ERROR
    try:
        why = reasons_for_the_full_way(*argv[1:])
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        print(f"FULL WAY: the difference could not be read ({type(exc).__name__})")
        return ERROR
    if why:
        print("\n".join(f"FULL WAY: {line}" for line in why[:20]))
        return FULL_WAY
    print("PAGES ONLY")
    return PAGES_ONLY


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
