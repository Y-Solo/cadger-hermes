"""cadger for Hermes — one package, three jobs.

* the **provider**: the box registered so its models appear in the model picker, and a
  client that wakes the box on demand (see :mod:`cadger.provider_profile`);
* the **tools**: the box's whole API, read and write (see :mod:`cadger.register`);
* the **desktop half**: a pane and a settings form (see ``desktop/plugin.js``).

The provider is registered here, at package import, so one installable folder does
everything.
"""
from providers import register_provider

from .provider_profile import CadgerProfile
from .register import register

__all__ = ["register"]

register_provider(CadgerProfile(
    name="cadger",
    aliases=("cadger-lan", "cadger-llm"),
    display_name="cadger",
    description="On-demand LAN LLM — a gaming PC that serves a local model when idle",
    env_vars=("CADGER_BASE_URL",),
    base_url="http://192.168.10.204:8081/v1",
    models_url="http://192.168.10.204:8081/v1/models",
    supports_health_check=False,
))
