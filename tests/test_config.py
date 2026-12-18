"""配置层测试：优先级、路径解析、偏好读写与迁移。"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "engine"))

import config  # noqa: E402


class ConfigPriorityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.user_dir = Path(self.tmp.name)
        self.patcher = mock.patch.dict(
            os.environ, {"AI_IDE_COMPANION_USER_DIR": str(self.user_dir)}, clear=False
        )
        self.patcher.start()
        for key in ("AI_IDE_COMPANION_PORT", "AI_IDE_COMPANION_SKIN", "AI_IDE_COMPANION_HOST"):
            os.environ.pop(key, None)

    def tearDown(self):
        self.patcher.stop()
        self.tmp.cleanup()

    def test_defaults_are_used_when_nothing_is_configured(self):
        cfg = config.load_config()
        self.assertEqual(cfg["port"], config.DEFAULTS["port"])
        self.assertEqual(cfg["host"], "127.0.0.1")

    def test_user_config_json_overrides_defaults(self):
        config.config_file().write_text(json.dumps({"port": 19001, "skin": "mine"}), encoding="utf-8")
        cfg = config.load_config()
        self.assertEqual(cfg["port"], 19001)
        self.assertEqual(cfg["skin"], "mine")

    def test_environment_overrides_config_file(self):
        config.config_file().write_text(json.dumps({"port": 19001}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"AI_IDE_COMPANION_PORT": "19002"}, clear=False):
            self.assertEqual(config.load_config()["port"], 19002)

    def test_cli_overrides_everything(self):
        config.config_file().write_text(json.dumps({"port": 19001}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"AI_IDE_COMPANION_PORT": "19002"}, clear=False):
            self.assertEqual(config.load_config({"port": 19003})["port"], 19003)

    def test_bad_environment_value_is_ignored(self):
        with mock.patch.dict(os.environ, {"AI_IDE_COMPANION_PORT": "not-a-number"}, clear=False):
            self.assertEqual(config.load_config()["port"], config.DEFAULTS["port"])


class PathsTest(unittest.TestCase):
    def test_brain_dir_env_override(self):
        with mock.patch.dict(os.environ, {"AI_IDE_COMPANION_BRAIN_DIR": "/tmp/brain-x"}, clear=False):
            self.assertEqual(config.brain_dir(), Path("/tmp/brain-x"))

    def test_quota_snapshot_is_self_contained_in_user_dir(self):
        with mock.patch.dict(os.environ, {"AI_IDE_COMPANION_USER_DIR": "/tmp/aic-user"}, clear=False):
            os.environ.pop("AI_IDE_COMPANION_QUOTA_FILE", None)
            self.assertEqual(config.quota_snapshot_file(), Path("/tmp/aic-user/quota.json"))
        with mock.patch.dict(os.environ, {"AI_IDE_COMPANION_QUOTA_FILE": "/tmp/custom-q.json"}, clear=False):
            self.assertEqual(config.quota_snapshot_file(), Path("/tmp/custom-q.json"))

    def test_skins_dir_points_into_repo(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AI_IDE_COMPANION_SKINS_DIR", None)
            self.assertEqual(config.skins_dir(), config.REPO_ROOT / "slots" / "pet")


class PrefsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patcher = mock.patch.dict(
            os.environ, {"AI_IDE_COMPANION_USER_DIR": str(Path(self.tmp.name))}, clear=False
        )
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.tmp.cleanup()

    def test_save_then_load_roundtrip(self):
        config.save_prefs(quota_report_interval_min=15)
        self.assertEqual(config.load_prefs()["quota_report_interval_min"], 15)

    def test_save_is_merge_not_replace(self):
        config.save_prefs(quota_report_interval_min=15)
        config.save_prefs(budget_5h_tokens=123456)
        prefs = config.load_prefs()
        self.assertEqual(prefs["budget_5h_tokens"], 123456)
        self.assertEqual(prefs["quota_report_interval_min"], 15)

    def test_legacy_repo_prefs_are_read_once(self):
        legacy = Path(self.tmp.name) / "legacy.json"
        legacy.write_text(json.dumps({"default_skin": "old-skin"}), encoding="utf-8")
        with mock.patch.object(config, "legacy_prefs_file", return_value=legacy):
            self.assertEqual(config.load_prefs()["default_skin"], "old-skin")
        # 新路径写下来之后就不再回到旧文件
        config.save_prefs(default_skin="new-skin")
        self.assertEqual(config.load_prefs()["default_skin"], "new-skin")


class ResolveSkinTest(unittest.TestCase):
    def test_existing_skin_is_kept(self):
        self.assertEqual(config.resolve_skin("cat", ["default", "cat"]), "cat")

    def test_missing_skin_falls_back_to_default(self):
        self.assertEqual(config.resolve_skin("ghost", ["default", "cat"]), "default")

    def test_missing_skin_without_default_uses_first(self):
        self.assertEqual(config.resolve_skin("ghost", ["cat", "dog"]), "cat")

    def test_empty_registry_keeps_request(self):
        self.assertEqual(config.resolve_skin("ghost", []), "ghost")


if __name__ == "__main__":
    unittest.main()
