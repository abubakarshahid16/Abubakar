"""The suite's own weight never stops the process in the middle of a timing test (24 Dec 2026; `conftest.pytest_collection`)."""

from __future__ import annotations

import gc
import weakref


def test_what_collection_made_is_set_apart_and_the_collector_still_works(request):
    assert gc.isenabled()
    assert gc.get_freeze_count() > 0
    walked = {id(o) for o in gc.get_objects()}
    assert id(request.session.items) not in walked, (
        "a full collection would walk every collected test again"
    )

    class Kept:
        pass

    a, b = Kept(), Kept()
    a.other, b.other = b, a
    gone = weakref.ref(a)
    del a, b
    gc.collect()
    assert gone() is None, "what a test makes itself is still collected"
