"""One client for the cadger box, shared by the agent tools, the provider and the backend.

Self-contained — standard library only, no relative imports — because the desktop backend
loads this file *by path* while the provider imports it as part of the package.

Two bases, because cadger has two faces:

* ``CADGER_API_URL`` — the controller (``/health``, ``/models``, ``/engine`` …);
* ``CADGER_BASE_URL`` — the OpenAI endpoint the engine serves (``/v1/...``), defaulting to
  the controller host.

Rules from cadger's own integration spec shape this client:

* ``GET /health`` is a **liveness probe only** and deliberately does NOT rearm the box's
  idle timer — never poll it in a loop, and never read it as "the box is available" (that
  is ``X-LLM-State``: ``free`` serves away, ``busy`` means a human holds the GPU);
* nothing here wakes the box on its own — Wake-on-LAN is the explicit :func:`wake`;
* the catalogue is **cached** and refreshed only while the box already answers.

No credential: cadger trusts the LAN and never calls out.
"""
from __future__ import annotations

import json
import os
import re
import socket
import tempfile
import time
import urllib.error
import urllib.request

DEFAULT_TIMEOUT = 30
DEFAULT_HOST = "http://192.168.10.204:8081"
PROBE_TIMEOUT = 6.0

_MMPROJ = re.compile(r"mmproj", re.IGNORECASE)
_SPLIT = re.compile(r"-\d{5}-of-\d{5}(\.gguf)?$", re.IGNORECASE)


def _strip_suffix(url: str) -> str:
    for suffix in ("/v1", "/chat/completions", "/models"):
        if url.endswith(suffix):
            return url[: -len(suffix)].rstrip("/")
    return url


def api_url() -> str:
    """The controller base (no trailing slash).

    Resolution: ``CADGER_API_URL`` → the address saved from the pane → the shipped default.
    So a fresh install works with NOTHING configured, and a box on another machine is set
    from the pane, live (no restart).
    """
    explicit = (os.environ.get("CADGER_API_URL") or "").strip().rstrip("/")
    if explicit:
        return explicit
    return normalise_url(_read_box().get("api_url") or "") or DEFAULT_HOST


# Kept as the historical name the tools import.
base_url = api_url


def box_root() -> str:
    """The box root used for OpenAI calls: CADGER_BASE_URL, else the controller."""
    explicit = (os.environ.get("CADGER_BASE_URL") or "").strip().rstrip("/")
    if explicit:
        return _strip_suffix(explicit)
    return _strip_suffix(api_url()) or DEFAULT_HOST


def _box_path() -> str:
    return os.path.join(os.path.dirname(_cache_path()), "box.json")


def _read_box() -> dict:
    """The box settings the pane saved: {"api_url": …, "mac": …}."""
    try:
        with open(_box_path()) as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def normalise_url(value: str) -> str:
    """An address the way this module wants it: http://host:port, no trailing slash.

    Accepts what people actually type — "192.168.10.204:8081", "http://host/v1", a bare
    hostname — and returns "" when there is nothing usable.
    """
    raw = str(value or "").strip().rstrip("/")
    if not raw:
        return ""
    if "://" not in raw:
        raw = "http://" + raw
    return _strip_suffix(raw).rstrip("/")


def save_box(api_url_value=None, mac_value=None) -> dict:
    """Persist the box address and/or wake MAC where :func:`api_url`/:func:`mac` read them.

    Read on every call, so it applies WITHOUT a backend restart — which an environment change
    would need. Each field is validated on its OWN and a blank one means "leave it alone":
    the address must be saveable while the MAC is still empty, because the MAC is optional (it
    is only needed to wake a box that has powered itself off).
    """
    box = _read_box()
    problems = []

    url = normalise_url(api_url_value or "")
    if url:
        box["api_url"] = url
    elif str(api_url_value or "").strip():
        problems.append("that is not an address (e.g. 192.168.10.204:8081)")

    raw = normalise_mac(mac_value or "")
    if raw:
        box["mac"] = raw
    elif str(mac_value or "").strip():
        problems.append("that is not a MAC (12 hex digits, e.g. 18:c0:4d:29:79:d8)")

    if problems:
        return {"ok": False, "note": " and ".join(problems)}
    if not box:
        return {"ok": False, "note": "nothing to set"}
    try:
        os.makedirs(os.path.dirname(_box_path()), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(_box_path()), prefix=".box-")
        with os.fdopen(fd, "w") as handle:
            json.dump(box, handle)
        os.replace(tmp, _box_path())
    except OSError as exc:
        return {"ok": False, "note": "could not save: %s" % exc}
    return {"ok": True, "api_url": box.get("api_url"), "mac": box.get("mac"),
            "note": "saved — applies immediately"}


