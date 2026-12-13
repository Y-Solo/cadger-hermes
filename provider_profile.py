"""The cadger provider profile (registered by the package __init__)."""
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
