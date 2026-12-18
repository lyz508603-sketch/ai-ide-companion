"""单一配置与路径入口。

开源后用户的第一类问题往往是「东西在哪、怎么改」。所以所有路径与默认值都收在这里：

    默认值  →  <用户目录>/config.json  →  环境变量  →  命令行参数

- 仓库内的东西（slots / engine / protocol）跟着 REPO_ROOT 走；
- 用户数据（偏好、日志、自定义皮肤）放 <USER_DIR>，绝不写回仓库；
- 反重力的数据目录允许用环境变量覆盖，方便换机器、换 IDE、做集成测试。

环境变量（全部以 AI_IDE_COMPANION_ 开头）：

    AI_IDE_COMPANION_USER_DIR      用户数据目录
    AI_IDE_COMPANION_BRAIN_DIR     反重力 brain 目录
    AI_IDE_COMPANION_SKINS_DIR     皮肤包目录
    AI_IDE_COMPANION_PORT          Hub 端口
    AI_IDE_COMPANION_HOST          Hub 监听地址
    AI_IDE_COMPANION_SKIN          默认皮肤 ID
    AI_IDE_COMPANION_PYTHON        扩展侧使用的 Python 解释器
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

ENV_PREFIX = "AI_IDE_COMPANION_"

REPO_ROOT = Path(__file__).resolve().parent.parent


def user_dir() -> Path:
    """用户可写目录：偏好、日志、缓存都放这里，不污染仓库。"""
    override = os.environ.get(ENV_PREFIX + "USER_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")
        return Path(base) / "ai-ide-companion"
    xdg = os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
    return Path(xdg) / "ai-ide-companion"


def brain_dir() -> Path:
    override = os.environ.get(ENV_PREFIX + "BRAIN_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".gemini" / "antigravity" / "brain"


def quota_snapshot_file() -> Path:
    """可选的自定义外部额度快照路径（默认位于用户数据目录，不依赖任何第三方插件）。"""
    override = os.environ.get(ENV_PREFIX + "QUOTA_FILE")
    if override:
        return Path(override).expanduser()
    return user_dir() / "quota.json"


def skins_dir() -> Path:
    override = os.environ.get(ENV_PREFIX + "SKINS_DIR")
    if override:
        return Path(override).expanduser()
    return REPO_ROOT / "slots" / "pet"


def user_skins_dir() -> Path:
    """用户自定义皮肤目录（升级安装包不丢失，支持图片/GIF/Live2D 零配置导入）。"""
    return user_dir() / "skins"


def config_file() -> Path:
    return user_dir() / "config.json"


def prefs_file() -> Path:
    """桌宠运行期偏好（缩放、皮肤选择、播报间隔等）。"""
    return user_dir() / "prefs.json"


def legacy_prefs_file() -> Path:
    """0.2 之前的偏好放在仓库里，读取时做一次无痛迁移。"""
    return REPO_ROOT / "engine" / ".companion_prefs.json"


DEFAULT_SKIN = "zipzippipe-gemini"
LOCKED_SKIN = DEFAULT_SKIN


def active_session_file() -> Path:
    """Antigravity 生命周期钩子写入的当前活跃会话指针（供 brain_bridge 精准绑定对话）。"""
    return user_dir() / "active_session.json"


def _plugin_paths_file() -> Path:
    return Path.home() / ".gemini" / "config" / "plugins" / "ai-ide-companion" / "companion_paths.json"


def get_locked_skin() -> Optional[str]:
    """返回显式配置的锁定皮肤 ID；未锁定时返回 None（允许自由换形象）。"""
    env_lock = os.environ.get(ENV_PREFIX + "LOCK_SKIN")
    if env_lock is not None:
        cleaned = env_lock.strip()
        if not cleaned or cleaned.lower() in ("0", "false", "no", "none", "off"):
            return None
        return cleaned

    cfg_lock = _read_json(config_file()).get("locked_skin")
    if isinstance(cfg_lock, str):
        cleaned = cfg_lock.strip()
        return cleaned or None

    # 兼容本机已安装的 Antigravity 插件锁定配置（仅当指向当前仓库时生效）
    plugin_meta = _read_json(_plugin_paths_file())
    if plugin_meta:
        try:
            plugin_repo = Path(str(plugin_meta.get("repo_root") or "")).resolve()
            if plugin_repo == REPO_ROOT.resolve():
                plock = str(plugin_meta.get("locked_skin") or "").strip()
                if plock:
                    return plock
        except OSError:
            pass
    return None


DEFAULTS: Dict[str, Any] = {
    "host": "127.0.0.1",
    "port": 18765,
    "skin": DEFAULT_SKIN,
    "locked_skin": "",
    "heartbeat_timeout": 15.0,
    "quota_report_interval_min": 30,
    "budget_5h_tokens": 1_500_000,
}

_ENV_KEYS = {
    "host": "HOST",
    "port": "PORT",
    "skin": "SKIN",
}


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_config(cli: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """按「默认值 → 用户 config.json → 环境变量 → 命令行」合并出最终配置。"""
    cfg: Dict[str, Any] = dict(DEFAULTS)
    cfg.update(_read_json(config_file()))
    for key, env_name in _ENV_KEYS.items():
        raw = os.environ.get(ENV_PREFIX + env_name)
        if raw is None or raw == "":
            continue
        try:
            cfg[key] = int(raw) if key == "port" else raw
        except ValueError:
            continue
    for key, value in (cli or {}).items():
        if value is not None:
            cfg[key] = value
    return cfg


def load_prefs() -> Dict[str, Any]:
    """读取偏好；首次运行时把仓库里的旧偏好搬过来。"""
    data = _read_json(prefs_file())
    if data:
        return data
    legacy = _read_json(legacy_prefs_file())
    return legacy


def save_prefs(**values: Any) -> Dict[str, Any]:
    """原子地写回偏好，返回合并后的完整字典。"""
    data = load_prefs()
    data.update({k: v for k, v in values.items() if v is not None})
    target = prefs_file()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        # 配置写不进去不该让桌宠崩掉，调用方按内存值继续跑
        pass
    return data


def resolve_skin(skin_id: Optional[str], available: Optional[list] = None) -> str:
    """把用户给的皮肤 ID 落到一个真实存在的皮肤上，避免黑屏。"""
    available = available or []
    if skin_id and (not available or skin_id in available):
        return skin_id
    if available:
        return "default" if "default" in available else available[0]
    return skin_id or "default"


def load_preferred_skin(
    cli_skin: Optional[str] = None,
    available: Optional[list] = None,
) -> str:
    """解析启动应加载的皮肤：显式锁定 > 命令行 > 环境变量 > 用户偏好 > config.json > 默认值。"""
    locked = get_locked_skin()
    if locked:
        return resolve_skin(locked, available)
    if cli_skin and str(cli_skin).strip():
        return resolve_skin(str(cli_skin).strip(), available)
    env_skin = os.environ.get(ENV_PREFIX + "SKIN", "").strip()
    if env_skin:
        return resolve_skin(env_skin, available)
    prefs = load_prefs()
    pref_skin = str(prefs.get("skin") or prefs.get("default_skin") or "").strip()
    if pref_skin:
        return resolve_skin(pref_skin, available)
    cfg_skin = str(_read_json(config_file()).get("skin") or "").strip()
    if cfg_skin:
        return resolve_skin(cfg_skin, available)
    return resolve_skin(DEFAULT_SKIN, available)
