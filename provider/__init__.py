"""cadger — an on-demand LAN LLM, registered as a Hermes inference provider.

What cadger is
--------------
A gaming PC that sleeps most of the day and serves a local model over the LAN when
nobody is at its keyboard. Its controller speaks plain OpenAI on ``<box>/v1`` with **no
API key** — the machine trusts the LAN and never calls out — and publishes the models it
holds on ``GET /v1/models``.

This profile honours cadger's own integration spec, in full:

* **Wake on demand, in the client.** The box is normally OFF, so before every request the
  provider's client wakes it (Wake-on-LAN) and waits out the cold start. There is no relay
  and no external process: the logic lives in :mod:`provider._wake`.
* **Never wake to list.** :func:`CadgerProfile.fetch_models` reads a cached catalogue
  (:mod:`provider._catalogue`) refreshed only while the box is already up, so "show the
  models" is free even when the box sleeps.
* **No key, ever.** ``env_vars`` names only ``CADGER_BASE_URL`` (the endpoint), no API-key
  variable; the box — and its LAN — require no credential.

Nothing is installed on the target from here: this profile only describes an endpoint and
wakes it.
"""
from __future__ import annotations

from typing import Any

from providers import register_provider
from providers.base import ProviderProfile

from . import _catalogue, _wake

# The box itself — NOT a relay. cadger's controller speaks OpenAI on :8081; point
# CADGER_BASE_URL elsewhere only if you run a relay in front (one layer, not two).
DEFAULT_BASE_URL = "http://192.168.10.204:8081/v1"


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


register_provider(CadgerProfile(
    name="cadger",
    aliases=("cadger-lan", "cadger-llm"),
    display_name="cadger",
    description="On-demand LAN LLM — a gaming PC that serves a local model when idle",
    env_vars=("CADGER_BASE_URL",),
    base_url=DEFAULT_BASE_URL,
    models_url=DEFAULT_BASE_URL + "/models",
    supports_health_check=False,
))
