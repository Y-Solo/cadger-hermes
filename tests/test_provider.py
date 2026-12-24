import os
import sys
import types
import unittest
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
        # Empty: Hermes merges fallback_models with the live list; the placeholder
        # comes from fetch_models() only when nothing live is available.
        self.assertEqual(self.profile.fallback_models, ())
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

    def test_fetch_models_filters_non_models_and_never_raises(self):
        server = FakeCadgerServer()
        try:
            models = self.profile.fetch_models(api_key=TOKEN, base_url=server.url + "/v1")
            self.assertEqual(models, ["file:Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
                                      "qwen4-00001-of-00002.gguf",
                                      "qwen36/UD-Q3_K_M"])
            self.assertNotIn("cadger", models)     # no placeholder beside a live model
            self.assertEqual(server.requests[-1]["auth"], "Bearer " + TOKEN)
            # a 503 (human, retired, loading) is not an error: only the placeholder
            server.state.phase = "human"
            self.assertEqual(self.profile.fetch_models(api_key=TOKEN,
                                                       base_url=server.url + "/v1"), ["cadger"])
            # wrong token -> 401 -> placeholder
            server.state.phase = "serving"
            self.assertEqual(self.profile.fetch_models(api_key="wrong",
                                                       base_url=server.url + "/v1"), ["cadger"])
        finally:
            server.close()
        # unreachable -> placeholder
        self.assertEqual(self.profile.fetch_models(api_key=TOKEN,
                                                   base_url="http://127.0.0.1:1/v1",
                                                   timeout=0.5), ["cadger"])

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
