"""反重力本地大脑实时桥接器 (Antigravity Brain Live Bridge)

直接监听 ~/.gemini/antigravity/brain/<最新对话>/.system_generated/logs/transcript.jsonl
以及 implementation_plan.md，把：
1. 具体任务进度（update_steps 做到第几步、update_focus 当前在干嘛）
2. 反重力发给你的每一条新消息摘要（PLANNER_RESPONSE.content）
3. 计划写完等你确认 / 向你提问（ask_question / RequestFeedback）
全部实时推送到桌宠头顶的星空对话框，点击气泡一键把反重力唤回前台！

用法：
    python adapters/antigravity/brain_bridge.py --skin zipzippipe-gemini
"""

from __future__ import annotations

import argparse
import ctypes
import datetime
import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# 解析层只有一份，住在 core/transcript.py；本文件只负责把语义事件翻译成 Hub 协议。
from core import transcript as tx  # noqa: E402

_ENGINE_DIR = _REPO_ROOT / "engine"
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

import config as companion_config  # noqa: E402

PREFS_FILE = companion_config.prefs_file()
DEFAULT_BUDGET_5H = 1_500_000  # 贴合 Antigravity 5h 实际容量的估算基准（有官方快照时自动以官方为准）
DEFAULT_QUOTA_REPORT_MIN = 30  # 默认每 30 分钟定时播报一次额度（0 表示关闭）


def load_prefs() -> Dict[str, Any]:
    """偏好统一由 engine/config.py 管理（含从仓库旧路径的一次性迁移）。"""
    data = companion_config.load_prefs()
    return data if isinstance(data, dict) else {}


def load_budget_5h() -> int:
    try:
        val = int(load_prefs().get("budget_5h_tokens", DEFAULT_BUDGET_5H))
        if val >= 50_000:
            return val
    except Exception:
        pass
    return DEFAULT_BUDGET_5H


def load_quota_report_interval_min() -> int:
    try:
        raw = load_prefs().get("quota_report_interval_min", DEFAULT_QUOTA_REPORT_MIN)
        val = int(raw)
        if val >= 0:
            return val
    except Exception:
        pass
    return DEFAULT_QUOTA_REPORT_MIN


def parse_iso_ts(raw: Any) -> Optional[float]:
    if not raw or not isinstance(raw, str):
        return None
    try:
        s = raw.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.datetime.fromisoformat(s).timestamp()
    except Exception:
        return None


def format_countdown(seconds: float) -> str:
    sec = max(0, int(seconds))
    days, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, _s = divmod(rem, 60)
    if days > 0:
        return f"{days}天{h}小时"
    if h > 0:
        return f"{h}小时{m}分"
    return f"{m}分钟"


