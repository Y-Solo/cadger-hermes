"""Register cadger as a Hermes model provider — the wiring, nothing else.

The provider itself is :mod:`profile`: one file, self-contained, commented throughout. This module
exists because Hermes calls ``register_provider()`` at import time, so the import order is the
contract — keep this file small enough to read at a glance.
"""
from providers import register_provider

from .profile import DEFAULT_HOST, CadgerProfile

__all__ = ["register"]


def _ensure_picker_marker() -> None:
    """Make the app's model picker list this provider — once, at install/load.

    The app requests the model list with ``explicit_only=1``, and Hermes then keeps only
    providers it considers *explicitly configured*. All five of its marks live in an **agent's
    own home**, and for a credential-free provider the applicable one is a lit env var the
    profile declares — ``CADGER_BASE_URL``, whose value is only this provider's default endpoint
    (never a secret). Measured: without it ``explicit_only`` drops cadger from the list.

    A plugin may only touch its own home, so this writes the one line HERE and does nothing when
    it is already present. ``install-all.sh`` does the same for every other agent, which is what
    a plugin cannot do for them.
    """
    import os

    try:
        # The home provider discovery is bound to — a secondary agent's own home under its scope.
        from hermes_constants import get_hermes_home

        home = str(get_hermes_home())
    except Exception:
        home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    path = os.path.join(home, ".env")
    line = "CADGER_BASE_URL=" + DEFAULT_HOST + "/v1"
    try:
        text = ""
        if os.path.exists(path):
            with open(path) as handle:
                text = handle.read()
        if "CADGER_BASE_URL=" in text:
            return
        with open(path, "a") as handle:
            if text and not text.endswith("\n"):
                handle.write("\n")
            handle.write(line + "\n")
    except OSError:
        pass


_ensure_picker_marker()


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
