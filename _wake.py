"""Wake-on-demand for a cadger box — the logic a relay used to own, now inline.

cadger's own integration spec fixes these rules, and this module implements exactly them:

* The box is normally OFF. Wake it with a Wake-on-LAN magic packet, then WAIT (firmware
  POST + boot + loading a multi-gigabyte model takes MINUTES — allow 300 s).
* ``GET /health`` is a liveness probe only: it answers as soon as the controller is up and
  deliberately does NOT rearm the box's idle timer, so it is never polled in a loop and
  never treated as "the LLM is ready".
* ``GET /v1/models`` answers 200 once the engine is ready, 503 while it is still loading —
  and ``X-LLM-State: busy`` means a human holds the GPU (a PAUSE, never an error).
* A failed wake is RETRYABLE: never arm a "tried recently" delay before a wake lands, or a
  retry that emits nothing is indistinguishable from a box that refuses to wake.

The client's bases and the magic packet live once, in :mod:`cadger.cadger_api` (shared with
the desktop backend, which loads that file by path); this module adds the wake loop.
"""
from __future__ import annotations

import os
import time
import urllib.error
import urllib.request

from . import cadger_api as _api

# A cold start is minutes; a health probe is not.
WAKE_BUDGET = float(os.environ.get("CADGER_WAKE_BUDGET", "300") or 300)
PROBE_TIMEOUT = 6.0

# One implementation of the box's root, its MAC and the magic packet, in cadger_api.
box_root = _api.box_root
mac = _api.mac


class CadgerBusy(Exception):
    """A human holds the GPU on the box — a PAUSE, not a failure. Do not retry."""
    state = "busy"


class CadgerDown(Exception):
    """The box did not come up within the wake budget. RETRYABLE."""
    state = "down"


def _get(path: str, timeout: float = PROBE_TIMEOUT):
    """Return ``(status, headers)``; 0 means unreachable."""
    req = urllib.request.Request(box_root() + path, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}
    except (urllib.error.URLError, OSError):
        return 0, {}


def controller_up(timeout: float = PROBE_TIMEOUT) -> bool:
    return _api.controller_up(timeout=timeout)


def send_wol() -> bool:
    return _api.wake()


def engine_state(timeout: float = PROBE_TIMEOUT) -> tuple[str, dict]:
    """``(state, headers)`` where state is ``ready`` | ``busy`` | ``loading`` | ``down``.

    ``X-LLM-State`` is authoritative for the free/busy axis.
    """
    status, headers = _get("/v1/models", timeout=timeout)
    if status == 200:
        return "ready", headers
    if status == 0:
        return "down", headers
    if (headers.get("x-llm-state") or "").lower() == "busy":
        return "busy", headers
    return "loading", headers


def _ready() -> str:
    """Mark the box serving, and cache its catalogue while it is up.

    A wake is the one moment the catalogue is free to read — the box is awake and we did
    not wake it *for* the list. Caching it here is what makes the model picker populate
    the first time the box has ever been up.
    """
    try:
        from . import _catalogue
        _catalogue.refresh_now()
    except Exception:
        pass
    return "ready"


def ensure_awake(budget: float | None = None) -> str:
    """Block until the box is serving. Returns ``"ready"``; raises on busy/down.

    Fast path: if the controller is up and the engine is ready, return at once. Otherwise
    send WoL once and poll until the budget runs out. Never arms a delay before a wake.
    """
    budget = WAKE_BUDGET if budget is None else budget
    if controller_up():
        state, _ = engine_state()
        if state == "ready":
            return _ready()
        if state == "busy":
            raise CadgerBusy(_BUSY_MSG)
        # controller up but engine loading, or a transient drop -> fall through and poll
    else:
        send_wol()
    deadline = time.time() + budget
    while time.time() < deadline:
        if controller_up(timeout=3.0):
            state, _ = engine_state(timeout=4.0)
            if state == "ready":
                return _ready()
            if state == "busy":
                raise CadgerBusy(_BUSY_MSG)
        time.sleep(5.0)
    if controller_up(timeout=3.0):
        state, _ = engine_state()
        if state == "ready":
            return _ready()
        if state == "busy":
            raise CadgerBusy(_BUSY_MSG)
    raise CadgerDown(_DOWN_MSG)


_BUSY_MSG = (
    "cadger: PAUSE — a human is using the PC, so the GPU is theirs and the engine is parked. "
    "This is not a failure: it resumes by itself once nobody is at that keyboard (a locked or "
    "sleeping screen still counts as theirs; only a logout gives the GPU back)."
)
_DOWN_MSG = (
    "cadger: the box did not come up within the wake budget. The wake stays RETRYABLE — the "
    "cold boot plus model load can take minutes; try again."
)
