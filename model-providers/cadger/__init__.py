"""Register cadger as a Hermes model provider — the wiring, nothing else.

The provider itself is :mod:`profile`: one file, self-contained, commented throughout. This module
exists because Hermes calls ``register_provider()`` at import time, so the import order is the
contract — keep this file small enough to read at a glance.
"""
from providers import register_provider

from .profile import DEFAULT_HOST, CadgerProfile

__all__ = ["register"]

register_provider(CadgerProfile(
    name="cadger",
    aliases=("cadger-lan", "cadger-llm"),
    display_name="cadger",
    description="On-demand LAN LLM — a gaming PC that serves a local model when idle",
    env_vars=("CADGER_BASE_URL",),      # one base-URL override; cadger needs no key
    base_url=DEFAULT_HOST + "/v1",
    models_url=DEFAULT_HOST + "/v1/models",
    supports_health_check=False,        # /health is liveness only — see profile.py
))
