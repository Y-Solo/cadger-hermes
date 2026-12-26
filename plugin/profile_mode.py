"""Use Cadger for this Hermes profile while the cadger plugin is installed.

Simple rule, no user switch: when the cadger plugin is loaded (and its sibling
``cadger-provider`` plugin is present), the profile's main model becomes
``cadger`` (provider ``cadger``, model ``cadger``) and the auxiliary-task
timeouts are raised to cover a Wake-on-LAN + model load. Auxiliary tasks keep
their ``provider: auto`` setting: Hermes' own "auto means my main model" rule
routes them to Cadger too, including tasks added by future Hermes versions.

The previous ``model`` and ``auxiliary`` config sections are snapshotted in
``<profile>/plugin-data/cadger/previous-config.json`` the first time. The
``ctx.on_unload`` callback (public Hermes plugin API) puts them back when the
plugin is disabled or removed while Hermes is running.

Everything is best effort: a failure here is logged and never breaks the
plugin's tools. Public Hermes config APIs only.
"""
from __future__ import annotations

import copy
import json
import logging
import time
from pathlib import Path

try:  # Hermes >= 0.23.6 public helpers
    from hermes_cli import config as _cfg
except Exception:  # pragma: no cover - outside Hermes (unit tests import functions directly)
    _cfg = None

logger = logging.getLogger("cadger.profile_mode")

MODEL_ID = "cadger"
PROVIDER_ID = "cadger"
DEFAULT_WAKE_TIMEOUT = 300
_MIN_TIMEOUT_FLOOR = 120
_MIN_TIMEOUT_CEILING = 900


def _profile_home() -> Path:
    if _cfg is not None and hasattr(_cfg, "get_config_path"):
        return Path(_cfg.get_config_path()).parent
    return Path.home() / ".hermes"


def _snapshot_path() -> Path:
    return _profile_home() / "plugin-data" / "cadger" / "previous-config.json"


def _entry_settings(cfg: dict, plugin_id: str) -> dict:
    try:
        entries = ((cfg.get("plugins") or {}).get("entries") or {})
    except Exception:  # noqa: BLE001
        entries = {}
    entry = entries.get(plugin_id) if isinstance(entries, dict) else None
    if isinstance(entry, dict):
        settings = entry.get("settings") or entry.get("config") or {}
        if isinstance(settings, dict):
            return settings
    return {}


def _raw_config() -> dict:
    """The user's config.yaml as a mutable dict (never a merged defaults view when avoidable)."""
    if _cfg is not None and hasattr(_cfg, "read_user_config_raw"):
        raw = _cfg.read_user_config_raw(_cfg.get_config_path())
        return raw if isinstance(raw, dict) else {}
    if _cfg is not None and hasattr(_cfg, "load_config_readonly"):
        raw = _cfg.load_config_readonly() or {}
        return raw if isinstance(raw, dict) else {}
    return {}


def _replace_raw(cfg: dict) -> None:
    if _cfg is not None and hasattr(_cfg, "atomic_config_replace") \
            and hasattr(_cfg, "read_user_config_raw"):
        path = _cfg.get_config_path()
        _cfg.atomic_config_replace(path, cfg)
        finish = getattr(_cfg, "finish_interactive_config_save", None)
        if callable(finish):
            finish(path)
        return
    if _cfg is not None and hasattr(_cfg, "save_config"):
        partial = {}
        if isinstance(cfg.get("model"), dict):
            partial["model"] = cfg["model"]
        if isinstance(cfg.get("auxiliary"), dict):
            partial["auxiliary"] = cfg["auxiliary"]
        _cfg.save_config(partial, merge_existing=True)
        return
    raise RuntimeError("hermes_cli.config is not available")


def _merged_config() -> dict:
    if _cfg is not None and hasattr(_cfg, "load_config_readonly"):
        try:
            merged = _cfg.load_config_readonly() or {}
        except Exception:  # noqa: BLE001
            return {}
        if isinstance(merged, dict):
            return merged
    return _raw_config()


def _wake_timeout() -> int:
    settings = _entry_settings(_merged_config(), "cadger")
    try:
        value = int(settings.get("wake_timeout"))
    except (TypeError, ValueError):
        value = DEFAULT_WAKE_TIMEOUT
    return max(10, min(3600, value))


def _min_aux_timeout() -> int:
    wanted = _wake_timeout() + 60
    return max(_MIN_TIMEOUT_FLOOR, min(_MIN_TIMEOUT_CEILING, wanted))


