"""将 2x2 / MxN 动作精灵表或 5x4 表情包大图自动精准切分、去白底、脚底重心对齐并合成透明 WebP/GIF 动画。

用法：
    # 合成 4 帧透明循环动作动画 (2x2)
    python tools/sprite_to_anim.py anim input.png slots/pet/zipzippipe-gemini/idle.webp --cols 2 --rows 2 --fps 5

    # 切分 20 个透明 PNG 表情包 (5x4)
    python tools/sprite_to_anim.py stickers input_sheet.png slots/pet/zipzippipe-gemini/stickers --cols 5 --rows 4
"""

from __future__ import annotations

import argparse
import collections
import math
import sys
from pathlib import Path
from typing import List

from PIL import Image, ImageDraw


def remove_white_bg_floodfill(im: Image.Image, threshold: int = 232, chroma_tol: int = 24) -> Image.Image:
    """从四条边缘洪泛去除纯白/近白背景，绝不误伤角色内部白色高光和白袜。"""
    rgba = im.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()
    visited = bytearray(w * h)
    q: collections.deque[tuple[int, int]] = collections.deque()

    for x in range(w):
        q.append((x, 0))
        q.append((x, h - 1))
    for y in range(h):
        q.append((0, y))
        q.append((w - 1, y))

    def is_bg(r: int, g: int, b: int) -> bool:
        return r >= threshold and g >= threshold and b >= threshold and (max(r, g, b) - min(r, g, b)) <= chroma_tol

    while q:
        x, y = q.popleft()
        idx = y * w + x
        if visited[idx]:
            continue
        visited[idx] = 1
        r, g, b, a = px[x, y]
        if is_bg(r, g, b):
            px[x, y] = (r, g, b, 0)
            if x > 0:
                q.append((x - 1, y))
            if x + 1 < w:
                q.append((x + 1, y))
            if y > 0:
                q.append((x, y - 1))
            if y + 1 < h:
                q.append((x, y + 1))

    # 边缘柔化：去除紧贴透明区域的 1px 白边毛刺
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            r, g, b, a = px[x, y]
            if a == 0:
                continue
            if r >= 220 and g >= 220 and b >= 220 and (max(r, g, b) - min(r, g, b)) <= 22:
                if (
                    px[x - 1, y][3] == 0
                    or px[x + 1, y][3] == 0
                    or px[x, y - 1][3] == 0
                    or px[x, y + 1][3] == 0
                ):
                    px[x, y] = (r, g, b, 90)
    return rgba


def split_grid(im: Image.Image, cols: int, rows: int, trim_margin: int = 4) -> List[Image.Image]:
    w, h = im.size
    cw = w / cols
    ch = h / rows
    cells: List[Image.Image] = []
    for r in range(rows):
        for c in range(cols):
            x0 = int(round(c * cw)) + trim_margin
            y0 = int(round(r * ch)) + trim_margin
            x1 = int(round((c + 1) * cw)) - trim_margin
            y1 = int(round((r + 1) * ch)) - trim_margin
            cells.append(im.crop((x0, y0, x1, y1)))
    return cells


def align_frames_bottom_center(frames: List[Image.Image], target_size: int = 360) -> List[Image.Image]:
    """将每一帧按透明裁切后的脚底中心对齐到统一画布，保证播放丝滑不跳帧。"""
    cropped: List[Image.Image] = []
    max_w = 1
    max_h = 1
    for f in frames:
        bbox = f.getbbox()
        sub = f.crop(bbox) if bbox else f
        cropped.append(sub)
        max_w = max(max_w, sub.width)
        max_h = max(max_h, sub.height)

    scale = min((target_size - 16) / max_w, (target_size - 16) / max_h)
    aligned: List[Image.Image] = []
    for sub in cropped:
        nw = max(1, int(round(sub.width * scale)))
        nh = max(1, int(round(sub.height * scale)))
        resized = sub.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
        px = (target_size - nw) // 2
        py = target_size - nh - 8
        canvas.alpha_composite(resized, (px, py))
        aligned.append(canvas)
    return aligned


def _rgba_to_transparent_gif_frame(im: Image.Image) -> Image.Image:
    """将单帧 RGBA 转为带干净透明通道的 P 模式帧（255 色 + 索引 255 留作透明）。"""
    rgba = im.convert("RGBA")
    alpha = rgba.getchannel("A")
    rgb = rgba.convert("RGB")
    quantized = rgb.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    # 透明像素全部设为索引 255
    mask = alpha.point(lambda a: 255 if a < 128 else 0)
    quantized.paste(255, mask=mask)
    return quantized


