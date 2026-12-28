"""Minimal Gmail API client used by the query worker.

The client is injectable and does not log tokens or message bodies. Tests use a
fake transport; no real Gmail request is made by the test suite.
"""

from __future__ import annotations

import base64
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any

import httpx

from . import docx_signs
from .technical_queries import require_enabled

BASE = "https://gmail.googleapis.com/gmail/v1/users/me"


@dataclass(frozen=True)
class GmailMessage:
    provider_message_id: str
    thread_id: str | None
    from_address: str
    to_addresses: list[str]
    cc_addresses: list[str]
    subject: str
    body: str
    received_at: str | None
    attachments: list[dict[str, Any]]
    label_ids: tuple[str, ...] = ()


class GmailApiClient:
    def __init__(self, access_token: str, transport: Callable[..., Any] | None = None):
        if not access_token:
            raise ValueError("an access token is required")
        self._token = access_token
        self._transport = transport

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._token}"}
        if self._transport is None:
            require_enabled()  # a real Gmail call only while the feature's switch is on
        if self._transport:
            response = self._transport(method, BASE + path, headers=headers, **kwargs)
        else:
            response = httpx.request(
                method,
                BASE + path,
                headers=headers,
                timeout=30,
                follow_redirects=False,
                trust_env=False,
                **kwargs,
            )
        response.raise_for_status()
        return response.json()

    def history(self, start_history_id: str, label_id: str | None = None) -> list[str]:
        return self.history_delta(start_history_id, label_id)[0]

    def history_delta(
        self, start_history_id: str, label_id: str | None = None
    ) -> tuple[list[str], str]:
        ids: list[str] = []
        page_token: str | None = None
        seen_tokens: set[str] = set()
        current_history_id = start_history_id
        while True:
            params = {
                "startHistoryId": start_history_id,
                "historyTypes": ["messageAdded", "labelAdded"],
            }
            if label_id:
                params["labelId"] = label_id
            if page_token:
                params["pageToken"] = page_token
            payload = self._request("GET", "/history", params=params)
            if payload.get("historyId"):
                current_history_id = str(payload["historyId"])
            for item in payload.get("history", []):
                for category in ("messagesAdded", "labelsAdded"):
                    for added in item.get(category, []):
                        message = added.get("message") or {}
                        if message.get("id"):
                            ids.append(str(message["id"]))
            next_token = payload.get("nextPageToken")
            if not next_token:
                break
            if next_token in seen_tokens:
                raise RuntimeError("Gmail history pagination did not advance")
            page_token = str(next_token)
            seen_tokens.add(page_token)
        return list(dict.fromkeys(ids)), current_history_id

    def message(self, message_id: str) -> GmailMessage:
        payload = self._request(
            "GET", f"/messages/{message_id}", params={"format": "full"}
        )
        self._fetch_large_text(message_id, payload.get("payload") or {})
        return normalize_message(payload)

    def _fetch_large_text(self, message_id: str, part: dict[str, Any]) -> None:
        """A very large text is not in the message: Gmail names it by an id, as it does a file, and it is fetched and put in its place (E13,
        28 Dec 2026: the question came in empty). A text Gmail does not have is said in the mail; any other failure is the message's own,
        which is tried again."""
        for child in part.get("parts") or []:
            self._fetch_large_text(message_id, child)
        body = part.get("body") or {}
        if str(part.get("mimeType", "")).lower() not in {"text/plain", "text/html"} or part.get("filename") or body.get("data") or not body.get("attachmentId"):
            return
        try:
            text = _in_its_letters(self.attachment(message_id, body["attachmentId"]), _headers(part).get("content-type", ""))
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (400, 404, 410):
                raise
            text = ""
        part["body"] = {**body, "data": base64.urlsafe_b64encode((text if text.strip() else TEXT_NOT_READ).encode()).decode()}

    def profile(self) -> dict[str, Any]:
        return self._request("GET", "/profile")

    def labels(self) -> list[dict[str, Any]]:
        payload = self._request("GET", "/labels")
        return [
            label for label in payload.get("labels", []) if label.get("type") == "user"
        ]

    def list_message_ids(self, label_id: str, *, limit: int = 5000) -> list[str]:
        ids: list[str] = []
        page_token: str | None = None
        seen_tokens: set[str] = set()
        while True:
            params: dict[str, Any] = {"labelIds": [label_id], "maxResults": 500}
            if page_token:
                params["pageToken"] = page_token
            payload = self._request("GET", "/messages", params=params)
            ids.extend(
                str(item["id"])
                for item in payload.get("messages", [])
                if item.get("id")
            )
            if len(ids) > limit:
                raise RuntimeError(
                    "too many labelled messages for initial import; narrow the Gmail label"
                )
            next_token = payload.get("nextPageToken")
            if not next_token:
                return list(dict.fromkeys(ids))
            if next_token in seen_tokens:
                raise RuntimeError("Gmail message pagination did not advance")
            page_token = str(next_token)
            seen_tokens.add(page_token)

    def raw_message(self, message_id: str) -> bytes:
        payload = self._request(
            "GET", f"/messages/{message_id}", params={"format": "raw"}
        )
        encoded = payload.get("raw") or ""
        if not encoded:
            raise ValueError("Gmail did not return the original message")
        return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))

    def attachment(self, message_id: str, attachment_id: str) -> bytes:
        payload = self._request(
            "GET", f"/messages/{message_id}/attachments/{attachment_id}"
        )
        return base64.urlsafe_b64decode(
            (payload.get("data") or "") + "=" * (-len(payload.get("data") or "") % 4)
        )

    def send_raw(
        self, raw: bytes, thread_id: str | None = None, *, mailbox_address: str | None = None, test_address: str | None = None,
        still: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Send one finished message TO THIS MAILBOX ITSELF (owner, 26 Nov 2026) or to the one stored test address (owner, 22 Dec 2026),
        and nowhere else. Whoever calls it: both switches must be on, and the bytes are read back against the address Google gives for this
        very token and `test_address`, so a message to any other address (or with a Cc or Bcc) is refused before the send request. With a
        `test_address` the caller also names the mailbox it means (`mailbox_address`), and a token of any other account sends nothing.
        Raises `NotSent` for every stop before that request; any other error means the request was made."""
        from . import technical_query_send

        technical_query_send.require_on()
        try:
            own = str(self.profile().get("emailAddress") or "")
        except (httpx.HTTPError, ValueError) as exc:
            raise technical_query_send.NotSent(
                "Gmail could not be reached, so nothing was sent. Try again in a moment."
            ) from exc
        if test_address is not None and own.lower() != str(mailbox_address or "").lower():
            raise technical_query_send.NotSent("Nothing was sent: Google answered for a different mailbox. Connect it again.")
        # read again after Google's own answer, right before the send request: cleared or changed meanwhile sends nothing
        if test_address is not None and technical_query_send.test_address() != test_address:
            raise technical_query_send.NotSent("Nothing was sent: the test address was changed. Reload the page.")
        technical_query_send.require_on()  # the switch and the approval too: that answer may have taken half a minute
        if still is not None and not still():
            raise technical_query_send.NotSent("Nothing was sent: the approval of this reply was taken back. Reload the page.")
        technical_query_send.check_bytes(raw, own, test_address)
        body = {"raw": base64.urlsafe_b64encode(raw).decode("ascii")}
        if thread_id:
            body["threadId"] = thread_id
        return self._request("POST", "/messages/send", json=body)

    def send_check(self, raw: bytes, *, mailbox_address: str, still: Callable[[], bool]) -> dict[str, Any]:
        """Send one finished reply to COMPANY's own engineer for a check (owner, 25 Dec 2026) and nowhere else: whoever calls it, the bytes are read back
        against the one stored address right before the request (`technical_query_check_mail.check_bytes`), and a token of another mailbox sends nothing."""
        from . import technical_query_check_mail
        from .technical_query_send import NotSent

        try:
            own = str(self.profile().get("emailAddress") or "")
        except (httpx.HTTPError, ValueError) as exc:
            raise NotSent(technical_query_check_mail.OFFLINE) from exc
        if not own or own.lower() != mailbox_address.lower():
            raise NotSent("Google answered for a different mailbox")
        if not still():
            raise NotSent("the reply changed or was decided meanwhile")
        technical_query_check_mail.check_bytes(raw)
        return self._request("POST", "/messages/send", json={"raw": base64.urlsafe_b64encode(raw).decode("ascii")})

    def thread_message_ids(self, thread_id: str) -> list[str]:
        payload = self._request("GET", f"/threads/{thread_id}", params={"format": "minimal"})
        return [str(m["id"]) for m in payload.get("messages", []) if m.get("id")]

    def watch(self, topic_name: str, label_id: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/watch",
            json={
                "topicName": topic_name,
                "labelIds": [label_id],
                "labelFilterBehavior": "INCLUDE",
            },
        )

def _headers(payload: dict[str, Any]) -> dict[str, str]:
    return {
        str(h.get("name", "")).lower(): str(h.get("value", ""))
        for h in payload.get("headers", [])
    }


def _decode(data: str | None) -> str:
    if not data:
        return ""
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode(
        "utf-8", errors="replace"
    )


OTHER_NOT_READ = "[The formatted version of this e-mail is very large and could not be read. Open the e-mail itself.]"
TEXT_NOT_READ = "[The text of this e-mail is very large and could not be read. Open the e-mail itself.]"


def _in_its_letters(data: bytes, content_type: str) -> str:
    """A text fetched as a file, in the letters its own header names where it is not UTF-8."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        named = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", content_type, re.IGNORECASE)
        try:
            return data.decode(named[1] if named else "utf-8", errors="replace")
        except LookupError:  # a name nobody knows
            return data.decode("utf-8", errors="replace")


