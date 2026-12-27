"""What a test puts on `sys.path` must not reach the next test (see `_import_path_is_put_back` in conftest.py)."""

from __future__ import annotations

import sys

LEFT_BEHIND = "/made-up/folder/left/on/the/path"


def test_1_a_test_leaves_a_folder_first_on_the_path():
    sys.path.insert(0, LEFT_BEHIND)
    assert sys.path[0] == LEFT_BEHIND


def test_2_the_next_test_does_not_see_it():
    assert LEFT_BEHIND not in sys.path
