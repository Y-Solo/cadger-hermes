import asyncio
import json
import os
import re
import sys
import types
import unittest
from unittest import mock

from tests.support import (FakeCadgerServer, FakeCtx, REPO_ROOT, TOKEN,
                           load_client_module, load_plugin_api, load_plugin_package,
                           read_text)


def run(coro):
    return asyncio.run(coro)


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.server = FakeCadgerServer()
        self.ctx = FakeCtx({"url": self.server.url, "mac": "18:c0:4d:29:79:d8",
                            "wake_timeout": 2})
        self.plugin = load_plugin_package()
        self.plugin.register(self.ctx)

    def tearDown(self):
        self.server.close()

    def call(self, name, args=None):
        handler = self.ctx.tools[name]["handler"]
        raw = run(handler(args or {}, task_id="test-session"))
        self.assertIsInstance(raw, str)
        return json.loads(raw)

    def last(self, path=None):
        reqs = [r for r in self.server.requests if path is None or r["path"].split("?")[0] == path]
        self.assertTrue(reqs, "no request to %s" % path)
        return reqs[-1]

    # --- manifest ------------------------------------------------------------
    def test_manifest_declares_the_registered_tools_and_settings(self):
        text = read_text("plugin", "plugin.yaml")
        self.assertIn("name: cadger", text)
        self.assertIn("kind: standalone", text)
        self.assertIn("manifest_version: 2", text)
        declared = set(re.findall(r"^\s+-\s+(cadger_\w+)\s*$", text, re.M))
        self.assertEqual(declared, set(self.ctx.tools))
        self.assertEqual(len(self.ctx.tools), 8)
        for name in self.ctx.tools:
            tool = self.ctx.tools[name]
            self.assertTrue(tool["is_async"], name)
            self.assertEqual(tool["toolset"], "cadger")
            self.assertEqual(tool["schema"]["name"], name)
            self.assertIn("parameters", tool["schema"])
        for key in ("url:", "token:", "mac:", "wake_timeout:"):
            self.assertIn(key, text)
        token_block = text.split("token:", 1)[1].split("mac:", 1)[0]
        self.assertIn("type: secret", token_block)
        self.assertIn("env: CADGER_TOKEN", token_block)

    # --- configuration is read live ------------------------------------------
    def test_settings_are_read_on_every_call_and_token_comes_from_the_secret_env(self):
        with mock.patch.dict(os.environ, {"CADGER_TOKEN": TOKEN}, clear=False):
            os.environ.pop("CADGER_URL", None)
            result = self.call("cadger_status")
        self.assertEqual(result["http_status"], 200)
        self.assertEqual(result["phase"], "serving")
        self.assertEqual(result["x_llm_state"], "free")
        self.assertEqual(self.last()["auth"], "Bearer " + TOKEN)
        self.assertIn("url", self.ctx.config_reads)
        self.assertIn("wake_timeout", self.ctx.config_reads)

    def test_wrong_token_surfaces_the_api_error(self):
        with mock.patch.dict(os.environ, {"CADGER_TOKEN": "wrong-token"}, clear=False):
            result = self.call("cadger_status")
        self.assertEqual(result["http_status"], 401)
        self.assertEqual(result["error"]["code"], "unauthorized")

    def test_a_stale_token_env_name_is_never_used(self):
        with mock.patch.dict(os.environ, {"CADGER_API_TOKEN": TOKEN}, clear=False):
            os.environ.pop("CADGER_TOKEN", None)
            result = self.call("cadger_status")
        self.assertEqual(result["http_status"], 401)
        self.assertEqual(self.last("/api/v1/state")["auth"], None)

    def test_unreachable_controller_is_an_answer_not_an_exception(self):
        self.ctx.settings["url"] = "http://127.0.0.1:1"
        with mock.patch.dict(os.environ, {"CADGER_TOKEN": TOKEN}, clear=False):
            result = self.call("cadger_status")
        self.assertEqual(result["http_status"], 0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "unreachable")

    # --- tools ---------------------------------------------------------------
    def test_models_and_model_selection(self):
        with mock.patch.dict(os.environ, {"CADGER_TOKEN": TOKEN}, clear=False):
            models = self.call("cadger_models")
            self.assertEqual(models["http_status"], 200)
            self.assertIn("file:test.gguf", models["available"])
            self.assertEqual(self.last("/api/v1/models")["method"], "GET")

            res = self.call("cadger_model", {"ref": "file:a.gguf", "context": "128k",
                                             "kv": "none", "vision": "yes"})
            self.assertEqual(res["http_status"], 200)
            body = self.last("/api/v1/model")["body"]
            self.assertEqual(body, {"family": "file", "model": "a.gguf", "context": "128k",
                                    "kv": None, "vision": "yes"})

            res = self.call("cadger_model", {"ref": "qwen36/UD-Q3_K_M", "kv": "q8_0"})
            self.assertEqual(res["http_status"], 200)
            self.assertEqual(self.last("/api/v1/model")["body"],
                             {"family": "qwen36", "model": "UD-Q3_K_M", "kv": "q8_0"})

            res = self.call("cadger_model", {})
            self.assertEqual(res["http_status"], 200)
            self.assertIn("available", res)            # lists the models, no POST

            before = len(self.server.requests)
            bad = self.call("cadger_model", {"ref": "not a ref"})
            self.assertEqual(bad["error"]["code"], "bad_request")
            self.assertEqual(len(self.server.requests), before)

    def test_bench_start_poll_and_list_modes(self):
        with mock.patch.dict(os.environ, {"CADGER_TOKEN": TOKEN}, clear=False):
            listed = self.call("cadger_bench", {})
            self.assertEqual(listed["modes"], ["quick", "thorough"])
            self.assertEqual(listed["phase"], "serving")

            started = self.call("cadger_bench", {"mode": "quick"})
            self.assertEqual(started["http_status"], 202)
            self.assertEqual(started["operation_id"], "op1")
            self.assertIn("cadger_bench(operation_id=", started["note"])

            polled = self.call("cadger_bench", {"operation_id": "op1"})
            self.assertEqual(polled["http_status"], 200)
            self.assertEqual(polled["state"], "done")

            refused = self.call("cadger_bench", {"mode": "bogus"})
            self.assertEqual(refused["http_status"], 400)
            self.assertEqual(refused["error"]["code"], "bad_mode")

    def test_logs_doctor_restart(self):
        with mock.patch.dict(os.environ, {"CADGER_TOKEN": TOKEN}, clear=False):
            logs = self.call("cadger_logs", {"lines": 20})
            self.assertEqual(logs["http_status"], 200)
            self.assertEqual(logs["lines"], 20)
            self.assertIn("lines=20", self.last("/api/v1/engine/logs")["path"])
            self.assertEqual(logs["last_start"]["result"], "started")
            bad = self.call("cadger_logs", {"lines": 0})
            self.assertEqual(bad["error"]["code"], "bad_request")
            doctor = self.call("cadger_doctor")
            self.assertTrue(doctor["ok"])
            restarted = self.call("cadger_restart")
            self.assertEqual(restarted["http_status"], 200)
            self.assertEqual(self.last("/api/v1/restart")["method"], "POST")

    def test_wake_when_already_serving_sends_nothing(self):
        with mock.patch.dict(os.environ, {"CADGER_TOKEN": TOKEN}, clear=False):
            result = self.call("cadger_wake", {"wait": True})
            quick = self.call("cadger_wake", {})
        self.assertFalse(result["sent"])
        self.assertEqual(result["state"], "serving")
        self.assertFalse(quick["sent"])
        self.assertTrue(quick["reachable"])
        self.assertEqual(quick["phase"], "serving")

    def test_wake_stops_early_when_a_human_is_present_or_retired(self):
        for phase, code in (("human", "human_present"), ("off", "retired")):
            self.server.state.phase = phase
            with mock.patch.dict(os.environ, {"CADGER_TOKEN": TOKEN}, clear=False):
                result = self.call("cadger_wake", {"wait": True})
                quick = self.call("cadger_wake", {})
            self.assertFalse(result["sent"])
            self.assertEqual(result["state"], phase)
            self.assertFalse(result["retryable"])
            self.assertEqual(result["error"]["code"], code)
            # the PC gaming answers: no magic packet for a machine that is already on
            self.assertFalse(quick["sent"])
            self.assertTrue(quick["reachable"])
            self.assertEqual(quick["phase"], phase)

    def test_wake_with_a_wrong_token_is_non_retryable_unauthorized(self):
        with mock.patch.dict(os.environ, {"CADGER_TOKEN": "wrong-token"}, clear=False):
            result = self.call("cadger_wake", {"wait": True})
        self.assertFalse(result["sent"])
        self.assertEqual(result["state"], "unauthorized")
        self.assertFalse(result["retryable"])
        self.assertEqual(result["error"]["code"], "unauthorized")
        self.assertEqual(result["error"]["message"], "missing or invalid bearer token")

    def test_wake_without_mac_reports_it(self):
        self.ctx.settings["mac"] = ""
        self.server.state.phase = "off"
        self.ctx.settings["url"] = "http://127.0.0.1:1"
        with mock.patch.dict(os.environ, {"CADGER_TOKEN": TOKEN}, clear=False):
            result = self.call("cadger_wake", {})
        self.assertFalse(result["sent"])
        self.assertEqual(result["error"]["code"], "no_mac")
        self.assertTrue(result["retryable"])

    def test_wake_sends_the_magic_packet_and_waits_asynchronously(self):
        self.ctx.settings["url"] = "http://127.0.0.1:1"     # powered off: unreachable
        client_mod = load_client_module()
        seen = {}

        def fake_wol(client):
            seen["mac"] = client.mac
            return True

        def fake_wait(client, timeout=None, poll=None, **kw):
            seen["timeout"] = timeout
            return {"state": "serving", "phase": "serving", "retryable": False,
                    "snapshot": {"phase": "serving", "engine": "polystrata"}}

        plugin_cc = self.plugin.tools.cc
        self.assertIsNotNone(client_mod)
        with mock.patch.dict(os.environ, {"CADGER_TOKEN": TOKEN}, clear=False), \
                mock.patch.object(plugin_cc.CadgerClient, "send_wol", fake_wol), \
                mock.patch.object(plugin_cc, "wait_until_serving", fake_wait):
            result = self.call("cadger_wake", {"wait": True})
        self.assertTrue(result["sent"])
        self.assertEqual(result["state"], "serving")
        self.assertEqual(seen, {"mac": "18c04d2979d8", "timeout": 2})
        self.assertFalse(result["retryable"])

    def test_tool_errors_never_escape_the_handler(self):
        with mock.patch.object(self.plugin.tools.Settings, "client", side_effect=RuntimeError("kaboom")):
            result = self.call("cadger_status")
        self.assertEqual(result["error"]["code"], "tool_error")
        self.assertIn("kaboom", result["error"]["message"])

    def test_tools_secret_falls_back_to_the_profile_env(self):
        with _fake_hermes_secret_modules(), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CADGER_TOKEN", None)
            self.assertEqual(self.plugin.tools.get_secret("CADGER_TOKEN"), TOKEN)


