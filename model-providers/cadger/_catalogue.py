"""The cadger catalogue cache, as the provider sees it.

The picker's list of models has one rule (cadger's, from its own integration spec): it is
**cached** and refreshed only while the box already answers — asking to see the models
never wakes the machine.

The implementation lives once, in :mod:`cadger.cadger_api` (stdlib, no relative imports),
so the provider — which imports it as part of the package — and the desktop backend —
which loads that file *by path* — share exactly one copy. This module is the provider's
facade over it.
"""
from __future__ import annotations

from . import cadger_api as _api


def models(probe_timeout: float = 2.5) -> list[str] | None:
    """The model ids to offer: the cache, refreshed ONLY if the box is already awake."""
    return _api.cached_or_refresh(probe_timeout=probe_timeout)


def refresh_now() -> list[str] | None:
    """Fetch the live catalogue unconditionally and cache it.

    Called on wake success — the box is up anyway, so this costs nothing — which is what
    populates the picker the first time the box has ever been awake.
    """
    return _api.refresh_catalogue()
