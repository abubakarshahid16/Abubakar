"""Shared helpers for the "stays linear" timing guards (not a test file).

A single wall-clock reading with a tight limit fails on a loaded CI runner although the code is linear. Two measures:
  1. warm up once, then take the BEST of several runs (noise only ever adds time);
  2. a generous absolute ceiling (catches catastrophic backtracking) AND a scaling check: input x10 must take less than
     x30 the time (quadratic work gives about x100). The small run is floored so a microsecond reading cannot make the ratio noisy.
"""

from __future__ import annotations

import time

CEILING = 3.0  # seconds, absolute; the old limits were 1 to 2 s on a quiet Mac
GROWTH = 30  # input x10 may take at most x30 time (linear is about x10, quadratic about x100)
FLOOR = 0.01  # seconds; the small run is counted as at least this when the ratio is taken


def best_of(fn, runs: int = 3) -> float:
    """Run fn once to warm up (caches, lazy imports), then return the fastest of `runs` timed runs, in seconds."""
    fn()
    best = float("inf")
    for _ in range(runs):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)
    return best


def assert_linear(run, small, big, label="", ceiling: float = CEILING, runs: int = 3) -> tuple[float, float]:
    """run(size) does the work for an input of that size. Fails above the ceiling or when big (10x small) takes over 30x."""
    t_small = best_of(lambda: run(small), runs)
    t_big = best_of(lambda: run(big), runs)
    assert t_big < ceiling, (label, "ceiling", round(t_big, 3))
    assert t_big < GROWTH * max(t_small, FLOOR), (label, "grows faster than linear", round(t_small, 4), round(t_big, 3))
    return t_small, t_big


def assert_under(fn, label="", ceiling: float = CEILING, runs: int = 3) -> float:
    """Best of `runs` after a warm-up must stay under the ceiling (for work with one fixed hostile input)."""
    took = best_of(fn, runs)
    assert took < ceiling, (label, round(took, 3))
    return took