class ClientAndApiContractTests(unittest.TestCase):
    def test_url_and_mac_normalisation(self):
        cc = load_client_module()
        self.assertEqual(cc.normalise_url("192.168.10.204:8081"), "http://192.168.10.204:8081")
        self.assertEqual(cc.normalise_url("http://host:8081/v1/"), "http://host:8081")
        self.assertEqual(cc.normalise_url("http://host:8081/chat/completions"), "http://host:8081")
        self.assertEqual(cc.normalise_url("  "), "")
        self.assertEqual(cc.normalise_mac("18:C0:4D:29:79:D8"), "18c04d2979d8")
        self.assertEqual(cc.normalise_mac("18-c0-4d-29-79-d8"), "18c04d2979d8")
        self.assertEqual(cc.normalise_mac("nope"), "")

    def test_not_configured_is_an_error_object(self):
        cc = load_client_module()
        status, payload, headers = cc.CadgerClient("").call("GET", "/api/v1/state")
        self.assertEqual(status, 0)
        self.assertEqual(payload["error"]["code"], "not_configured")
        self.assertEqual(headers, {})

    def test_wait_until_serving_handles_timeout_and_terminal_phases(self):
        cc = load_client_module()
        server = FakeCadgerServer()
        try:
            client = cc.CadgerClient(server.url, TOKEN)
            server.state.phase = "starting"
            res = cc.wait_until_serving(client, timeout=0.05, poll=0.01)
            self.assertEqual(res["state"], "timeout")
            self.assertTrue(res["retryable"])
            server.state.phase = "starting"
            result = {}
            import threading

            def flip():
                result["res"] = cc.wait_until_serving(client, timeout=2, poll=0.02)

            thread = threading.Thread(target=flip)
            thread.start()
            import time
            time.sleep(0.06)
            server.state.phase = "serving"
            thread.join(timeout=5)
            self.assertEqual(result["res"]["state"], "serving")
            self.assertFalse(result["res"]["retryable"])
            server.state.phase = "human"
            res = cc.wait_until_serving(client, timeout=2, poll=0.01)
            self.assertEqual(res["state"], "human")
            self.assertFalse(res["retryable"])
        finally:
            server.close()

    def test_plugin_api_and_desktop_js_are_present_and_compile(self):
        api_path = os.path.join(REPO_ROOT, "plugin", "dashboard", "plugin_api.py")
        text = read_text("plugin", "dashboard", "plugin_api.py")
        compile(text, api_path, "exec")
        for needle in ("async def", "/events", "/library", "/library/download",
                       "/library/delete", "/updates/check", "/engine/env", "/models/fetch",
                       "/operations"):
            self.assertIn(needle, text, needle)
        self.assertNotIn("/engine/hold", text)
        js = read_text("plugin", "desktop", "plugin.js")
        # The Hermes plugin HTTP proxy buffers streaming responses: poll /state on a
        # timer (slower while hidden, immediate on visibility) instead of EventSource.
        self.assertIn("POLL_MS", js)
        self.assertIn("HIDDEN_POLL_MS", js)
        self.assertIn("visibilitychange", js)
        self.assertIn("'/state'", js)
        self.assertNotIn("EventSource(", js)
        self.assertIn("engine_update", js)
        self.assertIn("cadger_update", js)
        self.assertIn("rolled_back", js)
        self.assertNotIn("setInterval(refresh, 15000)", js)
        # Simple-by-default UX, expert on demand, backup & restore view.
        for needle in ("MODE_KEY", "cadger.ui.mode", "BackupPanel", "/backup", "/restore",
                       "ui_mode", "ui_language", "ui_sections", "/settings",
                       "Sauvegarde et restauration", "Backup and restore",
                       "mode === 'expert'", "sectionOn(", "copyText(", "downloadJson(",
                       "host.state.profile", "useValue(", "notInstalled",
                       "ModelsPanel", "SettingsPanel", "/library", "/library/download",
                       "/library/delete", "/updates/check", "/engine/env", "/models/fetch",
                       "modelsTitle", "updatesCheckBtn", "powerOffLabel", "contextLabel",
                       "visionLabel", "kvLabel", "mtpLabel", "drafterLabel", "vramLabel",
                       "deleteConfirmBody", "downloadVisionOnly", "ctxTooSmall",
                       "openSettings", "/operations", "downloadsNote", "downloadDoneSelected",
                       "readerInstallBtn", "readerInstalling", "readerAdded", "readerFailed",
                       "visionHintNone", "forActive"):
            self.assertIn(needle, js, needle)
        manifest = json.loads(read_text("plugin", "dashboard", "manifest.json"))
        self.assertEqual(manifest["name"], "cadger")
        self.assertEqual(manifest["api"], "plugin_api.py")
        # Unified package: the dashboard manifest is the backend mount only; the UI is
        # the desktop half (desktop/plugin.js copied to desktop-plugins/<id>/). No
        # legacy web-dashboard bundle (entry/tab) is declared, or Hermes looks for a
        # missing dashboard/dist/index.js.
        for legacy in ("entry", "tab", "slots", "css"):
            self.assertNotIn(legacy, manifest, legacy)
        yaml_text = read_text("plugin", "plugin.yaml")
        for key in ("ui_mode:", "ui_language:", "ui_sections:", "choices: [simple, expert]",
                    "choices: [auto, fr, en]"):
            self.assertIn(key, yaml_text, key)


