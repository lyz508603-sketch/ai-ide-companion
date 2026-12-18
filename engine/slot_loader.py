"""插槽皮肤加载器：负责读取 slots/pet/<skin_id>/ 下的图片/GIF 皮肤与零配置 Live2D 皮肤。"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SUPPORTED_EXTENSIONS = (".webp", ".gif", ".png", ".jpg", ".jpeg")
DEFAULT_SKIN_ID = "zipzippipe-gemini"
LOCKED_SKIN_ID = DEFAULT_SKIN_ID

DEFAULT_STATE_META: Dict[str, Tuple[str, str, str, str]] = {
    "idle": ("待机中", "#7F9CFF", "#C7D8FF", "(・ω・)"),
    "thinking": ("正在思考", "#9A8BFF", "#D5CCFF", "(・_・?)"),
    "working": ("正在干活", "#67B7FF", "#B8E1FF", "(ง •̀_•́)ง"),
    "waiting_confirm": ("等你确认", "#FFB84D", "#FFE0A3", "(o゜▽゜)o"),
    "quota_low": ("额度告急", "#FF6B7B", "#FFC0C7", "(；′⌒`)"),
    "error": ("遇到报错", "#FF5E7E", "#FFB3C1", "(×_×)"),
    "done": ("任务完成", "#67E8A8", "#BDF7D8", "(≧▽≦)/"),
    "poke": ("害羞捂脸", "#FF8FD8", "#FFD1EE", "(*/ω\\*)"),
    "hiss": ("傲娇哈气", "#FF708D", "#FFC2CE", "(`Д´)ﾉ"),
    "sleep": ("打盹中", "#7E8BC9", "#C5CEFA", "(-.-)Zzz"),
}


@dataclass
class StateVisual:
    state_id: str
    asset_path: Optional[Path]
    label: str
    color: str
    accent: str
    kaomoji: str
    default_bubble: str


@dataclass
class StickerVisual:
    sticker_id: str
    asset_path: Optional[Path]
    fallback_emoji: str


@dataclass
class PetSkin:
    skin_id: str
    name: str
    root_dir: Path
    width: int = 148
    height: int = 148
    renderer: str = "image"  # "image" | "live2d"
    live2d_model_path: Optional[Path] = None
    live2d_version: int = 3  # 2 (.model.json) 或 3 (.model3.json)
    live2d_config: Dict[str, Any] = field(default_factory=dict)
    rig_dir: Optional[Path] = None  # 若存在 rig/rig.json 则自动启用 2.5D 分层骨骼混合模式
    states: Dict[str, StateVisual] = field(default_factory=dict)
    stickers: Dict[str, StickerVisual] = field(default_factory=dict)
    fallback_stickers_dir: Optional[Path] = None

    @property
    def is_live2d(self) -> bool:
        return self.renderer == "live2d" and self.live2d_model_path is not None

    def get_state(self, state_id: str) -> StateVisual:
        if state_id in self.states:
            return self.states[state_id]
        if state_id in DEFAULT_STATE_META:
            lbl, col, acc, kao = DEFAULT_STATE_META[state_id]
            return StateVisual(state_id, None, lbl, col, acc, kao, "")
        if "idle" in self.states:
            return self.states["idle"]
        return StateVisual(
            state_id=state_id,
            asset_path=None,
            label=state_id,
            color="#5B8CFF",
            accent="#A7C4FF",
            kaomoji="(・ω・)",
            default_bubble="",
        )

    def get_sticker(self, sticker_id: Optional[str]) -> Optional[StickerVisual]:
        if not sticker_id:
            return None
        if sticker_id in self.stickers:
            return self.stickers[sticker_id]
        # 允许直接按文件名探测 stickers/<sticker_id>.(png|gif|webp)
        for base_dir in (self.root_dir / "stickers", self.fallback_stickers_dir):
            if not base_dir or not base_dir.is_dir():
                continue
            for ext in SUPPORTED_EXTENSIONS:
                candidate = base_dir / f"{sticker_id}{ext}"
                if candidate.is_file():
                    return StickerVisual(sticker_id=sticker_id, asset_path=candidate, fallback_emoji="")
        return None


def discover_live2d_model(skin_dir: Path, explicit_rel: str = "") -> Tuple[Optional[Path], int]:
    """探测皮肤目录内的 Live2D 模型文件（优先 Cubism 3/4 的 *.model3.json，其次 Cubism 2 的 *.model.json）。"""
    if explicit_rel:
        p = (skin_dir / explicit_rel).resolve()
        if p.is_file():
            ver = 3 if p.name.endswith(".model3.json") else 2
            return p, ver

    # 最多向内扫描 2 层子目录，支持直接把下载的 Live2D 模型文件夹整个扔进来
    for pattern, ver in (("*.model3.json", 3), ("*.model.json", 2)):
        direct = sorted(skin_dir.glob(pattern))
        if direct:
            return direct[0], ver
        nested = sorted(skin_dir.glob(f"*/{pattern}"))
        if nested:
            return nested[0], ver
        deep = sorted(skin_dir.glob(f"*/*/{pattern}"))
        if deep:
            return deep[0], ver
    return None, 3


def _find_first_image(skin_dir: Path) -> Optional[Path]:
    """在皮肤根目录寻找第一张可用的图片/动图（用于零配置单图皮肤）。"""
    if not skin_dir.is_dir():
        return None
    for stem in ("idle", "main", "stand", "avatar", "pet"):
        for ext in SUPPORTED_EXTENSIONS:
            cand = skin_dir / f"{stem}{ext}"
            if cand.is_file():
                return cand
    for entry in sorted(skin_dir.iterdir()):
        if entry.is_file() and entry.suffix.lower() in SUPPORTED_EXTENSIONS:
            return entry
    return None


class SlotLoader:
    """管理内置 slots/pet/ 与用户自定义目录下的所有桌宠皮肤包（图片/GIF、2.5D骨骼、零配置 Live2D）。"""

    def __init__(
        self,
        slots_root: Path,
        extra_roots: Optional[List[Path]] = None,
        locked_skin: Optional[str] = None,
    ):
        self.slots_root = slots_root
        self.extra_roots: List[Path] = [Path(r) for r in (extra_roots or []) if r]
        self.locked_skin: Optional[str] = (locked_skin or "").strip() or None

    def _search_roots(self) -> List[Path]:
        # 用户自定义目录在前，允许用户自定义皮肤覆盖同名内置皮肤
        roots: List[Path] = []
        for r in [*self.extra_roots, self.slots_root]:
            if r not in roots:
                roots.append(r)
        return roots

    def _locate_skin_dir(self, skin_id: str) -> Optional[Path]:
        for root in self._search_roots():
            cand = root / skin_id
            if cand.is_dir():
                return cand
        return None

    def _is_valid_skin_dir(self, entry: Path) -> bool:
        if not entry.is_dir() or entry.name.startswith("."):
            return False
        if (entry / "skin.json").is_file():
            return True
        model_path, _ = discover_live2d_model(entry)
        if model_path is not None:
            return True
        return _find_first_image(entry) is not None

    def list_skins(self) -> List[str]:
        if self.locked_skin:
            locked_dir = self._locate_skin_dir(self.locked_skin)
            if locked_dir is not None and self._is_valid_skin_dir(locked_dir):
                return [self.locked_skin]
        found: List[str] = []
        seen: set[str] = set()
        for root in self._search_roots():
            if not root.is_dir():
                continue
            for entry in sorted(root.iterdir()):
                if entry.name in seen:
                    continue
                if self._is_valid_skin_dir(entry):
                    seen.add(entry.name)
                    found.append(entry.name)
        return found

    def describe_skins(self) -> List[Dict[str, str]]:
        """返回所有可用皮肤的简要元信息，供右键菜单与外部接口展示。"""
        items: List[Dict[str, str]] = []
        for sid in self.list_skins():
            skin = self.load_skin(sid)
            if skin.is_live2d:
                kind = "Live2D"
            elif skin.rig_dir is not None:
                kind = "2.5D骨骼"
            elif skin.skin_id == "default" and not any(st.asset_path for st in skin.states.values()):
                kind = "内置矢量"
            else:
                kind = "图片/动图"
            source = "custom" if any(self._is_under(skin.root_dir, r) for r in self.extra_roots) else "builtin"
            items.append(
                {
                    "id": skin.skin_id,
                    "name": skin.name,
                    "renderer": skin.renderer,
                    "kind": kind,
                    "source": source,
                }
            )
        return items

    @staticmethod
    def _is_under(child: Path, parent: Path) -> bool:
        try:
            child.resolve().relative_to(parent.resolve())
            return True
        except Exception:
            return False

    def import_image_skin(
        self,
        image_path: Path,
        display_name: str,
        target_root: Optional[Path] = None,
    ) -> str:
        """把单张 PNG/GIF/WebP/JPG 导入为一个完整的自定义皮肤目录并返回 skin_id。"""
        src = Path(image_path)
        if not src.is_file() or src.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"不支持的图片格式：{src.name}")

        dest_base = Path(target_root) if target_root else (self.extra_roots[0] if self.extra_roots else self.slots_root)
        dest_base.mkdir(parents=True, exist_ok=True)

        clean_name = display_name.strip() or src.stem
        slug = re.sub(r"[^a-zA-Z0-9_\-\u4e00-\u9fff]+", "_", clean_name).strip("_") or "custom_pet"
        skin_id = slug
        idx = 2
        while (dest_base / skin_id).exists():
            skin_id = f"{slug}_{idx}"
            idx += 1

        skin_dir = dest_base / skin_id
        skin_dir.mkdir(parents=True, exist_ok=True)
        asset_name = f"idle{src.suffix.lower()}"
        shutil.copy2(src, skin_dir / asset_name)

        # 按图片原比例计算最舒适的展示画布尺寸（宽/高控制在 120~196 之间）
        width, height = 160, 160
        try:
            from PIL import Image

            with Image.open(src) as img:
                iw, ih = img.size
            if iw > 0 and ih > 0:
                ratio = iw / float(ih)
                if ratio >= 1.0:
                    width = 180
                    height = max(110, min(180, int(round(180 / ratio))))
                else:
                    height = 192
                    width = max(110, min(180, int(round(192 * ratio))))
        except Exception:
            pass

        manifest = {
            "id": skin_id,
            "name": clean_name,
            "version": "1.0.0",
            "author": "Custom Import",
            "renderer": "image",
            "size": {"width": width, "height": height},
            "states": {
                st_id: {
                    "asset": asset_name,
                    "label": lbl,
                    "color": col,
                    "accent": acc,
                    "kaomoji": kao,
                }
                for st_id, (lbl, col, acc, kao) in DEFAULT_STATE_META.items()
            },
        }
        (skin_dir / "skin.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return skin_id

    def load_skin(self, skin_id: str = DEFAULT_SKIN_ID) -> PetSkin:
        if self.locked_skin:
            locked_dir = self._locate_skin_dir(self.locked_skin)
            if locked_dir is not None and self._is_valid_skin_dir(locked_dir):
                skin_id = self.locked_skin

        skin_dir = self._locate_skin_dir(skin_id)
        if skin_dir is None or not self._is_valid_skin_dir(skin_dir):
            # 兜底：优先 default，否则第一个可用皮肤
            available = self.list_skins()
            fallback_id = "default" if "default" in available else (available[0] if available else "default")
            skin_id = fallback_id
            skin_dir = self._locate_skin_dir(skin_id) or (self.slots_root / "default")

        manifest_path = skin_dir / "skin.json"
        raw: dict = {}
        if manifest_path.is_file():
            try:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                raw = {}

        live2d_cfg = raw.get("live2d") if isinstance(raw.get("live2d"), dict) else {}
        explicit_model = str(live2d_cfg.get("model") or raw.get("model") or "").strip()
        model_path, model_ver = discover_live2d_model(skin_dir, explicit_model)

        renderer = str(raw.get("renderer") or "").strip().lower()
        if not renderer:
            renderer = "live2d" if model_path is not None else "image"
        if renderer == "live2d" and model_path is None:
            renderer = "image"

        size = raw.get("size") or {}
        default_w = 240 if renderer == "live2d" else 160
        default_h = 270 if renderer == "live2d" else 160
        width = int(size.get("width", default_w))
        height = int(size.get("height", default_h))

        fallback_image = _find_first_image(skin_dir) if renderer != "live2d" else None
        states: Dict[str, StateVisual] = {}
        for st_id, st_cfg in (raw.get("states") or {}).items():
            asset_rel = (st_cfg.get("asset") or "").strip()
            asset_path = self._resolve_asset(skin_dir, asset_rel, st_id)
            if asset_path is None and skin_id != "default":
                asset_path = fallback_image
            states[st_id] = StateVisual(
                state_id=st_id,
                asset_path=asset_path,
                label=str(st_cfg.get("label", st_id)),
                color=str(st_cfg.get("color", "#5B8CFF")),
                accent=str(st_cfg.get("accent", "#A7C4FF")),
                kaomoji=str(st_cfg.get("kaomoji", "(・ω・)")),
                default_bubble=str(st_cfg.get("default_bubble", "")),
            )
        # 补齐默认状态标签（方便零配置 Live2D 或单图皮肤直接使用全部状态）
        for st_id, (lbl, col, acc, kao) in DEFAULT_STATE_META.items():
            if st_id not in states:
                auto_asset = self._resolve_asset(skin_dir, "", st_id) or (
                    fallback_image if skin_id != "default" else None
                )
                states[st_id] = StateVisual(st_id, auto_asset, lbl, col, acc, kao, "")

        stickers: Dict[str, StickerVisual] = {}
        for stk_id, stk_cfg in (raw.get("stickers") or {}).items():
            asset_rel = (stk_cfg.get("asset") or "").strip()
            asset_path = self._resolve_asset(skin_dir, asset_rel, f"stickers/{stk_id}")
            stickers[stk_id] = StickerVisual(
                sticker_id=stk_id,
                asset_path=asset_path,
                fallback_emoji=str(stk_cfg.get("fallback_emoji", "✨")),
            )

        # 若当前皮肤包没有自带表情包，自动复用 zipzippipe-gemini 的 20 个动态表情包作为联动兜底
        fallback_stk = self.slots_root / "zipzippipe-gemini" / "stickers"
        if not fallback_stk.is_dir():
            fallback_stk = None

        rig_candidate = skin_dir / "rig"
        rig_dir = rig_candidate if (rig_candidate / "rig.json").is_file() else None

        display_name = str(raw.get("name") or (f"{skin_id} (Live2D)" if renderer == "live2d" else skin_id))
        return PetSkin(
            skin_id=skin_id,
            name=display_name,
            root_dir=skin_dir,
            width=width,
            height=height,
            renderer=renderer,
            live2d_model_path=model_path,
            live2d_version=model_ver,
            live2d_config=live2d_cfg,
            rig_dir=rig_dir,
            states=states,
            stickers=stickers,
            fallback_stickers_dir=fallback_stk,
        )

    @staticmethod
    def _resolve_asset(skin_dir: Path, explicit_rel: str, fallback_stem: str) -> Optional[Path]:
        if explicit_rel:
            p = skin_dir / explicit_rel
            if p.is_file():
                return p
        for ext in SUPPORTED_EXTENSIONS:
            candidate = skin_dir / f"{fallback_stem}{ext}"
            if candidate.is_file():
                return candidate
        return None
