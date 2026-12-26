"""cadger as a Hermes model provider — one commented file.

cadger exposes the OpenAI-compatible endpoint of a PC gaming that serves a local
LLM while nobody is using it. Hermes sees ONE model for this provider: ``cadger``.
Which real model the PC gaming serves is chosen in the cadger plugin (per profile),
not in the model picker:

* the endpoint: this plugin's ``url`` setting, else CADGER_URL / CADGER_BASE_URL
  / CADGER_API_URL, else the documented placeholder ``http://cadger-pc:8081/v1``;
* the API key: the cadger token, handled by Hermes' standard provider auth
  (Accounts/Auth) or CADGER_TOKEN. This file never reads or writes auth.json/.env;
* the model list is static (``fallback_models = ("cadger",)``): the picker never
  contacts the PC and never wakes it;
* on demand: when a request cannot reach the PC gaming (asleep/powered off) or
  cadger answers 503 while it boots, a provider-supplied HTTP transport (the
  public ``ProviderProfile.create_client`` hook) sends the Wake-on-LAN magic
  packet, waits for ``GET /api/v1/events`` (SSE) to report ``serving``, makes the
  PC serve the profile's preferred model if needed, then replays the request.
  When Hermes passes its optional ``wait_notice`` callback to ``create_client``,
  the transport shows an explained wait with the median duration measured on this
  installation ("⏳ waiting on Cadger — waking the PC gaming (≈ 48 s)") and clears
  it once the wait is over;
* a PC gaming used by a human (``human``) or retired for this boot (``off``)
  is never woken: Hermes gets a clear 503 error instead of waiting for hours.

No side effects at import: no network, no socket, no file write. Every hook is a
plain public ``ProviderProfile`` override.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import socket
import statistics
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from providers.base import ProviderProfile

DEFAULT_BASE_URL = "http://cadger-pc:8081/v1"
PROBE_TIMEOUT = 6.0

#: The one model id Hermes sees for this provider. cadger's OpenAI-compatible
#: relay accepts it and serves the model the cadger plugin selected on the PC.
FALLBACK_MODEL = "cadger"

USER_AGENT = "cadger-hermes/3"
DEFAULT_WAKE_TIMEOUT = 300
_TERMINAL_PHASES = ("human", "off", "powering_off")
_WAITABLE_PHASES = ("booting", "idle", "starting", "draining", "benchmarking")

_log = logging.getLogger("cadger_provider")
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
_CONTEXT_CACHE: dict[str, int] = {}


# ── settings ──────────────────────────────────────────────────────────────────

def _base_url(value) -> str:
    """Normalise any form of the PC gaming URL to ``http://host:port/v1`` ('' if empty)."""
    raw = str(value or "").strip().rstrip("/")
    if not raw:
        return ""
    if "://" not in raw:
        raw = "http://" + raw
    for suffix in ("/chat/completions", "/models", "/v1"):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)].rstrip("/")
    return (raw + "/v1") if raw else ""


def _root_url(base_v1: str) -> str:
    raw = str(base_v1 or "").strip().rstrip("/")
    if raw.endswith("/v1"):
        raw = raw[:-3].rstrip("/")
    return raw


def _read_config() -> dict:
    try:
        from hermes_cli.config import load_config_readonly  # public Hermes API
        cfg = load_config_readonly() or {}
    except Exception:  # noqa: BLE001 - outside Hermes (tests) or no config yet
        return {}
    return cfg if isinstance(cfg, dict) else {}


def _entry_settings(cfg: dict, plugin_id: str) -> dict:
    try:
        entries = ((cfg.get("plugins") or {}).get("entries") or {})
    except Exception:  # noqa: BLE001
        return {}
    entry = entries.get(plugin_id) if isinstance(entries, dict) else None
    if isinstance(entry, dict):
        settings = entry.get("settings") or entry.get("config") or {}
        if isinstance(settings, dict):
            return settings
    return {}


