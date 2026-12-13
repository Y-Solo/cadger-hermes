"""Make the model picker show cadger in the agent home this plugin is loaded in.

Why this file exists
--------------------
Hermes allows a plugin folder to be exactly ONE kind. A ``kind: model-provider`` folder is picked
up by provider discovery and is deliberately SKIPPED by the general plugin loader
(``hermes_cli/plugins_discovery.py::gate_manifest`` — "a second import here would create two
``ProviderProfile`` instances"), so that kind can register no tools. So the 12 tools and the
desktop pane ship as a ``kind: standalone`` package (this folder), and the model provider ships
beside it as ``model-providers/cadger/`` — the one layout Hermes documents.

To make ONE install URL enough, this package places that bundled provider into its OWN agent home
at load. A plugin may write only its own home, and the app's Install dialog installs this package
into the agent the user picked — so the provider, and the two marks the picker needs, appear for
that same agent with no shell command and no restart. ``install-all.sh`` does the same for every
OTHER agent, which a plugin cannot do for them.

Every step is idempotent and best-effort: an already-placed provider is left untouched, and a
read-only home never breaks the tools.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

# The box's OpenAI endpoint. Used only as the value of the picker's env marker (a URL, never a
# secret) and as the placeholder auth entry's base_url. Same value the provider ships as its default.
DEFAULT_BASE_URL = "http://192.168.10.204:8081/v1"

# The provider ships INSIDE this package; copying from here is the single source of truth.
_BUNDLED_PROVIDER = Path(__file__).resolve().parent / "model-providers" / "cadger"

# cadger has no credential. Hermes lists a provider in the picker only when it looks authenticated,
# and it never asks the profile — this one placeholder entry is what tells Hermes cadger is usable.
# The value must not be a word Hermes rejects as a placeholder ("none", "placeholder", …).
_AUTH_ENTRY = {
    "provider": "cadger",
    "type": "api_key",
    "api_key": "cadger-lan-noauth",
    "base_url": DEFAULT_BASE_URL,
    "note": "cadger has no credential; this entry only tells Hermes the provider is usable",
}


def _home() -> Path:
    """The agent home this plugin is loaded in — the same home the loader found it under.

    ``get_hermes_home()`` follows the active profile scope, so a plugin loaded for a secondary
    agent writes into THAT agent's home and nowhere else.
    """
    try:
        from hermes_constants import get_hermes_home

        return Path(get_hermes_home())
    except Exception:
        return Path(os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes"))


def _copy_provider(home: Path) -> None:
    """Put the bundled provider folder where Hermes discovers providers, once.

    Hermes reads ``$HERMES_HOME/plugins/model-providers/<name>/`` live, so the provider works the
    moment the folder exists — no restart. A folder that is already there is left untouched, so
    the ``install-all.sh`` symlink is never clobbered.
    """
    target = home / "plugins" / "model-providers" / "cadger"
    if not _BUNDLED_PROVIDER.is_dir() or target.exists():
        return
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            _BUNDLED_PROVIDER, target, ignore=shutil.ignore_patterns("__pycache__")
        )
    except OSError:
        pass


def _record_auth_entry(home: Path) -> None:
    """Add cadger to this home's ``auth.json`` once, so the picker sees it as authenticated.

    Written through a temp file + ``os.replace`` to keep ``auth.json``'s private (``0600``) mode.
    A home that already names cadger is left alone.
    """
    path = home / "auth.json"
    try:
        data = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(data, dict):
            data = {}
        providers = data.get("providers")
        if not isinstance(providers, dict):
            providers = {}
            data["providers"] = providers
        if "cadger" in providers:
            return
        providers["cadger"] = dict(_AUTH_ENTRY)
        home.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(home), prefix=".auth-")
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except (OSError, ValueError):
        pass


def _write_picker_marker(home: Path) -> None:
    """Write the one line the app's ``explicit_only`` picker needs, once.

    The app asks for the model list with ``explicit_only=1``, and Hermes then keeps only providers
    it considers explicitly configured. All of its marks live in an agent's own home; for a
    credential-free provider the applicable one is a lit env var the profile declares —
    ``CADGER_BASE_URL``, whose value is only the provider's default endpoint, never a secret.
    Read live, per request. A home that already carries it is left alone.
    """
    path = home / ".env"
    marker = "CADGER_BASE_URL=" + DEFAULT_BASE_URL
    try:
        text = path.read_text() if path.exists() else ""
        if "CADGER_BASE_URL=" in text:
            return
        home.mkdir(parents=True, exist_ok=True)
        with path.open("a") as handle:
            if text and not text.endswith("\n"):
                handle.write("\n")
            handle.write(marker + "\n")
    except OSError:
        pass


def _seed_model_list() -> None:
    """Cache the box's model list once, but ONLY when the box already answers.

    A keyless provider's picker shows exactly ``fallback_models`` — a live view of
    ``$HERMES_HOME/cache/cadger/catalogue.json``, and cadger's ``fetch_models`` only ever reads that
    cache; it never calls the box. So on a fresh install nothing knows the models until someone asks
    the box once. The pane's Refresh and the ``cadger_wake`` tool do that on demand; this does it at
    load when the box HAPPENS to be awake, which is what breaks the fresh-install deadlock (an empty
    picker has no model to pick, so nothing wakes anything). It never wakes the box — the liveness
    probe sees it already up — and a home that already has a cached list is left alone.
    """
    from . import cadger_api

    if Path(cadger_api._cache_path()).exists():
        return
    try:
        cadger_api.cached_or_refresh()
    except Exception:
        pass


def ensure_provider_in_home() -> None:
    """Ready the cadger provider in this plugin's own home (idempotent; called at import)."""
    home = _home()
    _copy_provider(home)
    _record_auth_entry(home)
    _write_picker_marker(home)
    _seed_model_list()
