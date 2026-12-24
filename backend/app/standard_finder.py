"""`applicability.find_standard` for many names against one library, without walking the library for each.

WHY (24 Dec 2026). The missing-standards list asks for every citation in the library's papers. `find_standard` reads every held
standard's names again for each one: with about 1,000 held standards one look-up costs 8 ms or more, and a page made thousands of them.
Measured on the live app: 53 s for the list, and every other page waited meanwhile. Here each held name is read ONCE.

THE ANSWER IS `find_standard`'s, entry for entry (`tests/test_app_speed_lookups.py` holds the two together over many spellings): an exact
key first, in library order; then the same standard by `standard_ids.same_standard`'s rule, in library order.
"""

from __future__ import annotations

from . import standard_ids
from .applicability import _library_names, normalise_identifier


class StandardFinder:
    """One library, its names read once; `find` answers from that and remembers each name asked."""

    def __init__(self, library: list[dict]) -> None:
        self._library = library
        self._exact: dict[str, int] = {}
        #: (family, number) -> the held names read with it, as (place in the library, the parsed name)
        self._by_identity: dict[
            tuple[str, str], list[tuple[int, standard_ids.StandardId]]
        ] = {}
        #: flat key -> the first place, over every name / over the names no identifier is read in
        self._flat: dict[str, int] = {}
        self._flat_unread: dict[str, int] = {}
        self._asked: dict[str, dict | None] = {}
        for place, entry in enumerate(library):
            for name in _library_names(entry):
                self._exact.setdefault(normalise_identifier(name), place)
                flat, parsed = standard_ids.flat_key(name), standard_ids.parse(name)
                self._flat.setdefault(flat, place)
                if parsed is None:
                    self._flat_unread.setdefault(flat, place)
                    continue
                for identity in {reading.identity for reading in parsed.readings()}:
                    self._by_identity.setdefault(identity, []).append((place, parsed))

    def find(self, identifier: str) -> dict | None:
        if identifier not in self._asked:
            place = self._place(identifier)
            self._asked[identifier] = None if place is None else self._library[place]
        return self._asked[identifier]

    def _place(self, identifier: str) -> int | None:
        key = normalise_identifier(identifier)
        if not key:
            return None
        if key in self._exact:
            return self._exact[key]
        flat, cited = standard_ids.flat_key(identifier), standard_ids.parse(identifier)
        if cited is None:
            return self._flat.get(flat) if flat else None
        places = [
            place
            for identity in {reading.identity for reading in cited.readings()}
            for place, held in self._by_identity.get(identity, ())
            if standard_ids.same_identifier(cited, held)
        ]
        if flat and flat in self._flat_unread:
            places.append(self._flat_unread[flat])
        return min(places, default=None)
