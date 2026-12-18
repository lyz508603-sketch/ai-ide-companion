"""桌宠右键菜单：把「窗口能干什么」从窗口实现里剥出来。

菜单只是窗口状态的一层视图：它读窗口属性、调窗口方法，自己不持有任何状态。
好处是加一个菜单项不用再动那个一千多行的窗口文件，也方便单独测构建逻辑。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QMenu

from live2d_canvas import MEME_ACTIONS

if TYPE_CHECKING:  # pragma: no cover - 仅用于类型提示，避免循环导入
    from pet_window import PetWindow

MENU_STYLE = """
    QMenu {
        background-color: #1C2142;
        color: #F4F6FF;
        border: 1.5px solid #8EA8FF;
        border-radius: 10px;
        padding: 6px 4px;
        font-family: "Microsoft YaHei UI";
        font-size: 9pt;
    }
    QMenu::item {
        padding: 6px 20px 6px 14px;
        border-radius: 6px;
        margin: 1px 4px;
    }
    QMenu::item:selected {
        background-color: #3B468A;
        color: #FFE699;
    }
    QMenu::item:disabled {
        color: #9FB2E8;
        background: transparent;
    }
    QMenu::separator {
        height: 1px;
        background: rgba(154, 178, 255, 0.25);
        margin: 5px 10px;
    }