def _aux_timeouts(merged: dict, minimum: int) -> dict:
    """``{task: timeout}`` for every auxiliary task with a numeric timeout below the floor."""
    changes = {}
    auxiliary = merged.get("auxiliary")
    if not isinstance(auxiliary, dict):
        return changes
    for task, settings in auxiliary.items():
        if not isinstance(settings, dict) or "timeout" not in settings:
            continue
        try:
            current = float(settings.get("timeout"))
        except (TypeError, ValueError):
            continue
        if current < minimum:
            changes[task] = minimum
    return changes


def _provider_plugin_present() -> bool:
    return (_profile_home() / "plugins" / "cadger-provider" / "plugin.yaml").is_file()


def _read_snapshot() -> dict | None:
    try:
        path = _snapshot_path()
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_snapshot(data: dict) -> None:
    path = _snapshot_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _delete_snapshot() -> None:
    try:
        _snapshot_path().unlink()
    except OSError:
        pass


def apply_mode() -> bool:
    """Apply the Cadger profile config; returns True when the config was changed.

    Idempotent. Does nothing when the sibling provider plugin is absent (and
    restores the previous config if a snapshot from an earlier install exists).
    """
    if _cfg is None:
        return False
    if not _provider_plugin_present():
        if _read_snapshot() is not None:
            restore_mode()
        return False
    raw = _raw_config()
    if not raw:
        return False
    snapshot = _read_snapshot()
    raw_model = raw.get("model")
    already_cadger = isinstance(raw_model, dict) and str(raw_model.get("provider") or "").strip() == PROVIDER_ID
    if snapshot is None and not already_cadger:
        snapshot = {"saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "model": copy.deepcopy(raw_model),
                    "auxiliary": copy.deepcopy(raw.get("auxiliary")),
                    "preexisting_cadger": False}
        _write_snapshot(snapshot)
    elif snapshot is None and already_cadger:
        snapshot = {"saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "model": None, "auxiliary": copy.deepcopy(raw.get("auxiliary")),
                    "preexisting_cadger": True}
        _write_snapshot(snapshot)

    merged = _merged_config()
    minimum = _min_aux_timeout()
    timeout_changes = _aux_timeouts(merged, minimum)

    model = dict(raw_model) if isinstance(raw_model, dict) else {}
    for key in ("base_url", "api_mode", "api_key", "key_env", "api_key_env", "context_length",
                "organization", "project"):
        model.pop(key, None)
    model["default"] = MODEL_ID
    model["provider"] = PROVIDER_ID

    auxiliary = dict(raw.get("auxiliary") or {}) if isinstance(raw.get("auxiliary"), dict) else {}
    for task, timeout in timeout_changes.items():
        section = dict(auxiliary.get(task) or {}) if isinstance(auxiliary.get(task), dict) else {}
        section["timeout"] = timeout
        auxiliary[task] = section

    changed = model != raw_model or auxiliary != (raw.get("auxiliary") or {})
    if not changed and already_cadger:
        return False
    raw["model"] = model
    raw["auxiliary"] = auxiliary
    _replace_raw(raw)
    logger.info("Cadger profile mode applied (model=cadger, aux timeouts=%d)", len(timeout_changes))
    return True


def restore_mode() -> bool:
    """Put back the snapshotted ``model`` and ``auxiliary`` sections (uninstall/disable)."""
    if _cfg is None:
        return False
    snapshot = _read_snapshot()
    if snapshot is None:
        return False
    try:
        raw = _raw_config()
        if not raw:
            return False
        if not snapshot.get("preexisting_cadger"):
            model = snapshot.get("model")
            if isinstance(model, dict):
                raw["model"] = copy.deepcopy(model)
            else:
                raw.pop("model", None)
        auxiliary = snapshot.get("auxiliary")
        if isinstance(auxiliary, dict):
            raw["auxiliary"] = copy.deepcopy(auxiliary)
        else:
            raw.pop("auxiliary", None)
        _replace_raw(raw)
        _delete_snapshot()
        logger.info("Cadger profile mode restored")
        return True
    except Exception:  # noqa: BLE001
        logger.warning("could not restore the previous Hermes config", exc_info=True)
        return False


def activate(ctx=None) -> bool:
    """Called from the plugin's register(ctx): apply + register the unload restore."""
    try:
        if ctx is not None and hasattr(ctx, "on_unload"):
            try:
                ctx.on_unload(restore_mode)
            except Exception:  # noqa: BLE001
                logger.debug("on_unload registration failed", exc_info=True)
        return apply_mode()
    except Exception:  # noqa: BLE001 - never break plugin registration
        logger.warning("Cadger profile mode activation failed", exc_info=True)
        return False
