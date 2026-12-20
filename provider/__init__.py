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
    display_name="cadger",
    description="On-demand LAN LLM on a PC gaming: serves while nobody is using it",
    # CADGER_TOKEN is the API token (also the tool plugin's secret setting);
    # CADGER_BASE_URL, being the final *_BASE_URL entry, is Hermes' base URL override.
    env_vars=("CADGER_TOKEN", "CADGER_BASE_URL"),
    base_url=configured_base_url(),
    models_url="",
    auth_type="api_key",
    # Static, shown when the PC gaming is off/busy and the live fetch returns None.
    # "cadger" is accepted as a request model id by the OpenAI-compatible relay.
    fallback_models=("cadger",),
    supports_health_check=False,   # hermes doctor's /models probe would report a sleeping PC
    supports_model_listing=True,
    default_aux_model="",
))