def read_powertools_quota_snapshot() -> Optional[Dict[str, Any]]:
    """只读读取本机 agy-powertools 生成的 quota-snapshots.json（不修改原插件任何文件）。"""
    candidates = [
        companion_config.quota_snapshot_file(),
        Path.home() / ".gemini" / "antigravity" / "plugin_data" / "agy-powertools" / "quota-snapshots.json",
        Path.home()
        / ".gemini"
        / "antigravity"
        / "sidecar_data"
        / "agy-powertools"
        / "inspector"
        / "data"
        / "quota-snapshots.json",
    ]
    snap_path = next((p for p in candidates if p.is_file()), None)
    if not snap_path:
        return None
    try:
        raw = json.loads(snap_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not raw:
            return None
        # 取最新观测的账号快照
        best = max(
            (v for v in raw.values() if isinstance(v, dict) and v.get("groups")),
            key=lambda x: int(x.get("observedAt") or 0),
            default=None,
        )
        if not best:
            return None

        now_ms = time.time() * 1000.0
        parsed_groups: List[Dict[str, Any]] = []
        gemini_5h_pct: Optional[float] = None
        gemini_5h_reset: Optional[str] = None
        gemini_wk_pct: Optional[float] = None
        gemini_wk_reset: Optional[str] = None
        min_pct: Optional[float] = None
        min_reset: Optional[str] = None

        for grp in best.get("groups") or []:
            gname = str(grp.get("displayName") or "").strip() or "Model"
            g_low = gname.lower()
            is_gemini = "gemini" in g_low
            b_list: List[Dict[str, Any]] = []
            for b in grp.get("buckets") or []:
                pct = b.get("remainingPercent")
                if pct is None and b.get("remainingFraction") is not None:
                    pct = float(b["remainingFraction"]) * 100.0
                if pct is None:
                    continue
                pct = max(0.0, min(100.0, round(float(pct), 1)))
                win = "weekly" if (b.get("window") == "weekly" or "weekly" in str(b.get("bucketId", "")).lower()) else "5h"
                reset_ms = b.get("resetTimeMs") or b.get("resetAt")
                reset_str = None
                if isinstance(reset_ms, (int, float)) and reset_ms > now_ms:
                    reset_str = format_countdown((reset_ms - now_ms) / 1000.0)
                b_list.append({"window": win, "percent": pct, "reset_in": reset_str})

                if is_gemini and win == "5h":
                    gemini_5h_pct, gemini_5h_reset = pct, reset_str
                elif is_gemini and win == "weekly":
                    gemini_wk_pct, gemini_wk_reset = pct, reset_str
                if min_pct is None or pct < min_pct:
                    min_pct, min_reset = pct, reset_str
            if b_list:
                parsed_groups.append({"name": gname, "buckets": b_list})

        if not parsed_groups:
            return None

        # 主显示优先取 Gemini（如果周限额更紧迫则优先反映最低剩余 %）
        primary_pct = gemini_5h_pct if gemini_5h_pct is not None else min_pct
        primary_reset = gemini_5h_reset if gemini_5h_pct is not None else min_reset
        if gemini_wk_pct is not None and (primary_pct is None or gemini_wk_pct < primary_pct):
            primary_pct = gemini_wk_pct
            primary_reset = gemini_wk_reset

        return {
            "source": "agy-powertools",
            "primary_percent": primary_pct,
            "primary_reset_in": primary_reset,
            "groups": parsed_groups,
        }
    except Exception:
        return None


# ---- 旧名字保留为别名：外部脚本/旧适配器还在按这些名字调用 --------------------
# 实现全部在 core.transcript（唯一一份），这里只是转发，不再有第二份实现。
clean_markdown_summary = tx.clean_summary
record_status = tx.record_status
system_message_text = tx.system_message_text
_RECORD_STATUS_OK = tx.RESULT_OK
_RECORD_STATUS_CANCELED = tx.RESULT_CANCELED
_INTERRUPT_RE = tx.INTERRUPT_RE
_SYSTEM_BAD_RE = tx.SYSTEM_BAD_RE


def post_event(port: int, payload: Dict[str, Any]) -> bool:
    url = f"http://127.0.0.1:{port}/event"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def check_health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def _is_main_user_conversation(tfile: Path) -> bool:
    """判断是否为用户的真实主对话（过滤掉子代理的内部日志目录）。"""
    try:
        head = tfile.read_text(encoding="utf-8", errors="ignore")[:6000]
        return '"USER_EXPLICIT"' in head or '"USER_INPUT"' in head
    except OSError:
        return False


def find_latest_transcript(brain_dir: Path) -> Optional[Tuple[Path, Path]]:
    """返回最近活跃的主对话 (conv_dir, transcript_file)，自动忽略子代理目录。"""
    conv = tx.TranscriptReader(brain_dir).find_active(allow_fallback=True)
    if conv is None:
        return None
    return conv.conv_dir, conv.transcript


class BrainLiveBridge:
    def __init__(self, port: int = int(companion_config.DEFAULTS["port"]), brain_dir: Optional[Path] = None):
        self.port = port
        self.brain_dir = brain_dir or companion_config.brain_dir()
        self._active_conv: Optional[Path] = None
        self._last_step_index: int = -1
        self._last_plan_mtime: float = 0.0
        self._current_progress: Optional[Dict[str, Any]] = None
        self._token_usage: Dict[str, int] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "total_tokens": 0,
            "window_5h_tokens": 0,
            "today_tokens": 0,
            "budget_5h_tokens": load_budget_5h(),
        }
        self._agy_quota_percent: Optional[float] = None
        self._agy_reset_in: Optional[str] = None
        self._quota_groups: Optional[List[Dict[str, Any]]] = None
        self._quota_source: str = "none"
        self._quota_percent: Optional[float] = None
        self._last_official_pct: Optional[float] = None
        self._quota_reset_in: Optional[str] = None
        self._last_quota_poll: float = 0.0
        self._last_window_scan: float = 0.0
        self._last_official_poll: float = 0.0
        self._last_file_sig: Tuple[float, int] = (0.0, 0)
        self._last_done_ts: float = 0.0
        self._warned_20: bool = False
        self._warned_10: bool = False
        self._last_high_burn_warn: float = 0.0
        self._last_scheduled_report: float = time.time()
        self._last_heartbeat: float = 0.0
        self._last_sys_msg_text: str = ""
        self._last_sys_msg_ts: float = 0.0

    def _scan_usage_windows(self) -> Tuple[Optional[float], Optional[str], int]:
        """跨所有本地对话精确统计 5h/今日有效消耗(新输入+输出)与缓存命中率，绝不瞎猜剩余%。"""
        now = time.time()
        cutoff_5h = now - 5 * 3600
        cutoff_5m = now - 300
        local_now = datetime.datetime.now()
        today_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        mtime_floor = min(cutoff_5h, today_start) - 600

        used_5h = 0
        used_5h_in = 0
        used_5h_out = 0
        cache_5h = 0
        used_today = 0
        used_5m = 0

        if self.brain_dir.is_dir():
            for entry in self.brain_dir.iterdir():
                try:
                    if not entry.is_dir():
                        continue
                    tfile = entry / ".system_generated" / "logs" / "transcript.jsonl"
                    if not tfile.is_file():
                        continue
                    if tfile.stat().st_mtime < mtime_floor:
                        continue
                    lines = tfile.read_text(encoding="utf-8", errors="ignore").splitlines()
                except OSError:
                    continue
                seen_steps: set[int] = set()
                for line in lines:
                    if '"PLANNER_RESPONSE"' not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if obj.get("type") != "PLANNER_RESPONSE":
                        continue
                    step_idx = int(obj.get("step_index", -1))
                    if step_idx >= 0:
                        if step_idx in seen_steps:
                            continue
                        seen_steps.add(step_idx)
                    inp = int(obj.get("input_tokens") or 0)
                    out = int(obj.get("output_tokens") or 0)
                    c_read = int(obj.get("cache_read_tokens") or 0)
                    tok = inp + out
                    if tok <= 0 and c_read <= 0:
                        continue
                    ts = parse_iso_ts(obj.get("created_at"))
                    if ts is None:
                        continue
                    if ts >= today_start:
                        used_today += tok
                    if ts >= cutoff_5h:
                        used_5h += tok
                        used_5h_in += inp
                        used_5h_out += out
                        cache_5h += c_read
                    if ts >= cutoff_5m:
                        used_5m += tok

        hit_denom = cache_5h + used_5h_in
        cache_hit_rate = round((cache_5h / hit_denom) * 100.0, 1) if hit_denom > 0 else 0.0

        self._token_usage["window_5h_tokens"] = used_5h
        self._token_usage["window_5h_in"] = used_5h_in
        self._token_usage["window_5h_out"] = used_5h_out
        self._token_usage["window_5h_cache"] = cache_5h
        self._token_usage["cache_hit_rate"] = cache_hit_rate
        self._token_usage["today_tokens"] = used_today
        self._token_usage["window_5m_tokens"] = used_5m

        pct, reset_in = self._poll_official_quota_only()
        return pct, reset_in, used_5m

    def _poll_official_quota_only(self) -> Tuple[Optional[float], Optional[str]]:
        """只读取真实官方快照或 agy CLI；没有官方数据时返回 None，绝不伪造百分比。"""
        pt_snap = read_powertools_quota_snapshot()
        if pt_snap:
            self._quota_source = "official"
            self._quota_groups = pt_snap["groups"]
            pct: Optional[float] = float(pt_snap["primary_percent"]) if pt_snap["primary_percent"] is not None else None
            reset_in = pt_snap["primary_reset_in"]
        elif self._agy_quota_percent is not None:
            self._quota_source = "agy_cli"
            self._quota_groups = None
            pct = self._agy_quota_percent
            reset_in = self._agy_reset_in
        else:
            self._quota_source = "none"
            self._quota_groups = None
            pct = None
            reset_in = None

        self._token_usage["quota_source"] = self._quota_source
        self._quota_percent = pct
        self._quota_reset_in = reset_in
        return pct, reset_in

    def _check_quota_alerts(self, pct: Optional[float], reset_in: Optional[str], used_5m: int) -> None:
        now = time.time()
        reset_hint = f"（预计 {reset_in} 后重置）" if reset_in else ""

        # 官方真实额度预警（仅在存在真实官方数值时触发）
        if pct is not None:
            if pct > 25.0:
                self._warned_20 = False
                self._warned_10 = False

            if pct <= 10.0 and not self._warned_10:
                self._warned_10 = True
                self._warned_20 = True
                self._send(
                    {
                        "type": "bubble",
                        "status": "quota_low",
                        "phase_label": "额度严重告急",
                        "title": f"官方额度只剩 {int(pct)}%！",
                        "message": f"5小时已消耗 {self._token_usage.get('window_5h_tokens',0)/1000:.1f}k tok · 命中率 {self._token_usage.get('cache_hit_rate',0):.1f}%{reset_hint}",
                        "sticker": "panic",
                        "notify": True,
                    }
                )
                return

            if pct <= 20.0 and not self._warned_20:
                self._warned_20 = True
                self._send(
                    {
                        "type": "bubble",
                        "status": "quota_low",
                        "phase_label": "额度告急",
                        "title": f"官方额度告急 · 剩 {int(pct)}%",
                        "message": f"注意控制消耗哦{reset_hint}",
                        "sticker": "panic",
                        "notify": True,
                    }
                )
                return

        # 最近 5 分钟真实有效消耗 >= 50k Token -> 异常高消耗提醒（5 分钟冷却）
        if used_5m >= 50_000 and (now - self._last_high_burn_warn) >= 300.0:
            self._last_high_burn_warn = now
            hit = self._token_usage.get("cache_hit_rate", 0.0)
            self._send(
                {
                    "type": "bubble",
                    "status": "quota_low",
                    "phase_label": "高消耗警告",
                    "title": "短时高消耗提醒！",
                    "message": f"最近 5 分钟有效消耗 {used_5m/1000:.1f}k tok（缓存命中率 {hit:.1f}%），注意省着用喵~",
                    "sticker": "panic",
                    "notify": True,
                }
            )

    def _check_scheduled_quota_report(self, pct: Optional[float], reset_in: Optional[str]) -> None:
        """按用户设定的间隔定时播报 100% 真实消耗 + 缓存命中率（默认每 30 分钟，0 为关闭）。"""
        interval_min = load_quota_report_interval_min()
        if interval_min <= 0:
            return
        now = time.time()
        if (now - self._last_scheduled_report) < interval_min * 60.0:
            return
        self._last_scheduled_report = now

        now_str = datetime.datetime.now().strftime("%H:%M")
        w5 = self._token_usage.get("window_5h_tokens", 0) / 1000.0
        td = self._token_usage.get("today_tokens", 0) / 1000.0
        cur = self._token_usage.get("total_tokens", 0) / 1000.0
        hit = self._token_usage.get("cache_hit_rate", 0.0)
        lines: List[str] = [
            f"5小时消耗：{w5:.1f}k tok · 命中率：{hit:.1f}%",
            f"本轮对话：{cur:.1f}k · 今日累计：{td:.1f}k tok",
        ]
        if self._quota_groups:
            for g in self._quota_groups:
                gname = str(g.get("name") or "模型")
                if "gemini" in gname.lower():
                    gname = "Gemini 模型"
                elif "claude" in gname.lower() or "gpt" in gname.lower():
                    gname = "Claude/GPT"
                parts: List[str] = []
                for b in g.get("buckets") or []:
                    wlbl = "周剩" if b.get("window") == "weekly" else "5h剩"
                    bpct = round(float(b.get("percent", 0)), 1)
                    brst = f"({b['reset_in']})" if b.get("reset_in") else ""
                    parts.append(f"{wlbl}{bpct:g}%{brst}")
                if parts:
                    lines.append(f"{gname}：{' · '.join(parts)}")
        msg = "\n".join(lines)
        urgent = (pct is not None) and (pct <= 20.0)
        self._send(
            {
                "type": "bubble",
                "status": "quota_low" if urgent else "idle",
                "title": f"定时用量播报 · {now_str}",
                "message": msg,
                "sticker": "panic" if urgent else "sparkle",
                "notify": True,
            }
        )

    def _base_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "source": "antigravity",
            "pet_id": "antigravity_main",
            "conv_id": self._active_conv.name if self._active_conv else None,
            "window_hint": {"pid": None, "title_keywords": ["Antigravity"]},
            "token_usage": dict(self._token_usage),
            "timestamp": time.time(),
        }
        if self._quota_percent is not None:
            payload["quota_percent"] = self._quota_percent
        if self._quota_reset_in is not None:
            payload["quota_reset_in"] = self._quota_reset_in
        if self._quota_groups is not None:
            payload["quota_groups"] = self._quota_groups
        return payload

    def _poll_agy_quota(self) -> None:
        """带超时和防崩溃保护的 agy 额度探测（未安装时静默跳过）。"""
        for args in (["agy", "quota", "--json"], ["agy", "quota"]):
            try:
                res = subprocess.run(
                    args,
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if res.returncode != 0 or not res.stdout:
                    continue
                txt = res.stdout.strip()
                m_pct = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%", txt)
                if m_pct:
                    val = float(m_pct.group(1))
                    if 0 <= val <= 100:
                        self._agy_quota_percent = round(val, 1)
                        m_rst = re.search(r"(?:reset(?:s)?\s*in|刷新|重置)[^\w\d]{0,10}([0-9hms:\s]{2,20})", txt, re.I)
                        if m_rst:
                            self._agy_reset_in = m_rst.group(1).strip()
                        return
            except Exception:
                return

    def _accumulate_tokens(self, tokens: Dict[str, int]) -> None:
        inp = int(tokens.get("input_tokens") or 0)
        out = int(tokens.get("output_tokens") or 0)
        cache = int(tokens.get("cache_read_tokens") or 0)
        if not (inp or out or cache):
            return
        self._token_usage["input_tokens"] += inp
        self._token_usage["output_tokens"] += out
        self._token_usage["cache_read_tokens"] += cache
        self._token_usage["total_tokens"] = (
            self._token_usage["input_tokens"] + self._token_usage["output_tokens"]
        )
        denom = self._token_usage["cache_read_tokens"] + self._token_usage["input_tokens"]
        self._token_usage["conv_hit_rate"] = (
            round((self._token_usage["cache_read_tokens"] / denom) * 100.0, 1) if denom > 0 else 0.0
        )

    def _send(self, fields: Dict[str, Any]) -> None:
        payload = self._base_payload()
        payload.update(fields)
        if self._current_progress and "task_progress" not in payload:
            payload["task_progress"] = self._current_progress
        post_event(self.port, payload)

    def _handle_record(self, obj: Dict[str, Any]) -> None:
        """一条记录 → 0..n 个语义事件 → 桌宠表现。解析全在 core.transcript，这里只做翻译。"""
        for ev in tx.parse_record(obj):
            self._apply_event(ev)

    def _apply_event(self, ev: tx.Event) -> None:
        kind = ev.kind
        if kind == tx.TURN_START:
            self._last_done_ts = 0.0
            if ev.get("source") == "user":
                self._send(
                    {
                        "type": "pet_state",
                        "status": "thinking",
                        "phase_label": "思考中",
                        "title": "任务进度",
                        "message": "收到指令，思考中...",
                        "sticker": "thinking",
                        "notify": False,
                    }
                )
            else:
                self._send({"type": "pet_state", "status": "thinking", "phase_label": "思考中", "notify": False})
            return

        if kind == tx.TOKENS:
            self._accumulate_tokens(ev.data)
            return

        if kind == tx.TURN_ABNORMAL:
            self._emit_abnormal(ev.data)
            return

        if kind == tx.SYSTEM_ALERT:
            self._emit_system_alert(ev.data)
            return

        if kind == tx.WAITING_INPUT:
            if ev.get("kind") == "question":
                self._send(
                    {
                        "type": "bubble",
                        "status": "waiting_confirm",
                        "title": "反重力在问你问题",
                        "message": clean_markdown_summary(str(ev.get("message") or ""), 105),
                        "sticker": "plan",
                        "notify": True,
                    }
                )
            else:
                self._send(
                    {
                        "type": "bubble",
                        "status": "waiting_confirm",
                        "title": "计划写完等你点确认",
                        "message": "点我直接把反重力唤回前台确认计划~",
                        "sticker": "plan",
                        "notify": True,
                    }
                )
            return

        if kind == tx.TURN_DONE:
            self._emit_turn_done(ev.data)
            return

        if kind == tx.STEP:
            self._emit_step(ev.data)

    def _emit_step(self, data: Dict[str, Any]) -> None:
        progress = data.get("progress")
        if progress and progress.get("total"):
            self._current_progress = progress
            done = progress["done"]
            total = progress["total"]
            all_done = total > 0 and done == total
            message = data.get("checklist") or (
                "所有步骤都完成啦，快来验收吧！" if all_done else f"正在进行：{progress.get('current') or ''}"
            )
            self._send(
                {
                    "type": "bubble",
                    "status": "done" if all_done else "working",
                    "phase_label": "已完成" if all_done else "干活中",
                    "title": f"任务进度清单 ({done}/{total})",
                    "message": message,
                    "sticker": "done" if all_done else "working",
                    "task_progress": progress,
                    "notify": True,
                }
            )
            return

        phase = str(data.get("phase") or "思考中")
        focus = str(data.get("focus") or "")
        if focus:
            title = phase
            if self._current_progress and self._current_progress.get("total"):
                title = f"{phase} ({self._current_progress['done']}/{self._current_progress['total']})"
            self._send(
                {
                    "type": "bubble",
                    "status": "working",
                    "phase_label": phase,
                    "title": title,
                    "message": focus,
                    "sticker": "working",
                    "notify": True,
                }
            )
        else:
            self._send({"type": "pet_state", "status": "working", "phase_label": phase, "notify": False})

    def _emit_turn_done(self, data: Dict[str, Any]) -> None:
        final = bool(data.get("final"))
        phase = str(data.get("phase") or "已响应")
        if final:
            self._last_done_ts = time.time()
        title = "反重力响应了你" if final else f"反重力 · {phase}"
        if self._current_progress and self._current_progress.get("total"):
            title = f"{title} ({self._current_progress['done']}/{self._current_progress['total']})"
        self._send(
            {
                "type": "bubble",
                "status": "done" if final else "working",
                "phase_label": "已响应" if final else phase,
                "title": title,
                "message": data.get("summary") or "",
                "sticker": "sparkle" if final else "working",
                "notify": True,
            }
        )

    def _emit_abnormal(self, data: Dict[str, Any]) -> None:
        """回合状态不是正常完成：把「被打断 / 报错」如实推给桌宠。"""
        status = str(data.get("status") or "")
        if data.get("canceled"):
            title = "反重力被打断了"
            phase = "已中断"
            message = "这一回合被取消了，点我回去接着干~"
        else:
            title = f"反重力状态异常 · {status}"
            phase = "出错了"
            message = str(data.get("message") or "") or "点我回去看一眼发生了什么。"
        # 清掉「8 秒后回待机」的时间戳，让异常状态留在桌面上，直到有新记录覆盖它
        self._last_done_ts = 0.0
        self._send(
            {
                "type": "bubble",
                "status": "error",
                "phase_label": phase,
                "title": title,
                "message": message,
                "sticker": "error",
                "notify": True,
            }
        )

    def _emit_system_alert(self, data: Dict[str, Any]) -> None:
        """系统消息：只把真正影响你的那类（任务被取消 / 中断 / 失败 / 重启）抬上桌面。"""
        text = str(data.get("text") or "")
        if not text:
            return
        now = time.time()
        if text == self._last_sys_msg_text and (now - self._last_sys_msg_ts) < 300.0:
            self._last_sys_msg_ts = now
            return
        self._last_sys_msg_text = text
        self._last_sys_msg_ts = now
        if data.get("interrupted"):
            title = "有任务被中断了"
            phase = "已中断"
        else:
            title = "反重力报了异常"
            phase = "出错了"
        self._last_done_ts = 0.0
        self._send(
            {
                "type": "bubble",
                "status": "error",
                "phase_label": phase,
                "title": title,
                "message": text,
                "sticker": "error",
                "notify": True,
            }
        )

    def poll_once(self) -> None:
        now = time.time()
        if now - self._last_quota_poll >= 60.0:
            self._poll_agy_quota()
            self._last_quota_poll = now
        # 1. 官方额度快照每 15 秒轻量检查：只要官方剩余 % 变了就立刻同步更新
        if now - self._last_official_poll >= 15.0:
            self._last_official_poll = now
            pct, reset_in = self._poll_official_quota_only()
            if pct is not None and pct != self._last_official_pct:
                self._last_official_pct = pct
                self._check_quota_alerts(pct, reset_in, int(self._token_usage.get("window_5m_tokens", 0)))
                self._send({"type": "pet_state", "notify": False})

        # 2. Token 消耗 & 缓存命中率每 3 分钟自动滚动刷新一次（几分钟一变，不每秒晃眼）
        if now - self._last_window_scan >= 180.0:
            pct, reset_in, used_5m = self._scan_usage_windows()
            self._last_window_scan = now
            self._last_official_pct = pct
            self._check_quota_alerts(pct, reset_in, used_5m)
            self._check_scheduled_quota_report(pct, reset_in)
            self._send({"type": "pet_state", "notify": False})
        if now - self._last_heartbeat >= 5.0:
            self._send({"type": "heartbeat"})
            self._last_heartbeat = now

        latest = find_latest_transcript(self.brain_dir)
        if not latest:
            return
        conv_dir, tfile = latest
        plan_file = conv_dir / "implementation_plan.md"

        # 8 秒后把“已响应”自然切回“待机中”，避免一直挂着旧状态
        if self._last_done_ts > 0 and (now - self._last_done_ts) >= 8.0:
            self._last_done_ts = 0.0
            self._send({"type": "pet_state", "status": "idle", "phase_label": "待机中", "notify": False})

        # 首次挂载或切换到了新对话：累计历史 Token 与最新任务进度，并根据末尾真实记录还原状态
        if conv_dir != self._active_conv:
            self._active_conv = conv_dir
            self._last_file_sig = (0.0, 0)
            self._last_plan_mtime = plan_file.stat().st_mtime if plan_file.is_file() else 0.0
            self._current_progress = None
            self._token_usage = {
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "total_tokens": 0,
            }
            b = tx.TranscriptReader(self.brain_dir).bootstrap(tx.Conversation(conv_dir, tfile))
            last_obj: Optional[Dict[str, Any]] = b.last_obj
            self._last_step_index = b.last_step_index
            self._current_progress = b.progress
            self._token_usage["input_tokens"] = b.input_tokens
            self._token_usage["output_tokens"] = b.output_tokens
            self._token_usage["cache_read_tokens"] = b.cache_read_tokens
            self._token_usage["total_tokens"] = b.input_tokens + b.output_tokens
            self._token_usage["conv_hit_rate"] = b.hit_rate
            self._scan_usage_windows()
            self._last_window_scan = now
            init_status, init_phase = tx.initial_state(last_obj)
            self._send({
                "type": "pet_state",
                "status": init_status,
                "phase_label": init_phase,
                "task_progress": self._current_progress or {"done": 0, "total": 0, "current": "", "steps": []},
                "notify": False,
            })
            return

        # 检查计划文件更新
        if plan_file.is_file():
            pmtime = plan_file.stat().st_mtime
            if pmtime > self._last_plan_mtime:
                self._last_plan_mtime = pmtime
                self._send(
                    {
                        "type": "bubble",
                        "status": "waiting_confirm",
                        "title": "计划文档已更新",
                        "message": "implementation_plan.md 写好啦，点我回去确认！",
                        "sticker": "plan",
                        "notify": True,
                    }
                )

        # 增量读取：文件没变就不读，游标由 core.transcript 的 read_new 统一管理
        new_records, self._last_step_index, self._last_file_sig = tx.TranscriptReader(
            self.brain_dir
        ).read_new(tx.Conversation(conv_dir, tfile), self._last_step_index, self._last_file_sig)
        if not new_records:
            return

        for rec in new_records:
            self._handle_record(rec)
        if new_records:
            pct, reset_in, used_5m = self._scan_usage_windows()
            self._last_window_scan = time.time()
            self._last_official_pct = pct
            self._check_quota_alerts(pct, reset_in, used_5m)
            # 立刻把最新消耗与缓存命中率推给桌宠脚底栏，确保下边实时会变
            self._send({"type": "pet_state", "notify": False})


def _is_antigravity_alive() -> bool:
    """无窗口检测本机 Antigravity.exe 是否仍在运行（用于反重力关闭时自动退出桌宠）。"""
    if sys.platform != "win32":
        return True
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # SW_HIDE
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq Antigravity.exe", "/NH"],
            startupinfo=si,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=3,
        ).decode("mbcs", errors="ignore")
        return "Antigravity.exe" in out
    except Exception:
        return True


