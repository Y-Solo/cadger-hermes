"""The cadger provider profile (registered by the package __init__).

The box itself — NOT a relay. cadger's controller speaks OpenAI on :8081 with no key; point
CADGER_BASE_URL elsewhere only if you run a relay in front (cadger: "one layer, not two").
"""
from __future__ import annotations

import time
from typing import Any

from providers.base import ProviderProfile

from . import _catalogue, _wake

DEFAULT_BASE_URL = "http://192.168.10.204:8081/v1"

# A constant, NOT a secret: cadger requires no key at all, and its box ignores the
# Authorization header. Hermes' picker lists only "authenticated" providers, so the profile
# answers the authentication question itself (see CadgerProfile.resolve_api_key_secret) with
# this value — deliberately not one of the placeholder words Hermes rejects.
_PLACEHOLDER_KEY = "cadger-lan-noauth"


class _LiveCatalogue:
    """``fallback_models`` for a keyless provider: a tuple-like view over the cached list.

    Hermes only calls ``fetch_models()`` when an API key resolves, and a keyless provider
    never has one — so its models come from ``fallback_models``, which must therefore be
    **live**. This view re-reads the cache on each access (with a short memo) so the models
    a wake just cached appear in the picker without a restart. It is only ever a cache
    read — it never wakes the box to list.
    """

    _TTL = 2.0

    def __init__(self) -> None:
        self._at = 0.0
        self._ids: tuple[str, ...] = ()

    def _get(self) -> tuple[str, ...]:
        now = time.monotonic()
        if now - self._at > self._TTL:
            self._ids = tuple(_catalogue.models(probe_timeout=1.0) or ())
            self._at = now
        return self._ids

    def __iter__(self):
        return iter(self._get())

    def __len__(self) -> int:
        return len(self._get())

    def __bool__(self) -> bool:
        return bool(self._get())

    def __getitem__(self, index):
        return self._get()[index]

    def __contains__(self, item) -> bool:
        return item in self._get()

    def __eq__(self, other) -> bool:
        return tuple(self._get()) == tuple(other or ())

    def __repr__(self) -> str:
        return repr(self._get())


class _WakingCompletions:
    """``client.chat.completions`` that wakes the box, then delegates untouched."""

    def __init__(self, inner: Any, guard) -> None:
        self._inner = inner
        self._guard = guard

    def create(self, *args: Any, **kwargs: Any) -> Any:
        self._guard()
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
    """A thin passthrough over the real OpenAI client that wakes the box per request.

    Every attribute the SDK exposes delegates unchanged; only ``chat.completions.create``
    is intercepted, and only to run the wake first. The response/stream is returned as-is.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.chat = _WakingChat(inner.chat, self._wake)

    @staticmethod
    def _wake() -> None:
        _wake.ensure_awake()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class CadgerProfile(ProviderProfile):
    """cadger: a keyless, OpenAI-compatible LAN endpoint that wakes on demand."""

    # ``fallback_models`` is a dataclass field on the base, so an instance attribute would
    # shadow a plain property — hence the no-op setter that swallows the dataclass default.
    # This is what makes the picker's list live for a keyless provider (it never calls
    # fetch_models): the models a wake just cached show up without a restart.
    @property
    def fallback_models(self):
        live = self.__dict__.get("_live")
        if live is None:
            live = _LiveCatalogue()
            self.__dict__["_live"] = live
        return live

    @fallback_models.setter
    def fallback_models(self, value) -> None:
        pass

    def resolve_api_key_secret(self):
        """Answer with a fixed placeholder key.

        Hermes' model picker lists only providers it sees as **authenticated**
        (``list_authenticated_providers``), and a keyless provider is not — so cadger would be
        invisible no matter how good its endpoint is. cadger itself needs NO key (it trusts the
        LAN), so this profile answers the authentication question itself, with a constant: the
        box ignores the ``Authorization`` header entirely.
        """
        return (_PLACEHOLDER_KEY, "cadger")

    def runtime_base_url(self, *, api_key: str, default: str, env_url: str) -> str:
        root = (env_url or default or DEFAULT_BASE_URL).strip().rstrip("/")
        for suffix in ("/chat/completions", "/models"):
            if root.endswith(suffix):
                root = root[: -len(suffix)].rstrip("/")
                break
        return root or DEFAULT_BASE_URL

    def fetch_models(self, *, api_key: str | None = None, base_url: str | None = None,
                     timeout: float = 8.0) -> list[str] | None:
        """The cached catalogue (never wakes the box); None lets the caller fall back."""
        return _catalogue.models()

    def create_client(self, **client_kwargs: Any) -> Any:
        """The real OpenAI client, wrapped so every chat request wakes the box first.

        Built on the public ``openai`` surface (no Hermes-private imports): the caller has
        already stripped its own TLS keys, so the kwargs are the standard ``OpenAI(...)``
        set. Only ``chat.completions.create`` is fronted, and only to run the wake; the
        response or stream is returned untouched.
        """
        import openai

        kwargs = dict(client_kwargs)
        kwargs.setdefault("max_retries", 0)
        return WakingCadgerClient(openai.OpenAI(**kwargs))
