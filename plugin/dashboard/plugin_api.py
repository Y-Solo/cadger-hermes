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
SECRET_NAME = "CADGER_TOKEN"


def _settings() -> dict:
    """This plugin's settings (plugins.entries.<id>.settings), read-only."""
    cfg = {}
    try:
        from hermes_cli.config import load_config_readonly  # public Hermes API
        cfg = load_config_readonly() or {}
    except Exception:  # noqa: BLE001 - outside Hermes (tests) or no config yet
        cfg = {}
    entries = {}
    try:
        entries = ((cfg.get("plugins") or {}).get("entries") or {})
    except Exception:  # noqa: BLE001
        entries = {}
    if isinstance(entries, dict):
        for plugin_id in PLUGIN_IDS:
            entry = entries.get(plugin_id)
            if isinstance(entry, dict):
                settings = entry.get("settings") or entry.get("config") or {}
                if isinstance(settings, dict) and settings:
                    return settings
    return {}


def _secret(name: str = SECRET_NAME) -> str:
    value = None
    try:
        from agent.secret_scope import get_secret  # public Hermes API
        value = get_secret(name)
    except Exception:  # noqa: BLE001
        value = None
    if not value:
        value = os.environ.get(name)
    return str(value or "").strip()


def _client():
    settings = _settings()
    try:
        wake_timeout = int(settings.get("wake_timeout") or 300)
    except (TypeError, ValueError):
        wake_timeout = 300
    return _client_mod.CadgerClient(
        url=settings.get("url") or os.environ.get("CADGER_URL", ""),
        token=_secret(),
        mac=settings.get("mac") or os.environ.get("CADGER_MAC", ""),
        wake_timeout=wake_timeout,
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
    client = _client()
    state = await _call("GET", "/api/v1/state", None, 6.0)
    return {"configured": client.configured(), "url": client.url,
            "token_set": bool(client.token), "mac_set": bool(client.mac),
            "wake_timeout": client.wake_timeout, "state": state}


@router.get("/state")
async def state():
    return await _call("GET", "/api/v1/state", None, 8.0)


@router.get("/models")
async def models():
    return await _call("GET", "/api/v1/models")


@router.post("/model")
async def model(payload: dict = Body(...)):
    return await _call("POST", "/api/v1/model", payload, 60.0)


@router.post("/engine/bench")
async def engine_bench(payload: dict = Body(...)):
    return await _call("POST", "/api/v1/engine/bench", payload, 30.0)


@router.get("/operations/{operation_id}")
async def operation(operation_id: str):
    return await _call("GET", "/api/v1/operations/%s" % operation_id)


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