def _acquire_bridge_mutex(port: int) -> Optional[int]:
    """Windows 内核级单实例锁：保证反重力适配器永远只出 1 只反重力桌宠（不影响未来其他 AI 适配器同屏双宠）。"""
    if sys.platform != "win32":
        return 1
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, True, f"Local\\AI_IDE_Companion_Adapter_antigravity_{port}")
    if not handle:
        return None
    if kernel32.GetLastError() == 183:
        kernel32.CloseHandle(handle)
        return None
    return int(handle)


def main() -> int:
    parser = argparse.ArgumentParser(description="反重力大脑实时桥接器（把任务进度与 AI 消息交给桌宠播报）")
    parser.add_argument("--port", type=int, default=int(companion_config.DEFAULTS["port"]))
    parser.add_argument("--skin", default=str(companion_config.load_config().get("skin") or "default"))
    parser.add_argument("--interval", type=float, default=0.8, help="监听轮询秒数")
    args = parser.parse_args()

    _bridge_mutex = _acquire_bridge_mutex(args.port)
    if _bridge_mutex is None:
        return 0

    root = Path(__file__).resolve().parent.parent.parent
    engine_script = root / "engine" / "main.py"

    if not check_health(args.port):
        print(f"[BrainBridge] 正在启动桌宠引擎 (skin={args.skin})...")
        popen_kwargs: Dict[str, Any] = {"cwd": str(root)}
        if sys.platform == "win32":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 5  # SW_SHOW，避免继承后台终端的 SW_HIDE
            popen_kwargs["startupinfo"] = si
        subprocess.Popen(
            [sys.executable, str(engine_script), "--port", str(args.port), "--skin", args.skin],
            **popen_kwargs,
        )
        for _ in range(20):
            time.sleep(0.4)
            if check_health(args.port):
                break
        else:
            print("[BrainBridge] 无法连接到桌宠引擎，请先执行: pip install -r requirements.txt")
            return 1

    bridge = BrainLiveBridge(port=args.port)
    bridge._send(
        {
            "type": "register",
            "status": "idle",
            "title": "反重力已接管播报",
            "message": "以后具体任务进度和反重力发给你的消息，都由我在这里告诉你啦~",
            "sticker": "sparkle",
            "notify": True,
        }
    )
    print("[BrainBridge] 实时监听中（反重力关闭时将自动退出，零后台残留）...")
    ide_miss_count = 0
    last_ide_check = time.time()
    try:
        while True:
            bridge.poll_once()
            now = time.time()
            if now - last_ide_check >= 5.0:
                last_ide_check = now
                if _is_antigravity_alive():
                    ide_miss_count = 0
                else:
                    ide_miss_count += 1
                    if ide_miss_count >= 2:
                        bridge._send({"type": "unregister"})
                        print("[BrainBridge] 检测到 Antigravity 已关闭，正在自动退出桌宠。")
                        break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        bridge._send({"type": "unregister"})
        print("[BrainBridge] 已断开连接。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

