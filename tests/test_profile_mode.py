import copy
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

from tests.support import REPO_ROOT


def load_profile_mode():
    path = os.path.join(REPO_ROOT, "plugin", "profile_mode.py")
    spec = importlib.util.spec_from_file_location("cadger_profile_mode_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeConfig:
    """Stand-in for hermes_cli.config (raw read, atomic replace, merged read)."""

    def __init__(self, home, raw, merged):
        self.home = Path(home)
        self.raw = copy.deepcopy(raw)
        self.merged = copy.deepcopy(merged)
        self.replaced = 0

    def get_config_path(self):
        return self.home / "config.yaml"

    def read_user_config_raw(self, path=None):
        return copy.deepcopy(self.raw)

    def atomic_config_replace(self, path, cfg):
        self.raw = copy.deepcopy(cfg)
        self.replaced += 1

    def finish_interactive_config_save(self, path):
        pass

    def load_config_readonly(self):
        return copy.deepcopy(self.merged)


class ProfileModeTests(unittest.TestCase):
    def setUp(self):
        self.pm = load_profile_mode()
        self.tmp = tempfile.TemporaryDirectory()
        home = Path(self.tmp.name)
        (home / "plugins" / "cadger-provider").mkdir(parents=True)
        (home / "plugins" / "cadger-provider" / "plugin.yaml").write_text("name: cadger-provider\n",
                                                                           encoding="utf-8")
        self.original_model = {"default": "deepseek/deepseek-v4.1-flash-1214", "provider": "openrouter",
                               "base_url": "https://openrouter.ai/api/v1", "api_mode": "chat_completions"}
        raw = {"model": copy.deepcopy(self.original_model), "_config_version": 3}
        merged = {
            "model": copy.deepcopy(self.original_model),
            "plugins": {"entries": {"cadger": {"settings": {"wake_timeout": 300}}}},
            "auxiliary": {"title_generation": {"timeout": 30}, "compression": {"timeout": 600},
                          "vision": {"timeout": 120}, "review": {"provider": "auto"}},
        }
        self.cfg = FakeConfig(home, raw, merged)
        self.pm._cfg = self.cfg

    def tearDown(self):
        self.tmp.cleanup()
        self.pm._cfg = None

    def test_apply_uses_cadger_for_the_profile_and_restore_puts_it_back(self):
        self.assertTrue(self.pm.apply_mode())
        model = self.cfg.raw["model"]
        self.assertEqual(model["provider"], "cadger")
        self.assertEqual(model["default"], "cadger")
        self.assertNotIn("base_url", model)
        self.assertNotIn("api_mode", model)
        auxiliary = self.cfg.raw["auxiliary"]
        # wake_timeout 300 -> floor 360s; already-longer compression stays at 600; no timeout: untouched
        self.assertEqual(auxiliary["title_generation"]["timeout"], 360)
        self.assertEqual(auxiliary["vision"]["timeout"], 360)
        # already-longer compression (600s) and tasks without a timeout are left alone
        self.assertNotIn("compression", auxiliary)
        self.assertNotIn("review", auxiliary)
        # the auxiliary providers stay "auto": Hermes routes them to the main provider (Cadger)
        snapshot = json.loads((self.pm._snapshot_path()).read_text(encoding="utf-8"))
        self.assertEqual(snapshot["model"], self.original_model)
        # idempotent
        before = self.cfg.replaced
        self.assertFalse(self.pm.apply_mode())
        self.assertEqual(self.cfg.replaced, before)

        self.assertTrue(self.pm.restore_mode())
        self.assertEqual(self.cfg.raw["model"], self.original_model)
        self.assertNotIn("auxiliary", self.cfg.raw)
        self.assertFalse(self.pm._snapshot_path().exists())

    def test_provider_removed_restores_the_previous_config(self):
        self.assertTrue(self.pm.apply_mode())
        (self.pm._profile_home() / "plugins" / "cadger-provider" / "plugin.yaml").unlink()
        self.assertFalse(self.pm.apply_mode())
        self.assertEqual(self.cfg.raw["model"], self.original_model)

    def test_auxiliary_timeout_floor_follows_wake_timeout(self):
        self.cfg.merged["plugins"]["entries"]["cadger"]["settings"]["wake_timeout"] = 600
        self.assertEqual(self.pm._min_aux_timeout(), 660)
        self.cfg.merged["plugins"]["entries"]["cadger"]["settings"]["wake_timeout"] = 30
        self.assertEqual(self.pm._min_aux_timeout(), 120)

    def test_without_provider_plugin_nothing_changes(self):
        (self.pm._profile_home() / "plugins" / "cadger-provider" / "plugin.yaml").unlink()
        self.assertFalse(self.pm.apply_mode())
        self.assertEqual(self.cfg.raw["model"], self.original_model)
        self.assertFalse(self.pm._snapshot_path().exists())


if __name__ == "__main__":
    unittest.main()
