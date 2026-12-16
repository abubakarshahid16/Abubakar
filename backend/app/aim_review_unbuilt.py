"""Why a general run's page is not built: it has not finished, or it is a sealed record this request may not read.

Kept apart from `aim_review_view` (which re-exports both) so `sealed_access` can raise `Sealed` without importing the page builder.
"""

from __future__ import annotations


class NotFinished(Exception):
    """The run is queued or running (or failed with nothing stored): there is nothing to count yet."""


class Sealed(NotFinished):
    """The run is a SEALED record (`sealed_access`: a document it rests on was deleted) and this request was not granted it in
    full: nothing of its text is built. A NotFinished, so every reader that already treats "nothing to show" gracefully does."""
