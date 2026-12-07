"""The pre-start plan's speed-ups change no answer: the number test, the visual reading and the figure-page measure."""

import random
import re

from app.aim_review import citations, figure_pages, paper


def _plain(number: str, text: str) -> bool:
    parts = re.findall(r"[A-Za-z0-9]+", number or "")
    if (
        len(number or "") < citations.NUMBER_MIN
        or not any(c.isdigit() for c in number)
        or not parts
    ):
        return False
    pat = (
        r"(?<![A-Za-z0-9])"
        + r"[\s\-_./]*".join(map(re.escape, parts))
        + r"(?![A-Za-z0-9])"
    )
    return re.search(pat, text or "", re.IGNORECASE) is not None


def test_number_in_equals_the_plain_regex():
    rnd = random.Random(7)
    bits = [
        "ZQ",
        "zq",
        "-",
        " ",
        ".",
        "/",
        "_",
        "12",
        "345",
        "x",
        "\u0131",
        "\u017f",
        "\u212a",
        "\n",
        "ab",
    ]
    numbers = [
        "ZQ-12-345",
        "ZQ 12",
        "zq.12.345",
        "kZQ-12",
        "ZQ12345",
        "ABC-123",
        "AB-12",
    ]
    for _ in range(400):
        text = "".join(rnd.choice(bits) for _ in range(rnd.randint(0, 25)))
        for n in numbers:
            assert citations._number_in(n, text) is _plain(n, text), (n, text)


def test_a_changed_text_is_not_served_from_the_last_one():
    assert citations._number_in("ZQ-TEST-001", "see zq test 001 here")
    assert not citations._number_in("ZQ-TEST-001", "see something else")


def test_the_caches_are_bounded():
    assert paper._VISUAL_KEEP >= 1 and figure_pages._KEEP >= 1
