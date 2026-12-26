"""cadger pane backend: an async pass-through to the PC gaming's cadger API.

Mounted by Hermes at /api/plugins/cadger/ (the plugin's dashboard namespace).
Every route forwards to the controller with the URL/token/MAC from the plugin's
own settings (plugin.yaml config_schema, read with Hermes' public config and
secret helpers), falling back to CADGER_URL / CADGER_TOKEN / CADGER_MAC in the
process environment. All blocking HTTP runs in a worker thread: no handler
blocks the event loop. Nothing is stored here and no shell runs on the PC gaming.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import APIRouter, Body
from fastapi.responses import StreamingResponse

# The client lives at the tool plugin root; load it by path (Hermes imports this
# module standalone, so a relative package import is not available here).
_spec = importlib.util.spec_from_file_location(
    "cadger_control_client", Path(__file__).resolve().parents[1] / "cadger_client.py")
_client_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_client_mod)

router = APIRouter()

PLUGIN_IDS = ("cadger",)
PROVIDER_ID = "cadger-provider"
SECRET_NAME = "CADGER_TOKEN"

# UI preferences (plugin.yaml config_schema: ui_mode, ui_language, ui_sections).
UI_MODES = ("simple", "expert")
UI_LANGUAGES = ("auto", "fr", "en")
UI_SECTIONS = ("models", "engine", "benchmark", "updates")

# Portable backup format: one JSON file for the Hermes plugin settings and,
# when the PC gaming answers, the non-secret PC config profile.
BACKUP_FORMAT = "cadger.backup"
BACKUP_VERSION = 1
_BACKUP_TOP = ("format", "version", "exported_at", "cadger_version", "hermes", "pc", "secrets")
_HERMES_KEYS = ("url", "mac", "wake_timeout", "ui_mode", "ui_language", "ui_sections", "model", "provider")
_TOOL_SETTING_KEYS = ("url", "mac", "wake_timeout", "ui_mode", "ui_language", "ui_sections", "model")


def _hermes_config() -> dict:
    """Hermes' configuration, read-only ({} outside Hermes or before any config)."""
    try:
        from hermes_cli.config import load_config_readonly  # public Hermes API
        cfg = load_config_readonly() or {}
    except Exception:  # noqa: BLE001 - outside Hermes (tests) or no config yet
        cfg = {}
    return cfg if isinstance(cfg, dict) else {}


def _entry_settings(plugin_id: str, cfg=None) -> dict:
    """plugins.entries.<plugin_id>.settings (or .config) from a Hermes config dict."""
    cfg = _hermes_config() if cfg is None else cfg
    try:
        entries = ((cfg.get("plugins") or {}).get("entries") or {})
    except Exception:  # noqa: BLE001
        entries = {}
    if isinstance(entries, dict):
        entry = entries.get(plugin_id)
        if isinstance(entry, dict):
            settings = entry.get("settings") or entry.get("config") or {}
            if isinstance(settings, dict):
                return settings
    return {}


def _settings() -> dict:
    """This plugin's settings (plugins.entries.<id>.settings), read-only."""
    for plugin_id in PLUGIN_IDS:
        settings = _entry_settings(plugin_id)
        if settings:
            return settings
    return {}


def _secret(name: str = SECRET_NAME) -> str:
    """The secret from Hermes: active scope, else the current profile's .env, else env.

    Dashboard plugin requests do not run inside an agent turn, so no secret
    scope may be bound (multi-profile Hermes raises UnscopedSecretError).
    `hermes_cli.config.get_env_value` is the public reader the plugins settings
    page itself uses: it reads the current profile's `.env`, where the plugin's
    `type: secret` setting (`env: CADGER_TOKEN`) lives.
    """
    value = None
    try:
        from agent.secret_scope import get_secret  # public Hermes API
        value = get_secret(name)
    except Exception:  # noqa: BLE001 - no active secret scope (dashboard request)
        value = None
    if not value:
        try:
            from hermes_cli.config import get_env_value  # public Hermes API (profile .env)
            value = get_env_value(name)
        except Exception:  # noqa: BLE001 - outside Hermes (tests) or unreadable env
            value = None
    if not value:
        value = os.environ.get(name)
    return str(value or "").strip()