"""

# (状态 ID, 菜单文案, 是否强提醒)
ACTION_ITEMS = [
    ("poke", "戳一戳（害羞捂脸）", False),
    ("hiss", "逗她炸毛哈气！", True),
    ("working", "趴键盘疯狂干活", False),
    ("thinking", "浮空托腮思考", False),
    ("waiting_confirm", "举牌催看计划", True),
    ("quota_low", "抱空钱包哭哭（额度告急）", True),
    ("done", "撒星欢呼起飞（完成）", True),
    ("error", "蚊香眼瘫倒（报错）", True),
    ("sleep", "抱尾巴打瞌睡", False),
    ("idle", "恢复灵动待机", False),
]

SCALE_PRESETS = [("小号 (0.75x)", 0.75), ("标准 (1.0x)", 1.0), ("大号 (1.3x)", 1.3), ("超大 (1.6x)", 1.6)]

QUOTA_REPORT_INTERVALS = [
    ("每 15 分钟播报", 15),
    ("每 30 分钟播报（默认）", 30),
    ("每 1 小时播报", 60),
    ("每 2 小时播报", 120),
    ("关闭定时播报（仅告急提醒）", 0),
]

BUDGET_5H_PRESETS = [
    ("500k Token（轻度提醒）", 500_000),
    ("1.5M Token（标准推荐）", 1_500_000),
    ("3.0M Token（重度开发）", 3_000_000),
    ("5.0M Token（超高配额）", 5_000_000),
]


def _disabled(menu: QMenu, text: str) -> QAction:
    act = QAction(text, menu)
    act.setEnabled(False)
    menu.addAction(act)
    return act


def build_context_menu(win: "PetWindow") -> QMenu:
    """按窗口当前状态构建右键菜单（调用方负责 exec）。"""
    menu = QMenu(win)
    menu.setStyleSheet(MENU_STYLE)

    # 1. 一键切回反重力窗口
    focus_act = QAction("✦ 立即切回反重力窗口（或点气泡）", menu)
    focus_act.triggered.connect(win._on_bubble_clicked)
    menu.addAction(focus_act)
    if win._locked_skin:
        _disabled(menu, "🐾 Antigravity 专属伴侣 · Gemini 猫娘（已锁定形象）")
    else:
        _disabled(menu, f"🐾 AI IDE 桌面伴侣 · {win.skin.name}")
    _disabled(menu, "💡 快捷：单击=进度 · 双击=额度 · 三连戳=彩蛋")
    menu.addSeparator()

    # 2. 实时状态速查（任务进度清单 + 额度/Token）
    phase_str = win._phase_label or win.skin.get_state(win._status).label
    status_line = f"📌 当前状态：{phase_str}"
    if win._task_progress and win._task_progress.get("total"):
        status_line += f" ({win._task_progress.get('done', 0)}/{win._task_progress.get('total', 1)})"
    _disabled(menu, status_line)

    steps_act = QAction("📋 弹出完整任务步骤清单", menu)
    steps_act.triggered.connect(win._show_steps_checklist_bubble)
    menu.addAction(steps_act)

    if win._token_usage:
        w5 = win._token_usage.get("window_5h_tokens", 0) / 1000.0
        hit = win._token_usage.get("cache_hit_rate", 0.0)
        cur_k = win._token_usage.get("total_tokens", 0) / 1000.0
        td_k = win._token_usage.get("today_tokens", 0) / 1000.0
        _disabled(menu, f"📊 5h耗 {w5:.1f}k · 命中 {hit:.1f}% · 今日 {td_k:.1f}k · 本轮 {cur_k:.1f}k")

    if win._quota_percent is not None:
        src = str((win._token_usage or {}).get("quota_source") or "local_budget")
        q_lbl = "官方 CLI 剩余" if src == "agy_cli" else "5h 预算剩余"
        quota_text = f"⚡ {q_lbl}：{int(round(win._quota_percent))}%"
        if win._quota_reset_in:
            quota_text += f"（预计 {win._quota_reset_in} 后回血）"
        _disabled(menu, quota_text)

    report_menu = menu.addMenu("⏰ 定时播报与预算")
    now_rep_act = QAction("📢 立即播报一次真实用量", report_menu)
    now_rep_act.triggered.connect(win._announce_quota_now)
    report_menu.addAction(now_rep_act)
    report_menu.addSeparator()
    cur_interval = win._get_quota_report_interval_min()
    for r_label, r_val in QUOTA_REPORT_INTERVALS:
        r_act = QAction(r_label, report_menu)
        r_act.setCheckable(True)
        r_act.setChecked(cur_interval == r_val)
        r_act.triggered.connect(lambda _c=False, v=r_val: win._set_quota_report_interval_min(v))
        report_menu.addAction(r_act)
    report_menu.addSeparator()
    budget_menu = report_menu.addMenu("🎯 5小时提醒预算阈值")
    cur_budget = int((win._token_usage or {}).get("budget_5h_tokens") or 1_500_000)
    for b_label, b_val in BUDGET_5H_PRESETS:
        b_act = QAction(b_label, budget_menu)
        b_act.setCheckable(True)
        b_act.setChecked(cur_budget == b_val)
        b_act.triggered.connect(lambda _c=False, v=b_val: win._set_budget_5h(v))
        budget_menu.addAction(b_act)

    # 3. 最近消息速查
    hist_menu = menu.addMenu("💬 最近消息速查（点哪条重看）")
    if win._recent_messages:
        for item in win._recent_messages:
            short = item["message"][:22] + ("…" if len(item["message"]) > 22 else "")
            h_act = QAction(f"[{item['time']}] {item['title']}：{short}", hist_menu)
            h_act.triggered.connect(
                lambda _c=False, it=item: win.show_bubble(
                    it["message"],
                    sticker=win.skin.get_sticker("sparkle"),
                    urgent=False,
                    title=f"回看 · {it['title']}",
                )
            )
            hist_menu.addAction(h_act)
    else:
        _disabled(hist_menu, "（暂无历史消息）")

    menu.addSeparator()

    # 4. 互动与动作表演
    peek_label = "🫣 从躲猫猫里出来" if win._peek_mode else "🫣 玩躲猫猫（藏到屏幕边缘不挡路）"
    peek_act = QAction(peek_label, menu)
    peek_act.triggered.connect(lambda: win._toggle_peekaboo(auto=False))
    menu.addAction(peek_act)

    meme_menu = menu.addMenu(f"🎭 表情包动作表演（{len(MEME_ACTIONS)}套）")
    for m_id, m_spec in MEME_ACTIONS.items():
        m_act = QAction(m_spec["label"], meme_menu)
        m_act.triggered.connect(lambda _c=False, mid=m_id: win.play_meme_action(mid))
        meme_menu.addAction(m_act)

    act_menu = menu.addMenu("🐾 互动与动作表演")
    rnd_stk_act = QAction("🎁 随机发一个动态表情包", act_menu)
    rnd_stk_act.triggered.connect(win._send_random_sticker_bubble)
    act_menu.addAction(rnd_stk_act)
    act_menu.addSeparator()
    for st_id, title, is_urgent in ACTION_ITEMS:
        act = QAction(title, act_menu)
        act.triggered.connect(
            lambda _checked=False, s=st_id, u=is_urgent: win.apply_state(
                status=s,
                quota_percent=15 if s == "quota_low" else win._quota_percent,
                show_bubble=True,
                urgent=u,
            )
        )
        act_menu.addAction(act)

    # 5. 形象切换菜单（未锁定时开放全部内置与自定义形象）
    if not win._locked_skin:
        skin_items = win.slot_loader.describe_skins()
        skin_menu = menu.addMenu(f"🎨 切换桌宠形象（{len(skin_items)}套）")
        for item in skin_items:
            tag = f"[{item['kind']}]"
            s_act = QAction(f"{item['name']}  {tag}", skin_menu)
            s_act.setCheckable(True)
            s_act.setChecked(item["id"] == win.skin.skin_id)
            s_act.triggered.connect(lambda _c=False, sid=item["id"]: win.set_skin(sid, announce=True))
            skin_menu.addAction(s_act)
        skin_menu.addSeparator()
        imp_act = QAction("➕ 导入图片 / GIF 作为新形象...", skin_menu)
        imp_act.triggered.connect(win._import_custom_skin_dialog)
        skin_menu.addAction(imp_act)
        custom_dir_act = QAction("📂 打开自定义形象目录（可放 Live2D 模型）", skin_menu)
        custom_dir_act.triggered.connect(win._open_custom_skins_folder)
        skin_menu.addAction(custom_dir_act)
        ref_act = QAction("🔄 刷新形象列表", skin_menu)
        ref_act.triggered.connect(win._refresh_skins)
        skin_menu.addAction(ref_act)

    # 6. 桌宠偏好设置
    pref_menu = menu.addMenu("⚙️ 桌宠设置（大小/行为）")
    for label, sc in SCALE_PRESETS:
        sz_act = QAction(label, pref_menu)
        sz_act.triggered.connect(lambda _c=False, v=sc: win._set_scale_preset(v))
        pref_menu.addAction(sz_act)
    pref_menu.addSeparator()

    top_act = QAction("窗口始终置顶", pref_menu)
    top_act.setCheckable(True)
    top_act.setChecked(win._always_on_top)
    top_act.triggered.connect(win._toggle_always_on_top)
    pref_menu.addAction(top_act)

    wander_act = QAction("空闲时偶尔散步", pref_menu)
    wander_act.setCheckable(True)
    wander_act.setChecked(win._allow_wander)
    wander_act.triggered.connect(lambda checked: setattr(win, "_allow_wander", checked))
    pref_menu.addAction(wander_act)

    page_act = QAction("感知当前桌面页面互动", pref_menu)
    page_act.setCheckable(True)
    page_act.setChecked(win._allow_page_interact)
    page_act.triggered.connect(lambda checked: setattr(win, "_allow_page_interact", checked))
    pref_menu.addAction(page_act)

    reset_pos_act = QAction("归位到屏幕右下角", pref_menu)
    reset_pos_act.triggered.connect(win._move_to_bottom_right)
    pref_menu.addAction(reset_pos_act)

    open_skin_act = QAction("📂 打开当前形象素材目录", pref_menu)
    open_skin_act.triggered.connect(win._open_skin_folder)
    pref_menu.addAction(open_skin_act)

    menu.addSeparator()

    quit_act = QAction("👋 退出桌宠", menu)
    quit_act.triggered.connect(win.quit_requested.emit)
    menu.addAction(quit_act)
    return menu
