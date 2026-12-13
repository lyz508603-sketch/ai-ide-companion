"""brain_bridge 的翻译层测试：解析在 core，这里只保证「语义 → 桌宠表现」没错。

用的是夹具桥：把 _send 换成收集器，不连 Hub、不碰 PyQt。
"""

import json
import pathlib
import sys
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
ADAPTER = REPO_ROOT / "adapters" / "antigravity"
for p in (str(REPO_ROOT), str(ADAPTER)):
    if p not in sys.path:
        sys.path.insert(0, p)

import brain_bridge  # noqa: E402
from core import transcript as tx  # noqa: E402

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "antigravity_transcript.jsonl"


class StubBridge(brain_bridge.BrainLiveBridge):
    """只验证推送内容，不依赖 Hub 是否在跑。"""

    def __init__(self):
        self.sent = []
        self.port = 18765
        self.pet_id = "test"
        self.source = "antigravity"
        self._current_progress = None
        self._last_done_ts = 0.0
        self._last_sys_msg_text = ""
        self._last_sys_msg_ts = 0.0
        self._token_usage = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "total_tokens": 0,
        }

    def _send(self, fields):
        self.sent.append(fields)

    def replay(self, records):
        for rec in records:
            self._handle_record(rec)
        return self.sent


def load_fixture():
    return [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]


class BridgeMappingTest(unittest.TestCase):
    def test_canceled_turn_shows_error_and_never_idles_away(self):
        b = StubBridge()
        b.replay([{"type": "PLANNER_RESPONSE", "status": "CANCELED", "content": "Tool execution was canceled"}])
        bubble = b.sent[-1]
        self.assertEqual(bubble["status"], "error")
        self.assertEqual(bubble["sticker"], "error")
        self.assertEqual(bubble["title"], "反重力被打断了")
        self.assertEqual(b._last_done_ts, 0.0, "异常态不能被 8 秒回待机冲掉")

    def test_unknown_status_is_reported_with_its_name(self):
        b = StubBridge()
        b.replay([{"type": "PLANNER_RESPONSE", "status": "FAILED", "content": "boom"}])
        self.assertIn("FAILED", b.sent[-1]["title"])

    def test_system_alert_is_deduplicated_within_five_minutes(self):
        b = StubBridge()
        rec = {"type": "SYSTEM_MESSAGE", "content": "<SYSTEM_MESSAGE>content=All subagents stopped due to server restart</SYSTEM_MESSAGE>"}
        b.replay([rec, rec, rec])
        errors = [s for s in b.sent if s.get("status") == "error"]
        self.assertEqual(len(errors), 1, "同一句系统消息只应打扰一次")

    def test_different_system_alerts_are_all_kept(self):
        b = StubBridge()
        b.replay(
            [
                {"type": "SYSTEM_MESSAGE", "content": "<SYSTEM_MESSAGE>content=Task 1 was canceled</SYSTEM_MESSAGE>"},
                {"type": "SYSTEM_MESSAGE", "content": "<SYSTEM_MESSAGE>content=Task 2 was canceled</SYSTEM_MESSAGE>"},
            ]
        )
        self.assertEqual(len([s for s in b.sent if s.get("status") == "error"]), 2)

    def test_benign_system_message_is_silent(self):
        b = StubBridge()
        b.replay([{"type": "SYSTEM_MESSAGE", "content": "context compacted"}])
        self.assertEqual(b.sent, [])

    def test_question_waits_for_confirmation(self):
        b = StubBridge()
        b.replay(
            [
                {
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "tool_calls": [{"name": "ask_question", "args": {"questions": [{"question": "选 A 还是 B？"}]}}],
                }
            ]
        )
        self.assertEqual(b.sent[-1]["status"], "waiting_confirm")
        self.assertIn("选 A 还是 B", b.sent[-1]["message"])

    def test_final_answer_is_done_and_starts_idle_timer(self):
        b = StubBridge()
        b.replay([{"type": "PLANNER_RESPONSE", "status": "DONE", "content": "搞定了"}])
        self.assertEqual(b.sent[-1]["status"], "done")
        self.assertEqual(b.sent[-1]["title"], "反重力响应了你")
        self.assertGreater(b._last_done_ts, 0)

    def test_steps_bubble_carries_progress(self):
        steps = [{"title": "a", "status": "done"}, {"title": "b", "status": "in_progress"}]
        b = StubBridge()
        b.replay([{"type": "PLANNER_RESPONSE", "status": "DONE", "tool_calls": [{"name": "update_steps", "args": {"steps": steps}}]}])
        bubble = b.sent[0]
        self.assertIn("1/2", bubble["title"])
        self.assertEqual(bubble["task_progress"]["total"], 2)
        self.assertEqual(bubble["task_progress"]["done"], 1)

    def test_tokens_accumulate(self):
        b = StubBridge()
        b.replay([{"type": "PLANNER_RESPONSE", "status": "DONE", "input_tokens": 10, "output_tokens": 4, "cache_read_tokens": 6}])
        self.assertEqual(b._token_usage["total_tokens"], 14)
        self.assertAlmostEqual(b._token_usage["conv_hit_rate"], 37.5)

    def test_full_fixture_replay_produces_visible_failures(self):
        b = StubBridge()
        b.replay(load_fixture())
        statuses = [s.get("status") for s in b.sent]
        self.assertIn("error", statuses)
        self.assertIn("done", statuses)
        self.assertIn("waiting_confirm", statuses)
        self.assertEqual(len(b.sent), len([s for s in b.sent if s.get("type")]))


if __name__ == "__main__":
    unittest.main()
