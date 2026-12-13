"""core.transcript 的回归测试：解析层是唯一一份，所以这里必须是那唯一一份的守门人。

跑法（仓库根目录）：
    python -m unittest discover -s tests -v
"""

import json
import pathlib
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import transcript as tx  # noqa: E402

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "antigravity_transcript.jsonl"


def load_fixture():
    return [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]


def planner(**kwargs):
    obj = {
        "type": "PLANNER_RESPONSE",
        "status": "DONE",
        "step_index": 1,
        "created_at": "2026-12-13T00:00:00Z",
        "content": "",
        "thinking": "",
        "tool_calls": [],
    }
    obj.update(kwargs)
    return obj


class StatusAndSystemMessageTest(unittest.TestCase):
    def test_status_is_uppercased_and_blank_is_blank(self):
        self.assertEqual(tx.record_status({"status": " done "}), "DONE")
        self.assertEqual(tx.record_status({"status": ""}), "")
        self.assertEqual(tx.record_status({}), "")

    def test_success_and_cancel_whitelists_are_disjoint(self):
        self.assertFalse(tx.RESULT_OK & tx.RESULT_CANCELED)
        self.assertIn("CANCELED", tx.RESULT_CANCELED)

    def test_system_message_text_unwraps_nested_envelope(self):
        obj = {"content": "[Message] sender=system\n<SYSTEM_MESSAGE>content=All your subagents were stopped due to server restart</SYSTEM_MESSAGE>"}
        text = tx.system_message_text(obj)
        self.assertIn("server restart", text)
        self.assertNotIn("SYSTEM_MESSAGE", text)

    def test_system_message_text_truncates(self):
        obj = {"content": "x" * 400}
        self.assertLessEqual(len(tx.system_message_text(obj)), 105)


