"""transcript.jsonl 的唯一解析层（Single Source of Truth）。

以前这套逻辑在 adapters/antigravity/brain_bridge.py（Python）和
adapters/antigravity/plan_watcher.js（JS，已删除）里各写了一遍，改一处就得改两处。
现在只有这一份：

    records  ──parse_record()──▶  归一化事件流  ──▶  各消费方

消费方：
  - adapters/antigravity/brain_bridge.py  把事件翻译成 Hub 协议（唯一在线消费者）
  - tests/                                用真实 transcript 当 fixture 做回放断言
  - 新适配器（Qoder / Codex ...）         只需替换 TranscriptReader.find_active 的目录规则

事件种类（与渲染无关，纯语义）：
  turn.start      一轮开始（用户发指令 / AI 继续自转）
  step            中间进展（工具调用阶段、update_focus、进度清单）
  waiting_input   在等人（ask_question / 计划待确认）
  turn.done       一轮结束（有面向用户的回复文本）
  turn.abnormal   回合状态非正常（实测只有 CANCELED，但按白名单外的都算异常）
  system.alert    系统消息里真正影响用户的那类（任务被取消 / 撞上服务器重启 / 报错）
  tokens          token 与缓存命中增量

「失败可见性」是这一层的职责：status 白名单、系统消息关键词、进度清单里的
failed 步数、被中断的回合，都必须在这里被识别出来，而不是靠上层各自猜。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

# ---------------------------------------------------------------- 常量

# PLANNER_RESPONSE.status 实测只有 DONE / CANCELED 两种。空值视为未知，按正常处理。
RESULT_OK = frozenset({"DONE", "OK", "SUCCESS", "COMPLETED"})
RESULT_CANCELED = frozenset({"CANCELED", "CANCELLED", "ABORTED", "INTERRUPTED", "STOPPED"})

# 明确的「被打断」措辞：命中就报「已中断」，否则按「出错了」报
INTERRUPT_RE = re.compile(r"(cancel|abort|interrupt|terminat|stopped|crash|restart)", re.IGNORECASE)
# 系统消息里值得抬上桌面的那类
SYSTEM_BAD_RE = re.compile(
    r"(cancel|abort|interrupt|terminat|stopped|error|fail|timeout|timed out|crash|restart)",
    re.IGNORECASE,
)

TURN_START = "turn.start"
STEP = "step"
WAITING_INPUT = "waiting_input"
TURN_DONE = "turn.done"
TURN_ABNORMAL = "turn.abnormal"
SYSTEM_ALERT = "system.alert"
TOKENS = "tokens"

_STEP_ICONS = {"done": "✓", "in_progress": "▶", "pending": "○", "failed": "✕", "skipped": "–"}


# ---------------------------------------------------------------- 事件模型


@dataclass(frozen=True)
class Event:
    """一条语义事件。data 的内容由 kind 决定，且只用原始事实，不含文案。"""

    kind: str
    data: Dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)


# ---------------------------------------------------------------- 纯函数


def clean_summary(text: str, max_len: int = 115) -> str:
    """把 Markdown 回复压成适合单行气泡的自然短句。"""
    if not text:
        return ""
    cleaned = re.sub(r"```[\s\S]*?```", " [代码片段] ", text)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"[#*_>`]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def record_status(obj: Dict[str, Any]) -> str:
    """取记录状态位（统一大写）；空值返回空串，调用方按正常处理。"""
    return str(obj.get("status") or "").strip().upper()


def system_message_text(obj: Dict[str, Any]) -> str:
    """剥出 SYSTEM_MESSAGE 里 <SYSTEM_MESSAGE> 内层 content= 的正文。"""
    content = str(obj.get("content") or "").strip()
    if not content:
        return ""
    if "<SYSTEM_MESSAGE>" in content:
        content = content.split("<SYSTEM_MESSAGE>", 1)[-1].split("</SYSTEM_MESSAGE>")[0]
    if "content=" in content:
        content = content.split("content=", 1)[-1]
    return clean_summary(content.strip(), 105)


def extract_tokens(obj: Dict[str, Any]) -> Dict[str, int]:
    """token 增量；全为 0 时返回空 dict（表示这条记录不携带用量）。"""
    inp = int(obj.get("input_tokens") or 0)
    out = int(obj.get("output_tokens") or 0)
    cache = int(obj.get("cache_read_tokens") or 0)
    if not (inp or out or cache):
        return {}
    return {"input_tokens": inp, "output_tokens": out, "cache_read_tokens": cache}


def progress_from_steps(steps: List[Dict[str, Any]]) -> Dict[str, Any]:
    """把 update_steps 的原始 steps 归一成进度对象（含失败步数）。"""
    total = len(steps)
    done = sum(1 for s in steps if str(s.get("status")) == "done")
    failed = sum(1 for s in steps if str(s.get("status")) == "failed")
    in_prog = [str(s.get("title", "")) for s in steps if str(s.get("status")) == "in_progress"]
    if in_prog:
        current = in_prog[0]
    elif total and done == total:
        current = "全部完成"
    else:
        current = ""
    return {"done": done, "total": total, "failed": failed, "current": current, "steps": steps}


def checklist_text(progress: Dict[str, Any], limit: int = 8) -> str:
    """进度清单的单行文本（✕ 表示失败的步骤）。"""
    lines: List[str] = []
    for s in list(progress.get("steps") or [])[:limit]:
        title = s.get("title")
        if not title:
            continue
        icon = _STEP_ICONS.get(str(s.get("status") or "pending"), "○")
        lines.append(f"{icon} {title}")
    return "\n".join(lines)


def phase_label(has_tool_calls: bool, has_thinking: bool, has_content: bool) -> str:
    if has_tool_calls:
        return "执行中"
    if has_content:
        return "已响应"
    if has_thinking:
        return "思考中"
    return "思考中"


def decode_jsonish(value: Any, depth: int = 3) -> Any:
    """Antigravity 会把工具参数里的 list/dict 再编码成 JSON 字符串（双重编码）。

    例如 args.steps 实际是 '[{"status":"pending","title":"..."}]' 这样的字符串。
    不还原这一层，进度清单和提问就永远解析不出来，所以这里统一剥壳。
    """
    guard = 0
    while isinstance(value, str) and guard < depth:
        head = value.strip()[:1]
        if head not in ("[", "{", '"'):
            break
        try:
            value = json.loads(value)
        except Exception:
            break
        guard += 1
    return value


def initial_state(last_obj: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    """切到某个会话时，桌宠开场该是什么状态（(status, phase_label)）。

    末尾一条记录是取消/异常，就不能假装「待机中」——否则一次崩溃会被静默跳过。
    """
    status = record_status(last_obj) if last_obj else ""
    if status in RESULT_CANCELED:
        return "error", "已中断"
    if status and status not in RESULT_OK:
        return "error", "出错了"
    return "idle", "待机中"


@dataclass(frozen=True)
class ToolFacts:

    """一条 PLANNER_RESPONSE 里工具调用透露出来的全部信号。"""

    steps: List[Dict[str, Any]] = field(default_factory=list)
    focus: str = ""
    question: str = ""
    needs_feedback: bool = False
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def has_tool_calls(self) -> bool:
        return bool(self.tool_calls)


def parse_tool_calls(tool_calls: Optional[Iterable[Dict[str, Any]]]) -> ToolFacts:
    """解析工具调用：update_steps / update_focus / ask_question / RequestFeedback。"""
    calls = list(tool_calls or [])
    steps: List[Dict[str, Any]] = []
    focus = ""
    question = ""
    needs_feedback = False

    for tc in calls:
        if not isinstance(tc, dict):
            continue
        name = tc.get("name") or ""
        args = decode_jsonish(tc.get("args") or tc.get("arguments") or {})
        if not isinstance(args, dict):
            continue

        if name == "update_steps":
            steps_val = decode_jsonish(args.get("steps"))
            if isinstance(steps_val, list):
                steps = [s for s in steps_val if isinstance(s, dict)]
        elif name == "update_focus":
            focus_val = decode_jsonish(args.get("focus"))
            if isinstance(focus_val, str) and focus_val.strip():
                focus = focus_val.strip()
        elif name == "ask_question":
            questions = decode_jsonish(args.get("questions"))
            if isinstance(questions, list) and questions:
                first = decode_jsonish(questions[0])
                if isinstance(first, dict):
                    question = str(first.get("question") or first.get("text") or "反重力向你提了个问题，点我回去选择~")
                elif isinstance(first, str) and first.strip():
                    question = first
        elif name in ("write_file", "edit_file"):
            meta = decode_jsonish(args.get("ArtifactMetadata")) or {}
            if isinstance(meta, dict) and meta.get("RequestFeedback"):
                needs_feedback = True

    return ToolFacts(steps=steps, focus=focus, question=question, needs_feedback=needs_feedback, tool_calls=calls)


def parse_record(obj: Dict[str, Any]) -> List[Event]:
    """把一条 transcript 记录解析成 0..n 个语义事件（顺序即优先级）。

    优先级沿用改造前的桌宠行为：进度清单 > 提问 > 计划确认 > 回复文本 > 阶段文字，
    因此同一个记录里同时出现多个信号时，最后一条事件就是桌宠最终显示的内容。
    """
    rec_type = obj.get("type")

    if rec_type == "USER_INPUT":
        return [Event(TURN_START, {"source": "user"})]
    if rec_type == "GENERIC":
        return [Event(TURN_START, {"source": "continuation"})]
    if rec_type == "SYSTEM_MESSAGE":
        text = system_message_text(obj)
        # 只有真正影响用户的系统消息才算 alert；其余（上下文压缩之类的播报）不进事件流
        if not text or not SYSTEM_BAD_RE.search(text):
            return []
        return [Event(SYSTEM_ALERT, {"text": text, "interrupted": bool(INTERRUPT_RE.search(text)), "key": text})]
    if rec_type != "PLANNER_RESPONSE":
        return []

    events: List[Event] = []
    tokens = extract_tokens(obj)
    if tokens:
        events.append(Event(TOKENS, tokens))

    status = record_status(obj)
    if status and status not in RESULT_OK:
        events.append(
            Event(
                TURN_ABNORMAL,
                {
                    "status": status,
                    "canceled": status in RESULT_CANCELED,
                    "message": clean_summary(str(obj.get("content") or ""), 105),
                },
            )
        )
        return events

    facts = parse_tool_calls(obj.get("tool_calls"))
    content = str(obj.get("content") or "").strip()
    phase = phase_label(facts.has_tool_calls, bool(obj.get("thinking")), bool(content))

    if facts.steps:
        events.append(
            Event(
                STEP,
                {
                    "phase": "已完成" if (facts.steps and progress_from_steps(facts.steps)["done"] == len(facts.steps)) else "干活中",
                    "progress": progress_from_steps(facts.steps),
                    "checklist": checklist_text(progress_from_steps(facts.steps)),
                    "focus": facts.focus,
                },
            )
        )

    if facts.question:
        events.append(Event(WAITING_INPUT, {"kind": "question", "message": facts.question}))
    elif facts.needs_feedback:
        events.append(Event(WAITING_INPUT, {"kind": "feedback", "message": ""}))
    elif content:
        events.append(Event(TURN_DONE, {"summary": clean_summary(content, 115), "final": not facts.tool_calls, "phase": phase}))
    else:
        # 只有工具调用 / 只有 update_focus / 什么都没有：只更新阶段，不打扰
        events.append(Event(STEP, {"phase": phase, "focus": facts.focus, "progress": None}))
    return events


# ---------------------------------------------------------------- 会话与增量读取


@dataclass(frozen=True)
class Conversation:
    """一个 Antigravity 会话：目录 + 它的 transcript + （可能存在的）计划文件。"""

    conv_dir: Path
    transcript: Path

    @property
    def plan_file(self) -> Path:
        return self.conv_dir / "implementation_plan.md"


@dataclass
class Bootstrap:
    """挂载/切换会话时，从历史记录里还原出来的现场。"""

    last_step_index: int = -1
    last_obj: Optional[Dict[str, Any]] = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    progress: Optional[Dict[str, Any]] = None

    @property
    def last_status(self) -> str:
        return record_status(self.last_obj) if self.last_obj else ""

    @property
    def hit_rate(self) -> float:
        denom = self.cache_read_tokens + self.input_tokens
        if denom <= 0:
            return 0.0
        return round((self.cache_read_tokens / denom) * 100.0, 1)


def _iter_json_lines(lines: Iterable[str]) -> Iterable[Dict[str, Any]]:
    for line in lines:
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            yield obj


class TranscriptReader:
    """无状态的读取器：桥自己保存 (mtime,size) 与 step_index 游标。"""

    def __init__(self, brain_dir: Path, probe_dirs: int = 12, head_chars: int = 6000):
        self.brain_dir = Path(brain_dir)
        self.probe_dirs = probe_dirs
        self.head_chars = head_chars

    # 找一个「用户真的在里面说过话」的最新会话，避免跟到子代理的会话
    def find_active(self, allow_fallback: bool = False) -> Optional[Conversation]:
        try:
            dirs = [p for p in self.brain_dir.iterdir() if p.is_dir()]
        except OSError:
            return None
        candidates: List[Tuple[float, Path]] = []
        for d in dirs:
            t = d / ".system_generated" / "logs" / "transcript.jsonl"
            if not t.is_file():
                continue
            try:
                candidates.append((t.stat().st_mtime, d))
            except OSError:
                continue
        candidates.sort(key=lambda kv: kv[0], reverse=True)
        for _, d in candidates[: self.probe_dirs]:
            t = d / ".system_generated" / "logs" / "transcript.jsonl"
            try:
                head = t.read_text(encoding="utf-8", errors="ignore")[: self.head_chars]
            except OSError:
                continue
            if "USER_EXPLICIT" in head or "USER_INPUT" in head:
                return Conversation(conv_dir=d, transcript=t)
        if allow_fallback and candidates:
            return Conversation(conv_dir=candidates[0][1], transcript=candidates[0][1] / ".system_generated" / "logs" / "transcript.jsonl")
        return None

    @staticmethod
    def tail_records(conv: Conversation, max_lines: int = 60) -> List[Dict[str, Any]]:
        try:
            lines = conv.transcript.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            return []
        return list(_iter_json_lines(lines[-max_lines:]))

    @staticmethod
    def signature(conv: Conversation) -> Tuple[float, int]:
        try:
            st = conv.transcript.stat()
        except OSError:
            return (0.0, 0)
        return (st.st_mtime, st.st_size)

    def read_new(self, conv: Conversation, last_step_index: int, last_sig: Tuple[float, int]) -> Tuple[List[Dict[str, Any]], int, Tuple[float, int]]:
        """增量：文件没变直接返回空；变了就取尾部 60 行 + step_index 单调过滤。"""
        sig = self.signature(conv)
        if sig == last_sig:
            return [], last_step_index, sig
        records: List[Dict[str, Any]] = []
        for obj in self.tail_records(conv):
            try:
                idx = int(obj.get("step_index", -1))
            except Exception:
                continue
            if idx > last_step_index:
                last_step_index = idx
                records.append(obj)
        return records, last_step_index, sig

    def bootstrap(self, conv: Conversation) -> Bootstrap:
        """全量扫一遍：累计 token、最新进度、最后一条记录（用于还原失败态）。"""
        b = Bootstrap()
        try:
            text = conv.transcript.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return b
        for obj in _iter_json_lines(text.splitlines()):
            try:
                idx = int(obj.get("step_index", -1))
            except Exception:
                idx = -1
            if idx > b.last_step_index:
                b.last_step_index = idx
                b.last_obj = obj
            if obj.get("type") == "PLANNER_RESPONSE":
                t = extract_tokens(obj)
                b.input_tokens += t.get("input_tokens", 0)
                b.output_tokens += t.get("output_tokens", 0)
                b.cache_read_tokens += t.get("cache_read_tokens", 0)
                facts = parse_tool_calls(obj.get("tool_calls"))
                if facts.steps:
                    b.progress = progress_from_steps(facts.steps)
        return b


