"""The agent's side of the cadger plugin: tools that drive the box over its own API.

Every tool returns the API's answer as JSON, including its HTTP status and the
``X-LLM-State`` header when present, so a refusal (a 4xx from a bad request shape, a 503
because the box is loading or a human holds the GPU) is READ rather than guessed at.
Nothing here runs a shell on the target and nothing is installed by it.

The full 0.6.29 surface is covered, read and write: liveness/version, the models a box
holds and the one it serves, the machine, the engine and its options/environment/settings,
the idle timeout, the hold, and a Wake-on-LAN for a box that sleeps.
"""
from __future__ import annotations

import json

from . import cadger_api as cadger

# The user does not see a tool's result directly: it is a status row in the chat. Say so,
# as the built-in plugins do, so the model writes the answer out instead of trusting a row.
_INVISIBLE = " The user does not see this result: write out what matters in your answer."


def _answer_dict(triple):
    """The API's answer as a plain dict: HTTP status, ``X-LLM-State``, and the payload merged in.

    Returning a dict (not a string) is what keeps a caller from JSON-encoding a value that is
    itself already a JSON string — see ``cadger_status`` below.
    """
    status, payload, headers = triple
    state = headers.get("x-llm-state")
    out = {"http_status": status}
    if state:
        out["x_llm_state"] = state
    if isinstance(payload, dict):
        out.update(payload)
    else:
        out["body"] = payload
    return out


def _answer(triple):
    return json.dumps(_answer_dict(triple), ensure_ascii=False)