class PluginApiTests(unittest.TestCase):
    def setUp(self):
        self.api = load_plugin_api()
        self.server = FakeCadgerServer()
        self.env = {"CADGER_URL": self.server.url, "CADGER_TOKEN": TOKEN,
                    "CADGER_MAC": "18:c0:4d:29:79:d8"}

    def tearDown(self):
        self.server.close()

    def last(self, path=None):
        reqs = [r for r in self.server.requests
                if path is None or r["path"].split("?")[0] == path]
        self.assertTrue(reqs, "no request to %s" % path)
        return reqs[-1]

    def test_wake_never_sends_a_packet_when_the_pc_gaming_answers(self):
        with mock.patch.dict(os.environ, self.env, clear=False), \
                mock.patch.object(self.api, "_settings", return_value={}), \
                mock.patch.object(self.api._client_mod.CadgerClient, "send_wol") as wol:
            res = run(self.api.wake())
            self.assertFalse(res["sent"])
            self.assertTrue(res["reachable"])
            self.assertEqual(res["phase"], "serving")
            self.assertIn("nothing to wake", res["note"])
            self.server.state.phase = "human"
            res = run(self.api.wake())
            self.assertEqual(res["phase"], "human")
            wol.assert_not_called()

    def test_wake_surfaces_an_unauthorized_token_as_an_error(self):
        env = dict(self.env, CADGER_TOKEN="wrong-token")
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(self.api, "_settings", return_value={}), \
                mock.patch.object(self.api._client_mod.CadgerClient, "send_wol") as wol:
            res = run(self.api.wake())
            self.assertFalse(res["sent"])
            self.assertEqual(res["error"]["code"], "unauthorized")
            wol.assert_not_called()

    def test_wake_sends_the_packet_only_when_unreachable(self):
        env = dict(self.env, CADGER_URL="http://127.0.0.1:1")
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(self.api, "_settings", return_value={}), \
                mock.patch.object(self.api._client_mod.CadgerClient, "send_wol",
                                  return_value=True) as wol:
            res = run(self.api.wake())
            self.assertTrue(res["sent"])
            self.assertFalse(res["reachable"])
            wol.assert_called_once()

    def test_status_reports_ui_preferences(self):
        settings = {"ui_mode": "expert", "ui_language": "fr",
                    "ui_sections": "models, updates, bogus"}
        with mock.patch.dict(os.environ, self.env, clear=False), \
                mock.patch.object(self.api, "_settings", return_value=settings):
            res = run(self.api.status())
        self.assertTrue(res["configured"])
        self.assertEqual(res["ui"], {"mode": "expert", "language": "fr",
                                     "sections": ["models", "updates"]})
        self.assertNotIn("state", res)   # /status never waits on the PC gaming
        self.assertEqual(self.server.requests, [])
        with mock.patch.dict(os.environ, self.env, clear=False), \
                mock.patch.object(self.api, "_settings", return_value={"ui_mode": "nope"}):
            res = run(self.api.status())
        self.assertEqual(res["ui"], {"mode": "simple", "language": "auto", "sections": []})

    def test_secret_reads_the_profile_env_when_no_scope_is_bound(self):
        env = dict(self.env)
        env.pop("CADGER_TOKEN")
        with _fake_hermes_secret_modules(), mock.patch.dict(os.environ, env, clear=False):
            os.environ.pop("CADGER_TOKEN", None)
            self.assertEqual(self.api._secret(), TOKEN)
            res = run(self.api.status())
            self.assertTrue(res["token_set"])
            # /status never calls the PC gaming; the token is used on real calls.
            states = [r for r in self.server.requests if r["path"] == "/api/v1/state"]
            self.assertEqual(states, [])
            live = run(self.api.state())
        self.assertEqual(live["http_status"], 200)
        states = [r for r in self.server.requests if r["path"] == "/api/v1/state"]
        self.assertEqual(states[-1]["auth"], "Bearer " + TOKEN)

    def test_library_engine_updates_and_fetch_pass_through(self):
        with mock.patch.dict(os.environ, self.env, clear=False), \
                mock.patch.object(self.api, "_settings", return_value={}):
            res = run(self.api.model_library())
            self.assertEqual(res["http_status"], 200)
            self.assertEqual(len(res["models"]), 2)
            res = run(self.api.model_library_download({"ref": "file:qwen-new.gguf",
                                                       "vision": True}))
            self.assertEqual(res["http_status"], 202)
            self.assertEqual(self.last("/api/v1/models/library/download")["body"],
                             {"ref": "file:qwen-new.gguf", "vision": True})
            self.assertEqual(run(self.api.model_library_download({}))["http_status"], 400)
            res = run(self.api.model_library_delete({"ref": "file:test.gguf"}))
            self.assertEqual(res["http_status"], 409)
            self.assertEqual(res["error"]["code"], "in_use")
            res = run(self.api.model_library_delete({"ref": "file:qwen-new.gguf"}))
            self.assertEqual(res["http_status"], 200)
            self.assertEqual(self.last("/api/v1/models/library/delete")["body"],
                             {"ref": "file:qwen-new.gguf", "delete_vision": True})
            self.server.state.operations = [
                {"id": "op-dl", "kind": "model_download", "state": "running",
                 "name": "file:qwen-new.gguf", "bytes_done": 10, "bytes_total": 200,
                 "message": "downloading Qwen New 35B"}]
            res = run(self.api.operations())
            self.assertEqual(res["http_status"], 200)
            self.assertEqual(res["object"], "list")
            self.assertEqual(res["operations"][0]["id"], "op-dl")
            self.assertEqual(self.last("/api/v1/operations")["method"], "GET")
            res = run(self.api.engine_info())
            self.assertEqual(res["http_status"], 200)
            self.assertEqual(res["tuning"]["context"], "65536")
            res = run(self.api.engine_env({"set": {"MTP": "on", "VRAM_RESERVE": 800}}))
            self.assertEqual(res["http_status"], 200)
            self.assertEqual(res["env"]["MTP"], "on")
            self.assertEqual(res["env"]["VRAM_RESERVE"], "800")
            self.assertEqual(self.last("/api/v1/engine/env")["method"], "PUT")
            res = run(self.api.engine_env({"unset": ["TUNE"]}))
            self.assertEqual(res["http_status"], 200)
            self.assertNotIn("TUNE", res["env"])
            self.assertEqual(run(self.api.engine_env({}))["http_status"], 400)
            res = run(self.api.updates_check({"target": "engine"}))
            self.assertEqual(res["http_status"], 202)
            self.assertEqual(self.server.state.last_check, {"target": "engine"})
            self.assertEqual(run(self.api.updates_check({}))["http_status"], 202)
            self.assertEqual(self.server.state.last_check, {"target": "all"})
            res = run(self.api.model_fetch({"url": "https://example.invalid/m.gguf",
                                            "name": "m.gguf", "sha256": "abc"}))
            self.assertEqual(res["http_status"], 202)
            self.assertEqual(self.last("/api/v1/models/fetch")["body"],
                             {"url": "https://example.invalid/m.gguf", "name": "m.gguf",
                              "sha256": "abc"})

    def test_settings_proxy_validates_and_forwards(self):
        with mock.patch.dict(os.environ, self.env, clear=False), \
                mock.patch.object(self.api, "_settings", return_value={}):
            res = run(self.api.settings())
            self.assertEqual(res["http_status"], 200)
            self.assertEqual(res["idle_timeout"], 300)
            res = run(self.api.update_settings({"engine_auto_update": True}))
            self.assertEqual(res["http_status"], 200)
            self.assertTrue(res["engine_auto_update"])
            self.assertEqual(self.server.state.settings["engine_auto_update"], True)
            before = len(self.server.requests)
            bad = run(self.api.update_settings({"engine": "other"}))
            self.assertEqual(bad["http_status"], 400)
            self.assertEqual(bad["error"]["code"], "bad_request")
            empty = run(self.api.update_settings({}))
            self.assertEqual(empty["http_status"], 400)
            self.assertEqual(len(self.server.requests), before)


