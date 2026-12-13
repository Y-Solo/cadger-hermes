"""cadger as a Hermes **model provider** — the documented kind for a picker entry.

Hermes discovers model providers from ``$HERMES_HOME/plugins/model-providers/<name>/`` and from
a flat ``$HERMES_HOME/plugins/<name>/`` **only when ``plugin.yaml`` declares
``kind: model-provider``** (``hermes_cli/plugins_discovery.py::gate_manifest`` skips that kind in
the general loader). Two consequences that matter in practice:

* discovery is **live** — a running process picks the provider up on its next provider lookup, so
  a fix here needs no gateway restart (a standalone package that calls ``register_provider()``
  by hand gets no such treatment);
* the provider half is **default-on**, and it carries no tools: the tools and the desktop pane
  live in the sibling ``plugins/cadger/`` package (one folder, one kind — the docs' rule).

cadger needs no credential. Its profile answers the authentication question itself
(``resolve_api_key_secret``) and its models come from a **live view** of the box's cached
catalogue, so a picker entry shows the models the box actually serves — and never invents one.
"""
from providers import register_provider

from .provider_profile import CadgerProfile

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
