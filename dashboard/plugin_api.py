"""The cadger pane's backend: cadger's own API, reached from the app.

It adds exactly one thing — the hop. The pane calls the plugin's own namespace
(``/api/plugins/cadger-control/...``); this forwards each call to cadger with the
profile's ``CADGER_API_URL``/``CADGER_MAC``. cadger needs no credential, so nothing
secret lives here; the split is kept so a future token (or a different base URL per
profile) stays in the backend and never reaches the renderer. Nothing is installed, no
shell is run on the target.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from fastapi import APIRouter, Body

# The client lives at the plugin root; load it by path (core imports this module
# standalone, so a relative package import is not available here).
_spec = importlib.util.spec_from_file_location(
    "cadger_control_client", Path(__file__).resolve().parents[1] / "cadger_api.py")
_client = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_client)

router = APIRouter()


def _triple(t):
    status, payload, headers = t
    out = {"http_status": status}
    state = headers.get("x-llm-state")
    if state:
        out["x_llm_state"] = state
    if isinstance(payload, dict):
        out.update(payload)
    else:
        out["body"] = payload
    return out


@router.get("/status")
def status():
    _, health, headers = _client.call("GET", "/health", timeout=6)
    _, version, _ = _client.call("GET", "/version", timeout=6)
    _, config, _ = _client.call("GET", "/config", timeout=6)
    return {"configured": _client.configured(), "mac_set": bool(_client.mac()),
            "x_llm_state": headers.get("x-llm-state"),
            "health_status": (headers.get("x-llm-state") is not None) or bool(health),
            "health": health, "version": version, "config": config}


@router.get("/models")
def models():
    return _triple(_client.call("GET", "/models"))


@router.post("/select")
def select(payload: dict = Body(...)):
    return _triple(_client.call("POST", "/models/select", payload, timeout=120))


@router.get("/host")
def host_info():
    return _triple(_client.call("GET", "/host"))


@router.get("/engine")
def engine():
    return _triple(_client.call("GET", "/engine"))


@router.get("/engine/flags")
def engine_flags():
    return _triple(_client.call("GET", "/engine/flags"))


@router.post("/engine/flags")
def engine_flags_set(payload: dict = Body(...)):
    return _triple(_client.call("POST", "/engine/flags", payload))


@router.post("/engine/env")
def engine_env(payload: dict = Body(...)):
    return _triple(_client.call("POST", "/engine/env", payload))


@router.get("/engine/settings")
def engine_settings():
    return _triple(_client.call("GET", "/engine/settings"))


@router.post("/engine/settings")
def engine_settings_set(payload: dict = Body(...)):
    return _triple(_client.call("POST", "/engine/settings", payload))


@router.post("/engine/restart")
def engine_restart():
    return _triple(_client.call("POST", "/engine/restart"))


@router.post("/hold")
def hold(payload: dict = Body(...)):
    return _triple(_client.call("POST", "/engine/hold", {"on": bool(payload.get("on"))}))


@router.post("/config")
def config(payload: dict = Body(...)):
    return _triple(_client.call("POST", "/config", payload))


@router.post("/wake")
def wake():
    sent = _client.wake()
    return {"sent": sent,
            "note": ("magic packet sent; the box answers /health a few minutes later"
                     if sent else "no packet sent: CADGER_MAC is not set or not a MAC")}