#: A plain version that holds less than this share of the words of the other version is not the same text ("please view this in HTML").
SAME_TEXT = 0.6


def _words(text: str) -> Counter[str]:
    """The words and numbers of a text, each as often as it stands there; a link's address is not a word anybody reads."""
    return Counter(re.findall(r"\w+", re.sub(r"<?(?:https?|mailto|cid):[^\s>]*>?", " ", text.casefold())))


def _holds(plain: str, rich: str) -> bool:
    said, other = _words(plain), _words(rich)
    return sum(w in said for w in other) >= SAME_TEXT * len(other)


ONLY_THERE = "[Only in the formatted version of this e-mail:]"
CROSSED_THERE = "[Words are crossed out in the formatted version of this e-mail and stand here as if they were not. Open the e-mail itself.]"
MORE_THERE = "[More stands in the formatted version of this e-mail and is not given here. Open the e-mail itself.]"


def _with_the_rest(plain: str, rich: str) -> str:
    """The plain version with the lines that only the other one holds under it: a table left out of the plain text. Where these may be
    COMPANY's own words, it is only said that there is more."""
    from .technical_query_company_words import mail, may_be_company

    said, more, title, near = _words(plain), [], False, False
    for line in rich.split("\n"):
        words = _words(line)
        title = title or (may_be_company(line) and not re.match(r"\W*(?:dear\b|(?:to|attn)\s*:)", line, re.IGNORECASE))
        if any(said[w] < n for w, n in words.items()):
            more.append(line)
            near = title
        else:
            said.subtract(words)
    if not more:
        return plain
    return plain.rstrip() + "\n\n" + (MORE_THERE if near or mail(rich) != rich else "\n".join([ONLY_THERE, *more]))


