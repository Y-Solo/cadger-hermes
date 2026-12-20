"""Self-contained client for the cadger API (controller + OpenAI relay).

Standard library only, no relative imports: the tool plugin imports it as part
of its package and the dashboard backend (dashboard/plugin_api.py) loads this
file by path. Nothing here runs at import time: no network, no file read, no
socket. Every call is explicit.

cadger is the API of a PC gaming that serves an LLM only while nobody is using
it:
  * requests from outside loopback need ``Authorization: Bearer <token>`` (the
    token printed by the cadger installer; the same value is the OpenAI key for
    ``/v1/*``);
  * ``GET /api/v1/state`` tells the phase (booting, idle, starting, serving,
    draining, human, off, benchmarking, powering_off) and does NOT rearm the PC's
    idle timer;
  * ``/v1/*`` answers 200 while serving, 503 with
    ``{"error": {...}, "phase": "...", "retryable": ..., "retry_after": ...}``
    otherwise. ``human`` and ``off`` (retired for this boot) are not retryable;
  * waking a powered-off PC is a Wake-on-LAN magic packet to UDP :9.
"""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_TIMEOUT = 20.0
DEFAULT_WAKE_TIMEOUT = 300
WAKE_POLL = 3.0
#: Phases in which cadger will not serve again until the next boot (after a power-off + WoL).
TERMINAL_PHASES = ("human", "off", "powering_off")


def normalise_url(value) -> str:
    """The controller base URL: ``http://host:port``, no trailing slash or /v1.

    Accepts what people type: ``192.168.10.204:8081``, ``http://host:8081/v1``,
    a bare hostname. Returns "" when there is nothing usable.
    """
    raw = str(value or "").strip().rstrip("/")
    if not raw:
        return ""
    if "://" not in raw:
        raw = "http://" + raw
    for suffix in ("/v1", "/chat/completions", "/models"):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)].rstrip("/")
    return raw.rstrip("/")


def normalise_mac(value) -> str:
    """A MAC address as 12 lowercase hex digits, or '' when it is not one."""
    raw = "".join(ch for ch in str(value or "") if ch not in " :-.")
    ok = len(raw) == 12 and all(ch in "0123456789abcdefABCDEF" for ch in raw)
    return raw.lower() if ok else ""


def _error(code: str, message: str, **details):
    return {"error": {"code": code, "message": message, "details": details}}


class CadgerClient:
    """One configuration of the cadger connection: URL, token, wake MAC."""

    def __init__(self, url="", token="", mac="", wake_timeout=DEFAULT_WAKE_TIMEOUT,
                 opener=urllib.request.urlopen):
        self.url = normalise_url(url)
        self.token = str(token or "").strip()
        self.mac = normalise_mac(mac)
        try:
            self.wake_timeout = int(wake_timeout or DEFAULT_WAKE_TIMEOUT)
        except (TypeError, ValueError):
            self.wake_timeout = DEFAULT_WAKE_TIMEOUT
        self._open = opener

    def configured(self) -> bool:
        return bool(self.url)

    # --- HTTP -----------------------------------------------------------------
    def call(self, method: str, path: str, body=None, timeout: float = DEFAULT_TIMEOUT):
        """One API call. Returns ``(status, payload, headers)``; status 0 = unreachable.

        Never raises for an HTTP error: 4xx and 503 are answers to show, not
        exceptions. ``headers`` is lower-cased and carries ``x-llm-state`` when
        present.
        """
        if not self.url:
            return 0, _error("not_configured",
                             "the PC gaming URL is not set in the plugin settings"), {}
        data = None
        headers = {"Accept": "application/json", "User-Agent": "cadger-hermes/2"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.url + path, data=data, headers=headers,
                                         method=method)
        try:
            with self._open(request, timeout=timeout) as resp:
                raw = resp.read()
                status = resp.status
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = exc.code
            hdrs = {k.lower(): v for k, v in (exc.headers or {}).items()}
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return 0, _error("unreachable", "cadger unreachable at %s: %s" % (self.url, exc)), {}
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, UnicodeDecodeError):
            payload = _error("bad_response",
                             "cadger answered a non-JSON body (HTTP %s)" % status)
        return status, payload, hdrs

    # --- Wake-on-LAN -----------------------------------------------------------
    def send_wol(self) -> bool:
        """Broadcast a Wake-on-LAN magic packet (6x 0xFF + 16x MAC) to UDP :9.

        Sent to 255.255.255.255 and, when the PC host resolves, to its address
        too (some switches filter the limited broadcast). True when at least one
        packet left. A failed wake stays retryable: nothing is cached.
        """
        if not self.mac:
            return False
        try:
            payload = b"\xff" * 6 + bytes.fromhex(self.mac) * 16
        except ValueError:
            return False
        targets = ["255.255.255.255"]
        host = urllib.parse.urlsplit(self.url).hostname if self.url else ""
        if host:
            try:
                address = socket.gethostbyname(host)
                if address and address not in targets and not address.startswith("127."):
                    targets.append(address)
            except OSError:
                pass
        sent = False
        for target in targets:
            sock = None
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.sendto(payload, (target, 9))
                sent = True
            except OSError:
                continue
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
        return sent


def state_phase(client: CadgerClient, timeout: float = 5.0):
    """``(status, phase, payload)`` from GET /api/v1/state (never raises)."""
    status, payload, _ = client.call("GET", "/api/v1/state", timeout=timeout)
    phase = payload.get("phase") if isinstance(payload, dict) else None
    return status, phase, payload


def wait_until_serving(client: CadgerClient, timeout=None, poll: float = WAKE_POLL,
                       sleep=time.sleep, clock=time.monotonic):
    """Poll GET /api/v1/state until the PC gaming serves (sync helper).

    Stops as soon as the controller reports a terminal phase (human / off /
    powering_off): waiting longer cannot help. Returns a dict:
      {"state": "serving"|"human"|"off"|"powering_off"|"unauthorized"|"timeout"|"unreachable",
       "phase": <last phase or None>, "retryable": bool, "snapshot": <last state>}
    """
    timeout = client.wake_timeout if timeout is None else timeout
    deadline = clock() + max(0.0, float(timeout))
    last_phase = None
    last_state = None
    while True:
        status, phase, payload = state_phase(client)
        if status in (401, 403):
            return {"state": "unauthorized", "phase": None, "retryable": False,
                    "snapshot": payload}
        if status == 200 and phase:
            last_phase, last_state = phase, payload
            if phase == "serving":
                return {"state": "serving", "phase": phase, "retryable": False,
                        "snapshot": payload}
            if phase in TERMINAL_PHASES:
                return {"state": phase, "phase": phase, "retryable": False,
                        "snapshot": payload}
        if clock() >= deadline:
            return {"state": "timeout" if status == 200 or last_phase else "unreachable",
                    "phase": last_phase, "retryable": True, "snapshot": last_state}
        sleep(poll)