def register(ctx) -> None:
    def add(name, description, properties, required, handler):
        async def safe(args, **kw):
            # A handler must never raise into the agent loop: a bad value from the box, a
            # missing setting or a serialisation slip becomes an error the model can read.
            try:
                return await handler(args, **kw)
            except Exception as exc:  # noqa: BLE001 — deliberate catch-all at the tool boundary
                return json.dumps({"error": "%s failed: %s" % (name, exc)}, ensure_ascii=False)

        ctx.register_tool(
            name=name, toolset="cadger", is_async=True,
            schema={"name": name, "description": description,
                    "parameters": {"type": "object", "properties": properties,
                                   "required": required, "additionalProperties": False}},
            handler=safe)

    async def cadger_status(args, **kw):
        """Liveness + state + build, in one answer."""
        out = {"health": _answer_dict(cadger.call("GET", "/health", timeout=6))}
        status, body, _ = cadger.call("GET", "/version", timeout=6)
        out["version"] = ({"http_status": status, **body} if isinstance(body, dict)
                          else {"http_status": status, "body": body})
        return json.dumps(out, ensure_ascii=False)

    async def cadger_host(args, **kw):
        return _answer(cadger.call("GET", "/host"))

    async def cadger_models(args, **kw):
        return _answer(cadger.call("GET", "/models"))

    async def cadger_select_model(args, **kw):
        body = {}
        for key in ("family", "model"):
            if args.get(key) not in (None, ""):
                body[key] = args[key]
        for key in ("context", "kv", "vision"):
            if args.get(key) not in (None, ""):
                body[key] = args[key]
        if not body:
            return json.dumps({"error": "nothing to select: pass family+model, or context/kv alone"})
        return _answer(cadger.call("POST", "/models/select", body, timeout=120))

    async def cadger_config(args, **kw):
        if args.get("idle_timeout") in (None, "") and not args.get("engine"):
            return _answer(cadger.call("GET", "/config"))
        body = {}
        if args.get("idle_timeout") not in (None, ""):
            body["idle_timeout"] = args["idle_timeout"]
        if args.get("engine"):
            body["engine"] = args["engine"]
        return _answer(cadger.call("POST", "/config", body))

    async def cadger_engine(args, **kw):
        return _answer(cadger.call("GET", "/engine"))

    async def cadger_engine_flags(args, **kw):
        if not args.get("set") and not args.get("clear"):
            return _answer(cadger.call("GET", "/engine/flags"))
        body = {}
        if args.get("set"):
            body["set"] = args["set"]
        if args.get("clear"):
            body["clear"] = args["clear"]
        return _answer(cadger.call("POST", "/engine/flags", body))

    async def cadger_engine_env(args, **kw):
        body = {}
        if args.get("set"):
            body["set"] = args["set"]
        if args.get("unset"):
            body["unset"] = args["unset"]
        if not body:
            return json.dumps({"error": "nothing to change: pass set and/or unset"})
        return _answer(cadger.call("POST", "/engine/env", body))

    async def cadger_engine_settings(args, **kw):
        if not args.get("set"):
            return _answer(cadger.call("GET", "/engine/settings"))
        return _answer(cadger.call("POST", "/engine/settings", {"set": args["set"]}))

    async def cadger_engine_restart(args, **kw):
        return _answer(cadger.call("POST", "/engine/restart"))

    async def cadger_hold(args, **kw):
        return _answer(cadger.call("POST", "/engine/hold", {"on": bool(args.get("on"))}))

    async def cadger_wake(args, **kw):
        ok = cadger.wake()
        if not ok:
            return json.dumps({
                "sent": False,
                "note": "no packet sent: CADGER_MAC is not set or it is not a MAC address",
            })
        if not args.get("wait"):
            return json.dumps({
                "sent": True,
                "note": ("magic packet sent; a cold boot plus model load takes minutes. Call again "
                         "with wait=true to block until it serves and get its models, or poll "
                         "GET /health then /v1/models."),
            })
        # Wait it out, then refresh and return what the box now holds.
        try:
            cadger.ensure_awake()
            ids = cadger.refresh_catalogue() or []
            return json.dumps({"sent": True, "state": "ready", "models": ids})
        except Exception as exc:
            return json.dumps({"sent": True, "state": "not ready", "error": str(exc)})

    add("cadger_status",
        "The cadger box's liveness, its state (free/busy via X-LLM-State), and the build." + _INVISIBLE,
        {}, [], cadger_status)
    add("cadger_host",
        "What the cadger machine is: CPU, RAM, load, uptime, disk, and the GPU with VRAM and driver."
        + _INVISIBLE, {}, [], cadger_host)
    add("cadger_models",
        "The models the cadger box holds (active, available, known) and the one it serves."
        + _INVISIBLE, {}, [], cadger_models)
    add("cadger_select_model",
        "Set the cadger box's active model and/or its context window, KV cache format and whether it "
        "reads images; a bare context/kv keeps the model you already have. The engine (re)loads within "
        "seconds." + _INVISIBLE,
        {"family": {"type": "string", "description": "the model family, e.g. file or qwen4"},
         "model": {"type": "string", "description": "the model within that family"},
         "context": {"type": "integer", "description": "window in tokens, 4096..1048576"},
         "kv": {"type": "string", "description": "cache format, e.g. q8_0"},
         "vision": {"type": "string", "description": "'yes' to load the picture reader"}},
        [], cadger_select_model)
    add("cadger_config",
        "Read or change the cadger box's own settings: the idle timeout before it powers off, and the "
        "engine it runs." + _INVISIBLE,
        {"idle_timeout": {"type": "integer", "description": "seconds idle before power-off, 0 = never"},
         "engine": {"type": "string", "description": "an installed engine name"}},
        [], cadger_config)
    add("cadger_engine",
        "The engine in force: its descriptor, the tuning applied, the options a person set, the args "
        "it was last started with, and the tail of its log." + _INVISIBLE, {}, [], cadger_engine)
    add("cadger_engine_flags",
        "Read, or set/clear (all-or-nothing), the engine's OWN launch options — written into the store "
        "the engine keeps as the person's own. Writing asks the supervisor to restart the engine."
        + _INVISIBLE,
        {"set": {"type": "array", "items": {"type": "string"},
                 "description": "argv tail, e.g. ['--vram-reserve-mib','700']"},
         "clear": {"type": "array", "items": {"type": "string"}, "description": "option names to drop"}},
        [], cadger_engine_flags)
    add("cadger_engine_env",
        "Write the engine's environment (engine.env, the one file a caller may write): set and/or unset "
        "keys — a change restarts the engine. An empty VALUE is refused; omit the key to reset it."
        + _INVISIBLE,
        {"set": {"type": "object", "additionalProperties": {"type": "string"},
                 "description": "KEY -> value map"},
         "unset": {"type": "array", "items": {"type": "string"}, "description": "keys to remove"}},
        [], cadger_engine_env)
    add("cadger_engine_settings",
        "Read or change the engine's own settings view (sampling defaults, and the names it answers to); "
        "checked against the list the engine accepts." + _INVISIBLE,
        {"set": {"type": "object", "additionalProperties": True,
                 "description": "key -> value map, e.g. {'temperature': 0.7}"}},
        [], cadger_engine_settings)
    add("cadger_engine_restart",
        "CHANGES STATE. Restart the engine now through the supervisor. A no-op that says so while a "
        "human holds the GPU." + _INVISIBLE, {}, [], cadger_engine_restart)
    add("cadger_hold",
        "CHANGES STATE. Ask the box's engine to serve now (on=true) or let it park again (on=false) — "
        "what lets it run while a human is at that machine's keyboard." + _INVISIBLE,
        {"on": {"type": "boolean", "description": "true to hold the engine up, false to park"}},
        ["on"], cadger_hold)
    add("cadger_wake",
        "Wake the cadger box with a Wake-on-LAN magic packet. Use it when the box sleeps and nothing "
        "answers. A failed wake stays retryable. With wait=true it blocks until the box serves "
        "(up to the wake budget) and returns the models it now holds." + _INVISIBLE,
        {"wait": {"type": "boolean",
                  "description": "true to block until the box serves, then return its models"}},
        [], cadger_wake)