class ParseRecordTest(unittest.TestCase):
    def kinds(self, obj):
        return [ev.kind for ev in tx.parse_record(obj)]

    def test_user_input_starts_turn(self):
        events = tx.parse_record({"type": "USER_INPUT", "content": "hi"})
        self.assertEqual([e.kind for e in events], [tx.TURN_START])
        self.assertEqual(events[0].get("source"), "user")

    def test_generic_is_continuation(self):
        events = tx.parse_record({"type": "GENERIC"})
        self.assertEqual(events[0].get("source"), "continuation")

    def test_unknown_type_is_ignored(self):
        self.assertEqual(tx.parse_record({"type": "WEIRD_THING"}), [])

    def test_canceled_turn_becomes_abnormal(self):
        events = tx.parse_record(planner(status="CANCELED", content="Tool execution was canceled"))
        self.assertEqual([e.kind for e in events if e.kind != tx.TOKENS], [tx.TURN_ABNORMAL])
        abnormal = [e for e in events if e.kind == tx.TURN_ABNORMAL][0]
        self.assertTrue(abnormal.get("canceled"))
        self.assertIn("canceled", abnormal.get("message"))

    def test_unknown_status_is_abnormal_but_not_canceled(self):
        events = tx.parse_record(planner(status="FAILED"))
        abnormal = [e for e in events if e.kind == tx.TURN_ABNORMAL][0]
        self.assertFalse(abnormal.get("canceled"))

    def test_blank_status_is_treated_as_normal(self):
        events = tx.parse_record(planner(status="", content="ok"))
        self.assertNotIn(tx.TURN_ABNORMAL, [e.kind for e in events])
        self.assertIn(tx.TURN_DONE, [e.kind for e in events])

    def test_update_steps_emits_step_with_failures_counted(self):
        steps = [
            {"title": "读代码", "status": "done"},
            {"title": "改桥", "status": "in_progress"},
            {"title": "跑测试", "status": "failed"},
        ]
        obj = planner(tool_calls=[{"name": "update_steps", "args": {"steps": steps}}])
        step = [e for e in tx.parse_record(obj) if e.kind == tx.STEP][0]
        progress = step.get("progress")
        self.assertEqual(progress["total"], 3)
        self.assertEqual(progress["done"], 1)
        self.assertEqual(progress["failed"], 1)
        self.assertEqual(progress["current"], "改桥")
        self.assertIn("✕ 跑测试", step.get("checklist"))

    def test_question_beats_content(self):
        obj = planner(
            content="随便说点",
            tool_calls=[{"name": "ask_question", "args": {"questions": [{"question": "选哪个方案？"}]}}],
        )
        kinds = self.kinds(obj)
        self.assertIn(tx.WAITING_INPUT, kinds)
        self.assertNotIn(tx.TURN_DONE, kinds)

    def test_feedback_flag_waits_for_input(self):
        obj = planner(
            content="计划写好了",
            tool_calls=[
                {
                    "name": "write_file",
                    "args": {"ArtifactMetadata": {"RequestFeedback": True}},
                }
            ],
        )
        waiting = [e for e in tx.parse_record(obj) if e.kind == tx.WAITING_INPUT][0]
        self.assertEqual(waiting.get("kind"), "feedback")

    def test_plain_content_is_turn_done(self):
        events = tx.parse_record(planner(content="## 结论\n已经修好了"))
        done = [e for e in events if e.kind == tx.TURN_DONE][0]
        self.assertTrue(done.get("final"))
        self.assertNotIn("##", done.get("summary"))

    def test_tool_only_record_falls_back_to_phase_step(self):
        obj = planner(tool_calls=[{"name": "run_command", "args": {}}])
        steps = [e for e in tx.parse_record(obj) if e.kind == tx.STEP]
        self.assertTrue(steps)
        self.assertEqual(steps[-1].get("phase"), "执行中")

    def test_tokens_are_reported_once(self):
        obj = planner(input_tokens=100, output_tokens=20, cache_read_tokens=50)
        tokens = [e for e in tx.parse_record(obj) if e.kind == tx.TOKENS]
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0].get("cache_read_tokens"), 50)

    def test_jsonsish_values_are_unwrapped(self):
        self.assertEqual(tx.decode_jsonish('"[1,2]"'), [1, 2])
        self.assertEqual(tx.decode_jsonish('{"a":1}'), {"a": 1})
        self.assertEqual(tx.decode_jsonish("plain"), "plain")

    def test_double_encoded_args_still_produce_progress_and_questions(self):
        """真实 transcript 里 args.steps 是 JSON 字符串里再套 JSON，必须能剥到 list。"""
        steps_json = json.dumps([{"title": "读代码", "status": "done"}, {"title": "改桥", "status": "in_progress"}], ensure_ascii=False)
        obj = planner(tool_calls=[{"name": "update_steps", "args": {"steps": steps_json}}])
        step = [e for e in tx.parse_record(obj) if e.kind == tx.STEP][0]
        self.assertEqual(step.get("progress")["total"], 2)

        questions_json = json.dumps([{"question": "选 A 还是 B？"}], ensure_ascii=False)
        obj = planner(tool_calls=[{"name": "ask_question", "args": {"questions": questions_json}}])
        waiting = [e for e in tx.parse_record(obj) if e.kind == tx.WAITING_INPUT][0]
        self.assertIn("选 A 还是 B", waiting.get("message"))

    def test_system_alert_marks_interruption(self):
        obj = {"type": "SYSTEM_MESSAGE", "content": "<SYSTEM_MESSAGE>content=Task was canceled</SYSTEM_MESSAGE>"}
        alert = tx.parse_record(obj)[0]
        self.assertEqual(alert.kind, tx.SYSTEM_ALERT)
        self.assertTrue(alert.get("interrupted"))

    def test_benign_system_message_is_not_an_alert(self):
        obj = {"type": "SYSTEM_MESSAGE", "content": "context compacted"}
        self.assertEqual(tx.parse_record(obj), [])


class FixtureReplayTest(unittest.TestCase):
    """用真实会话裁出来的 9 条记录回放：失败必须可见，正常必须不误报。"""

    def test_fixture_is_small_and_representative(self):
        records = load_fixture()
        self.assertGreaterEqual(len(records), 6)
        kinds = {k for r in records for k in [e.kind for e in tx.parse_record(r)]}
        for expected in (tx.TURN_START, tx.STEP, tx.WAITING_INPUT, tx.TURN_DONE, tx.TURN_ABNORMAL, tx.SYSTEM_ALERT):
            self.assertIn(expected, kinds, f"fixture 缺少 {expected}")

    def test_replay_finds_both_canceled_turn_and_interrupted_tasks(self):
        events = [ev for r in load_fixture() for ev in tx.parse_record(r)]
        abnormal = [e for e in events if e.kind == tx.TURN_ABNORMAL]
        alerts = [e for e in events if e.kind == tx.SYSTEM_ALERT]
        self.assertTrue(any(e.get("canceled") for e in abnormal))
        self.assertTrue(any(e.get("interrupted") for e in alerts))