def mac() -> str:
    """The wake MAC: CADGER_MAC first, then the one saved from the pane (in ``box.json``).

    ``box.json`` is read on every call, so setting it from the pane takes effect WITHOUT
    restarting the backend. One source of truth: the pane, the tools and the model provider's
    wake path all read this same file.
    """
    explicit = (os.environ.get("CADGER_MAC") or "").strip()
    if explicit:
        return explicit
    return normalise_mac(_read_box().get("mac") or "")


def normalise_mac(value: str) -> str:
    """A MAC as 12 lowercase hex digits, or '' when it is not one."""
    raw = "".join(ch for ch in str(value or "") if ch not in " :-.")
    ok = len(raw) == 12 and all(ch in "0123456789abcdefABCDEF" for ch in raw)
    return raw.lower() if ok else ""


def set_mac(value: str) -> str:
    """Save the wake MAC where :func:`mac` reads it (``box.json``). Returns the MAC, or ''.

    Written into the same file the pane's address lives in, so the tools, the pane and the
    model provider all read one value — never two.
    """
    raw = normalise_mac(value)
    if not raw:
        return ""
    result = save_box(mac_value=raw)
    return raw if result.get("ok") else ""


def configured() -> bool:
    """Whether the box can be addressed at all.

    True by construction: cadger ships a default box address and needs no credential, so
    there is nothing a user MUST set before the pane is meaningful (the MAC is only needed
    to *wake* a sleeping box). Kept as a function so a future required setting can make it
    false again.
    """
    return True


def call(method: str, path: str, body=None, timeout: float = DEFAULT_TIMEOUT):
    """One controller call. Returns ``(status, payload, headers)``; status 0 = unreachable.

    Never raises for an HTTP error: a 4xx (bad shape, unknown model) or a 503 (the box is
    loading, or a human holds the GPU) is an ANSWER the caller must show, not an exception
    that buries it. ``headers`` carries ``X-LLM-State`` (lower-cased) when present.
    """
    url = api_url()
    if not url:
        return 0, {"error": "CADGER_API_URL is not set (the cadger controller address)"}, {}
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            try:
                return resp.status, json.loads(raw or b"{}"), hdrs
            except ValueError:
                return resp.status, {"raw": raw.decode("utf-8", "replace")[:4000]}, hdrs
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        hdrs = {k.lower(): v for k, v in (exc.headers or {}).items()}
        try:
            return exc.code, json.loads(raw or b"{}"), hdrs
        except ValueError:
            return exc.code, {"error": raw.decode("utf-8", "replace")[:4000]}, hdrs
    except (urllib.error.URLError, OSError) as exc:
        return 0, {"error": "cadger unreachable: %s" % exc}, {}


