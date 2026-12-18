"""Antigravity 生命周期 Hooks 与专属形象锁定的单元测试。"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK_SCRIPTS = REPO_ROOT / "adapters" / "antigravity-plugin" / "scripts"
ADAPTER_DIR = REPO_ROOT / "adapters" / "antigravity"
ENGINE_DIR = REPO_ROOT / "engine"

for p in (str(REPO_ROOT), str(HOOK_SCRIPTS), str(ADAPTER_DIR), str(ENGINE_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import agy_hook  # noqa: E402
import brain_bridge  # noqa: E402
import config as companion_config  # noqa: E402
from slot_loader import LOCKED_SKIN_ID, SlotLoader  # noqa: E402


class SkinLockTest(unittest.TestCase):
    def test_default_skin_is_custom_cat(self):
        self.assertEqual(companion_config.DEFAULT_SKIN, "zipzippipe-gemini")
        self.assertEqual(companion_config.LOCKED_SKIN, "zipzippipe-gemini")
        self.assertEqual(companion_config.DEFAULTS["skin"], "zipzippipe-gemini")

    def test_slot_loader_supports_free_switching_and_custom_image_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom_root = Path(tmp) / "skins"
            loader = SlotLoader(REPO_ROOT / "slots" / "pet", extra_roots=[custom_root], locked_skin=None)
            skins = loader.list_skins()
            self.assertIn("zipzippipe-gemini", skins)
            self.assertIn("default", skins)
            self.assertIn("live2d-mao", skins)

            mao = loader.load_skin("live2d-mao")
            self.assertEqual(mao.skin_id, "live2d-mao")
            self.assertTrue(mao.is_live2d)

            # 导入单张图片自动生成自定义皮肤并可被识别加载
            src_png = REPO_ROOT / "slots" / "pet" / "zipzippipe-gemini" / "idle.png"
            new_id = loader.import_image_skin(src_png, "我的测试宠物", target_root=custom_root)
            self.assertIn(new_id, loader.list_skins())
            custom_skin = loader.load_skin(new_id)
            self.assertEqual(custom_skin.skin_id, new_id)
            self.assertEqual(custom_skin.name, "我的测试宠物")
            self.assertIsNotNone(custom_skin.get_state("working").asset_path)

    def test_slot_loader_enforces_explicit_lock_when_configured(self):
        loader = SlotLoader(REPO_ROOT / "slots" / "pet", locked_skin=LOCKED_SKIN_ID)
        self.assertEqual(loader.list_skins(), [LOCKED_SKIN_ID])
        for requested in ("default", "live2d-mao", "nonexistent", LOCKED_SKIN_ID):
            skin = loader.load_skin(requested)
            self.assertEqual(skin.skin_id, LOCKED_SKIN_ID)
            self.assertFalse(skin.is_live2d)


class AgyHookMappingTest(unittest.TestCase):
    def test_session_start_registers_idle_and_spawns_if_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"AI_IDE_COMPANION_USER_DIR": tmp}, clear=False):
                with mock.patch.object(agy_hook, "post_event", return_value=False) as post_m, mock.patch.object(
                    agy_hook, "spawn_bridge_detached", return_value=True
                ) as spawn_m:
                    agy_hook.process_hook(
                        {
                            "hookEventName": "SessionStart",
                            "conversationId": "conv-123",
                            "transcriptPath": str(Path(tmp) / "transcript.jsonl"),
                        }
                    )
                    self.assertTrue(post_m.called)
                    self.assertEqual(post_m.call_args[0][0]["type"], "register")
                    self.assertEqual(post_m.call_args[0][0]["conv_id"], "conv-123")
                    self.assertTrue(spawn_m.called)

                saved = json.loads((Path(tmp) / "active_session.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["conversation_id"], "conv-123")

    def test_pre_invocation_distinguishes_first_turn_and_followup(self):
        ev0 = agy_hook.build_event_payload(
            {"hookEventName": "PreInvocation", "invocationNum": 0, "lastUserInput": "帮我改下桌宠"}
        )
        self.assertEqual(ev0["status"], "thinking")
        self.assertEqual(ev0["phase_label"], "思考中")
        self.assertIn("帮我改下桌宠", ev0["message"])

        ev2 = agy_hook.build_event_payload({"hookEventName": "PreInvocation", "invocationNum": 2})
        self.assertEqual(ev2["status"], "thinking")
        self.assertEqual(ev2["phase_label"], "分析中")

    def test_pre_tool_use_maps_common_tools_and_ask_question(self):
        ev_edit = agy_hook.build_event_payload(
            {"hookEventName": "PreToolUse", "toolCall": {"name": "edit_file", "args": {}}}
        )
        self.assertEqual(ev_edit["status"], "working")
        self.assertEqual(ev_edit["phase_label"], "改代码中")
        self.assertFalse(ev_edit["notify"])

        ev_q = agy_hook.build_event_payload(
            {
                "hookEventName": "PreToolUse",
                "toolCall": {"name": "ask_question", "args": {"questions": [{"question": "要绑定吗？"}]}},
            }
        )
        self.assertEqual(ev_q["type"], "bubble")
        self.assertEqual(ev_q["status"], "waiting_confirm")
        self.assertTrue(ev_q["notify"])
        self.assertIn("要绑定吗", ev_q["message"])

        self.assertIsNone(
            agy_hook.build_event_payload(
                {"hookEventName": "PreToolUse", "toolCall": {"name": "update_steps", "args": {}}}
            )
        )

        # 新增 MCP / 上下文 / 文档工具智能状态标签校验
        self.assertEqual(agy_hook.resolve_tool_label("call_mcp_tool"), "调扩展中")
        self.assertEqual(agy_hook.resolve_tool_label("ctx_search"), "查上下文")
        self.assertEqual(
            agy_hook.resolve_tool_label("mcp_gemini-api_gemini-api-docs_gemini_search_docs"),
            "查文档中",
        )

    def test_post_tool_use_only_emits_on_error(self):
        self.assertIsNone(agy_hook.build_event_payload({"hookEventName": "PostToolUse", "error": ""}))
        ev_err = agy_hook.build_event_payload({"hookEventName": "PostToolUse", "error": "exit status 1"})
        self.assertEqual(ev_err["status"], "error")
        self.assertIn("exit status 1", ev_err["message"])

    def test_stop_maps_done_cancel_and_error(self):
        ev_done = agy_hook.build_event_payload({"hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL"})
        self.assertEqual(ev_done["status"], "done")
        self.assertFalse(ev_done["notify"])

        ev_cancel = agy_hook.build_event_payload({"hookEventName": "Stop", "terminationReason": "USER_CANCELED"})
        self.assertEqual(ev_cancel["status"], "idle")
        self.assertEqual(ev_cancel["phase_label"], "已中断")

        ev_err = agy_hook.build_event_payload(
            {"hookEventName": "Stop", "terminationReason": "ERROR", "error": "timeout"}
        )
        self.assertEqual(ev_err["type"], "bubble")
        self.assertEqual(ev_err["status"], "error")
        self.assertTrue(ev_err["notify"])

    def test_brain_bridge_prefers_hook_active_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            tfile = Path(tmp) / "conv-a" / ".system_generated" / "logs" / "transcript.jsonl"
            tfile.parent.mkdir(parents=True, exist_ok=True)
            tfile.write_text('{"type": "USER_INPUT"}\n', encoding="utf-8")
            with mock.patch.dict(os.environ, {"AI_IDE_COMPANION_USER_DIR": tmp}, clear=False):
                agy_hook.persist_active_session({"conversationId": "conv-a", "transcriptPath": str(tfile)})
                res = brain_bridge.find_latest_transcript(Path(tmp))
                self.assertIsNotNone(res)
                self.assertEqual(res[0], Path(tmp) / "conv-a")
                self.assertEqual(res[1], tfile)

    def test_brain_bridge_computes_5h_usage_and_recovery_without_powertools(self):
        import datetime

        self.assertFalse(hasattr(brain_bridge, "read_powertools_quota_snapshot"))
        with tempfile.TemporaryDirectory() as tmp:
            tfile = Path(tmp) / "conv-usage" / ".system_generated" / "logs" / "transcript.jsonl"
            tfile.parent.mkdir(parents=True, exist_ok=True)
            one_hour_ago = (
                datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)
            ).isoformat()
            rec = {
                "type": "PLANNER_RESPONSE",
                "step_index": 1,
                "created_at": one_hour_ago,
                "input_tokens": 100_000,
                "output_tokens": 50_000,
                "cache_read_tokens": 300_000,
            }
            tfile.write_text(json.dumps(rec) + "\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"AI_IDE_COMPANION_USER_DIR": tmp}, clear=False):
                br = brain_bridge.BrainLiveBridge(port=18765, brain_dir=Path(tmp))
                pct, reset_in, _used_5m = br._scan_usage_windows()
                self.assertEqual(br._quota_source, "local_budget")
                self.assertEqual(br._token_usage["window_5h_tokens"], 150_000)
                self.assertAlmostEqual(br._token_usage["cache_hit_rate"], 75.0)
                self.assertAlmostEqual(pct, 90.0)
                self.assertIsNotNone(reset_in)
                self.assertIn("小时", reset_in)


if __name__ == "__main__":
    unittest.main()
