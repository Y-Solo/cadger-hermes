"""Register cadger as a Hermes model provider (kind: model-provider).

Hermes imports this package when it discovers model-provider plugins; the only
contract is that it calls providers.register_provider() at import. Reading the
configured URL (a local config file) is the only import-time work: no network,
no socket, no file write. The actual HTTP calls happen later in fetch_models()
and in the OpenAI client Hermes builds from the profile.
"""
from providers import register_provider

from .profile import CadgerProfile, configured_base_url


register_provider(CadgerProfile(
    name="cadger",
    aliases=("cadger-lan",),
    display_name="Cadger",
    description="On-demand LAN LLM on a PC gaming: serves while nobody is using it",
    # CADGER_TOKEN is the API token (also the tool plugin's secret setting);
    # CADGER_BASE_URL, being the final *_BASE_URL entry, is Hermes' base URL override.
    env_vars=("CADGER_TOKEN", "CADGER_BASE_URL"),
    base_url=configured_base_url(),
    models_url="",
    auth_type="api_key",
    # The ONE model Hermes sees for this provider. The real model is chosen per
    # profile in the cadger plugin (setting "model") and enforced by the transport
    # when a request reaches the PC; fetch_models() never contacts the PC.
    fallback_models=("cadger",),
    # Canonical model_overrides schema; read by Hermes' catalog/vision lookup.
    model_capabilities={"cadger": {"supports_vision": True, "supports_tools": True,
                                   "supports_reasoning": True}},
    supports_health_check=False,   # hermes doctor's /models probe would report a sleeping PC
    supports_model_listing=False,
    default_aux_model="",
))