def save_transparent_gif(frames: List[Image.Image], dst: Path, fps: float) -> None:
    """导出零残影透明背景 GIF (disposal=2)。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    duration_ms = max(40, int(round(1000.0 / fps)))
    p_frames = [_rgba_to_transparent_gif_frame(f) for f in frames]
    p_frames[0].save(
        dst,
        save_all=True,
        append_images=p_frames[1:],
        duration=duration_ms,
        loop=0,
        transparency=255,
        disposal=2,
        optimize=False,
    )


def build_anim(src: Path, dst: Path, cols: int, rows: int, fps: float, size: int) -> None:
    im = Image.open(src).convert("RGBA")
    raw_cells = split_grid(im, cols, rows)
    clean_frames = [remove_white_bg_floodfill(c) for c in raw_cells]
    aligned = align_frames_bottom_center(clean_frames, target_size=size)

    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.suffix.lower() == ".gif":
        save_transparent_gif(aligned, dst, fps=fps)
    else:
        duration_ms = max(40, int(round(1000.0 / fps)))
        aligned[0].save(
            dst,
            save_all=True,
            append_images=aligned[1:],
            duration=duration_ms,
            loop=0,
            lossless=False,
            quality=90,
            method=4,
        )
    print(f"ANIM_SAVED: {dst} ({len(aligned)} frames @ {fps}fps)")


def _draw_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, color: tuple[int, int, int, int]) -> None:
    ir = r * 0.34
    pts = [
        (cx, cy - r),
        (cx + ir, cy - ir),
        (cx + r, cy),
        (cx + ir, cy + ir),
        (cx, cy + r),
        (cx - ir, cy + ir),
        (cx - r, cy),
        (cx - ir, cy - ir),
    ]
    draw.polygon(pts, fill=color)


def make_motion_gif_from_pose(
    pose_rgba: Image.Image,
    dst: Path,
    style: str = "idle",
    size: int = 320,
    num_frames: int = 12,
    fps: float = 12.0,
) -> None:
    """将单张透明姿势立绘合成为带专属动作节奏与特效的零残影透明 GIF。"""
    bbox = pose_rgba.getbbox()
    base = pose_rgba.crop(bbox) if bbox else pose_rgba
    scale = min((size - 56) / max(1, base.width), (size - 56) / max(1, base.height))
    bw = max(1, int(round(base.width * scale)))
    bh = max(1, int(round(base.height * scale)))
    base = base.resize((bw, bh), Image.Resampling.LANCZOS)

    frames: List[Image.Image] = []
    for i in range(num_frames):
        phase = (i / num_frames) * math.tau
        s = math.sin(phase)
        c = math.cos(phase)

        sx, sy, angle, dx, dy = 1.0, 1.0, 0.0, 0.0, 0.0
        if style == "working":
            # 高频哒哒敲代码 + 轻微前倾活力震动
            hop = abs(math.sin(phase * 2.0))
            sy = 1.0 - hop * 0.05 + 0.02
            sx = 1.0 + hop * 0.04 - 0.015
            dy = -hop * 5.0
            angle = math.sin(phase * 2.0) * 2.8
        elif style == "thinking":
            # 轻盈浮空上下缓慢漂浮 + 微歪头
            dy = -s * 10.0 - 6.0
            angle = c * 3.5
        elif style == "waiting_confirm":
            # 举牌双连弹跳催促 + 左右摇牌
            hop = abs(math.sin(phase * 2.0))
            dy = -hop * 14.0
            angle = math.sin(phase) * 5.5
            sy = 1.0 + hop * 0.06
            sx = 1.0 - hop * 0.04
        elif style == "quota_low":
            # 委屈抽泣发抖
            dx = math.sin(phase * 4.0) * 3.2
            sy = 1.0 - abs(s) * 0.045
            sx = 1.0 + abs(s) * 0.035
        elif style == "poke":
            # 炸毛 Q 弹跳起回弹
            hop = max(0.0, math.sin(phase))
            dy = -hop * 16.0
            sy = 1.0 + math.sin(phase * 2.0) * 0.09
            sx = 1.0 - math.sin(phase * 2.0) * 0.06
            angle = math.sin(phase * 2.0) * 6.0
        elif style == "done":
            # 欢呼原地起飞 + 开心摆动
            hop = abs(math.sin(phase))
            dy = -hop * 18.0
            angle = math.sin(phase * 2.0) * 7.5
            sy = 1.0 + hop * 0.06
        elif style == "error":
            # 晕倒微微抽搐
            dx = math.sin(phase * 3.0) * 2.0
            angle = math.sin(phase * 2.0) * 2.2
        elif style == "sleep":
            # 香甜缓慢呼吸起伏
            sy = 1.0 + s * 0.04
            sx = 1.0 - s * 0.025
        else:
            # 待机温柔呼吸 + 轻轻歪头
            sy = 1.0 + s * 0.028
            sx = 1.0 - s * 0.018
            angle = s * 2.0

        tw = max(1, int(round(bw * sx)))
        th = max(1, int(round(bh * sy)))
        warped = base.resize((tw, th), Image.Resampling.LANCZOS)
        if abs(angle) > 0.2:
            warped = warped.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)

        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        px = int(round((size - warped.width) / 2.0 + dx))
        py = int(round(size - warped.height - 16 + dy))
        canvas.alpha_composite(warped, (px, py))

        # 叠加专属动效粒子（星星 / 烟雾 / 汗滴 / Zzz 感星点）
        draw = ImageDraw.Draw(canvas)
        if style in ("working", "done", "waiting_confirm", "poke"):
            p1_y = 48 - ((i * 7) % 34)
            p2_y = 66 - (((i + 5) * 7) % 38)
            star_col = (255, 224, 120, 235) if style in ("done", "waiting_confirm") else (188, 218, 255, 235)
            _draw_star(draw, size * 0.22 + c * 6, p1_y, 7.0 + s * 2.0, star_col)
            _draw_star(draw, size * 0.78 - s * 6, p2_y, 5.5 + c * 1.8, (255, 180, 228, 230))
        elif style == "thinking":
            _draw_star(draw, size * 0.76, 44 - s * 6, 7.5, (190, 220, 255, 235))
        elif style == "error":
            smoke_y = 44 - ((i * 5) % 28)
            draw.ellipse((size * 0.56 - 7, smoke_y - 5, size * 0.56 + 7, smoke_y + 5), fill=(150, 155, 175, 190))

        frames.append(canvas)

    save_transparent_gif(frames, dst, fps=fps)
    print(f"POSE_GIF_SAVED: {dst} (style={style}, {num_frames} frames @ {fps}fps)")


def build_action_sheet_gifs(
    src: Path,
    dst_dir: Path,
    cols: int,
    rows: int,
    names: List[str],
    size: int = 320,
) -> None:
    """将 MxN 的不同大动作合集大图，自动切成 N 个独立透明动图 GIF。"""
    im = Image.open(src).convert("RGBA")
    raw_cells = split_grid(im, cols, rows)
    dst_dir.mkdir(parents=True, exist_ok=True)
    for idx, cell in enumerate(raw_cells):
        clean = remove_white_bg_floodfill(cell)
        name = names[idx] if idx < len(names) else f"action_{idx + 1:02d}"
        make_motion_gif_from_pose(clean, dst_dir / f"{name}.gif", style=name, size=size)


def build_stickers(src: Path, dst_dir: Path, cols: int, rows: int, names: List[str], size: int) -> None:
    """将 5x4 表情包大图切分，并为每个表情包生成 Q 弹透明动态 GIF 动图。"""
    im = Image.open(src).convert("RGBA")
    raw_cells = split_grid(im, cols, rows)
    dst_dir.mkdir(parents=True, exist_ok=True)

    style_cycle = ["poke", "working", "waiting_confirm", "done", "quota_low"]
    for idx, cell in enumerate(raw_cells):
        clean = remove_white_bg_floodfill(cell)
        name = names[idx] if idx < len(names) else f"sticker_{idx + 1:02d}"
        out_path = dst_dir / f"{name}.gif"
        make_motion_gif_from_pose(
            clean,
            out_path,
            style=style_cycle[idx % len(style_cycle)],
            size=size,
            num_frames=10,
            fps=10.0,
        )
    print(f"STICKERS_GIF_SAVED: {len(raw_cells)} gifs -> {dst_dir}")


def main() -> int:
    parser = argparse.ArgumentParser(description="精灵表自动切帧抠图合成工具")
    sub = parser.add_subparsers(dest="mode", required=True)

    p_anim = sub.add_parser("anim")
    p_anim.add_argument("src", type=Path)
    p_anim.add_argument("dst", type=Path)
    p_anim.add_argument("--cols", type=int, default=2)
    p_anim.add_argument("--rows", type=int, default=2)
    p_anim.add_argument("--fps", type=float, default=4.5)
    p_anim.add_argument("--size", type=int, default=360)

    p_stk = sub.add_parser("stickers")
    p_stk.add_argument("src", type=Path)
    p_stk.add_argument("dst_dir", type=Path)
    p_stk.add_argument("--cols", type=int, default=5)
    p_stk.add_argument("--rows", type=int, default=4)
    p_stk.add_argument("--size", type=int, default=160)
    p_stk.add_argument("--names", default="")

    p_act = sub.add_parser("action_gifs")
    p_act.add_argument("src", type=Path)
    p_act.add_argument("dst_dir", type=Path)
    p_act.add_argument("--cols", type=int, default=4)
    p_act.add_argument("--rows", type=int, default=2)
    p_act.add_argument("--size", type=int, default=320)
    p_act.add_argument("--names", default="working,thinking,waiting_confirm,quota_low,poke,done,error,sleep")

    args = parser.parse_args()
    if args.mode == "anim":
        build_anim(args.src, args.dst, args.cols, args.rows, args.fps, args.size)
    elif args.mode == "action_gifs":
        names = [x.strip() for x in args.names.split(",") if x.strip()]
        build_action_sheet_gifs(args.src, args.dst_dir, args.cols, args.rows, names, args.size)
    else:
        names = [x.strip() for x in args.names.split(",") if x.strip()]
        build_stickers(args.src, args.dst_dir, args.cols, args.rows, names, args.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
