"""Agent tools: the cadger API as Hermes tools, async and non-blocking.

Every tool returns a JSON string. Network calls and every blocking helper run in
a worker thread (``asyncio.to_thread``) so the agent loop is never blocked;
long waits (wake + cold boot) sleep asynchronously between short polls.

Settings come from the plugin's own declared config (``plugin.yaml`` →
``config_schema``) through ``ctx.get_config``; the token is a secret setting
read with Hermes' public secret helper, with a process-environment fallback.
"""
from __future__ import annotations

import asyncio
import json
import os

from . import cadger_client as cc

# The user does not see a tool's result directly: it is a status row in the chat.
# Say so, as built-in plugins do, so the model writes the answer out.
_INVISIBLE = " The user does not see this result: write out what matters in your answer."

SECRET_NAME = "CADGER_TOKEN"


# --- configuration (read live on every call) -----------------------------------
def get_secret(name: str) -> str:
    """A plugin secret through Hermes' public helpers: active secret scope, else
    the current profile's .env (`get_env_value`), else the process env."""
    value = None
    try:
        from agent.secret_scope import get_secret as _hermes_secret  # public Hermes API
        value = _hermes_secret(name)
    except Exception:  # noqa: BLE001 - not inside Hermes, or no secret scope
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


class Settings:
    """The plugin's settings, read from ctx on every call (applies without restart)."""

    def __init__(self, ctx):
        self._ctx = ctx

    def get(self, key: str, default=None):
        try:
            value = self._ctx.get_config(key, default=default)
        except Exception:  # noqa: BLE001 - a broken config must not break the tool
            value = None
        return default if value is None else value

    def client(self) -> cc.CadgerClient:
        try:
            wake_timeout = int(self.get("wake_timeout", cc.DEFAULT_WAKE_TIMEOUT) or 0)
        except (TypeError, ValueError):
            wake_timeout = cc.DEFAULT_WAKE_TIMEOUT
        return cc.CadgerClient(
            url=self.get("url", "") or os.environ.get("CADGER_URL", ""),
            token=get_secret(SECRET_NAME),
            mac=self.get("mac", "") or os.environ.get("CADGER_MAC", ""),
            wake_timeout=wake_timeout or cc.DEFAULT_WAKE_TIMEOUT,
        )


def _answer(triple) -> str:
    """The API's answer as one JSON string: status, X-LLM-State, payload merged in."""
    status, payload, headers = triple
    out = {"http_status": status}
    state = headers.get("x-llm-state") if isinstance(headers, dict) else None
    if state:
        out["x_llm_state"] = state
    if isinstance(payload, dict):
        out.update(payload)
    else:
        out["body"] = payload
    if status == 0 and "ok" not in out:
        out["ok"] = False
    return json.dumps(out, ensure_ascii=False)


def _refused(code: str, message: str) -> str:
    return json.dumps({"error": {"code": code, "message": message, "details": {}}},
                      ensure_ascii=False)


async def _call(client: cc.CadgerClient, method: str, path: str, body=None,
                timeout: float = cc.DEFAULT_TIMEOUT):
    return await asyncio.to_thread(client.call, method, path, body, timeout)


