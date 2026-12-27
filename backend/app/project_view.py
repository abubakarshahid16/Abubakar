"""THE PROJECT IN 3D ON THE DASHBOARD (owner, 27 Dec 2026): a visual made outside the app, shown behind one card.

THE VISUAL IS CLIENT MATERIAL: it stands only in the data folder (`FILE`, put there by `scripts/prepare_project_view.py`) and never enters
the repository. Without it, or with a file the tool did not prepare, there is no card.

IT IS NOT OUR CODE. The page shows it in a closed frame that has no part in the app's sign-in; the prepared file carries rules (`RULES`)
that let it load nothing from anywhere, and the app's own page (`frontend/index.html`, frame-src) lets no frame go to another address. The server hands it out as plain text, so that its address opened by itself runs nothing.

WHO MAY OPEN IT: administrators, and the people an administrator ticked (`project_view_people`). To anybody else it does not exist.
THE PICTURE OF THE SIGN-IN PAGE (`SIGN_IN_PICTURE`; owner, 27 Dec 2026) is one still picture of the same view, seen before anybody signed in:
it must hold no name, label, number or logo. Without it that page looks as before.

THE FILM (`FILM`; owner, 27 Dec 2026: "like a video") is a short silent loop of the same view, over the still pictures of the sign-in page and
the card. It is seen before sign-in too, so the same holds for it: no name, label, number or logo. Without it the still pictures stay.

THE PROJECT'S NAME (`NAME`; owner, 27 Dec 2026) stands on the sign-in page, the card and the page of the view. It is one line of text in
the data folder too: the repository is public and does not say it. It is the only word of a project that is shown before sign-in.

It is a concept picture: the guide inside the visual says so. Read only: no model, no network. The way-back switch: PROJECT_3D_VIEW_ENABLED.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from .access import AccessScope
from .config import settings
from .db import connect

FILE = ("project_view", "view.html")
SIGN_IN_PICTURE = ("project_view", "sign-in.jpg")
#: The wide still picture on the Dashboard card: only for who may open the view.
CARD_PICTURE = ("project_view", "card.jpg")
FILM = ("project_view", "film.mp4")
NAME = ("project_view", "name.txt")
#: Letters: it has to stand on one line of a phone.
NAME_MOST = 40
#: The first bytes of a JPEG picture, and the most it may weigh: the page before sign-in must open at once.
JPEG = b"\xff\xd8\xff"
PICTURE_MOST = 600_000
#: What stands at the fifth byte of an MP4 film, and the most it may weigh.
MP4 = b"ftyp"
FILM_MOST = 12_000_000
#: The first bytes of a prepared file; a visual without them is not shown.
MARK = b"<!doctype html><!-- prepared for the app: project view 1 -->"
#: What the visual may do: run its own parts and draw its own pictures. Nothing is loaded from, or sent to, any address.
RULES = (
    "default-src 'none'; script-src 'unsafe-inline' 'wasm-unsafe-eval' blob:; worker-src blob:; style-src 'unsafe-inline'; "
    "img-src data: blob:; font-src data:; media-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'"
)


def path() -> Path:
    return settings.data_dir.joinpath(*FILE)


def here() -> bool:
    if not settings.project_3d_view_enabled:
        return False
    try:
        with path().open("rb") as f:
            return f.read(len(MARK)) == MARK
    except FileNotFoundError:
        return False


def still(which: tuple[str, str]) -> Path | None:
    """`SIGN_IN_PICTURE` or `CARD_PICTURE`; None: there is none, it is no picture, or the view is switched off."""
    picture = settings.data_dir.joinpath(*which)
    if not settings.project_3d_view_enabled:
        return None
    try:
        with picture.open("rb") as f:
            return picture if f.read(len(JPEG)) == JPEG and picture.stat().st_size <= PICTURE_MOST else None
    except FileNotFoundError:
        return None


def film() -> Path | None:
    """The film; None: there is none, it is no film, or the view is switched off."""
    found = settings.data_dir.joinpath(*FILM)
    if not settings.project_3d_view_enabled:
        return None
    try:
        with found.open("rb") as f:
            return found if f.read(8)[4:] == MP4 and found.stat().st_size <= FILM_MOST else None
    except FileNotFoundError:
        return None


def a_name(text: str) -> str | None:
    """The one line as a name; None: it is empty, too long, or no plain line of text."""
    text = text.strip()
    return text if 0 < len(text) <= NAME_MOST and text.isprintable() else None


def name() -> str | None:
    """The project's name as this computer holds it; None: it holds none, or the view is switched off."""
    if not settings.project_3d_view_enabled:
        return None
    try:
        with settings.data_dir.joinpath(*NAME).open(encoding="utf-8-sig") as f:  # an editor may put a mark before the first letter
            return a_name(f.read(NAME_MOST * 4))
    except (OSError, UnicodeDecodeError):
        return None


def _table(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS project_view_people (user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, set_by TEXT, set_at TEXT NOT NULL)"
    )


def may_open(scope: AccessScope) -> bool:
    if scope.is_admin:
        return True
    if not scope.user_id:
        return False
    with connect() as conn:
        _table(conn)
        return conn.execute("SELECT 1 FROM project_view_people WHERE user_id = ?", (scope.user_id,)).fetchone() is not None


def people() -> list[dict]:
    """Every active account that is no administrator, and whether it may open the view: for an administrator only."""
    from .access import is_admin
    from .admin import is_test_account

    with connect() as conn:
        _table(conn)
        rows = conn.execute(
            "SELECT u.id, u.email, u.display_name, p.user_id IS NOT NULL AS allowed FROM users u LEFT JOIN project_view_people p ON p.user_id = u.id WHERE u.is_active = 1"
        ).fetchall()
    found = [
        {"id": r["id"], "name": str(r["display_name"] or r["email"]).strip(), "allowed": bool(r["allowed"])}
        for r in rows
        if not is_test_account(r["email"], r["display_name"]) and not is_admin(r["id"])
    ]
    return sorted(found, key=lambda p: (p["name"].casefold(), p["id"]))


def allow(user_id: str, allowed: bool, actor: str | None) -> bool:
    """Lets one person open the view, or takes it back. False: there is no such account."""
    with connect() as conn:
        _table(conn)
        if conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
            return False
        if allowed:
            conn.execute(
                "INSERT INTO project_view_people(user_id, set_by, set_at) VALUES (?,?,?) ON CONFLICT(user_id) DO NOTHING",
                (user_id, actor, datetime.now(UTC).isoformat(timespec="seconds")),
            )
        else:
            conn.execute("DELETE FROM project_view_people WHERE user_id = ?", (user_id,))
    return True