def _body(part: dict[str, Any]) -> str:
    """The words of an e-mail. Of two versions of one text (multipart/alternative) the plain one, with what only the other
    one says under it, unless the other says clearly more or crosses words out, which plain text cannot show. Parts that stand one after the other are all read: a scanner's plain footer once
    replaced the whole question, which was in HTML."""
    mime = str(part.get("mimeType", "")).lower()
    if mime == "text/plain":
        return _decode((part.get("body") or {}).get("data"))
    if mime == "text/html":
        return "" if part.get("filename") else visible(_decode((part.get("body") or {}).get("data")))
    children = part.get("parts", [])
    if mime != "multipart/alternative":
        said = [text for child in children if (text := _body(child)).strip()]
        return "".join(text if n == 0 or said[n - 1].endswith("\n") else "\n" + text for n, text in enumerate(said))
    plain = rich = ""
    for child in children:
        text = _body(child)
        if str(child.get("mimeType", "")).lower() == "text/plain":
            plain = plain or text
        else:
            rich = text or rich  # the last version is the fullest one
    if plain.strip() and TEXT_NOT_READ in rich:  # the version that came is read, and it is said that the other did not come
        rest = rich.replace(TEXT_NOT_READ, "").strip()
        if plain.strip() != TEXT_NOT_READ:
            return (_with_the_rest(plain, rest) if rest else plain).rstrip() + "\n\n" + OTHER_NOT_READ
        if not rest:
            return plain
    if plain.strip():
        from .technical_query_company_words import mail

        struck = docx_signs.STRUCK in rich
        # a box of COMPANY's ends at an empty line, which only the plain version keeps
        if _hides(plain, rich) or (_holds(plain, rich) and (not struck or mail(plain) != plain)):
            return _with_the_rest(plain, rich) + ("\n" + CROSSED_THERE if struck else "")
    return rich or plain