# --- the tools -------------------------------------------------------------------
def make_handlers(settings: Settings):
    async def status(args=None, **kwargs):
        client = settings.client()
        return _answer(await _call(client, "GET", "/api/v1/state", timeout=8.0))

    async def wake(args=None, **kwargs):
        args = args or {}
        wait = bool(args.get("wait"))
        client = settings.client()
        if not client.configured():
            return _refused("not_configured", "set the PC gaming URL in the plugin settings")
        # Already on? Never send a magic packet for a machine that answers.
        st, phase, doc = await asyncio.to_thread(cc.state_phase, client)
        if st in (401, 403):
            err = doc.get("error") if isinstance(doc, dict) else None
            return json.dumps({"sent": False, "state": "unauthorized", "retryable": False,
                               "error": err if isinstance(err, dict) else {
                                   "code": "unauthorized",
                                   "message": "the cadger token is missing or invalid"}})
        if st == 200:
            if not wait:
                return json.dumps({
                    "sent": False, "reachable": True, "phase": phase,
                    "message": ("the PC gaming is on (phase: %s); nothing to wake" % phase)})
            if phase == "serving":
                return json.dumps({"sent": False, "reachable": True, "state": "serving",
                                   "phase": phase,
                                   "message": "the PC gaming is already serving"})
            if phase in ("human", "off"):
                return json.dumps({
                    "sent": False, "reachable": True, "state": phase, "phase": phase,
                    "retryable": False,
                    "error": {"code": "human_present" if phase == "human" else "retired",
                              "message": ("a human is using the PC gaming: it stays off until "
                                          "they leave and it powers off" if phase == "human" else
                                          "cadger is retired for this boot: it returns only after "
                                          "a full power-off and a Wake-on-LAN")}})
            sent = False    # booting / idle / starting / draining: just wait for it
        else:
            sent = await asyncio.to_thread(client.send_wol) if client.mac else False
            if not sent:
                return json.dumps({
                    "sent": False, "state": "unreachable", "retryable": True,
                    "error": {"code": "no_mac" if not client.mac else "wake_failed",
                              "message": ("the PC gaming is unreachable and no wake MAC is "
                                          "configured" if not client.mac else
                                          "the magic packet could not be sent")}})
            if not wait:
                return json.dumps({
                    "sent": True, "reachable": False, "phase": None,
                    "message": ("magic packet sent; a cold boot plus model load takes minutes. "
                                "Call cadger_wake(wait=true) or poll cadger_status.")})
        result = await asyncio.to_thread(cc.wait_until_serving, client, client.wake_timeout)
        out = {"sent": sent, "state": result["state"], "phase": result["phase"],
               "retryable": result["retryable"]}
        snap = result.get("snapshot")
        if isinstance(snap, dict):
            out["snapshot"] = {k: snap.get(k) for k in
                               ("phase", "engine", "model", "model_selected",
                                "idle_timeout", "benchmark", "engine_update",
                                "cadger_update") if k in snap}
        if result["state"] != "serving":
            if result["state"] == "unauthorized":
                err = snap.get("error") if isinstance(snap, dict) else None
                out["error"] = err if isinstance(err, dict) else {
                    "code": "unauthorized", "message": "the cadger token is missing or invalid"}
            elif result["state"] in ("human", "off"):
                out["error"] = {"code": "human_present" if result["state"] == "human" else "retired",
                                "message": "cadger cannot serve in this boot"}
            elif result["state"] == "powering_off":
                out["error"] = {"code": "powering_off",
                                "message": "the PC gaming is powering off; try again later"}
            else:
                out["error"] = {"code": "wake_timeout" if result["state"] == "timeout" else "unreachable",
                                "message": "the PC gaming did not start serving within %ds"
                                           % client.wake_timeout}
        return json.dumps(out, ensure_ascii=False)

    async def models(args=None, **kwargs):
        client = settings.client()
        return _answer(await _call(client, "GET", "/api/v1/models"))

    async def model(args=None, **kwargs):
        args = args or {}
        body = {}
        ref = str(args.get("ref") or "").strip()
        if ref:
            if ref.startswith("file:"):
                body["family"], body["model"] = "file", ref[len("file:"):]
            elif "/" in ref:
                body["family"], body["model"] = ref.split("/", 1)
            else:
                return _refused("bad_request", "ref must be family/model or file:<name>.gguf")
        for key in ("context", "vision"):
            if args.get(key) not in (None, ""):
                body[key] = args[key]
        if "kv" in args:
            kv_arg = args.get("kv")
            if kv_arg is None:
                body["kv"] = None
            else:
                kv = str(kv_arg).strip()
                body["kv"] = None if kv.lower() in ("", "none", "null") else kv
        client = settings.client()
        if not body:
            return _answer(await _call(client, "GET", "/api/v1/models"))
        status, payload, headers = await _call(client, "POST", "/api/v1/model", body, 60.0)
        return _answer((status, payload, headers))

    async def bench(args=None, **kwargs):
        args = args or {}
        client = settings.client()
        operation_id = str(args.get("operation_id") or "").strip()
        if operation_id:
            return _answer(await _call(client, "GET",
                                       "/api/v1/operations/%s" % operation_id))
        mode = str(args.get("mode") or "").strip()
        if mode:
            status, payload, headers = await _call(client, "POST", "/api/v1/engine/bench",
                                                   {"mode": mode}, 30.0)
            out = {"http_status": status}
            if isinstance(payload, dict):
                out.update(payload)
            if status == 202 and isinstance(payload, dict):
                out["note"] = ("benchmark started; poll cadger_bench(operation_id=%r) — it "
                               "restarts the engine with the chosen tuning mode"
                               % payload.get("operation_id"))
            return json.dumps(out, ensure_ascii=False)
        st, state, _ = await _call(client, "GET", "/api/v1/state")
        out = {"http_status": st}
        if isinstance(state, dict):
            caps = state.get("capabilities") or {}
            out.update({"modes": caps.get("bench_values") or [],
                        "active": state.get("benchmark"), "phase": state.get("phase")})
        return json.dumps(out, ensure_ascii=False)

    async def logs(args=None, **kwargs):
        args = args or {}
        raw = args.get("lines", 80)
        try:
            lines = int(raw)
        except (TypeError, ValueError):
            return _refused("bad_request", "lines must be a whole number between 1 and 500")
        if lines < 1 or lines > 500:
            return _refused("bad_request", "lines must be between 1 and 500")
        client = settings.client()
        return _answer(await _call(client, "GET", "/api/v1/engine/logs?lines=%d" % lines))

    async def doctor(args=None, **kwargs):
        client = settings.client()
        return _answer(await _call(client, "GET", "/api/v1/doctor"))

    async def restart(args=None, **kwargs):
        client = settings.client()
        return _answer(await _call(client, "POST", "/api/v1/restart", {}, 30.0))

    return {"cadger_status": status, "cadger_wake": wake, "cadger_models": models,
            "cadger_model": model, "cadger_bench": bench, "cadger_logs": logs,
            "cadger_doctor": doctor, "cadger_restart": restart}


