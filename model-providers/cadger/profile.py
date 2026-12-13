"""cadger as a Hermes **model provider** — the picker entry, self-contained.

Why this folder exists
----------------------
Hermes discovers a model provider from ``$HERMES_HOME/plugins/model-providers/<name>/`` and a
running process picks it up on its **next provider lookup** (no gateway restart). A folder is
either a provider or a general plugin — never both — so cadger's tools and desktop pane live in
the sibling ``plugins/cadger/`` package. This file needs nothing from it.

What the two halves share: TWO FILES, and nothing else
------------------------------------------------------
``$HERMES_HOME/cache/cadger/box.json``        ``{"api_url": "http://host:8081", "mac": "..."}``
``$HERMES_HOME/cache/cadger/catalogue.json``  ``{"ids": ["<model id>", ...]}``

The pane writes both. This half only reads them, so a model the box has published shows up in
the picker without a restart — and a box that has never been awake shows NO model, because
nothing is ever invented.

The rules cadger itself fixed (its agent-integration spec)
----------------------------------------------------------
* The box is normally **off**. Wake it with a Wake-on-LAN magic packet, then WAIT: firmware POST
  plus loading a multi-gigabyte model takes minutes (300 s budget).
* ``GET /health`` is a **liveness probe only**; it deliberately does not rearm the box's idle
  timer. Never poll it in a loop and never read it as "the LLM is ready".
* ``GET /v1/models`` answers 200 when the engine is ready, 503 while it loads, and
  ``X-LLM-State: busy`` means a human holds the GPU — a PAUSE, never an error.
* A failed wake stays **retryable**.
* Listing the models must NEVER wake the box: it reads the cache.
"""
from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from typing import Any

from providers.base import ProviderProfile

# The box's address, and the two files the pane writes. Overridable by one env var each.
DEFAULT_HOST = "http://192.168.10.204:8081"
WAKE_BUDGET = float(os.environ.get("CADGER_WAKE_BUDGET", "300") or 300)

# A constant, not a secret: cadger has NO credential and its box ignores the Authorization
# header. Hermes' picker only lists providers it believes are authenticated, and it never asks
# a profile — so the profile answers with this (deliberately not one of the placeholder words
# Hermes rejects). See resolve_api_key_secret() below and the README.
PLACEHOLDER_KEY = "cadger-lan-noauth"


# ── the two files the pane writes ────────────────────────────────────────────────────────
def _cache_dir() -> str:
    try:
        from hermes_constants import get_hermes_home
        home = str(get_hermes_home())
    except Exception:
        home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    return os.path.join(home, "cache", "cadger")


def _read_json(name: str) -> dict:
    try:
        with open(os.path.join(_cache_dir(), name)) as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def api_url() -> str:
    """The controller base: the env override, else the address saved from the pane, else the default."""
    explicit = (os.environ.get("CADGER_API_URL") or "").strip().rstrip("/")
    saved = str(_read_json("box.json").get("api_url") or "").strip().rstrip("/")
    return explicit or saved or DEFAULT_HOST


def mac() -> str:
    """The wake MAC: the env override, else the one saved from the pane, else ''."""
    explicit = (os.environ.get("CADGER_MAC") or "").strip()
    return explicit or str(_read_json("box.json").get("mac") or "").strip()


def catalogue_ids() -> list[str]:
    """The model ids the box last published (a cache read — this NEVER wakes the box)."""
    ids = _read_json("catalogue.json").get("ids")
    return [str(i) for i in ids if isinstance(i, str) and i.strip()] if isinstance(ids, list) else []


