"""One client for the cadger API, shared by the agent tools and the desktop backend.

cadger is a plain HTTP API: no credential, no token, no handshake — it trusts the LAN and
never calls out. Standard library only, so this imports on any box Hermes runs on.

Two rules from cadger's own integration spec shape this client:

* ``GET /health`` is a **liveness probe only** and deliberately does NOT rearm the box's
  idle timer — it must never be polled in a loop, and it is never used to mean "the
  machine is available" (that is the ``X-LLM-State`` header: ``free`` serves away,
  ``busy`` means a human holds the GPU).
* Nothing here wakes the box on its own. Wake-on-LAN is a separate, explicit verb
  (:func:`wake`), because waking costs real electricity.
"""
from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request

# A cold start loads a model (minutes), but no status call should hang forever.
DEFAULT_TIMEOUT = 30


def base_url() -> str:
    return (os.environ.get("CADGER_API_URL") or "").strip().rstrip("/")


def mac() -> str:
    return (os.environ.get("CADGER_MAC") or "").strip()


def configured() -> bool:
    return bool(base_url())


def call(method: str, path: str, body=None, timeout: int = DEFAULT_TIMEOUT):
    """One call. Returns ``(status, payload, headers)``; status 0 means unreachable.

    Never raises for an HTTP error: a 4xx (bad shape, unknown model) or a 503 (the box is
    loading, or a human holds the GPU) is an ANSWER the caller must show, not an exception
    that buries it. ``headers`` carries ``X-LLM-State`` (lower-cased) when present.
    """
    url = base_url()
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


def wake() -> bool:
    """Send a Wake-on-LAN magic packet. Pure stdlib: no dependency, no shell.

    Six 0xFF bytes, then the target MAC sixteen times, broadcast on UDP 9. The box that
    sleeps never answers anything else, so this is the only way in. It never arms a
    "tried recently" delay — a failed wake stays retryable.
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
