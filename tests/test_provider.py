import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from tests.support import (FakeCadgerServer, REPO_ROOT, TOKEN, load_provider_package,
                           read_text)


def install_fake_hermes_config(settings_by_plugin):
    """Fake hermes_cli.config.load_config_readonly returning plugins.entries settings."""
    hermes_cli = sys.modules.get("hermes_cli") or types.ModuleType("hermes_cli")
    config = types.ModuleType("hermes_cli.config")
    cfg = {"plugins": {"entries": {pid: {"settings": settings} for pid, settings in
                                   settings_by_plugin.items()}}}
    config.load_config_readonly = lambda: cfg
    hermes_cli.config = config
    sys.modules["hermes_cli"] = hermes_cli
    sys.modules["hermes_cli.config"] = config


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.pkg, self.registered = load_provider_package()
        self.profile = self.registered[-1]

    def test_profile_is_registered_with_public_fields_only(self):
        self.assertEqual(self.profile.name, "cadger")
        self.assertIn("cadger-lan", self.profile.aliases)
        self.assertEqual(self.profile.auth_type, "api_key")
        self.assertEqual(self.profile.env_vars, ("CADGER_TOKEN", "CADGER_BASE_URL"))
        self.assertIsInstance(self.profile.fallback_models, tuple)
        # The ONE model Hermes sees: the real model is chosen in the cadger plugin.
        self.assertEqual(self.profile.fallback_models, ("cadger",))
        self.assertTrue(self.profile.model_capabilities["cadger"]["supports_vision"])
        self.assertFalse(self.profile.supports_model_listing)
        self.assertFalse(self.profile.supports_health_check)
        base = sys.modules["providers.base"].ProviderProfile
        self.assertTrue(issubclass(self.pkg.CadgerProfile, base))

    def test_manifest(self):
        text = read_text("provider", "plugin.yaml")
        self.assertIn("name: cadger-provider", text)
        self.assertIn("kind: model-provider", text)
        self.assertIn("url:", text)
        self.assertNotIn("api_key:", text)     # the token lives in Hermes' standard auth, not here

    def test_runtime_base_url_prefers_the_plugin_setting_then_env_then_default(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            for name in ("CADGER_URL", "CADGER_API_URL", "CADGER_BASE_URL"):
                os.environ.pop(name, None)
            install_fake_hermes_config({"cadger-provider": {"url": "192.168.10.204:8081"}})
            self.assertEqual(
                self.profile.runtime_base_url(api_key="k", default="", env_url=""),
                "http://192.168.10.204:8081/v1")
            # a tool-plugin style url is accepted too, /v1 already present or not
            install_fake_hermes_config({"cadger": {"url": "http://pc:8081/v1"}})
            self.assertEqual(
                self.profile.runtime_base_url(api_key="k", default="", env_url=""),
                "http://pc:8081/v1")
            install_fake_hermes_config({})
            self.assertEqual(
                self.profile.runtime_base_url(api_key="k", default="", env_url="http://nas:1/v1"),
                "http://nas:1/v1")
            self.assertEqual(
                self.profile.runtime_base_url(api_key="k", default="", env_url=""),
                self.pkg.profile.DEFAULT_BASE_URL)
        sys.modules.pop("hermes_cli.config", None)
        sys.modules.pop("hermes_cli", None)

    def test_configured_base_url_reads_env_without_hermes(self):
        sys.modules.pop("hermes_cli.config", None)
        sys.modules.pop("hermes_cli", None)
        with mock.patch.dict(os.environ, {"CADGER_URL": "10.0.0.5:8081"}, clear=False):
            self.assertEqual(self.pkg.profile.configured_base_url(), "http://10.0.0.5:8081/v1")
        with mock.patch.dict(os.environ, {"CADGER_BASE_URL": "http://10.0.0.6:8081/v1"}, clear=False):
            self.assertEqual(self.pkg.profile.configured_base_url(), "http://10.0.0.6:8081/v1")

    def test_fetch_models_is_static_and_never_contacts_the_pc(self):
        server = FakeCadgerServer()
        try:
            self.assertIsNone(self.profile.fetch_models(api_key=TOKEN, base_url=server.url + "/v1"))
            self.assertEqual(server.requests, [])          # picker never touches (or wakes) the PC
        finally:
            server.close()
        self.assertIsNone(self.profile.fetch_models(api_key=TOKEN,
                                                    base_url="http://127.0.0.1:1/v1",
                                                    timeout=0.5))

    def test_wake_helpers(self):
        prof = self.pkg.profile
        self.assertEqual(prof._normalise_mac("18-c0-4d-29-79-d8"), "18c04d2979d8")
        self.assertEqual(prof._normalise_mac("nope"), "")
        self.assertEqual(prof._read_503(b'{"phase":"human","retryable":false}'), ("human", False))
        self.assertEqual(prof._read_503(b'{"phase":"starting","retryable":true}'), ("starting", True))
        self.assertEqual(prof._read_503(b'not json'), ("", False))

    def test_ensure_ready_fails_fast_when_a_human_uses_the_pc(self):
        prof = self.pkg.profile
        with mock.patch.object(prof, "_state", return_value=(200, {"phase": "human"})), \
                mock.patch.object(prof, "_send_wol") as wol:
            result = prof._ensure_ready("http://pc:8081", TOKEN, "18:c0:4d:29:79:d8", 60)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "in_use")
        self.assertFalse(wol.called)

    def test_ensure_ready_wakes_then_switches_to_the_profile_model(self):
        prof = self.pkg.profile
        serving_other = {"phase": "serving", "model": {"ref": "file:other.gguf"}}
        serving_wanted = {"phase": "serving", "model": {"ref": "file:wanted.gguf"}}
        seen = []

        def fake_api(root, token, method, path, body=None, timeout=10.0):
            seen.append((method, path, body))
            if path == "/api/v1/models/library":
                return 200, {"models": [{"ref": "file:wanted.gguf", "family": "file",
                                         "model": "wanted.gguf", "vision": {"present": True}}]}
            if method == "POST" and path == "/api/v1/model":
                return 200, {"ok": True}
            return 0, {}

        with mock.patch.object(prof, "_state", return_value=(0, {})), \
                mock.patch.object(prof, "_send_wol", return_value=True) as wol, \
                mock.patch.object(prof, "_read_events_until_serving", side_effect=[
                    ("serving", serving_other), ("serving", serving_wanted)]), \
                mock.patch.object(prof, "_api_call", side_effect=fake_api):
            result = prof._ensure_ready("http://pc:8081", TOKEN, "18:c0:4d:29:79:d8", 60,
                                        "file:wanted.gguf")
        self.assertTrue(result["ok"])
        self.assertTrue(wol.called)
        posts = [s for s in seen if s[0] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][1], "/api/v1/model")
        # tuning is preserved when the provider switches the model: here vision is on
        # (the wanted model has a picture reader) and no context/kv was forced
        self.assertEqual(posts[0][2], {"family": "file", "model": "wanted.gguf", "vision": "yes"})

    def test_wait_notice_is_measured_and_cleared(self):
        prof = self.pkg.profile
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(prof, "_profile_home", return_value=Path(tmp)):
                for value in (40, 50, 60):
                    prof._timing_record("wake", value)
                self.assertEqual(prof._timing_estimate("wake"), 50)
                self.assertEqual(prof._wait_label("wake", 50),
                                 "⏳ waiting on Cadger — waking the PC gaming (≈ 50 s)")
                self.assertTrue(prof._wait_label("wake").startswith("⏳ waiting on Cadger"))
                notices = []
                serving = {"phase": "serving", "model": {"ref": "file:x.gguf"}}
                with mock.patch.object(prof, "_state", return_value=(0, {})), \
                        mock.patch.object(prof, "_send_wol", return_value=True), \
                        mock.patch.object(prof, "_read_events_until_serving",
                                          return_value=("serving", serving)):
                    result = prof._ensure_ready("http://pc:8081", TOKEN, "18:c0:4d:29:79:d8", 60,
                                                notice=notices.append)
                self.assertTrue(result["ok"])
                self.assertEqual(notices[0],
                                 "⏳ waiting on Cadger — waking the PC gaming (≈ 50 s)")
                self.assertEqual(notices[-1], "")          # hint cleared when the wait ends
                # without the Hermes callback nothing fails
                with mock.patch.object(prof, "_state", return_value=(200, {"phase": "human"})):
                    self.assertFalse(prof._ensure_ready("http://pc:8081", TOKEN, "", 60)["ok"])

    def test_model_context_length_reads_the_pc_state(self):
        prof = self.pkg.profile
        prof._CONTEXT_CACHE.clear()
        with mock.patch.dict(os.environ, {"CADGER_URL": "http://192.168.10.204:8081"}, clear=False), \
                mock.patch.object(prof, "_state", return_value=(200, {"phase": "serving",
                                              "model": {"context": "262144"}})) as state:
            self.assertEqual(self.profile.get_model_context_length("cadger"), 262144)
            self.assertTrue(state.called)
        # sleeping PC: the last known value is reused, no wake
        with mock.patch.dict(os.environ, {"CADGER_URL": "http://192.168.10.204:8081"}, clear=False), \
                mock.patch.object(prof, "_state", return_value=(0, {})):
            self.assertEqual(self.profile.get_model_context_length("cadger"), 262144)

    def test_client_kwargs_disable_retries(self):
        self.assertEqual(self.profile.build_client_kwargs_extras(), {"max_retries": 0})

    def test_import_has_no_network_or_file_side_effects(self):
        # The package is already imported; importing again in a clean subprocess with a
        # socket guard must succeed without touching the network.
        import subprocess
        script = (
            "import sys, types, os, urllib.request\n"
            "def blocked(*a, **k):\n"
            "    raise RuntimeError('network used at import')\n"
            "urllib.request.urlopen = blocked\n"
            "class P:\n"
            "    def __init__(self, **kw): self.__dict__.update(kw)\n"
            "    def runtime_base_url(self, **kw): return None\n"
            "    def fetch_models(self, **kw): return None\n"
            "    def build_client_kwargs_extras(self): return {}\n"
            "mods = types.ModuleType('providers'); mods.register_provider = lambda p: None\n"
            "base = types.ModuleType('providers.base'); base.ProviderProfile = P\n"
            "mods.base = base; sys.modules['providers'] = mods; sys.modules['providers.base'] = base\n"
            "import importlib.util\n"
            "d = os.path.join(%r, 'provider')\n"
            "spec = importlib.util.spec_from_file_location('p', os.path.join(d, '__init__.py'),\n"
            "    submodule_search_locations=[d])\n"
            "m = importlib.util.module_from_spec(spec); sys.modules['p'] = m\n"
            "spec.loader.exec_module(m)\n"
            "print('ok')\n" % REPO_ROOT)
        env = dict(os.environ)
        for key in ("CADGER_URL", "CADGER_API_URL", "CADGER_BASE_URL", "CADGER_TOKEN", "HERMES_HOME"):
            env.pop(key, None)
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                                env=env, cwd=REPO_ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