# name, description, properties, required
TOOLS = [
    ("cadger_status",
     "The PC gaming's cadger state: phase (booting/idle/starting/serving/draining/human/off/"
     "benchmarking/powering_off), llm_state, engine, selected model, idle timeout, whether a "
     "human is using it or cadger is retired for this boot, and a running benchmark." + _INVISIBLE,
     {}, []),
    ("cadger_wake",
     "Wake the PC gaming with a Wake-on-LAN magic packet (needs the MAC in the plugin settings). "
     "Use wait=true to poll until it serves (cold boot + model load can take minutes); it stops "
     "early if a human is using it or cadger is retired for this boot. A failed wake stays "
     "retryable." + _INVISIBLE,
     {"wait": {"type": "boolean",
               "description": "true = wait (asynchronously) until the PC gaming serves or the "
                              "wake timeout expires; false = send the packet and return"}},
     []),
    ("cadger_models",
     "The models stored on the PC gaming: active model and tuning, available models a client "
     "can select, known history, and the current phase." + _INVISIBLE,
     {}, []),
    ("cadger_model",
     "Select the active model on the PC gaming (ref = family/model or file:<name>.gguf) and/or "
     "change its tuning (context window, kv cache format, vision). A tuning-only call keeps the "
     "current model. kv='none' removes the cache format. The engine restarts within seconds when "
     "serving; with no arguments, lists the models. Do not change it while a generation is in "
     "flight." + _INVISIBLE,
     {"ref": {"type": "string", "description": "family/model or file:<name>.gguf"},
      "context": {"type": "string", "description": "context window, e.g. 131072 or '128k'"},
      "kv": {"type": "string", "description": "KV cache format (e.g. q8_0), or 'none' to remove it"},
      "vision": {"type": "string", "description": "yes | no | gpu | cpu"}},
     []),
    ("cadger_bench",
     "Benchmark / auto-configure the engine's model setup (e.g. mode='quick' or 'thorough' — the "
     "modes are declared by the engine). With mode: starts an operation (returns 202 and an "
     "operation_id; it restarts the engine and is refused while a human is at the PC gaming or "
     "when retired). With operation_id: polls that operation. With neither: lists the modes and "
     "any active benchmark. The chosen mode is persisted on success." + _INVISIBLE,
     {"mode": {"type": "string", "description": "bench mode, e.g. quick or thorough"},
      "operation_id": {"type": "string", "description": "poll an operation started earlier"}},
     []),
    ("cadger_logs",
     "Tail of the engine log on the PC gaming (plus the last launch output and the supervisor's "
     "verdict on the last start: started, or died with its exit code)." + _INVISIBLE,
     {"lines": {"type": "integer", "description": "number of lines, 1..500 (default 80)"}},
     []),
    ("cadger_doctor",
     "Diagnostics of the cadger installation on the PC gaming (controller, token, state directory, "
     "engine descriptor/unit, model selected, benchmark capability, GPU record, disk)." + _INVISIBLE,
     {}, []),
    ("cadger_restart",
     "CHANGES STATE. Restart the engine on the PC gaming with its current settings. A no-op "
     "with an explanatory note while a human is using it or when retired for this boot; refused "
     "while a benchmark is running." + _INVISIBLE,
     {}, []),
]

_SCHEMAS = {
    name: {"name": name, "description": description,
           "parameters": {"type": "object", "properties": props, "required": required,
                          "additionalProperties": False}}
    for name, description, props, required in TOOLS
}


def register(ctx) -> None:
    settings = Settings(ctx)
    handlers = make_handlers(settings)
    for name, _description, _props, _required in TOOLS:
        inner = handlers[name]

        async def safe(args, _inner=inner, _name=name, **kwargs):
            # A handler must never raise into the agent loop: any failure becomes an
            # error JSON the model can read.
            try:
                return await _inner(args or {}, **kwargs)
            except Exception as exc:  # noqa: BLE001 - deliberate catch-all at the tool boundary
                return _refused("tool_error", "%s failed: %s" % (_name, exc))

        ctx.register_tool(name=name, toolset="cadger", schema=_SCHEMAS[name],
                          handler=safe, is_async=True)
    # Installing the plugin is the switch: use Cadger for this profile, and put
    # the previous Hermes config back through ctx.on_unload when it is removed.
    try:
        from .profile_mode import activate
        activate(ctx)
    except Exception:  # noqa: BLE001 - profile mode must never break tool registration
        pass
