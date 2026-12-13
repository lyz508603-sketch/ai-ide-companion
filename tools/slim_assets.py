"""资产瘦身：把骨骼图里只占一小块的部件从整张画布裁到实际不透明区域。

原来的 rig 部件都是整张 654x977 画布大小的 RGBA PNG（每张约 900KB），其中尾巴只占
131x178、呆毛只占 113x98 —— 透明像素在磁盘上和显存里都是纯浪费。
裁剪后把「这块原来在画布的哪个位置」写回 rig.json 的 parts.<name>.box，
渲染端（engine/rigged_pet.py）按 box 画回原位，视觉不变。

用法：
    python tools/slim_assets.py            # 只报告，不改文件
    python tools/slim_assets.py --apply    # 真的写回（会先备份 rig.json 到 rig.json.bak）
"""

from __future__ import annotations

import argparse
import io
import json
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
PART_NAMES = ("body_base", "tail", "ahoge", "ear_left", "ear_right")
PAD = 6
MIN_GAIN_BYTES = 8 * 1024


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True, compress_level=9)
    return buf.getvalue()


def best_effort_reencode(path: Path) -> Tuple[int, int]:
    """不改变尺寸，只重编码；返回 (旧字节, 新字节)。"""
    before = path.stat().st_size
    img = Image.open(path)
    img.load()
    data = png_bytes(img)
    if len(data) >= before:
        return before, before
    path.write_bytes(data)
    return before, len(data)


def slim_part(path: Path, canvas: Tuple[int, int], apply: bool) -> Optional[Dict[str, Any]]:
    """裁剪单个部件；返回要写进 rig.json 的 box（不需要裁剪时返回 None）。"""
    before = path.stat().st_size
    img = Image.open(path)
    img.load()
    if img.mode != "RGBA":
        img = img.convert("RGBA")

    bbox = img.getchannel("A").getbbox()
    if not bbox:
        return None

    x0 = max(0, bbox[0] - PAD)
    y0 = max(0, bbox[1] - PAD)
    x1 = min(canvas[0], bbox[2] + PAD)
    y1 = min(canvas[1], bbox[3] + PAD)
    box = (x0, y0, x1, y1)

    cropped = img.crop(box)
    data = png_bytes(cropped)
    if len(data) + MIN_GAIN_BYTES >= before:
        # 裁了也没省多少（比如主体本来就是满画布），保持原样，只顺手重编码
        old, new = best_effort_reencode(path) if apply else (before, before)
        print(f"  {path.name:14s} {old/1024:8.1f}KB -> {new/1024:8.1f}KB  (保留整张画布)")
        return None

    if apply:
        path.write_bytes(data)
    print(f"  {path.name:14s} {before/1024:8.1f}KB -> {len(data)/1024:8.1f}KB  box={box} size={cropped.size}")
    return {"box": [x0, y0, x1 - x0, y1 - y0]}


def slim_rig(rig_dir: Path, apply: bool) -> Tuple[int, int]:
    meta_path = rig_dir / "rig.json"
    if not meta_path.is_file():
        return 0, 0

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    canvas = tuple(int(v) for v in (meta.get("canvas_size") or (0, 0)))
    if len(canvas) != 2 or min(canvas) <= 0:
        print(f"  {rig_dir}: rig.json 没有可用的 canvas_size，跳过")
        return 0, 0

    total_before = 0
    total_after = 0
    parts: Dict[str, Dict[str, Any]] = dict(meta.get("parts") or {})
    changed = False

    print(f"骨骼图：{rig_dir.relative_to(REPO_ROOT)}  canvas={canvas}")
    for name in PART_NAMES:
        path = rig_dir / f"{name}.png"
        if not path.is_file():
            continue
        before = path.stat().st_size
        box = slim_part(path, canvas, apply)
        after = path.stat().st_size
        total_before += before
        total_after += after
        if box:
            parts[name] = box
            changed = True

    if changed and apply:
        if meta_path.with_suffix(".json.bak").is_file() is False:
            meta_path.with_suffix(".json.bak").write_text(
                json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        meta["parts"] = parts
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  已更新 {meta_path.name}（parts 写入 {len(parts)} 项，原件备份为 rig.json.bak）")

    return total_before, total_after


def slim_loose_pngs(skin_dir: Path, apply: bool) -> Tuple[int, int]:
    total_before = 0
    total_after = 0
    for path in sorted(skin_dir.glob("*.png")):
        if path.stat().st_size < 64 * 1024:
            continue
        before = path.stat().st_size
        after = before
        if apply:
            before, after = best_effort_reencode(path)
        if after < before:
            print(f"  {path.name:24s} {before/1024:8.1f}KB -> {after/1024:8.1f}KB  (仅重编码)")
        total_before += before
        total_after += after
    return total_before, total_after


def main() -> None:
    parser = argparse.ArgumentParser(description="桌宠资产瘦身")
    parser.add_argument("--apply", action="store_true", help="真正写入文件（默认只报告）")
    args = parser.parse_args()

    grand_before = 0
    grand_after = 0
    for skin_dir in sorted((REPO_ROOT / "slots" / "pet").glob("*")):
        if not skin_dir.is_dir():
            continue
        print(f"\n== {skin_dir.relative_to(REPO_ROOT)}")
        rig_dir = skin_dir / "rig"
        if rig_dir.is_dir():
            b, a = slim_rig(rig_dir, args.apply)
            grand_before += b
            grand_after += a
        b, a = slim_loose_pngs(skin_dir, args.apply)
        grand_before += b
        grand_after += a

    saved = grand_before - grand_after
    print(
        f"\n合计：{grand_before/1024/1024:.2f}MB -> {grand_after/1024/1024:.2f}MB"
        f"（省 {saved/1024/1024:.2f}MB，{(saved / grand_before * 100) if grand_before else 0:.1f}%）"
    )
    if not args.apply:
        print("这是预演，加 --apply 才写盘。")


if __name__ == "__main__":
    main()

