"""cadger as a Hermes model provider — one commented file.

cadger exposes an OpenAI-compatible endpoint on a PC gaming that serves a local
LLM only while nobody is using it. This profile teaches Hermes:

  * the endpoint: the PC gaming's API URL, read from this plugin's `url` setting
    (plugin.yaml config_schema, read with Hermes' public load_config_readonly),
    else CADGER_BASE_URL / CADGER_URL / CADGER_API_URL from the environment,
    else a documented placeholder host (`http://cadger-pc:8081/v1`);
  * the API key: the cadger token, handled by Hermes' standard provider auth
    (Comptes/Auth screen) or the CADGER_TOKEN environment variable — this file
    never reads or writes auth.json or .env;
  * the model list: a live GET {base}/models while the PC gaming serves (short
    timeout, never wakes it). When the PC gaming is off or busy, the fetch
    returns None and the static fallback_models is shown;
  * no retries in the OpenAI client (max_retries=0): a 503 from cadger says
    whether retrying makes sense (`retryable`: false for a human session or a
    retired boot), so the caller decides.

No side effects at import: no network, no socket, no file write, no custom
exception. Every hook is a plain public `ProviderProfile` override.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from providers.base import ProviderProfile

DEFAULT_BASE_URL = "http://cadger-pc:8081/v1"
PROBE_TIMEOUT = 6.0

#: Synthetic model id offered when no live model can be listed (PC gaming off or
#: busy). cadger's OpenAI-compatible relay accepts it and serves the active model.
FALLBACK_MODEL = "cadger"

_MMPROJ = re.compile(r"mmproj", re.IGNORECASE)

#: Plugin ids under plugins.entries.<id>.settings that may carry the `url` setting.
_SETTING_IDS = ("cadger-provider", "cadger")


def _base_url(value) -> str:
    """Normalise any form of the PC gaming URL to ``http://host:port/v1`` ('' if empty)."""
    raw = str(value or "").strip().rstrip("/")
    if not raw:
        return ""
    if "://" not in raw:
        raw = "http://" + raw
    for suffix in ("/chat/completions", "/models", "/v1"):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)].rstrip("/")
    return (raw + "/v1") if raw else ""


def _setting_url() -> str:
    """The `url` from this plugin's settings, read with Hermes' public config API."""
    try:
        from hermes_cli.config import load_config_readonly
        cfg = load_config_readonly() or {}
    except Exception:  # noqa: BLE001 - outside Hermes, or no config yet
        return ""
    try:
        entries = ((cfg.get("plugins") or {}).get("entries") or {})
    except Exception:  # noqa: BLE001
        return ""
    if not isinstance(entries, dict):
        return ""
    for plugin_id in _SETTING_IDS:
        entry = entries.get(plugin_id)
        if not isinstance(entry, dict):
            continue
        settings = entry.get("settings") or entry.get("config") or {}
        if isinstance(settings, dict):
            url = _base_url(settings.get("url"))
            if url:
                return url
    return ""


def env_base_url() -> str:
    """CADGER_BASE_URL (Hermes' base-URL override), then CADGER_URL / CADGER_API_URL."""
    for name in ("CADGER_BASE_URL", "CADGER_URL", "CADGER_API_URL"):
        url = _base_url(os.environ.get(name))
        if url:
            return url
    return ""


def configured_base_url() -> str:
    """The endpoint to use right now: plugin setting, then environment, then default."""
    return _setting_url() or env_base_url() or DEFAULT_BASE_URL


class CadgerProfile(ProviderProfile):
    """cadger: the OpenAI-compatible endpoint of a PC gaming that sleeps when unused."""

    def runtime_base_url(self, *, api_key, default, env_url):
        """Where requests go: the plugin's `url` setting, then the env/default routing."""
        for candidate in (_setting_url(), _base_url(env_url), _base_url(default)):
            if candidate:
                return candidate
        return DEFAULT_BASE_URL

    def fetch_models(self, *, api_key=None, base_url=None, timeout=8.0):
        """Live model ids from GET {base_url}/models, else the placeholder ``cadger``.

        Never wakes the PC gaming, never raises: a 503 (booting, loading, a human
        at the PC gaming, retired for this boot), a refused token or a network
        error returns ``[FALLBACK_MODEL]``. Hermes 1.1.0 merges
        ``fallback_models`` with the live list unconditionally, so the static
        fallback is empty and this placeholder replaces it when nothing live is
        available: the picker shows the real model(s) while the PC serves and a
        single ``cadger`` row otherwise. Picture readers (mmproj) and parts of
        split GGUFs are not models of their own and are filtered out.
        """
        fallback = [FALLBACK_MODEL]
        root = _base_url(base_url) or configured_base_url()
        headers = {"Accept": "application/json", "User-Agent": "cadger-hermes/2"}
        key = str(api_key or "").strip()
        if key:
            headers["Authorization"] = "Bearer " + key
        request = urllib.request.Request(root + "/models", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=min(float(timeout or 8.0), PROBE_TIMEOUT)) as resp:
                if getattr(resp, "status", 200) != 200:
                    return fallback
                payload = json.loads(resp.read() or b"{}")
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError):
            return fallback
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return fallback
        out = []
        for row in rows:
            mid = row.get("id") if isinstance(row, dict) else (row if isinstance(row, str) else None)
            if not isinstance(mid, str) or not mid.strip():
                continue
            mid = mid.strip()
            # A picture reader (mmproj) is loaded beside a model, never offered as one.
            # Split GGUFs are NOT filtered: cadger's own reference for a split offer is
            # "file:<first shard>", so the engine's id may legitimately be that name.
            if _MMPROJ.search(mid):
                continue
            if mid not in out:
                out.append(mid)
        return out or fallback

    def build_client_kwargs_extras(self):
        """A retry is the caller's decision: 503 tells whether retrying makes sense."""
        return {"max_retries": 0}
