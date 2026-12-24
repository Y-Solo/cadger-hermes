"""Test harness: a fake cadger controller (HTTP) and a fake Hermes context.

No Hermes, no network beyond loopback, no PC gaming: the plugin talks to an
in-process HTTP server that checks the Bearer token and records every request.
"""
import importlib.util
import json
import os
import sys
import threading
import types
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TOKEN = "test-token-0123456789abcdef0123456789"


def read_text(*parts):
    """A repository file as UTF-8 text (file closed deterministically)."""
    with open(os.path.join(REPO_ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class _State:
    def __init__(self):
        self.phase = "serving"
        self.llm_state = "free"
        self.token = TOKEN
        self.requests = []
        self.reject_auth = False
        self.engine_down = False
        self.v1_models = [{"id": "file:Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf"},
                          {"id": "mmproj-BF16.gguf"},
                          {"id": "qwen4-00001-of-00002.gguf"},
                          {"id": "qwen36/UD-Q3_K_M"}]
        self.settings = {"idle_timeout": 300, "engine": "polystrata",
                         "engine_auto_update": False, "cadger_auto_update": False}
        self.config_profile = {
            "format": "cadger.pc-config", "version": 1,
            "exported_at": "2026-01-01T00:00:00Z", "cadger_version": "0.9.5",
            "engine": "polystrata",
            "settings": {"idle_timeout": 300, "engine": "polystrata",
                         "engine_auto_update": False, "cadger_auto_update": False},
            "model": {"ref": "file:test.gguf", "family": "file", "model": "test.gguf",
                      "context": "", "kv": "", "vision": "no"},
            "engine_env": {}, "engine_flags": [],
        }
        self.library = {
            "object": "model_library", "engine": "polystrata", "phase": "serving",
            "active": "file:test.gguf",
            "models": [
                {"ref": "file:test.gguf", "name": "test.gguf", "why": "", "size": 4,
                 "offered": False, "installed": True, "active": True, "state": "installed",
                 "parts": [{"name": "test.gguf", "bytes": 4, "sha256": "", "url": "",
                            "present": True, "bytes_present": 4}],
                 "vision": None, "downloaded_bytes": 4, "total_bytes": 4,
                 "can_download": False, "can_delete": False},
                {"ref": "file:qwen-new.gguf", "name": "Qwen New 35B", "why": "a test offer",
                 "size": 200, "offered": True, "installed": False, "active": False,
                 "state": "missing",
                 "parts": [{"name": "qwen-new.gguf", "bytes": 150, "sha256": "",
                            "url": "https://example.invalid/a", "present": False,
                            "bytes_present": 0}],
                 "vision": {"name": "mmproj-new.gguf", "bytes": 50, "sha256": "",
                            "url": "https://example.invalid/m", "present": False,
                            "bytes_present": 0},
                 "downloaded_bytes": 0, "total_bytes": 200,
                 "can_download": True, "can_delete": False},
            ],
        }
        self.engine_info = {
            "engine": "polystrata",
            "capabilities": {"bench": {"env": "TUNE", "values": ["quick", "thorough"],
                                       "reset": []}, "flags": True},
            "tuning": {"context": "65536", "kv": "", "vision": "yes"},
            "tuning_forwarded": {"context": True, "kv": True, "vision": True},
            "env": {"TUNE": "quick"},
        }
        self.last_check = None
        self.operations = []


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    @property
    def st(self):
        return self.server.state

    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-LLM-State", self.st.llm_state)
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self):
        if self.st.reject_auth:
            return False
        return self.headers.get("Authorization") == "Bearer " + self.st.token

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            return json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            return raw.decode("utf-8", "replace")

    def _handle(self, method):
        body = self._read_body()
        self.st.requests.append({"method": method, "path": self.path,
                                 "auth": self.headers.get("Authorization"), "body": body})
        if not self._authorized():
            return self._send(401, {"error": {"code": "unauthorized",
                                              "message": "missing or invalid bearer token",
                                              "details": {}}})
        path = self.path.split("?", 1)[0]
        if path == "/api/v1/state":
            return self._send(200, {
                "version": "0.7.7", "phase": self.st.phase, "llm_state": self.st.llm_state,
                "retired": self.st.phase == "off", "human": self.st.phase == "human",
                "engine": "polystrata", "engine_running": self.st.phase == "serving",
                "model_selected": True,
                "model": {"ref": "file:test.gguf", "family": "file", "model": "test.gguf",
                          "context": "", "kv": "", "vision": "no"},
                "idle_timeout": 300, "idle_seconds": 12, "benchmark": None,
                "capabilities": {"bench": True, "bench_values": ["quick", "thorough"]},
                "proxy_port": 8081})
        if path == "/api/v1/models":
            return self._send(200, {"object": "list", "engine": "polystrata",
                                    "phase": self.st.phase,
                                    "active": {"family": "file", "model": "test.gguf",
                                               "context": "", "kv": "", "vision": "no"},
                                    "model_selected": True, "known": ["file:test.gguf"],
                                    "available": ["file:test.gguf", "qwen36/UD-Q3_K_M"],
                                    "state": "free"})
        if path == "/api/v1/model" and method == "POST":
            return self._send(200, dict({"ok": True, "note": "the engine restarts within seconds"},
                                        **(body if isinstance(body, dict) else {})))
        if path == "/api/v1/engine/bench" and method == "POST":
            mode = (body or {}).get("mode")
            if mode not in ("quick", "thorough"):
                return self._send(400, {"error": {"code": "bad_mode",
                                                  "message": "mode must be one of: quick, thorough",
                                                  "details": {}}})
            return self._send(202, {"ok": True, "operation_id": "op1",
                                    "operation": {"id": "op1", "kind": "bench",
                                                  "state": "running", "mode": mode,
                                                  "message": "queued"}})
        if path == "/api/v1/operations":
            return self._send(200, {"object": "list", "operations": list(self.st.operations)})
        if path == "/api/v1/operations/op1":
            return self._send(200, {"id": "op1", "kind": "bench", "state": "done",
                                    "mode": "quick", "message": "benchmark finished"})
        if path == "/api/v1/engine/logs":
            lines = self.path.split("lines=")[-1] if "lines=" in self.path else "80"
            return self._send(200, {"engine": "polystrata", "lines": int(lines),
                                    "log_tail": "engine ready\n", "log_tail_truncated": False,
                                    "launch_tail": "", "launch_tail_truncated": False,
                                    "last_start": {"result": "started", "pid": "42"}})
        if path == "/api/v1/doctor":
            return self._send(200, {"ok": True, "counts": {"ok": 2, "fail": 0},
                                    "checks": [{"name": "controller", "status": "ok",
                                                "message": "ok"}]})
        if path == "/api/v1/restart" and method == "POST":
            return self._send(200, {"ok": True, "phase": self.st.phase,
                                    "note": "the engine restarts within seconds"})
        if path == "/api/v1/settings":
            if method == "GET":
                return self._send(200, dict(self.st.settings))
            if method == "PUT" and isinstance(body, dict):
                unknown = sorted(set(body) - set(self.st.settings))
                if unknown:
                    return self._send(400, {"error": {
                        "code": "bad_request", "message": "unknown setting(s): " + ", ".join(unknown),
                        "details": {}}})
                self.st.settings.update(body)
                return self._send(200, dict({"ok": True, "changed": sorted(body)},
                                            **self.st.settings))
        if path == "/api/v1/config/export" and method == "GET":
            return self._send(200, json.loads(json.dumps(self.st.config_profile)))
        if path == "/api/v1/config/import" and method == "PUT":
            data = body
            dry_run = False
            if isinstance(data, dict) and isinstance(data.get("profile"), dict) \
                    and "format" not in data:
                dry_run = bool(data.get("dry_run"))
                data = data["profile"]
            if not isinstance(data, dict) or data.get("format") != "cadger.pc-config":
                return self._send(400, {"error": {"code": "invalid_profile",
                                                  "message": "profile must be a cadger.pc-config object",
                                                  "details": {}}})
            current = self.st.config_profile
            changed = []
            for key, value in (data.get("settings") or {}).items():
                if self.st.settings.get(key) != value:
                    changed.append("settings." + key)
            for key, value in (data.get("model") or {}).items():
                if current.get("model", {}).get(key) != value:
                    changed.append("model." + key)
            if data.get("engine_env") != current.get("engine_env"):
                changed.append("engine_env")
            if dry_run:
                return self._send(200, {"ok": True, "changed": changed, "warnings": [],
                                        "restart_required": bool(changed)})
            self.st.config_profile = json.loads(json.dumps(data))
            self.st.settings.update(data.get("settings") or {})
            return self._send(200, {"ok": True, "changed": changed, "warnings": [],
                                    "restart_required": bool(changed),
                                    "restart_requested": False, "note": "applied"})
        if path == "/api/v1/models/library" and method == "GET":
            return self._send(200, json.loads(json.dumps(self.st.library)))
        if path == "/api/v1/models/library/download" and method == "POST":
            ref = (body or {}).get("ref") if isinstance(body, dict) else None
            if not any(m["ref"] == ref and m.get("offered") for m in self.st.library["models"]):
                return self._send(404, {"error": {"code": "not_found",
                                                  "message": "no offered model", "details": {}}})
            return self._send(202, {"ok": True, "operation_id": "op-dl",
                                    "operation": {"id": "op-dl", "kind": "model_download",
                                                  "state": "running", "name": ref,
                                                  "bytes_done": 0, "bytes_total": 200,
                                                  "message": "downloading"}})
        if path == "/api/v1/models/library/delete" and method == "POST":
            ref = (body or {}).get("ref") if isinstance(body, dict) else None
            if any(m["ref"] == ref and m.get("active") for m in self.st.library["models"]):
                return self._send(409, {"error": {"code": "in_use",
                                                  "message": "the active model cannot be deleted",
                                                  "details": {}}})
            return self._send(200, {"ok": True, "ref": ref, "deleted": ["qwen-new.gguf"],
                                    "kept_vision": False, "errors": []})
        if path == "/api/v1/engine" and method == "GET":
            return self._send(200, dict(self.st.engine_info))
        if path == "/api/v1/engine/env" and method == "PUT" and isinstance(body, dict):
            env = self.st.engine_info["env"]
            for key in body.get("unset") or []:
                env.pop(key, None)
            for key, value in (body.get("set") or {}).items():
                env[str(key)] = str(value)
            self.st.config_profile["engine_env"] = dict(env)
            return self._send(200, {"ok": True, "set": sorted((body.get("set") or {}).keys()),
                                    "unset": list(body.get("unset") or []), "env": dict(env),
                                    "note": "the engine restarts within seconds"})
        if path == "/api/v1/updates/check" and method == "POST":
            self.st.last_check = body
            return self._send(202, {"ok": True, "started": ["cadger-engine-update.service",
                                                            "cadger-update.service"],
                                    "missing": [], "note": "update check started"})
        if path == "/api/v1/models/fetch" and method == "POST":
            return self._send(202, {"ok": True, "operation_id": "op-fetch",
                                    "operation": {"id": "op-fetch", "kind": "fetch",
                                                  "state": "running"}})
        if path == "/v1/models":
            if self.st.engine_down or self.st.phase != "serving":
                return self._send(503, {"error": {"code": "human_present" if self.st.phase == "human"
                                                  else "engine_not_ready",
                                                  "message": "not serving now",
                                                  "details": {"phase": self.st.phase}},
                                        "phase": self.st.phase, "retryable": False,
                                        "retry_after": None})
            return self._send(200, {"object": "list", "data": self.st.v1_models})
        return self._send(404, {"error": {"code": "not_found", "message": "no route " + path,
                                          "details": {}}})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")


class FakeCadgerServer:
    def __init__(self, **state):
        self.state = _State()
        for key, value in state.items():
            setattr(self.state, key, value)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.daemon_threads = True
        self.server.state = self.state
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def requests(self):
        return self.state.requests

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class FakeCtx:
    """The documented PluginContext surface this plugin uses: get_config + register_tool."""

    def __init__(self, settings=None):
        self.settings = dict(settings or {})
        self.tools = {}
        self.config_reads = []

    def get_config(self, key, default=None):
        self.config_reads.append(key)
        return self.settings.get(key, default)

    def register_tool(self, **kwargs):
        self.tools[kwargs["name"]] = kwargs
        return kwargs["name"]


def load_module_from_path(name, path, package_dir=None):
    kwargs = {}
    if package_dir is not None:
        kwargs["submodule_search_locations"] = [package_dir]
    spec = importlib.util.spec_from_file_location(name, path, **kwargs)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@dataclass
class FakeProviderProfile:
    """Minimal stand-in for Hermes' providers.base.ProviderProfile (fields we use)."""
    name: str
    api_mode: str = "chat_completions"
    aliases: tuple = ()
    display_name: str = ""
    description: str = ""
    signup_url: str = ""
    env_vars: tuple = ()
    base_url: str = ""
    models_url: str = ""
    auth_type: str = "api_key"
    supports_streaming: object = None
    supports_health_check: bool = True
    supports_model_listing: bool = True
    fallback_models: tuple = ()
    default_aux_model: str = ""
    model_capabilities: dict = field(default_factory=dict)
    hidden: bool = False

    def runtime_base_url(self, *, api_key, default, env_url):
        return None

    def fetch_models(self, *, api_key=None, base_url=None, timeout=8.0):
        return None

    def build_client_kwargs_extras(self):
        return {}

    def create_client(self, **client_kwargs):
        return None


def install_fake_providers():
    """Put fake `providers` modules in sys.modules so provider/ imports outside Hermes."""
    if "providers" in sys.modules and getattr(sys.modules["providers"], "_fake_cadger", False):
        return sys.modules["providers"].registered
    registered = []
    providers = types.ModuleType("providers")
    providers._fake_cadger = True
    providers.registered = registered

    def register_provider(profile):
        registered.append(profile)

    providers.register_provider = register_provider
    base = types.ModuleType("providers.base")
    base.ProviderProfile = FakeProviderProfile
    providers.base = base
    sys.modules["providers"] = providers
    sys.modules["providers.base"] = base
    return registered


def load_provider_package():
    registered = install_fake_providers()
    name = "cadger_provider_under_test"
    if name not in sys.modules:
        pkg_dir = os.path.join(REPO_ROOT, "provider")
        load_module_from_path(name, os.path.join(pkg_dir, "__init__.py"), package_dir=pkg_dir)
    return sys.modules[name], registered


def load_plugin_package():
    name = "cadger_tool_under_test"
    if name not in sys.modules:
        pkg_dir = os.path.join(REPO_ROOT, "plugin")
        load_module_from_path(name, os.path.join(pkg_dir, "__init__.py"), package_dir=pkg_dir)
    return sys.modules[name]


def load_client_module():
    name = "cadger_client_under_test"
    if name not in sys.modules:
        load_module_from_path(name, os.path.join(REPO_ROOT, "plugin", "cadger_client.py"))
    return sys.modules[name]


def load_plugin_api():
    """Load plugin/dashboard/plugin_api.py with minimal fastapi stand-ins (no fastapi needed)."""
    if "fastapi" not in sys.modules or not getattr(sys.modules["fastapi"], "_fake_cadger", False):
        fastapi = types.ModuleType("fastapi")
        fastapi._fake_cadger = True

        class APIRouter:
            def __init__(self):
                self.routes = {}

            def get(self, path):
                def deco(fn):
                    self.routes[("GET", path)] = fn
                    return fn
                return deco

            def post(self, path):
                def deco(fn):
                    self.routes[("POST", path)] = fn
                    return fn
                return deco

        class StreamingResponse:
            def __init__(self, body, **kwargs):
                self.body = body
                self.kwargs = kwargs

        fastapi.APIRouter = APIRouter
        fastapi.Body = lambda *args, **kwargs: None
        responses = types.ModuleType("fastapi.responses")
        responses.StreamingResponse = StreamingResponse
        fastapi.responses = responses
        sys.modules["fastapi"] = fastapi
        sys.modules["fastapi.responses"] = responses
    name = "cadger_plugin_api_under_test"
    if name not in sys.modules:
        load_module_from_path(name, os.path.join(REPO_ROOT, "plugin", "dashboard", "plugin_api.py"))
    return sys.modules[name]