def _int_in(value, default: int, low: int, high: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if low <= number <= high else default


def _clean_sections(raw) -> list:
    """Known expert sections in order, from a comma/semicolon separated string or list."""
    if isinstance(raw, (list, tuple)):
        parts = [str(part).strip().lower() for part in raw]
    else:
        parts = [part.strip().lower()
                 for part in str(raw or "").replace(";", ",").split(",")]
    return [name for name in UI_SECTIONS if name in parts]


def _ui_prefs(settings=None) -> dict:
    settings = _settings() if settings is None else settings
    mode = str(settings.get("ui_mode") or "simple").strip().lower()
    language = str(settings.get("ui_language") or "auto").strip().lower()
    return {
        "mode": mode if mode in UI_MODES else "simple",
        "language": language if language in UI_LANGUAGES else "auto",
        "sections": _clean_sections(settings.get("ui_sections")),
    }


def _client(settings=None, token=None):
    settings = _settings() if settings is None else settings
    return _client_mod.CadgerClient(
        url=settings.get("url") or os.environ.get("CADGER_URL", ""),
        token=_secret() if token is None else token,
        mac=settings.get("mac") or os.environ.get("CADGER_MAC", ""),
        wake_timeout=_int_in(settings.get("wake_timeout"), 300, 1, 86400),
    )


def _answer(triple) -> dict:
    status, payload, headers = triple
    out = {"http_status": status}
    state = headers.get("x-llm-state") if isinstance(headers, dict) else None
    if state:
        out["x_llm_state"] = state
    if isinstance(payload, dict):
        out.update(payload)
    else:
        out["body"] = payload
    return out


async def _call(method: str, path: str, body=None, timeout: float = 20.0) -> dict:
    client = _client()
    return _answer(await asyncio.to_thread(client.call, method, path, body, timeout))


@router.get("/status")
async def status():
    """Local settings snapshot (never waits on the PC gaming's network)."""
    client = _client()
    return {"configured": client.configured(), "url": client.url,
            "token_set": bool(client.token), "mac_set": bool(client.mac),
            "wake_timeout": client.wake_timeout, "ui": _ui_prefs(),
            "model": str(_settings().get("model") or "").strip()}


@router.get("/state")
async def state():
    return await _call("GET", "/api/v1/state", None, 8.0)


@router.get("/models")
async def models():
    return await _call("GET", "/api/v1/models")


@router.post("/model")
async def model(payload: dict = Body(...)):
    body = dict(payload) if isinstance(payload, dict) else payload
    prefer = ""
    if isinstance(body, dict):
        # The Models tab sends the picked library ref here: this profile then
        # prefers that model on the PC gaming (the provider enforces it later).
        prefer = str(body.pop("prefer_ref", "") or "").strip()
    answer = await _call("POST", "/api/v1/model", body, 60.0)
    if prefer and isinstance(answer, dict) and answer.get("http_status") == 200:
        try:
            await asyncio.to_thread(_write_plugin_settings, PLUGIN_IDS[0], {"model": prefer})
        except Exception as exc:  # noqa: BLE001 - the PC switch already happened
            answer = dict(answer)
            answer["preference_saved"] = False
            answer["warning"] = "model preference not saved: %s" % exc
    return answer


@router.post("/engine/bench")
async def engine_bench(payload: dict = Body(...)):
    return await _call("POST", "/api/v1/engine/bench", payload, 30.0)


@router.get("/operations")
async def operations():
    """Recent operations (model downloads, fetches...): lets the UI resume a running download."""
    return await _call("GET", "/api/v1/operations", None, 15.0)


@router.get("/operations/{operation_id}")
async def operation(operation_id: str):
    return await _call("GET", "/api/v1/operations/%s" % operation_id)


def _journal_file() -> Path:
    try:
        from hermes_cli.config import get_config_path  # public Hermes API (profile config)
        return Path(get_config_path()).parent / "plugin-data" / "cadger" / "events.jsonl"
    except Exception:  # noqa: BLE001
        return Path(os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes"))) \
            / "plugin-data" / "cadger" / "events.jsonl"


@router.get("/journal")
async def journal(limit: int = 50):
    """Last wake / model-switch / task events written by the cadger provider (expert debug)."""
    limit = max(1, min(200, int(limit)))
    events = []
    try:
        lines = _journal_file().read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines[-limit:]:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            events.append(item)
    return {"events": events}


@router.get("/engine/logs")
async def engine_logs(lines: int = 80):
    lines = max(1, min(500, int(lines)))
    return await _call("GET", "/api/v1/engine/logs?lines=%d" % lines)


@router.get("/doctor")
async def doctor():
    return await _call("GET", "/api/v1/doctor")


@router.post("/restart")
async def restart():
    return await _call("POST", "/api/v1/restart", {}, 30.0)


@router.post("/wake")
async def wake():
    client = _client()
    if not client.configured():
        return {"sent": False, "ok": False,
                "note": "set the PC gaming URL in the plugin settings first"}
    if not client.mac:
        return {"sent": False, "ok": False,
                "note": "no wake MAC configured in the plugin settings"}
    # Never send a magic packet to a PC gaming that answers.
    status, payload, _ = await asyncio.to_thread(client.call, "GET", "/api/v1/state", None, 5.0)
    if status in (401, 403):
        error = payload.get("error") if isinstance(payload, dict) else None
        return {"sent": False, "ok": False, "reachable": True,
                "error": error if isinstance(error, dict) else {
                    "code": "unauthorized", "message": "the cadger token is missing or invalid"}}
    if status == 200:
        phase = payload.get("phase") if isinstance(payload, dict) else None
        return {"sent": False, "ok": True, "reachable": True, "phase": phase,
                "note": "the PC gaming is on (phase: %s); nothing to wake" % phase}
    sent = await asyncio.to_thread(client.send_wol)
    return {"sent": bool(sent), "ok": bool(sent), "reachable": False,
            "note": ("magic packet sent; the PC gaming boots and loads its model over the next "
                     "few minutes" if sent else "the magic packet could not be sent")}


@router.get("/settings")
async def settings():
    """The PC gaming's runtime settings (idle timeout, engine, auto-update switches)."""
    return await _call("GET", "/api/v1/settings")


@router.post("/settings")
async def update_settings(payload: dict = Body(...)):
    """Change runtime settings on the PC gaming (POST here -> PUT /api/v1/settings)."""
    if not isinstance(payload, dict) or not payload:
        return {"http_status": 400,
                "error": {"code": "bad_request", "message": "send a JSON object of settings"}}
    allowed = ("idle_timeout", "engine_auto_update", "cadger_auto_update")
    unknown = sorted(k for k in payload if k not in allowed)
    if unknown:
        return {"http_status": 400,
                "error": {"code": "bad_request",
                          "message": "unknown setting(s): %s - allowed: %s"
                                     % (", ".join(unknown), ", ".join(allowed))}}
    return await _call("PUT", "/api/v1/settings", payload, 30.0)


@router.get("/library")
async def model_library():
    """The PC's model library: descriptor offers + files in the store + download states.

    ``preferred_model`` is the model this Hermes profile uses on the PC gaming
    (choosing it in the Models tab writes ``plugins.entries.cadger.settings.model``).
    """
    answer = await _call("GET", "/api/v1/models/library", None, 20.0)
    if isinstance(answer, dict):
        answer = dict(answer)
        answer["preferred_model"] = str(_settings().get("model") or "").strip()
    return answer


@router.post("/library/download")
async def model_library_download(payload: dict = Body(...)):
    """Download an offered model (missing parts + its picture reader when asked)."""
    if not isinstance(payload, dict) or not str(payload.get("ref") or "").strip():
        return {"http_status": 400,
                "error": {"code": "bad_request", "message": "ref is required"}}
    return await _call("POST", "/api/v1/models/library/download",
                       {"ref": str(payload["ref"]).strip(),
                        "vision": bool(payload.get("vision", False))}, 30.0)


@router.post("/library/delete")
async def model_library_delete(payload: dict = Body(...)):
    """Delete an installed model (never the active one) and its unused picture reader."""
    if not isinstance(payload, dict) or not str(payload.get("ref") or "").strip():
        return {"http_status": 400,
                "error": {"code": "bad_request", "message": "ref is required"}}
    return await _call("POST", "/api/v1/models/library/delete",
                       {"ref": str(payload["ref"]).strip(),
                        "delete_vision": bool(payload.get("delete_vision", True))}, 30.0)


@router.post("/models/fetch")
async def model_fetch(payload: dict = Body(...)):
    """Download a custom model (or picture reader) from a URL, with verification."""
    if not isinstance(payload, dict):
        return {"http_status": 400,
                "error": {"code": "bad_request", "message": "send a JSON object"}}
    body = {"url": str(payload.get("url") or "").strip(),
            "name": str(payload.get("name") or "").strip()}
    sha = str(payload.get("sha256") or "").strip().lower()
    if sha:
        body["sha256"] = sha
    if payload.get("size") not in (None, ""):
        body["size"] = payload.get("size")
    return await _call("POST", "/api/v1/models/fetch", body, 30.0)


@router.get("/engine")
async def engine_info():
    """Active engine surface: tuning, forwarded knobs, engine.env, capabilities."""
    return await _call("GET", "/api/v1/engine", None, 20.0)


@router.post("/engine/env")
async def engine_env(payload: dict = Body(...)):
    """Set/unset engine.env parameters (MTP, DRAFTER, VRAM_RESERVE, TUNE, ...)."""
    if not isinstance(payload, dict):
        return {"http_status": 400,
                "error": {"code": "bad_request", "message": "send set and/or unset"}}
    body = {}
    if isinstance(payload.get("set"), dict):
        body["set"] = {str(k): str(v) for k, v in payload["set"].items()
                       if not isinstance(v, (dict, list)) and v is not None}
    if isinstance(payload.get("unset"), list):
        body["unset"] = [str(k) for k in payload["unset"]]
    if not body:
        return {"http_status": 400,
                "error": {"code": "bad_request", "message": "send set and/or unset"}}
    return await _call("PUT", "/api/v1/engine/env", body, 30.0)


@router.post("/updates/check")
async def updates_check(payload: dict = Body(default=None)):
    """Force an update check now (engine image and/or cadger release)."""
    target = "all"
    if isinstance(payload, dict) and payload.get("target") in ("all", "engine", "cadger"):
        target = payload["target"]
    return await _call("POST", "/api/v1/updates/check", {"target": target}, 30.0)


# --- portable backup / restore ------------------------------------------------
class BackupError(ValueError):
    """The backup file is invalid; a message says why in plain words."""


def _valid_url(value) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if any(ch.isspace() for ch in raw):
        raise BackupError("a URL must not contain spaces")
    normalised = _client_mod.normalise_url(raw)
    if not (normalised.startswith("http://") or normalised.startswith("https://")):
        raise BackupError("a URL must start with http:// or https://")
    return normalised


def _effective_hermes() -> dict:
    """The Hermes-side settings a backup carries (tool plugin + provider URL)."""
    settings = _settings()
    prefs = _ui_prefs(settings)
    provider = _entry_settings(PROVIDER_ID)
    return {
        "url": _client_mod.normalise_url(settings.get("url") or os.environ.get("CADGER_URL", "")),
        "mac": str(settings.get("mac") or os.environ.get("CADGER_MAC", "")).strip(),
        "wake_timeout": _int_in(settings.get("wake_timeout"), 300, 1, 86400),
        "ui_mode": prefs["mode"],
        "ui_language": prefs["language"],
        "ui_sections": ",".join(prefs["sections"]),
        "model": str(settings.get("model") or "").strip(),
        "provider": {
            "url": _client_mod.normalise_url(
                provider.get("url") or os.environ.get("CADGER_BASE_URL", "")),
        },
    }


def validate_backup(data) -> dict:
    """Strictly validate a cadger.backup document; returns its normalized form."""
    if not isinstance(data, dict):
        raise BackupError("backup must be a JSON object")
    unknown = sorted(set(data) - set(_BACKUP_TOP))
    if unknown:
        raise BackupError("unknown backup key(s): %s" % ", ".join(unknown))
    if data.get("format") != BACKUP_FORMAT:
        raise BackupError("format must be %r" % BACKUP_FORMAT)
    version = data.get("version")
    if isinstance(version, bool) or version != BACKUP_VERSION:
        raise BackupError("unsupported backup version %r (expected %d)"
                          % (version, BACKUP_VERSION))
    out = {}
    hermes = data.get("hermes")
    if hermes is not None:
        if not isinstance(hermes, dict):
            raise BackupError("hermes must be an object")
        unknown = sorted(set(hermes) - set(_HERMES_KEYS))
        if unknown:
            raise BackupError("unknown hermes key(s): %s" % ", ".join(unknown))
        clean = {}
        for key in ("url", "ui_sections", "model"):
            if key in hermes:
                if not isinstance(hermes[key], str):
                    raise BackupError("hermes.%s must be a string" % key)
                clean[key] = hermes[key].strip()
        if "url" in clean:
            clean["url"] = _valid_url(clean["url"])
        if "mac" in hermes:
            mac = hermes["mac"]
            if not isinstance(mac, str):
                raise BackupError("hermes.mac must be a string")
            if mac.strip() and not _client_mod.normalise_mac(mac):
                raise BackupError("hermes.mac is not a MAC address")
            clean["mac"] = mac.strip()
        if "wake_timeout" in hermes:
            timeout = hermes["wake_timeout"]
            if isinstance(timeout, bool) or not isinstance(timeout, int) \
                    or not 1 <= timeout <= 86400:
                raise BackupError("hermes.wake_timeout must be an integer between 1 and 86400")
            clean["wake_timeout"] = timeout
        if "ui_mode" in hermes:
            if hermes["ui_mode"] not in UI_MODES:
                raise BackupError("hermes.ui_mode must be one of: %s" % ", ".join(UI_MODES))
            clean["ui_mode"] = hermes["ui_mode"]
        if "ui_language" in hermes:
            if hermes["ui_language"] not in UI_LANGUAGES:
                raise BackupError("hermes.ui_language must be one of: %s"
                                  % ", ".join(UI_LANGUAGES))
            clean["ui_language"] = hermes["ui_language"]
        if "ui_sections" in clean:
            bad = [part.strip() for part in clean["ui_sections"].replace(";", ",").split(",")
                   if part.strip() and part.strip().lower() not in UI_SECTIONS]
            if bad:
                raise BackupError("hermes.ui_sections has unknown section(s): %s (known: %s)"
                                  % (", ".join(bad), ", ".join(UI_SECTIONS)))
            clean["ui_sections"] = ",".join(_clean_sections(clean["ui_sections"]))
        if "provider" in hermes:
            provider = hermes["provider"]
            if not isinstance(provider, dict) or set(provider) - {"url"}:
                raise BackupError("hermes.provider must be an object carrying only url")
            clean["provider"] = {}
            if "url" in provider:
                if not isinstance(provider["url"], str):
                    raise BackupError("hermes.provider.url must be a string")
                clean["provider"]["url"] = _valid_url(provider["url"])
        out["hermes"] = clean
    pc = data.get("pc")
    if pc is not None:
        if not isinstance(pc, dict) or pc.get("format") != "cadger.pc-config":
            raise BackupError("pc must be a cadger.pc-config object (or null)")
        out["pc"] = pc
    secrets = data.get("secrets")
    if secrets is not None:
        if not isinstance(secrets, dict) or set(secrets) != {"token"}:
            raise BackupError("secrets must contain exactly: token")
        token = secrets.get("token")
        if not isinstance(token, str) or len(token) < 16 or any(ch.isspace() for ch in token):
            raise BackupError("secrets.token must be a token string (16+ characters, no whitespace)")
        out["secrets"] = {"token": token}
    return out


def _hermes_diff(current: dict, target: dict) -> list:
    changed = []
    for key in _TOOL_SETTING_KEYS:
        if key in target and target[key] != current.get(key):
            changed.append(key)
    provider = target.get("provider") or {}
    if "url" in provider and provider["url"] != (current.get("provider") or {}).get("url"):
        changed.append("provider.url")
    return changed


def _write_plugin_settings(plugin_id: str, values: dict) -> None:
    """Persist plugin settings through Hermes' public writers (never secrets)."""
    if not values:
        return
    try:
        from hermes_cli.plugins_state import save_plugin_setting  # public Hermes API
    except Exception:  # noqa: BLE001 - older Hermes: use the config writer directly
        save_plugin_setting = None
    if save_plugin_setting is not None:
        for key, value in values.items():
            save_plugin_setting(plugin_id, (key,), value)
        return
    from hermes_cli.config import save_config  # public Hermes API
    partial = {"plugins": {"entries": {plugin_id: {"settings": dict(values)}}}}
    save_config(partial, merge_existing=True)


def _write_secret(name: str, value: str) -> None:
    """Write a profile secret through Hermes' public environment writer.

    The same writer the Settings page uses (``save_env_value_secure`` when the
    Hermes build has the credential lifecycle, the plain ``.env`` writer
    otherwise). Nothing here touches auth.json or a Hermes store directly.
    """
    from hermes_cli.config import save_env_value  # public Hermes API
    try:
        from hermes_cli.config import save_env_value_secure  # public Hermes API
    except Exception:  # noqa: BLE001 - older Hermes: no credential lifecycle
        save_env_value_secure = None
    if save_env_value_secure is not None:
        try:
            save_env_value_secure(name, value)
            return
        except Exception:  # noqa: BLE001 - fall back to the plain writer
            pass
    save_env_value(name, value)


def _apply_hermes(target: dict) -> list:
    """Write the backup's Hermes settings; roll back the touched keys on failure."""
    current = _effective_hermes()
    changed = _hermes_diff(current, target)
    if not changed:
        return []
    tool_values = {key: target[key] for key in _TOOL_SETTING_KEYS if key in target}
    provider_values = {}
    if "url" in (target.get("provider") or {}):
        provider_values = {"url": target["provider"]["url"]}
    old_tool = {key: current[key] for key in tool_values}
    old_provider = {"url": current["provider"]["url"]} if provider_values else {}
    try:
        _write_plugin_settings(PLUGIN_IDS[0], tool_values)
        if provider_values:
            _write_plugin_settings(PROVIDER_ID, provider_values)
    except Exception as exc:  # noqa: BLE001 - report + restore the previous values
        try:
            _write_plugin_settings(PLUGIN_IDS[0], old_tool)
            if old_provider:
                _write_plugin_settings(PROVIDER_ID, old_provider)
        except Exception:  # noqa: BLE001 - best effort, the original error is reported
            pass
        raise BackupError("cannot save the Hermes plugin settings: %s" % exc) from exc
    return changed


def _pc_config_call(client, method: str, body, timeout: float = 30.0) -> dict:
    return _answer(client.call(method, "/api/v1/config/import", body, timeout))


@router.get("/backup")
async def backup(include_token: bool = False, include_pc: bool = True):
    """Build a portable backup: Hermes plugin settings + PC config profile (+ token opt-in)."""
    warnings = []
    hermes = _effective_hermes()
    client = _client()
    pc = None
    if include_pc:
        if not client.configured():
            warnings.append("PC gaming URL is not set: the backup carries Hermes settings only")
        else:
            result = await asyncio.to_thread(client.call, "GET", "/api/v1/config/export",
                                             None, 15.0)
            status_code, payload, _ = result
            if status_code == 200 and isinstance(payload, dict) \
                    and payload.get("format") == "cadger.pc-config":
                pc = payload
            else:
                message = ""
                if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
                    message = str(payload["error"].get("message") or payload["error"].get("code") or "")
                warnings.append("PC gaming unreachable or not ready (%s): the backup carries "
                                "Hermes settings only" % (message or "HTTP %s" % status_code))
    document = {
        "format": BACKUP_FORMAT,
        "version": BACKUP_VERSION,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cadger_version": str((pc or {}).get("cadger_version") or ""),
        "hermes": hermes,
        "pc": pc,
    }
    token = client.token
    if include_token and token:
        document["secrets"] = {"token": token}
        warnings.append("the backup contains the API token in clear text: store it carefully")
    filename = "cadger-backup-%s.json" % time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    return {"ok": True, "backup": document, "warnings": warnings,
            "pc_included": pc is not None, "token_included": "secrets" in document,
            "filename": filename}


async def _restore_result(backup_data, dry_run: bool, apply_hermes: bool, apply_pc: bool,
                          restore_token: bool = False) -> dict:
    try:
        document = validate_backup(backup_data)
    except BackupError as exc:
        return {"ok": False, "error": {"code": "invalid_backup", "message": str(exc)}}
    target = document.get("hermes") or {}
    current = _effective_hermes()
    changed = _hermes_diff(current, target)
    token = str((document.get("secrets") or {}).get("token") or "")
    token_present = bool(token)
    # Writing a secret is opt-in: the caller must ask for it explicitly.
    restore_the_token = bool(restore_token and token_present and apply_hermes)
    warnings = []
    if token_present and not restore_the_token:
        warnings.append("the token is never written to Hermes by a restore: copy it and paste it "
                        "into Settings -> Plugins -> cadger (API token), then Accounts/Auth")
    secrets_part = {"token_present": token_present, "restore": restore_the_token}
    if dry_run:
        hermes_part = {"changed": changed, "current": current,
                       "target": {key: target[key] for key in target if key != "provider"},
                       "provider": target.get("provider", {})}
        pc_part = None
        if "pc" in document and apply_pc:
            merged = dict(current)
            merged.update(target)
            client = _client(merged, token=(_secret() or (document.get("secrets") or {}).get("token", "")))
            pc_part = await asyncio.to_thread(
                _pc_config_call, client, "PUT", {"profile": document["pc"], "dry_run": True})
            if pc_part.get("http_status") == 0:
                warnings.append("PC gaming unreachable: its configuration would not be restored now")
        return {"ok": True, "dry_run": True, "hermes": hermes_part, "pc": pc_part,
                "warnings": warnings, "secrets": secrets_part}
    # Apply: Hermes settings first (with rollback on failure), then the PC section.
    hermes_part = {"changed": [], "current": current, "target": {}}
    if apply_hermes and target:
        try:
            hermes_part["changed"] = await asyncio.to_thread(_apply_hermes, target)
        except BackupError as exc:
            return {"ok": False, "dry_run": False,
                    "error": {"code": "hermes_write_failed", "message": str(exc)}}
        hermes_part["target"] = {key: target[key] for key in target if key != "provider"}
        hermes_part["provider"] = target.get("provider", {})
    secret_ok = True
    secrets_part["restored"] = False
    if restore_the_token:
        try:
            await asyncio.to_thread(_write_secret, SECRET_NAME, token)
            secrets_part["restored"] = True
        except Exception as exc:  # noqa: BLE001 - reported, the other settings stay applied
            secret_ok = False
            warnings.append("the API token could not be restored into Hermes (%s): copy it and "
                            "paste it into Settings -> Plugins -> cadger (API token)" % exc)
    pc_part = None
    pc_ok = True
    if "pc" in document and apply_pc:
        merged = dict(current)
        merged.update(target)
        token = _secret() or (document.get("secrets") or {}).get("token", "")
        client = _client(merged, token=token)
        pc_part = await asyncio.to_thread(_pc_config_call, client, "PUT", {"profile": document["pc"]})
        status_code = pc_part.get("http_status", 0)
        if status_code != 200 or "error" in pc_part:
            pc_ok = False
            message = ""
            if isinstance(pc_part.get("error"), dict):
                message = str(pc_part["error"].get("message") or pc_part["error"].get("code") or "")
            warnings.append("PC configuration was not restored: %s"
                            % (message or "HTTP %s" % status_code))
    return {"ok": bool(pc_ok and secret_ok), "dry_run": False, "hermes": hermes_part,
            "pc": pc_part, "warnings": warnings, "secrets": secrets_part}


@router.post("/restore")
async def restore(payload: dict = Body(...)):
    """Preview (dry_run) or apply a cadger.backup document.

    ``restore_token: true`` also writes the backup's API token into the profile
    environment (CADGER_TOKEN) through Hermes' public writer; it is off by default.
    """
    if not isinstance(payload, dict) or "backup" not in payload:
        return {"ok": False, "error": {"code": "bad_request",
                                       "message": 'send {"backup": {...}, "dry_run": true|false}'}}
    return await _restore_result(payload.get("backup"), bool(payload.get("dry_run", True)),
                                 bool(payload.get("apply_hermes", True)),
                                 bool(payload.get("apply_pc", True)),
                                 bool(payload.get("restore_token", False)))


@router.get("/events")
async def events():
    """Server-Sent Events pass-through from the controller (/api/v1/events)."""
    client = _client()
    if not client.configured():
        return {"error": {"code": "not_configured",
                          "message": "set the PC gaming URL in the plugin settings"}}

    def generate():
        headers = {"Accept": "text/event-stream", "User-Agent": "cadger-hermes/2"}
        if client.token:
            headers["Authorization"] = "Bearer " + client.token
        request = urllib.request.Request(client.url + "/api/v1/events", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=3600) as response:
                for raw in response:
                    yield raw
        except Exception as exc:  # noqa: BLE001 - the stream ends with an error event
            payload = json.dumps({"error": {"code": "unreachable", "message": str(exc)}})
            yield ("event: error\ndata: %s\n\n" % payload).encode("utf-8")

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