def controller_up(timeout: float = PROBE_TIMEOUT) -> bool:
    """Liveness only — ``/health`` deliberately does NOT rearm the box's idle timer."""
    req = urllib.request.Request(box_root() + "/health", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            return resp.status == 200
    except (urllib.error.HTTPError, urllib.error.URLError, OSError):
        return False


def wake() -> bool:
    """Broadcast a Wake-on-LAN magic packet (6x 0xFF + 16x MAC) to UDP :9. stdlib only.

    It never arms a "tried recently" delay — a failed wake stays retryable.
    """
    raw = mac().replace(":", "").replace("-", "").replace(".", "")
    if len(raw) != 12:
        return False
    try:
        payload = b"\xff" * 6 + bytes.fromhex(raw) * 16
    except ValueError:
        return False
    for addr in ("255.255.255.255",):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.sendto(payload, (addr, 9))
            sock.close()
            return True
        except OSError:
            continue
    return False


# ── the catalogue cache ──────────────────────────────────────────────────────────────
# The catalogue is served by the box, so it exists only while the box is awake, and waking
# it costs electricity. So it is CACHED and refreshed only while the box already answers:
# asking to see the models never wakes the machine.

def _cache_path() -> str:
    try:
        from hermes_constants import get_hermes_home
        home = str(get_hermes_home())
    except Exception:
        home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    return os.path.join(home, "cache", "cadger", "catalogue.json")


def read_catalogue() -> list[str]:
    try:
        with open(_cache_path()) as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    ids = data.get("ids") if isinstance(data, dict) else None
    return [str(i) for i in ids if isinstance(i, str) and i.strip()] if isinstance(ids, list) else []


def write_catalogue(ids: list[str]) -> None:
    path = _cache_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".catalogue-")
        with os.fdopen(fd, "w") as handle:
            json.dump({"ids": ids}, handle)
        os.replace(tmp, path)
    except OSError:
        pass


def live_model_ids(timeout: float = 6.0) -> list[str] | None:
    """``GET /v1/models`` of the box, filtered to real chat models. None when unreachable."""
    req = urllib.request.Request(box_root() + "/v1/models", headers={"Accept": "application/json"})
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
        # A picture reader loads BESIDE a model; a split part is not a model of its own.
        if _MMPROJ.search(mid) or _SPLIT.search(mid):
            continue
        out.append(mid)
    return out or None


def refresh_catalogue(timeout: float = 6.0) -> list[str] | None:
    """Fetch the live catalogue and cache it. None when the box does not answer."""
    fresh = live_model_ids(timeout=timeout)
    if fresh:
        write_catalogue(fresh)
    return fresh or None


def cached_or_refresh(probe_timeout: float = 2.5) -> list[str] | None:
    """The model ids to offer: the cache, refreshed ONLY if the box is already awake."""
    cached = read_catalogue()
    if controller_up(timeout=probe_timeout):
        fresh = refresh_catalogue()
        if fresh:
            return fresh
    return cached or None


# ── waking on demand ─────────────────────────────────────────────────────────────────────
# The box is normally OFF, so "wake, then wait" is a first-class operation, not an error path.
# These three rules come from cadger's own integration spec:
#   * /health is a LIVENESS probe: never poll it in a loop, and never read it as "ready";
#   * /v1/models answers 200 when the engine is ready and 503 while it loads; ``X-LLM-State:
#     busy`` means a human holds the GPU — a PAUSE, never a failure;
#   * a failed wake stays RETRYABLE: never arm a "tried recently" delay before one lands.

WAKE_BUDGET = float(os.environ.get("CADGER_WAKE_BUDGET", "300") or 300)


class CadgerBusy(Exception):
    """A human holds the GPU on the box: pause, do not retry."""


class CadgerDown(Exception):
    """The box did not come up within the budget: retryable."""


def engine_state(timeout: float = 6.0) -> str:
    """``ready`` | ``busy`` | ``loading`` | ``down`` — ``X-LLM-State`` is authoritative."""
    status, _, headers = call("GET", "/v1/models", timeout=timeout)
    if status == 200:
        return "ready"
    if status == 0:
        return "down"
    return "busy" if (headers.get("x-llm-state") or "").lower() == "busy" else "loading"


def ensure_awake(budget: float | None = None) -> None:
    """Block until the box serves; raise :class:`CadgerBusy` / :class:`CadgerDown` otherwise.

    Fast path when it is already up, else one magic packet, then poll until the budget runs out
    (a cold boot plus a multi-gigabyte model load takes minutes).
    """
    budget = WAKE_BUDGET if budget is None else budget
    if not controller_up():
        wake()
    else:
        state = engine_state()
        if state == "ready":
            refresh_catalogue()
            return
        if state == "busy":
            raise CadgerBusy()
    deadline = time.time() + budget
    while time.time() < deadline:
        if controller_up(timeout=3.0):
            state = engine_state(timeout=4.0)
            if state == "ready":
                refresh_catalogue()      # the one moment the catalogue is free to read
                return
            if state == "busy":
                raise CadgerBusy()
        time.sleep(5.0)
    raise CadgerDown()
