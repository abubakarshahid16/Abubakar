"""Functions a helper process runs in `test_app_speed_reading_process.py` (a child finds a function by its module's name)."""

import os
import time


class Odd(Exception):
    def __init__(self, first, second):  # does not survive pickling as itself
        super().__init__(f"{first} {second}")


def where(*, word="x"):
    from app.config import settings

    return {
        "pid": os.getpid(),
        "word": word,
        "db": str(settings.db_path),
        "nice": os.nice(0),
    }


def refuse():
    raise ValueError("a plain refusal")


def refuse_oddly():
    raise Odd("an odd", "refusal")


def die(*_):
    os._exit(9)


def slow(seconds):
    time.sleep(seconds)
    return "done"


def busy(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        sum(range(500))
    return "done"
