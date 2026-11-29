"""Input views over legacy records (spec §2): V-legacy (naive, legacy_invalid) and V-strict (primary for legacy data)."""
from __future__ import annotations

from .loader import Record
from .metrics import Ineligible, item_set

STRICT_OK = ("ok_nonempty", "accepted_empty")


def legacy_view(rec: Record, key_fn):
    """Frozen `parsed` as-is: container items and bare single items; every failure becomes an EMPTY set.
    Reproduces the naive treatment for comparison only (labelled legacy_invalid)."""
    return item_set(rec.items, key_fn)[0]


def strict_view(rec: Record, key_fn):
    """Only complete-container records are observations; every other state is Ineligible(status)."""
    if rec.status not in STRICT_OK:
        return Ineligible(rec.status)
    return item_set(rec.items, key_fn)[0]
