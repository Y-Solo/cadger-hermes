import asyncio
import json
import os
import re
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
        self.assertIn("async def", text)
        self.assertIn("/events", text)
        self.assertNotIn("/engine/hold", text)
        js = read_text("plugin", "desktop", "plugin.js")
        self.assertIn("/events", js)
        self.assertIn("EventSource", js)
        self.assertIn("backoff", js)
        self.assertIn("engine_update", js)
        self.assertIn("cadger_update", js)
        self.assertIn("rolled_back", js)
        self.assertNotIn("setInterval(refresh, 15000)", js)
        manifest = json.loads(read_text("plugin", "dashboard", "manifest.json"))
        self.assertEqual(manifest["name"], "cadger")
        self.assertEqual(manifest["api"], "plugin_api.py")


class PluginApiTests(unittest.TestCase):
    def setUp(self):
        self.api = load_plugin_api()
        self.server = FakeCadgerServer()
        self.env = {"CADGER_URL": self.server.url, "CADGER_TOKEN": TOKEN,
                    "CADGER_MAC": "18:c0:4d:29:79:d8"}

    def tearDown(self):
        self.server.close()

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


if __name__ == "__main__":
    unittest.main()