def _hides(plain: str, rich: str) -> bool:
    """COMPANY's own answer, pasted into the mail, would stay in the other version and not in the plain one: then the plain one is read,
    for that answer never reaches the AI that writes."""
    from .technical_query_company_words import shows_answer

    return shows_answer(rich) and not shows_answer(plain)


_VOID = {"br", "hr", "img", "input", "meta", "link", "col", "area", "base", "wbr", "source", "embed", "param", "track"}
_LINES = {"p", "div", "br", "li", "table", "blockquote", "hr", "h1", "h2", "h3", "h4", "h5", "h6"}
_UNSEEN = {"script", "style", "head", "title"}
#: Tags inside tags are followed this deep; what stands deeper is kept, beside the others.
_DEEPEST = 200


class _Tree(HTMLParser):
    """An e-mail's HTML as nested [tag, attributes, children]; a forgotten end tag of a cell or row is made good."""

    def __init__(self, crossed: dict[str, str]) -> None:
        super().__init__(convert_charrefs=True)
        self.crossed = crossed
        self.root: list[Any] = ["", {}, []]
        self.open = [self.root]

    def _close(self, tags: set[str], within: set[str]) -> None:
        for n in range(len(self.open) - 1, 0, -1):
            if self.open[n][0] in tags:
                del self.open[n:]
                return
            if self.open[n][0] in within:
                return

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"td", "th"}:
            self._close({"td", "th"}, {"tr", "table"})
        elif tag == "tr":
            self._close({"tr"}, {"table"})
        node = [tag, dict(attrs), []]
        look = str(node[1].get("style") or "")
        if "text-decoration" not in look.lower() and any(self.crossed.get(k) in {"", tag} for k in str(node[1].get("class") or "").lower().split()):
            node[1]["style"] = look + ";text-decoration:line-through"
        self.open[-1][2].append(node)
        if tag not in _VOID and len(self.open) < _DEEPEST:
            self.open.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.open[-1][2].append([tag, dict(attrs), []])

    def handle_endtag(self, tag: str) -> None:
        self._close({tag}, {"table"} if tag != "table" else set())

    def handle_data(self, data: str) -> None:
        self.open[-1][2].append(data)


def _tidy(text: str) -> str:
    """A line's spaces to one, no empty lines."""
    return "\n".join(line for raw in text.split("\n") if (line := " ".join(raw.split())))


def _said(node: list[Any]) -> str:
    tag, attrs, children = node
    if tag in _UNSEEN:
        return ""
    if tag == "tr":
        return "\n" + _row([_tidy(c if isinstance(c, str) else _said(c)) for c in children if not isinstance(c, str) or c.strip()]) + "\n"
    text = ""
    for child in children:
        if isinstance(child, str):
            text += " ".join(child.split("\n")) if tag != "pre" else child
        elif child[0] == "sup":  # a raised number after a digit is a power, never one more digit
            up = _said(child)
            text += docx_signs.power(up, text)
        else:
            text += _said(child)
    if (tag in {"s", "strike", "del"} or "line-through" in str(attrs.get("style") or "").lower()) and docx_signs.STRUCK not in text:
        text = "\n".join(docx_signs.crossed_out(line) if line.strip() else line for line in text.split("\n"))
    return f"\n{text}\n" if tag in _LINES else text