def _fake_hermes_secret_modules():
    """Hermes modules where no secret scope is bound and the profile .env has the token."""
    fake_agent = types.ModuleType("agent")
    fake_scope = types.ModuleType("agent.secret_scope")

    def unscoped(name, default=None):
        raise RuntimeError("UnscopedSecretError: %s" % name)

    fake_scope.get_secret = unscoped
    fake_agent.secret_scope = fake_scope
    fake_cli = types.ModuleType("hermes_cli")
    fake_cfg = types.ModuleType("hermes_cli.config")
    fake_cfg.get_env_value = lambda name: TOKEN if name == "CADGER_TOKEN" else None
    fake_cli.config = fake_cfg
    return mock.patch.dict(sys.modules, {
        "agent": fake_agent, "agent.secret_scope": fake_scope,
        "hermes_cli": fake_cli, "hermes_cli.config": fake_cfg,
    })


def _hermes_cfg(settings=None, provider_url=""):
    return {"plugins": {"entries": {
        "cadger": {"settings": dict(settings or {})},
        "cadger-provider": {"settings": {"url": provider_url}},
    }}}


class BackupRestoreTests(unittest.TestCase):
    def setUp(self):
        self.api = load_plugin_api()
        self.server = FakeCadgerServer()
        self.env = {"CADGER_URL": self.server.url, "CADGER_TOKEN": TOKEN,
                    "CADGER_MAC": "18:c0:4d:29:79:d8"}
        self.settings = {"url": self.server.url, "mac": "18:c0:4d:29:79:d8",
                         "wake_timeout": 300, "ui_mode": "simple", "ui_language": "auto",
                         "ui_sections": ""}
        self.saved = {}
        self.secrets_written = {}
        self.cfg = _hermes_cfg(self.settings, provider_url=self.server.url)

    def tearDown(self):
        self.server.close()

    def _patches(self, cfg=None):
        cfg_box = cfg if cfg is not None else self.cfg
        return (mock.patch.dict(os.environ, self.env, clear=False),
                mock.patch.object(self.api, "_hermes_config", side_effect=lambda: cfg_box),
                mock.patch.object(self.api, "_write_plugin_settings", side_effect=self._save),
                mock.patch.object(self.api, "_write_secret", side_effect=self._save_secret))

    def _save(self, plugin_id, values):
        self.saved.setdefault(plugin_id, {}).update(values)

    def _save_secret(self, name, value):
        self.secrets_written[name] = value

    def test_backup_carries_hermes_settings_and_pc_profile(self):
        p = self._patches()
        with p[0], p[1], p[2]:
            res = run(self.api.backup(include_token=False, include_pc=True))
            self.assertTrue(res["ok"])
            doc = res["backup"]
            self.assertEqual(doc["format"], "cadger.backup")
            self.assertEqual(doc["version"], 1)
            self.assertEqual(doc["hermes"]["url"], self.server.url)
            self.assertEqual(doc["hermes"]["mac"], "18:c0:4d:29:79:d8")
            self.assertEqual(doc["hermes"]["wake_timeout"], 300)
            self.assertEqual(doc["hermes"]["ui_mode"], "simple")
            self.assertEqual(doc["hermes"]["provider"]["url"], self.server.url)
            self.assertEqual(doc["pc"]["format"], "cadger.pc-config")
            self.assertNotIn("secrets", doc)
            self.assertTrue(res["pc_included"])
            self.assertFalse(res["token_included"])
            self.assertTrue(res["filename"].startswith("cadger-backup-"))
            self.assertTrue(res["filename"].endswith(".json"))

            res = run(self.api.backup(include_token=True, include_pc=False))
            self.assertEqual(res["backup"]["secrets"]["token"], TOKEN)
            self.assertIsNone(res["backup"]["pc"])
            self.assertFalse(res["pc_included"])
            self.assertTrue(res["token_included"])
            self.assertTrue(any("clear text" in w for w in res["warnings"]))
        # the validation accepts what backup produced
        self.api.validate_backup(doc)

    def test_backup_when_pc_is_unreachable_still_carries_hermes(self):
        env = dict(self.env, CADGER_URL="http://127.0.0.1:1")
        cfg = _hermes_cfg(dict(self.settings, url="http://127.0.0.1:1"))
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(self.api, "_hermes_config", side_effect=lambda: cfg):
            res = run(self.api.backup(include_token=False, include_pc=True))
        self.assertTrue(res["ok"])
        self.assertIsNone(res["backup"]["pc"])
        self.assertFalse(res["pc_included"])
        self.assertTrue(any("unreachable" in w.lower() or "PC gaming" in w for w in res["warnings"]))

    def test_restore_refuses_invalid_backups(self):
        good = {"format": "cadger.backup", "version": 1,
                "hermes": {"url": self.server.url, "mac": "18:c0:4d:29:79:d8",
                           "wake_timeout": 300, "ui_mode": "simple", "ui_language": "auto",
                           "ui_sections": "", "provider": {"url": ""}},
                "pc": self.server.state.config_profile}
        bad_docs = [
            "nope",
            dict(good, format="other"),
            dict(good, version=2),
            dict(good, version=True),
            dict(good, extra=1),
            dict(good, hermes=dict(good["hermes"], extra=1)),
            dict(good, hermes=dict(good["hermes"], mac="not-a-mac")),
            dict(good, hermes=dict(good["hermes"], wake_timeout=0)),
            dict(good, hermes=dict(good["hermes"], wake_timeout=True)),
            dict(good, hermes=dict(good["hermes"], ui_mode="fancy")),
            dict(good, hermes=dict(good["hermes"], ui_language="de")),
            dict(good, hermes=dict(good["hermes"], ui_sections="models,nope")),
            dict(good, hermes=dict(good["hermes"], url="http://bad url")),
            dict(good, hermes=dict(good["hermes"], provider={"url": "x", "other": 1})),
            dict(good, pc={"format": "nope"}),
            dict(good, secrets={"token": "short"}),
            dict(good, secrets={"token": TOKEN, "other": "x"}),
        ]
        for doc in bad_docs:
            res = run(self.api.restore({"backup": doc, "dry_run": True}))
            self.assertFalse(res["ok"], repr(doc))
            self.assertEqual(res["error"]["code"], "invalid_backup", repr(doc))
        missing = run(self.api.restore({}))
        self.assertEqual(missing["error"]["code"], "bad_request")

    def test_restore_dry_run_then_apply(self):
        p = self._patches()
        with p[0], p[1]:
            doc = run(self.api.backup(include_token=True, include_pc=True))["backup"]
        doc["hermes"]["wake_timeout"] = 600
        doc["hermes"]["ui_mode"] = "expert"
        doc["hermes"]["ui_language"] = "fr"
        doc["hermes"]["ui_sections"] = "models,updates"
        doc["hermes"]["provider"]["url"] = "http://192.168.10.204:8081"
        doc["pc"]["settings"]["idle_timeout"] = 120
        doc["pc"]["settings"]["engine_auto_update"] = True
        p = self._patches()
        with p[0], p[1], p[2]:
            preview = run(self.api.restore({"backup": doc, "dry_run": True}))
            self.assertTrue(preview["ok"])
            self.assertTrue(preview["dry_run"])
            for key in ("wake_timeout", "ui_mode", "ui_language", "ui_sections", "provider.url"):
                self.assertIn(key, preview["hermes"]["changed"])
            self.assertEqual(preview["pc"]["http_status"], 200)
            self.assertIn("settings.idle_timeout", preview["pc"]["changed"])
            self.assertIn("settings.engine_auto_update", preview["pc"]["changed"])
            self.assertEqual(self.server.state.settings["idle_timeout"], 300)
            self.assertEqual(self.saved, {})
            self.assertEqual(self.secrets_written, {})
            self.assertNotIn(TOKEN, json.dumps(preview))
            self.assertTrue(preview["secrets"]["token_present"])
            self.assertFalse(preview["secrets"]["restore"])
            self.assertTrue(any("never written" in w for w in preview["warnings"]))

            applied = run(self.api.restore({"backup": doc, "dry_run": False}))
            self.assertTrue(applied["ok"])
            self.assertNotIn(TOKEN, json.dumps(applied))
            self.assertEqual(self.secrets_written, {})
            self.assertFalse(applied["secrets"]["restored"])
            self.assertTrue(any("never written" in w for w in applied["warnings"]))
            self.assertIn("wake_timeout", applied["hermes"]["changed"])
            self.assertEqual(self.saved["cadger"]["wake_timeout"], 600)
            self.assertEqual(self.saved["cadger"]["ui_mode"], "expert")
            self.assertEqual(self.saved["cadger"]["ui_language"], "fr")
            self.assertEqual(self.saved["cadger"]["ui_sections"], "models,updates")
            self.assertEqual(self.saved["cadger-provider"], {"url": "http://192.168.10.204:8081"})
            self.assertNotIn("token", json.dumps(self.saved))
            self.assertEqual(self.server.state.settings["idle_timeout"], 120)
            self.assertTrue(self.server.state.settings["engine_auto_update"])
            imports = [r for r in self.server.requests if r["path"].startswith("/api/v1/config/import")]
            self.assertEqual(len(imports), 2)
            self.assertEqual(imports[-1]["method"], "PUT")
            self.assertEqual(imports[-1]["auth"], "Bearer " + TOKEN)

    def test_restore_uses_the_backup_token_for_the_pc_without_writing_it_to_hermes(self):
        p = self._patches()
        with p[0], p[1]:
            doc = run(self.api.backup(include_token=True, include_pc=True))["backup"]
        doc["hermes"]["wake_timeout"] = 450
        env = dict(self.env)
        env.pop("CADGER_TOKEN")
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(self.api, "_hermes_config", side_effect=lambda: self.cfg), \
                mock.patch.object(self.api, "_secret", return_value=""), \
                mock.patch.object(self.api, "_write_plugin_settings", side_effect=self._save):
            os.environ.pop("CADGER_TOKEN", None)
            applied = run(self.api.restore({"backup": doc, "dry_run": False}))
        self.assertTrue(applied["ok"])
        self.assertNotIn("token", json.dumps(self.saved))
        imports = [r for r in self.server.requests if r["path"].startswith("/api/v1/config/import")]
        self.assertTrue(imports)
        self.assertEqual(imports[-1]["auth"], "Bearer " + TOKEN)

    def test_restore_writes_the_api_key_only_when_explicitly_asked(self):
        p = self._patches()
        with p[0], p[1]:
            doc = run(self.api.backup(include_token=True, include_pc=True))["backup"]
        doc["hermes"]["wake_timeout"] = 450
        env = dict(self.env)
        env.pop("CADGER_TOKEN")
        p = self._patches()
        with p[0], p[1], p[2], p[3]:
            os.environ.pop("CADGER_TOKEN", None)
            preview = run(self.api.restore({"backup": doc, "dry_run": True, "restore_token": True}))
            self.assertTrue(preview["ok"])
            self.assertTrue(preview["secrets"]["restore"])
            self.assertEqual(self.secrets_written, {})
            self.assertNotIn(TOKEN, json.dumps(preview))
            self.assertFalse(any("never written" in w for w in preview["warnings"]), preview["warnings"])

            applied = run(self.api.restore({"backup": doc, "dry_run": False, "restore_token": True}))
            self.assertTrue(applied["ok"])
            self.assertEqual(self.secrets_written, {"CADGER_TOKEN": TOKEN})
            self.assertTrue(applied["secrets"]["restored"])
            self.assertNotIn(TOKEN, json.dumps(applied))
            self.assertFalse(any("never written" in w for w in applied["warnings"]), applied["warnings"])
            imports = [r for r in self.server.requests if r["path"].startswith("/api/v1/config/import")]
            self.assertTrue(imports)
            self.assertEqual(imports[-1]["auth"], "Bearer " + TOKEN)

    def test_restore_reports_a_token_write_failure_and_keeps_the_rest(self):
        p = self._patches()
        with p[0], p[1]:
            doc = run(self.api.backup(include_token=True, include_pc=True))["backup"]
        doc["hermes"]["wake_timeout"] = 450
        p = self._patches()
        with p[0], p[1], p[2], mock.patch.object(self.api, "_write_secret", side_effect=OSError("denied")):
            applied = run(self.api.restore({"backup": doc, "dry_run": False, "restore_token": True}))
        self.assertFalse(applied["ok"])
        self.assertFalse(applied["secrets"]["restored"])
        self.assertIn("wake_timeout", applied["hermes"]["changed"])
        self.assertTrue(any("API token could not be restored" in w for w in applied["warnings"]))
        self.assertTrue(any("copy it" in w for w in applied["warnings"]))
        self.assertNotIn(TOKEN, json.dumps(applied))

    def test_write_secret_uses_hermes_public_env_writer(self):
        hermes_cli = types.ModuleType("hermes_cli")
        cfg = types.ModuleType("hermes_cli.config")
        calls = []
        cfg.save_env_value = lambda name, value: calls.append(("plain", name, value))
        cfg.save_env_value_secure = lambda name, value: calls.append(("secure", name, value))
        with mock.patch.dict(sys.modules, {"hermes_cli": hermes_cli, "hermes_cli.config": cfg}):
            self.api._write_secret("CADGER_TOKEN", TOKEN)
        self.assertEqual(calls, [("secure", "CADGER_TOKEN", TOKEN)])
        calls.clear()
        cfg.save_env_value_secure = lambda name, value: (_ for _ in ()).throw(OSError("locked"))
        with mock.patch.dict(sys.modules, {"hermes_cli": hermes_cli, "hermes_cli.config": cfg}):
            self.api._write_secret("CADGER_TOKEN", TOKEN)
        self.assertEqual(calls, [("plain", "CADGER_TOKEN", TOKEN)])
        calls.clear()
        old_cfg = types.ModuleType("hermes_cli.config")
        old_cfg.save_env_value = lambda name, value: calls.append(("plain", name, value))
        with mock.patch.dict(sys.modules, {"hermes_cli": hermes_cli, "hermes_cli.config": old_cfg}):
            self.api._write_secret("CADGER_TOKEN", TOKEN)
        self.assertEqual(calls, [("plain", "CADGER_TOKEN", TOKEN)])

    def test_restore_rolls_back_hermes_settings_and_pc_when_unreachable(self):
        p = self._patches()
        with p[0], p[1]:
            doc = run(self.api.backup(include_token=False, include_pc=True))["backup"]
        doc["hermes"]["wake_timeout"] = 700
        with mock.patch.dict(os.environ, self.env, clear=False), \
                mock.patch.object(self.api, "_hermes_config", side_effect=lambda: self.cfg), \
                mock.patch.object(self.api, "_write_plugin_settings", side_effect=OSError("disk full")):
            failed = run(self.api.restore({"backup": doc, "dry_run": False}))
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["error"]["code"], "hermes_write_failed")
        doc["pc"]["settings"]["idle_timeout"] = 77
        doc["hermes"]["url"] = "http://127.0.0.1:1"
        with mock.patch.dict(os.environ, self.env, clear=False), \
                mock.patch.object(self.api, "_hermes_config", side_effect=lambda: self.cfg), \
                mock.patch.object(self.api, "_write_plugin_settings", side_effect=self._save):
            partial = run(self.api.restore({"backup": doc, "dry_run": False}))
        self.assertFalse(partial["ok"])
        self.assertIn("wake_timeout", partial["hermes"]["changed"])
        self.assertIn("url", partial["hermes"]["changed"])
        self.assertEqual(partial["pc"]["http_status"], 0)
        self.assertTrue(any("PC configuration was not restored" in w for w in partial["warnings"]))


if __name__ == "__main__":
    unittest.main()
