"""The cadger pane's backend: cadger's own API, reached from the app.

It adds exactly one thing — the hop. The pane calls the plugin's own namespace
(``/api/plugins/cadger/...``); this forwards each call to cadger with the profile's
``CADGER_API_URL``/``CADGER_MAC``. cadger needs no credential, so nothing secret lives
here; the split is kept so a future token (or a different base URL per profile) stays in
the backend and never reaches the renderer. Nothing is installed, no shell is run on the
target.
"""
from __future__ import annotations

import importlib.util
import os
import threading
import time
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
            "api_url": _client.api_url(), "mac": _client.mac(),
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


@router.get("/hold")
def hold_state():
    return _triple(_client.call("GET", "/engine/hold"))


@router.post("/config")
def config(payload: dict = Body(...)):
    return _triple(_client.call("POST", "/config", payload))


# The cold start is minutes; a wake should keep watching for the box that long so the
# model picker's cache fills the first time the box has ever been awake.
_WAKE_BUDGET = float(os.environ.get("CADGER_WAKE_BUDGET", "300") or 300)


def _refresh_when_awake(budget: float) -> None:
    """Wait for the box to serve, then cache its catalogue — in the background.

    Waking is what makes the list free; doing this off the request keeps the Wake button
    instant instead of blocking it for minutes.
    """
    deadline = time.time() + budget
    while time.time() < deadline:
        if _client.controller_up(timeout=3.0) and _client.refresh_catalogue():
            return
        time.sleep(5.0)


@router.post("/wake")
def wake():
    sent = _client.wake()
    if sent:
        threading.Thread(target=_refresh_when_awake, args=(_WAKE_BUDGET,), daemon=True).start()
    return {"sent": sent,
            "note": ("magic packet sent; the box boots and loads its model over the next few "
                     "minutes — the model list fills once it is up" if sent else
                     "no packet sent: CADGER_MAC is not set or not a MAC")}


@router.post("/catalogue/refresh")
def catalogue_refresh():
    """Refresh the cached catalogue now (only works while the box answers)."""
    return {"ids": _client.refresh_catalogue() or [], "cached": _client.read_catalogue()}


@router.post("/mac")
def set_mac(payload: dict = Body(...)):
    """Save the wake MAC. Read on every wake, so it applies without a backend restart."""
    saved = _client.set_mac(payload.get("mac") or "")
    return {"ok": bool(saved), "mac": saved,
            "note": ("MAC saved — Wake works now" if saved else
                     "that is not a MAC (12 hex digits, e.g. 18:c0:4d:29:79:d8)")}


@router.post("/box")
def set_box(payload: dict = Body(...)):
    """Save the box's address and/or wake MAC — the machine cadger runs on, set from the pane.

    Read live by the client, so the address applies on the very next call: no restart, and
    no environment to edit.
    """
    return _client.save_box(api_url_value=payload.get("api_url"), mac_value=payload.get("mac"))