def _row(cells: list[str]) -> str:
    """The cells of a row side by side, an empty one in between kept. A table that only lays out the page holds whole texts: one under the other."""
    while cells and not cells[-1]:
        cells.pop()
    if sum(bool(c) for c in cells) < 2 or any(c.count("\n") > 5 or " | " in c for c in cells):
        return "\n".join(c for c in cells if c)
    return " | ".join(" ".join(c.split()) for c in cells)


def _crossed_classes(html: str) -> dict[str, str]:
    """{style class: the tag it is for, or none} of the classes that cross words out in an e-mail; the last rule of a class counts."""
    found: dict[str, str] = {}
    for block in re.split(r"<style", html, flags=re.IGNORECASE)[1:]:
        for rule in block.lower().split("</style", 1)[0].split("}"):
            names, _, look = rule.partition("{")
            for name in names.split(",") if "text-decoration" in look else []:
                tag, dot, kind = name.split(">")[-1].strip().partition(".")
                if dot and re.fullmatch(r"[\w-]+", kind) and re.fullmatch(r"\w*", tag):
                    if "line-through" in look:
                        found[kind] = tag
                    else:
                        found.pop(kind, None)
    return found


def visible(html: str) -> str:
    """What a reader sees of an e-mail in HTML: a line for each paragraph and table row, crossed-out words said to be so."""
    tree = _Tree(_crossed_classes(html))
    tree.feed(html)
    tree.close()
    return _tidy(_said(tree.root))


def inline_picture(part: dict[str, Any]) -> bool:
    """A picture shown INSIDE the mail body (a signature logo, a banner): it has a Content-ID the body refers to as "cid:" and is not
    sent as an attachment. Counted apart on the query, never uploaded or read; which of them may be a sketch and not a signature is said by
    `technical_query_unread.sketches`."""
    headers = _headers(part)
    disposition = headers.get("content-disposition", "").strip().lower()
    return (
        str(part.get("mimeType", "")).lower().startswith("image/")
        and bool(headers.get("content-id"))
        and not disposition.startswith("attachment")
    )


def normalize_message(payload: dict[str, Any]) -> GmailMessage:
    headers = _headers(payload.get("payload") or {})
    attachments: list[dict[str, Any]] = []
    stack = list((payload.get("payload") or {}).get("parts", []))
    while stack:
        part = stack.pop()
        body = part.get("body") or {}
        # a picture pasted into the text may have no file name: it is named here, or nobody would know of it
        name = part.get("filename") or ("picture in the e-mail" if inline_picture(part) else "")
        if name:
            attachments.append(
                {
                    "filename": name,
                    "media_type": part.get("mimeType", "application/octet-stream"),
                    "size_bytes": int(body.get("size", 0)),
                    "attachment_id": body.get("attachmentId"),
                    "inline_data": body.get("data"),
                    "inline_picture": inline_picture(part),
                }
            )
        stack.extend(part.get("parts", []))
    received_at = None
    if payload.get("internalDate"):
        received_at = (
            datetime.fromtimestamp(int(payload["internalDate"]) / 1000, UTC)
            .isoformat()
            .replace("+00:00", "Z")
        )
    elif headers.get("date"):
        try:
            received_at = (
                parsedate_to_datetime(headers["date"])
                .astimezone(UTC)
                .isoformat()
                .replace("+00:00", "Z")
            )
        except (TypeError, ValueError, OverflowError):
            received_at = None
    return GmailMessage(
        provider_message_id=str(payload["id"]),
        thread_id=payload.get("threadId"),
        from_address=headers.get("from", ""),
        to_addresses=[x.strip() for x in headers.get("to", "").split(",") if x.strip()],
        cc_addresses=[x.strip() for x in headers.get("cc", "").split(",") if x.strip()],
        subject=headers.get("subject", "(no subject)"),
        body=_body(payload.get("payload") or {}),
        received_at=received_at,
        attachments=attachments,
        label_ids=tuple(payload.get("labelIds") or []),
    )
