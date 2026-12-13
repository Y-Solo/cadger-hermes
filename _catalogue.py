"""The cadger catalogue cache — what the picker lists without ever waking the box.

cadger's spec is explicit: the catalogue is served by the CONTROLLER, so it only exists
while the box is awake, and waking it costs real electricity. So the list is CACHED, and
refreshed only when the box already answers — never to refresh a list, only to serve a
request. When the box is off, the picker shows the last catalogue it saw.

The cache lives under the Hermes home (``cache/cadger/catalogue.json``), plain JSON — the
same "plain file, not a socket" spirit as the rest of cadger.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import urllib.request

from . import _wake

_MMPROJ = re.compile(r"mmproj", re.IGNORECASE)
_SPLIT = re.compile(r"-\d{5}-of-\d{5}(\.gguf)?$", re.IGNORECASE)


def _cache_path() -> str:
    try:
        from hermes_constants import get_hermes_home
        home = str(get_hermes_home())
    except Exception:
        home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    return os.path.join(home, "cache", "cadger", "catalogue.json")


def _read_cache() -> list[str]:
    try:
        with open(_cache_path()) as handle:
            data = json.load(handle)
        ids = data.get("ids") if isinstance(data, dict) else None
        return [str(i) for i in ids if isinstance(i, str) and i.strip()] if isinstance(ids, list) else []
    except (OSError, ValueError):
        return []


def _write_cache(ids: list[str]) -> None:
    path = _cache_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".catalogue-")
        with os.fdopen(fd, "w") as handle:
            json.dump({"ids": ids}, handle)
        os.replace(tmp, path)
    except OSError:
        pass


def _live_ids(timeout: float = 6.0) -> list[str] | None:
    """``GET /v1/models`` of the box, filtered to real chat models. None when unreachable."""
    req = urllib.request.Request(_wake.box_root() + "/v1/models", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read() or b"{}")
    except Exception:
        return None
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    out: list[str] = []
    for row in rows:
        mid = row.get("id") if isinstance(row, dict) else (row if isinstance(row, str) else None)
        if not isinstance(mid, str) or not mid.strip():
            continue
        mid = mid.strip()
        # A picture reader is loaded BESIDE a model, never instead of one; a split part is
        # not a model of its own. Never offer either.
        if _MMPROJ.search(mid) or _SPLIT.search(mid):
            continue
        out.append(mid)
    return out or None


def models() -> list[str] | None:
    """The model ids to offer, from cache. Refreshes ONLY if the box is already awake."""
    cached = _read_cache()
    # Never wake to list: probe the cheap liveness route and, if the box answers, refresh.
    if _wake.controller_up(timeout=2.5):
        fresh = _live_ids()
        if fresh:
            _write_cache(fresh)
            return fresh
    return cached or None