# ── the box: is it up, and wake it ───────────────────────────────────────────────────────
def _get(path: str, timeout: float) -> tuple[int, dict]:
    """``(status, headers)``; status 0 means unreachable."""
    request = urllib.request.Request(api_url() + path, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read()
            return response.status, {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}
    except (urllib.error.URLError, OSError):
        return 0, {}


def controller_up(timeout: float = 6.0) -> bool:
    """Liveness only (see the module docstring: this does not rearm the idle timer)."""
    return _get("/health", timeout)[0] == 200


def engine_state(timeout: float = 6.0) -> str:
    """``ready`` | ``busy`` | ``loading`` | ``down`` — X-LLM-State is authoritative."""
    status, headers = _get("/v1/models", timeout)
    if status == 200:
        return "ready"
    if status == 0:
        return "down"
    return "busy" if (headers.get("x-llm-state") or "").lower() == "busy" else "loading"


def send_wol() -> bool:
    """Broadcast the Wake-on-LAN magic packet (6x 0xFF + 16x MAC) to UDP :9. stdlib only."""
    raw = mac().replace(":", "").replace("-", "").replace(".", "")
    if len(raw) != 12:
        return False
    try:
        payload = b"\xff" * 6 + bytes.fromhex(raw) * 16
    except ValueError:
        return False
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(payload, ("255.255.255.255", 9))
        sock.close()
        return True
    except OSError:
        return False


class Awake(Exception):
    """The box did not come up within the wake budget. Retryable — say so, never cache the failure."""


class Busy(Exception):
    """A human holds the GPU: a PAUSE, not a failure. Do not retry; the box resumes by itself."""


class WakingUp(Exception):
    """Recoverable for the client: from an exception constructor the message is the first argument."""

    def __init__(self, message: str = "cadger is waking up — this may take a few minutes") -> None:
        super().__init__(message)


def ensure_awake(budget: float | None = None) -> None:
    """Block until the box serves. Fast path when it is already up; else one WoL, then poll.

    Never arms a "tried recently" delay before a wake lands: a retry that emits nothing must stay
    distinguishable from a box that refuses to wake.
    """
    budget = WAKE_BUDGET if budget is None else budget
    if not controller_up():
        send_wol()
    elif engine_state() == "ready":
        return
    elif engine_state() == "busy":
        raise Busy()
    deadline = time.time() + budget
    while time.time() < deadline:
        if controller_up(timeout=3.0):
            state = engine_state(timeout=4.0)
            if state == "ready":
                return
            if state == "busy":
                raise Busy()
        time.sleep(5.0)
    raise Awake()


# ── the OpenAI client, wrapped so every chat request wakes the box first ────────────────
class _WakingCompletions:
    def __init__(self, inner: Any, guard) -> None:
        self._inner = inner
        self._guard = guard

    def create(self, *args: Any, **kwargs: Any) -> Any:
        self._guard()          # wake here, and only here
        return self._inner.create(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class _WakingChat:
    def __init__(self, inner: Any, guard) -> None:
        self._inner = inner
        self.completions = _WakingCompletions(inner.completions, guard)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class WakingCadgerClient:
    """The real OpenAI client with ``chat.completions.create`` fronted by the wake.

    Everything else (streams, extra kwargs, other endpoints) delegates untouched.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.chat = _WakingChat(inner.chat, self._wake)

    @staticmethod
    def _wake() -> None:
        ensure_awake()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


# ── the profile ─────────────────────────────────────────────────────────────────────────
class _LiveCatalogue:
    """``fallback_models`` for a keyless provider: a live view of the cached catalogue.

    Hermes calls ``fetch_models()`` only when an API key resolves, and cadger has none — so the
    picker shows exactly ``fallback_models``. Returning a live view (with a 2 s memo, because the
    picker reads it two or three times per build) means the models a wake just cached appear
    without a restart. Only ever a cache read: listing never wakes the box.
    """

    _TTL = 2.0

    def __init__(self) -> None:
        self._at = 0.0
        self._ids: tuple[str, ...] = ()

    def _ids_now(self) -> tuple[str, ...]:
        if time.monotonic() - self._at > self._TTL:
            self._ids = tuple(catalogue_ids())
            self._at = time.monotonic()
        return self._ids

    def __iter__(self):
        return iter(self._ids_now())

    def __len__(self) -> int:
        return len(self._ids_now())

    def __bool__(self) -> bool:
        return bool(self._ids_now())

    def __getitem__(self, index):
        return self._ids_now()[index]

    def __contains__(self, item) -> bool:
        return item in self._ids_now()

    def __eq__(self, other) -> bool:
        return tuple(self._ids_now()) == tuple(other or ())

    def __repr__(self) -> str:
        return repr(self._ids_now())


class CadgerProfile(ProviderProfile):
    """cadger: a keyless, OpenAI-compatible LAN endpoint that wakes on demand."""

    # ``fallback_models`` is a dataclass field on the base, which an instance attribute would
    # shadow — hence the property plus the setter that swallows the dataclass default.
    @property
    def fallback_models(self):
        return self.__dict__.setdefault("_live", _LiveCatalogue())

    @fallback_models.setter
    def fallback_models(self, value) -> None:
        pass

    def resolve_api_key_secret(self):
        """Answer the authentication question with a constant (see PLACEHOLDER_KEY above)."""
        return (PLACEHOLDER_KEY, self.name)

    def runtime_base_url(self, *, api_key: str, default: str, env_url: str) -> str:
        root = (env_url or default or DEFAULT_HOST).strip().rstrip("/")
        for suffix in ("/chat/completions", "/models"):
            if root.endswith(suffix):
                return root[: -len(suffix)].rstrip("/") or DEFAULT_HOST
        return root or DEFAULT_HOST

    def fetch_models(self, *, api_key: str | None = None, base_url: str | None = None,
                     timeout: float = 8.0) -> list[str] | None:
        """The cached catalogue — never a network call, never a wake."""
        return catalogue_ids() or None

    def create_client(self, **client_kwargs: Any) -> Any:
        """The public OpenAI client, wrapped so a chat wakes the box first."""
        import openai

        kwargs = dict(client_kwargs)
        kwargs.setdefault("max_retries", 0)     # a retry must be the caller's decision
        return WakingCadgerClient(openai.OpenAI(**kwargs))