def _setting_url(cfg: dict | None = None) -> str:
    """The `url` from this plugin's settings (or the cadger tool plugin's)."""
    cfg = _read_config() if cfg is None else cfg
    for plugin_id in ("cadger-provider", "cadger"):
        url = _base_url(_entry_settings(cfg, plugin_id).get("url"))
        if url:
            return url
    return ""


def _int_in(value, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _tool_settings(cfg: dict | None = None) -> dict:
    """Wake/preferred-model settings owned by the cadger tool plugin (same profile)."""
    settings = _entry_settings(_read_config() if cfg is None else cfg, "cadger")
    mac = str(settings.get("mac") or os.environ.get("CADGER_MAC", "") or "").strip()
    wake_timeout = _int_in(settings.get("wake_timeout"), DEFAULT_WAKE_TIMEOUT, 10, 3600)
    preferred = str(settings.get("model") or "").strip()
    return {"mac": mac, "wake_timeout": wake_timeout, "preferred_model": preferred}


def _normalise_mac(value) -> str:
    raw = "".join(ch for ch in str(value or "") if ch not in " :-.")
    ok = len(raw) == 12 and all(ch in "0123456789abcdefABCDEF" for ch in raw)
    return raw.lower() if ok else ""


def _token(explicit: str = "") -> str:
    token = str(explicit or os.environ.get("CADGER_TOKEN", "") or "").strip()
    if token:
        return token
    try:
        from hermes_cli.config import get_env_value  # public Hermes API
        token = str(get_env_value("CADGER_TOKEN") or "").strip()
    except Exception:  # noqa: BLE001
        token = ""
    return token


def _profile_home() -> Path:
    try:
        from hermes_cli.config import get_config_path  # public Hermes API
        path = get_config_path()
        if path:
            return Path(path).parent
    except Exception:  # noqa: BLE001
        pass
    return Path(os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes")))


# ── journal (read by the cadger plugin UI, expert mode) ───────────────────────

def _journal(kind: str, **fields) -> None:
    record = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kind": kind}
    record.update({k: v for k, v in fields.items() if v is not None})
    try:
        path = _profile_home() / "plugin-data" / "cadger" / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - a journal must never break a request
        pass
    try:
        level = logging.WARNING if kind in ("error", "timeout") else logging.INFO
        _log.log(level, "cadger %s %s", kind, json.dumps({k: v for k, v in fields.items() if v is not None},
                                                         ensure_ascii=False))
    except Exception:  # noqa: BLE001
        pass


# ── measured timings (last wakes / model switches, per installation) ──────────

_TIMINGS_LOCK = threading.Lock()
_TIMING_SAMPLES = 20


def _timings_path() -> Path:
    return _profile_home() / "plugin-data" / "cadger" / "timings.json"


def _timing_record(kind: str, seconds) -> None:
    """Remember one measured duration (seconds) for ``kind`` (wake / switch)."""
    try:
        value = round(float(seconds), 1)
        if not 0.1 <= value <= 3600:
            return
        with _TIMINGS_LOCK:
            path = _timings_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            data = {}
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, ValueError):
                pass
            raw = data.get(kind)
            values = [v for v in raw if isinstance(v, (int, float))] if isinstance(raw, list) else []
            values.append(value)
            data[kind] = values[-_TIMING_SAMPLES:]
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            tmp.replace(path)
    except Exception:  # noqa: BLE001 - measurements must never break a request
        pass


def _timing_estimate(kind: str) -> int | None:
    """Median of the measured durations for ``kind`` (whole seconds), or None."""
    try:
        data = json.loads(_timings_path().read_text(encoding="utf-8"))
        raw = data.get(kind) if isinstance(data, dict) else None
        values = sorted(float(v) for v in raw if isinstance(v, (int, float))) if isinstance(raw, list) else []
        if values:
            return max(1, int(round(statistics.median(values))))
    except (OSError, ValueError):
        pass
    return None


def _say(notice, text: str) -> None:
    """Optional Hermes core callback (``wait_notice``): show/clear an explained wait."""
    if callable(notice):
        try:
            notice(text)
        except Exception:  # noqa: BLE001
            pass


def _wait_label(kind: str, estimate: int | None = None) -> str:
    """A frame the Hermes desktop already understands (``providerWait``)."""
    what = {"wake": "waking the PC gaming", "switch": "switching the PC gaming model",
            "start": "PC gaming is starting"}.get(kind, "waiting for the PC gaming")
    return "⏳ waiting on Cadger — " + what + ((" (≈ %d s)" % estimate) if estimate else "")


# ── Wake-on-LAN ───────────────────────────────────────────────────────────────

def _send_wol(mac: str, host: str) -> bool:
    """Broadcast a Wake-on-LAN magic packet (6x 0xFF + 16x MAC) to UDP :9."""
    normalised = _normalise_mac(mac)
    if not normalised:
        return False
    payload = b"\xff" * 6 + bytes.fromhex(normalised) * 16
    targets = ["255.255.255.255"]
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


# ── cadger API helpers (stdlib only) ──────────────────────────────────────────

def _api_call(root: str, token: str, method: str, path: str, body=None,
              timeout: float = 10.0):
    """``(status, payload)``; status 0 = unreachable. Never raises."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = "Bearer " + token
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(root + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            raw = resp.read()
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read()
        except Exception:  # noqa: BLE001
            raw = b""
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return 0, {"error": {"code": "unreachable", "message": str(exc)}}
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeDecodeError):
        payload = {}
    return status, payload if isinstance(payload, dict) else {}


def _state(root: str, token: str, timeout: float = 4.0):
    return _api_call(root, token, "GET", "/api/v1/state", None, timeout)


def _phase_of(payload) -> str:
    return str((payload or {}).get("phase") or "") if isinstance(payload, dict) else ""


def _read_events_until_serving(root: str, token: str, deadline: float,
                               fallback_poll: bool = False, want_ref: str = ""):
    """Wait for the PC gaming to serve using the controller's SSE stream.

    With ``want_ref`` the model must also be that reference (model switch done:
    the controller can still report ``serving`` for the old model just after
    ``POST /api/v1/model``).
    Returns ``(outcome, state)`` where outcome is one of ``serving``, ``human``,
    ``off``, ``powering_off``, ``timeout``, ``unauthorized``, ``unreachable``.
    """
    def _matching(state_obj) -> bool:
        if not want_ref:
            return True
        return str(((state_obj or {}).get("model") or {}).get("ref") or "") == want_ref

    last_phase = ""
    last_state = None
    backoff = 0.5
    poll_mode = fallback_poll
    headers = {"Accept": "text/event-stream", "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = "Bearer " + token
    while time.monotonic() < deadline:
        if poll_mode:
            status, payload = _state(root, token, timeout=3.0)
            if status in (401, 403):
                return "unauthorized", payload
            if status == 200:
                phase = _phase_of(payload)
                last_phase, last_state = phase, payload
                if phase == "serving":
                    if _matching(payload):
                        return "serving", payload
                elif phase in _TERMINAL_PHASES:
                    return phase, payload
            time.sleep(min(2.0, max(0.0, deadline - time.monotonic())))
            continue
        request = urllib.request.Request(root + "/api/v1/events", headers=headers, method="GET")
        try:
            resp = urllib.request.urlopen(request, timeout=20.0)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                return "unauthorized", {}
            if exc.code in (404, 405, 501):
                poll_mode = True
                continue
            time.sleep(min(backoff, max(0.0, deadline - time.monotonic())))
            backoff = min(backoff * 2, 3.0)
            continue
        except (urllib.error.URLError, OSError, ValueError):
            time.sleep(min(backoff, max(0.0, deadline - time.monotonic())))
            backoff = min(backoff * 2, 3.0)
            continue
        backoff = 0.5
        try:
            with resp:
                event_type = ""
                data_lines: list[str] = []
                while time.monotonic() < deadline:
                    try:
                        raw = resp.readline()
                    except (socket.timeout, TimeoutError):
                        continue
                    except (OSError, ValueError):
                        break
                    if not raw:
                        break
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if line == "":
                        if data_lines:
                            try:
                                event = json.loads("\n".join(data_lines))
                            except ValueError:
                                event = None
                            if isinstance(event, dict):
                                state_obj = event.get("state")
                                if isinstance(state_obj, dict) and state_obj:
                                    phase = _phase_of(state_obj)
                                    if phase:
                                        last_phase, last_state = phase, state_obj
                                        if phase == "serving":
                                            # The SSE history can replay an older serving
                                            # event (e.g. before a model switch): confirm
                                            # with the live state before trusting it.
                                            cstatus, cpayload = _state(root, token, timeout=3.0)
                                            if cstatus == 401 or cstatus == 403:
                                                return "unauthorized", cpayload
                                            if cstatus == 200:
                                                cphase = _phase_of(cpayload)
                                                if cphase == "serving":
                                                    if _matching(cpayload):
                                                        return "serving", cpayload
                                                elif cphase:
                                                    last_phase, last_state = cphase, cpayload
                                                if cphase in _TERMINAL_PHASES:
                                                    return cphase, cpayload
                                            continue
                                        if phase in _TERMINAL_PHASES:
                                            # History can hold an old terminal event from a
                                            # previous boot: confirm against the live state.
                                            cstatus, cpayload = _state(root, token, timeout=3.0)
                                            if cstatus == 200:
                                                cphase = _phase_of(cpayload)
                                                if cphase == "serving":
                                                    return "serving", cpayload
                                                if cphase in _TERMINAL_PHASES:
                                                    return cphase, cpayload
                        event_type = ""
                        data_lines = []
                        continue
                    if line.startswith(":"):
                        continue
                    if line.startswith("event:"):
                        event_type = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
                    if event_type not in ("", "state") and event_type not in ("human", "off"):
                        data_lines = []
        except (OSError, ValueError):
            pass
        # the stream ended: try again (PC still booting, controller restarting...)
        time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))
    if last_phase in _TERMINAL_PHASES:
        return last_phase, last_state
    return "timeout", last_state


# ── recovery: wake, wait for serving, enforce the profile's preferred model ────

def _error_message(code: str, detail: str = "") -> str:
    messages = {
        "in_use": "Le PC gaming est en cours d'utilisation par quelqu'un : réessaie quand il sera libre.",
        "retired": "Le PC gaming a été utilisé : il doit être éteint puis réveillé (Wake-on-LAN) pour redevenir disponible.",
        "powering_off": "Le PC gaming est en train de s'éteindre : réessaie dans un instant.",
        "no_mac": "Le PC gaming est endormi et aucune adresse MAC de réveil n'est configurée dans le plugin Cadger.",
        "timeout": "Le PC gaming ne s'est pas réveillé à temps.",
        "unauthorized": "Le jeton du plugin Cadger a été refusé par le PC gaming.",
        "model_missing": "Le modèle préféré de ce profil",
        "model_failed": "Le PC gaming n'a pas pu activer le modèle préféré de ce profil",
    }
    text = messages.get(code, "Le PC gaming n'est pas disponible.")
    return (text + " " + detail).strip() if detail else text


def _select_body(root: str, token: str, ref: str, state=None):
    """POST /api/v1/model body from a library ref (or None): keeps tuning and vision."""
    ref = str(ref or "").strip()
    if not ref:
        return None
    st_model = (state or {}).get("model") or {} if isinstance(state, dict) else {}
    family = model = ""
    vision_present = None
    status, payload = _api_call(root, token, "GET", "/api/v1/models/library", timeout=5.0)
    if status == 200 and isinstance(payload.get("models"), list):
        for entry in payload["models"]:
            if isinstance(entry, dict) and entry.get("ref") == ref:
                family = str(entry.get("family") or "").strip()
                model = str(entry.get("model") or "").strip()
                if "vision" in entry:
                    vision = entry.get("vision")
                    vision_present = bool(vision.get("present")) if isinstance(vision, dict) else bool(vision)
                break
    if not (family and model):
        if ref.startswith("file:"):
            family, model = "file", ref[5:]
        elif "/" in ref:
            family, model = ref.split("/", 1)
        else:
            return None
    body = {"family": family, "model": model}
    # Keep the user's engine tuning and picture reader when switching model.
    current_vision = str(st_model.get("vision") or "").strip()
    if vision_present is True:
        body["vision"] = current_vision if current_vision in ("yes", "gpu", "cpu") else "yes"
    elif vision_present is False:
        body["vision"] = "no"
    elif current_vision:
        body["vision"] = current_vision
    for key in ("context", "kv"):
        value = str(st_model.get(key) or "").strip()
        if value:
            body[key] = value
    return body


def _ensure_ready(root: str, token: str, mac: str, wake_timeout: int,
                  preferred_ref: str = "", notice=None) -> dict:
    """Make the PC gaming serve (wake it if needed) and load the preferred model.

    ``notice`` is Hermes' optional wait-notice callback: when it is provided, an
    explained wait (with the median duration measured on this installation) is
    shown while the PC wakes or switches model, then cleared.

    Returns ``{"ok": bool, "status": int, "code": str, "message": str, "state": dict|None}``.
    """
    started = time.monotonic()
    deadline = started + max(10.0, float(wake_timeout))
    announced = False

    def announce(kind: str, estimate=None) -> None:
        nonlocal announced
        announced = True
        _say(notice, _wait_label(kind, estimate))

    def clear() -> None:
        nonlocal announced
        if announced:
            announced = False
            _say(notice, "")

    try:
        status, payload = _state(root, token, timeout=4.0)
        state = payload if status == 200 else None
        phase = _phase_of(state)
        if status in (401, 403):
            _journal("error", code="unauthorized", message="token refused")
            return {"ok": False, "status": 503, "code": "unauthorized",
                    "message": _error_message("unauthorized"), "state": None}
        if status == 200 and phase in _TERMINAL_PHASES:
            code = "in_use" if phase == "human" else phase
            _journal("unavailable", code=code, phase=phase)
            return {"ok": False, "status": 503, "code": code,
                    "message": _error_message(code), "state": state}
        woke = status != 200
        if woke:
            # unreachable: asleep or powered off -> Wake-on-LAN
            if not _normalise_mac(mac):
                _journal("error", code="no_mac", message="PC unreachable and no wake MAC configured")
                return {"ok": False, "status": 503, "code": "no_mac",
                        "message": _error_message("no_mac"), "state": None}
            announce("wake", _timing_estimate("wake"))
            host = urllib.parse.urlsplit(root).hostname or ""
            sent = _send_wol(mac, host)
            _journal("wake_sent" if sent else "error", mac=_normalise_mac(mac), sent=bool(sent),
                     **({} if sent else {"code": "wol_failed", "message": "magic packet failed"}))
        if not (status == 200 and phase == "serving"):
            if not woke:
                announce("start")
            outcome, state = _read_events_until_serving(root, token, deadline)
            if outcome != "serving":
                clear()
                code = {"human": "in_use", "off": "retired", "powering_off": "powering_off",
                        "unauthorized": "unauthorized", "timeout": "timeout"}.get(outcome, "unreachable")
                _journal("timeout" if code == "timeout" else "error", code=code, outcome=outcome,
                         waited_s=round(time.monotonic() - started, 1))
                return {"ok": False, "status": 503, "code": code, "message": _error_message(code),
                        "state": state}
            waited = round(time.monotonic() - started, 1)
            _journal("serving", waited_s=waited, phase="serving")
            if woke:
                _timing_record("wake", waited)
            clear()
        # The PC serves: enforce this profile's preferred model (chosen in the plugin).
        if preferred_ref:
            current = str(((state or {}).get("model") or {}).get("ref") or "")
            if current != preferred_ref:
                body = _select_body(root, token, preferred_ref, state)
                if not body:
                    _journal("error", code="model_missing", model=preferred_ref)
                    return {"ok": False, "status": 503, "code": "model_missing",
                            "message": _error_message("model_missing", preferred_ref + " est introuvable sur le PC gaming (choisis-en un autre dans le plugin Cadger)."),
                            "state": state}
                switch_started = time.monotonic()
                announce("switch", _timing_estimate("switch") or 20)
                status, payload = _api_call(root, token, "POST", "/api/v1/model", body, timeout=15.0)
                if status != 200:
                    clear()
                    message = ""
                    if isinstance(payload.get("error"), dict):
                        message = str(payload["error"].get("message") or payload["error"].get("code") or "")
                    _journal("error", code="model_failed", model=preferred_ref, status=status, message=message)
                    return {"ok": False, "status": 503, "code": "model_failed",
                            "message": _error_message("model_failed", preferred_ref + (" : " + message if message else "")),
                            "state": state}
                outcome, state = _read_events_until_serving(root, token, deadline, want_ref=preferred_ref)
                clear()
                if outcome != "serving":
                    code = {"human": "in_use", "off": "retired", "powering_off": "powering_off",
                            "unauthorized": "unauthorized", "timeout": "timeout"}.get(outcome, "unreachable")
                    _journal("error", code=code, outcome=outcome, model=preferred_ref)
                    return {"ok": False, "status": 503, "code": code, "message": _error_message(code),
                            "state": state}
                switched = round(time.monotonic() - switch_started, 1)
                _timing_record("switch", switched)
                _journal("model_switched", model=preferred_ref, waited_s=switched)
        return {"ok": True, "status": 200, "code": "ok", "message": "", "state": state}
    finally:
        clear()


def _lock_for(root: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(root)
        if lock is None:
            lock = _LOCKS[root] = threading.Lock()
        return lock


class _WakeContext:
    """Thread-safe per-endpoint guard: one wake/model switch at a time per PC."""

    def __init__(self, root: str):
        self.root = root
        self._thread_lock = _lock_for(root)
        self._file = None

    def __enter__(self):
        self._thread_lock.acquire()
        try:
            self._file = open(os.path.join(tempfile.gettempdir(), "cadger-wake-%s.lock"
                                           % hashlib.sha1(self.root.encode()).hexdigest()[:12]), "a+")
            try:
                import fcntl
                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX)
            except Exception:  # noqa: BLE001 - non-POSIX or unsupported filesystem
                pass
        except OSError:
            self._file = None
        return self

    def __exit__(self, *exc):
        try:
            if self._file is not None:
                try:
                    import fcntl
                    fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
                except Exception:  # noqa: BLE001
                    pass
                self._file.close()
        except OSError:
            pass
        self._thread_lock.release()
        return False


def _response_error(request, status: int, code: str, message: str):
    import httpx
    body = json.dumps({"error": {"message": message, "type": "cadger_" + code,
                                 "param": None, "code": "cadger_" + code}}).encode("utf-8")
    return httpx.Response(status, headers={"Content-Type": "application/json"}, content=body,
                          request=request)


def _status_error(status: int, body: bytes, request):
    """A 503 we pass through (or a fresh error) -> httpx.Response."""
    import httpx
    return httpx.Response(status, headers={"Content-Type": "application/json"}, content=body,
                          request=request)


def _read_503(body: bytes) -> tuple[str, bool]:
    """(phase, retryable) from a cadger 503 JSON body, ('', False) otherwise."""
    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception:  # noqa: BLE001
        return "", False
    if not isinstance(payload, dict):
        return "", False
    phase = str(payload.get("phase") or "")
    if not phase and isinstance(payload.get("error"), dict):
        details = payload["error"].get("details")
        if isinstance(details, dict):
            phase = str(details.get("phase") or "")
        code = str(payload["error"].get("code") or "")
        if code == "human_present":
            phase = phase or "human"
        elif code == "retired":
            phase = phase or "off"
    return phase, bool(payload.get("retryable"))


def _make_transport(inner, root: str, token: str, settings_getter, wait_notice=None):
    import httpx

    class CadgerTransport(httpx.BaseTransport):
        """Wake the PC gaming (or wait for its preferred model), then replay."""

        def _precheck(self, request):
            """Enforce the profile's preferred model even when the PC already serves.

            Only when a preferred model is configured: a quick state read (no
            wake) decides whether the PC serves it; otherwise the shared recovery
            path wakes / waits / switches before the request is sent.
            """
            try:
                settings = settings_getter()
                preferred = settings.get("preferred_model") or ""
                root, token = settings.get("root") or "", settings.get("token") or ""
                if not preferred or not root:
                    return None
                status, payload = _state(root, token, timeout=1.5)
                if status == 200 and _phase_of(payload) == "serving":
                    current = str(((payload.get("model") or {}).get("ref") or ""))
                    if current == preferred:
                        return None
                result = self._recover("precheck")
                if not result["ok"]:
                    return _response_error(request, result["status"], result["code"], result["message"])
                return None
            except Exception:  # noqa: BLE001 - precheck must never break a request
                return None

        def handle_request(self, request):
            try:
                request.read()
            except Exception:  # noqa: BLE001
                pass
            early = self._precheck(request)
            if early is not None:
                return early
            try:
                response = inner.handle_request(request)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.NetworkError) as exc:
                result = self._recover(str(exc))
                if not result["ok"]:
                    return _response_error(request, result["status"], result["code"], result["message"])
                try:
                    return inner.handle_request(request)
                except Exception as again:  # noqa: BLE001
                    result = self._recover("retry: %s" % again)
                    if not result["ok"]:
                        return _response_error(request, result["status"], result["code"], result["message"])
                    return _response_error(request, 503, "unreachable", _error_message("timeout"))
            if response.status_code == 503:
                try:
                    body = response.read()
                except Exception:  # noqa: BLE001
                    body = b""
                try:
                    response.close()
                except Exception:  # noqa: BLE001
                    pass
                phase, retryable = _read_503(body)
                if retryable and phase in _WAITABLE_PHASES:
                    result = self._recover("503 phase=%s" % phase)
                    if result["ok"]:
                        try:
                            return inner.handle_request(request)
                        except Exception as again:  # noqa: BLE001
                            result = self._recover("retry: %s" % again)
                    if not result["ok"]:
                        return _response_error(request, result["status"], result["code"], result["message"])
                return _status_error(503, body, request)
            return response

        def _recover(self, reason: str) -> dict:
            settings = settings_getter()
            root, token, mac = settings["root"], settings["token"], settings["mac"]
            if not root:
                return {"ok": False, "status": 503, "code": "not_configured",
                        "message": "L'URL du PC gaming n'est pas configurée dans le plugin Cadger.", "state": None}
            with _WakeContext(root):
                return _ensure_ready(root, token, mac, settings["wake_timeout"],
                                     settings.get("preferred_model") or "", notice=wait_notice)

    return CadgerTransport()


# ── provider profile ──────────────────────────────────────────────────────────

def _live_settings(api_key: str = "", base_url: str = "") -> dict:
    tool = _tool_settings()
    base = _base_url(base_url) or configured_base_url()
    return {"root": _root_url(base), "token": _token(api_key), "mac": tool["mac"],
            "wake_timeout": tool["wake_timeout"], "preferred_model": tool["preferred_model"]}


class CadgerProfile(ProviderProfile):
    """cadger: the OpenAI-compatible endpoint of a PC gaming that sleeps when unused."""

    def runtime_base_url(self, *, api_key, default, env_url):
        """Where requests go: the plugin's `url` setting, then the env/default routing."""
        for candidate in (_setting_url(), _base_url(env_url), _base_url(default)):
            if candidate:
                return candidate
        return DEFAULT_BASE_URL

    def fetch_models(self, *, api_key=None, base_url=None, timeout=8.0):
        """No live listing: Hermes shows the one static model ``cadger``.

        The picker never contacts the PC (never wakes it, never blocks). The real
        model is chosen per profile in the cadger plugin (``plugins.entries.cadger``
        setting ``model``) and enforced when a request reaches the PC.
        """
        return None

    def create_client(self, **client_kwargs):
        """The standard OpenAI client with a transport that wakes the PC gaming.

        Uses the public ``ProviderProfile.create_client`` seam; falls back to the
        standard client (returning None) when openai/httpx are unavailable.
        """
        try:
            import httpx
            import openai
        except Exception:  # noqa: BLE001
            return None
        api_key = str(client_kwargs.get("api_key") or "")
        base = _base_url(client_kwargs.get("base_url")) or configured_base_url()
        settings_getter = lambda: _live_settings(api_key, base)  # noqa: E731
        # Optional Hermes core callback (newer Hermes): explained wait frames shown by
        # the desktop instead of its fixed "taking longer than usual" timer. Ignored
        # when Hermes does not pass one.
        wait_notice = client_kwargs.get("wait_notice")
        inner = httpx.HTTPTransport()
        transport = _make_transport(inner, _root_url(base), _token(api_key), settings_getter,
                                    wait_notice=wait_notice if callable(wait_notice) else None)
        timeout = client_kwargs.get("timeout")
        try:
            http_client = httpx.Client(transport=transport, timeout=httpx.Timeout(
                connect=10.0, read=float(timeout) if isinstance(timeout, (int, float)) else 600.0,
                write=60.0, pool=60.0))
        except Exception:  # noqa: BLE001
            return None
        allowed = ("api_key", "organization", "project", "base_url", "websocket_base_url",
                   "timeout", "max_retries", "default_headers", "default_query",
                   "_strict_response_validation")
        kwargs = {k: v for k, v in client_kwargs.items() if k in allowed}
        kwargs["api_key"] = api_key or "cadger"
        kwargs["base_url"] = base or configured_base_url()
        kwargs["http_client"] = http_client
        kwargs.setdefault("max_retries", 0)
        try:
            return openai.OpenAI(**kwargs)
        except Exception:  # noqa: BLE001
            try:
                http_client.close()
            except Exception:  # noqa: BLE001
                pass
            return None

    def build_client_kwargs_extras(self, **context):
        """A retry is the caller's decision: 503 tells whether retrying makes sense."""
        return {"max_retries": 0}

    def get_model_context_length(self, model: str):
        """The context window of the model the PC gaming serves (from its state).

        Never wakes the PC: the last known value is reused while the PC sleeps.
        """
        settings = _live_settings()
        root, token = settings["root"], settings["token"]
        if not root:
            return None
        status, payload = _state(root, token, timeout=2.0)
        if status == 200:
            try:
                context = int(str(((payload.get("model") or {}).get("context") or "")).strip())
            except (TypeError, ValueError):
                context = 0
            if context > 0:
                _CONTEXT_CACHE[root] = context
                return context
        return _CONTEXT_CACHE.get(root)


def env_base_url() -> str:
    """CADGER_BASE_URL (Hermes' base-URL override), then CADGER_URL / CADGER_API_URL."""
    for name in ("CADGER_BASE_URL", "CADGER_URL", "CADGER_API_URL"):
        url = _base_url(os.environ.get(name))
        if url:
            return url
    return ""


def configured_base_url() -> str:
    """The endpoint to use right now: plugin setting, then environment, then default."""
    return _setting_url() or env_base_url() or DEFAULT_BASE_URL