class InitialStateTest(unittest.TestCase):
    def test_canceled_session_opens_in_error(self):
        self.assertEqual(tx.initial_state({"status": "CANCELED"}), ("error", "已中断"))

    def test_unknown_status_does_not_lie_idle(self):
        self.assertEqual(tx.initial_state({"status": "FAILED"}), ("error", "出错了"))

    def test_done_and_missing_status_open_idle(self):
        self.assertEqual(tx.initial_state({"status": "DONE"}), ("idle", "待机中"))
        self.assertEqual(tx.initial_state({"type": "SYSTEM_MESSAGE"}), ("idle", "待机中"))
        self.assertEqual(tx.initial_state(None), ("idle", "待机中"))


class TranscriptReaderTest(unittest.TestCase):
    def make_brain(self, tmp, records, sub="conv-a"):
        conv_dir = pathlib.Path(tmp) / sub
        logs = conv_dir / ".system_generated" / "logs"
        logs.mkdir(parents=True)
        tfile = logs / "transcript.jsonl"
        tfile.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
        return conv_dir, tfile

    def test_find_active_skips_subagent_conversations(self):
        with tempfile.TemporaryDirectory() as tmp:
            sub_dir = pathlib.Path(tmp) / "sub-1"
            logs = sub_dir / ".system_generated" / "logs"
            logs.mkdir(parents=True)
            (logs / "transcript.jsonl").write_text(
                json.dumps({"type": "PLANNER_RESPONSE", "step_index": 0}) + "\n", encoding="utf-8"
            )
            self.make_brain(tmp, [{"type": "USER_INPUT", "content": "hello", "step_index": 0}], sub="main-1")
            conv = tx.TranscriptReader(pathlib.Path(tmp)).find_active()
            self.assertEqual(conv.conv_dir.name, "main-1")

    def test_read_new_is_incremental(self):
        with tempfile.TemporaryDirectory() as tmp:
            conv_dir, tfile = self.make_brain(tmp, [{"type": "USER_INPUT", "step_index": 0}])
            reader = tx.TranscriptReader(pathlib.Path(tmp))
            conv = tx.Conversation(conv_dir=conv_dir, transcript=tfile)
            records, cursor, sig = reader.read_new(conv, -1, (0.0, 0))
            self.assertEqual(len(records), 1)
            self.assertEqual(cursor, 0)
            again, cursor2, sig2 = reader.read_new(conv, cursor, sig)
            self.assertEqual(again, [])
            with tfile.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"type": "GENERIC", "step_index": 1}) + "\n")
            third, cursor3, _ = reader.read_new(conv, cursor2, sig2)
            self.assertEqual([r["step_index"] for r in third], [1])
            self.assertEqual(cursor3, 1)

    def test_bootstrap_restores_tokens_progress_and_last_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            records = [
                planner(input_tokens=10, output_tokens=2, cache_read_tokens=8),
                planner(
                    step_index=2,
                    input_tokens=5,
                    output_tokens=1,
                    cache_read_tokens=5,
                    tool_calls=[{"name": "update_steps", "args": {"steps": [{"title": "a", "status": "done"}]}}],
                ),
                planner(step_index=3, status="CANCELED"),
            ]
            conv_dir, tfile = self.make_brain(tmp, records)
            b = tx.TranscriptReader(pathlib.Path(tmp)).bootstrap(tx.Conversation(conv_dir, tfile))
            self.assertEqual(b.last_step_index, 3)
            self.assertEqual(b.last_status, "CANCELED")
            self.assertEqual(b.input_tokens, 15)
            self.assertEqual(b.progress["total"], 1)
            self.assertAlmostEqual(b.hit_rate, 46.4, places=1)


if __name__ == "__main__":
    unittest.main()

