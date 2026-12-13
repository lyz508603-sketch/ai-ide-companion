"""Gemini 猫娘（猫猫基准图.png）像素级无痕分层拆解工具

从 d:\antigravity\ai-ide-companion\猫猫基准图.png 生成：
  slots/pet/zipzippipe-gemini/rig/
    - body_base.png   （主体：已无痕分离背后尾巴与头顶呆毛）
    - tail.png        （背后独立猫尾巴，挂在主体后层做弹性摇摆，零白缝）
    - ahoge.png       （头顶独立呆毛，做物理弹簧颤动）
    - ear_left.png    （左猫耳羽化独立层，做情绪轻抖）
    - ear_right.png   （右猫耳羽化独立层，做情绪轻抖）
    - iris_left.png   （左眼玫红异色瞳提取图，用于眼眶内平滑追随鼠标）
    - iris_right.png  （右眼金黄异色瞳提取图，用于眼眶内平滑追随鼠标）
    - rig.json        （归一化骨骼锚点、眼眶、嘴巴、腮红与原画采样色）
"""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def remove_white_bg_floodfill(im: Image.Image, thresh: int = 242) -> Image.Image:
    """从图像四边洪泛去纯白背景，完整保护角色内部白色袜子/衣领/眼白，并柔和抗锯齿边缘。"""
    arr = np.array(im.convert("RGBA"), dtype=np.uint8)
    h, w, _ = arr.shape
    is_near_white = (arr[:, :, 0] >= thresh) & (arr[:, :, 1] >= thresh) & (arr[:, :, 2] >= thresh)

    visited = np.zeros((h, w), dtype=bool)
    q = deque()
    for x in range(w):
        if is_near_white[0, x]:
            visited[0, x] = True
            q.append((0, x))
        if is_near_white[h - 1, x]:
            visited[h - 1, x] = True
            q.append((h - 1, x))
    for y in range(h):
        if is_near_white[y, 0]:
            visited[y, 0] = True
            q.append((y, 0))
        if is_near_white[y, w - 1]:
            visited[y, w - 1] = True
            q.append((y, w - 1))

    while q:
        cy, cx = q.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and is_near_white[ny, nx]:
                visited[ny, nx] = True
                q.append((ny, nx))

    arr[visited, 3] = 0

    # 边缘柔化去白边（仅处理与透明背景紧邻的 1~2px 浅白灰像素）
    bg = visited
    dilated = bg.copy()
    dilated[1:, :] |= bg[:-1, :]
    dilated[:-1, :] |= bg[1:, :]
    dilated[:, 1:] |= bg[:, :-1]
    dilated[:, :-1] |= bg[:, 1:]
    edge = dilated & (~bg)
    lum = (arr[:, :, 0].astype(np.float32) + arr[:, :, 1] + arr[:, :, 2]) / 3.0
    soft_white = edge & (lum > 215)
    alpha_scale = np.clip((250.0 - lum) / 35.0, 0.0, 1.0)
    arr[soft_white, 3] = (arr[soft_white, 3].astype(np.float32) * alpha_scale[soft_white]).astype(np.uint8)

    return Image.fromarray(arr, mode="RGBA")


def polygon_mask(size: Tuple[int, int], pts: list[Tuple[float, float]], feather: float = 2.0) -> Image.Image:
    m = Image.new("L", size, 0)
    draw = ImageDraw.Draw(m)
    draw.polygon(pts, fill=255)
    if feather > 0:
        m = m.filter(ImageFilter.GaussianBlur(radius=feather))
    return m


def extract_layer(base: Image.Image, mask: Image.Image) -> Image.Image:
    out = base.copy()
    a = np.array(out.getchannel("A"), dtype=np.float32)
    m = np.array(mask, dtype=np.float32) / 255.0
    out.putalpha(Image.fromarray(np.clip(a * m, 0, 255).astype(np.uint8), mode="L"))
    return out


def erase_from_base(base: Image.Image, mask: Image.Image) -> Image.Image:
    out = base.copy()
    a = np.array(out.getchannel("A"), dtype=np.float32)
    m = np.array(mask, dtype=np.float32) / 255.0
    out.putalpha(Image.fromarray(np.clip(a * (1.0 - m), 0, 255).astype(np.uint8), mode="L"))
    return out


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    src_path = root / "猫猫基准图.png"
    out_dir = root / "slots" / "pet" / "zipzippipe-gemini" / "rig"
    out_dir.mkdir(parents=True, exist_ok=True)

    raw = Image.open(src_path).convert("RGBA")
    clean = remove_white_bg_floodfill(raw, thresh=240)
    arr = np.array(clean)

    # 裁剪角色紧凑画布（留 18px 呼吸边距，方便局部部件摆动不裁切）
    ys, xs = np.where(arr[:, :, 3] > 20)
    x0 = max(0, int(xs.min()) - 18)
    y0 = max(0, int(ys.min()) - 24)
    x1 = min(clean.width, int(xs.max()) + 18)
    y1 = min(clean.height, int(ys.max()) + 16)
    crop = clean.crop((x0, y0, x1, y1))
    cw, ch = crop.size

    def to_local(px: float, py: float) -> Tuple[float, float]:
        return (px - x0, py - y0)

    def to_norm(px: float, py: float) -> list[float]:
        return [round((px - x0) / cw, 4), round((py - y0) / ch, 4)]

    # 1. 提取左下蓬松猫尾巴（在背后层独立物理摆动，主体擦除干净，绝无重影/白缝）
    tail_poly = [
        to_local(320, 775),
        to_local(436, 755),
        to_local(440, 825),
        to_local(418, 938),
        to_local(320, 938),
    ]
    tail_mask = polygon_mask((cw, ch), tail_poly, feather=1.8)
    tail_img = extract_layer(crop, tail_mask)

    # 2. 提取头顶独立呆毛（y: 45..148, x: 448..568）
    ahoge_poly = [
        to_local(448, 45),
        to_local(565, 45),
        to_local(555, 134),
        to_local(495, 146),
        to_local(452, 132),
    ]
    ahoge_mask = polygon_mask((cw, ch), ahoge_poly, feather=1.5)
    ahoge_img = extract_layer(crop, ahoge_mask)

    # 3. 提取左右猫耳（底部保留柔和羽化衔接在发顶上，轻抖绝不露缝）
    ear_l_poly = [
        to_local(302, 85),
        to_local(438, 118),
        to_local(415, 182),
        to_local(336, 224),
        to_local(302, 190),
    ]
    ear_r_poly = [
        to_local(552, 112),
        to_local(688, 56),
        to_local(694, 178),
        to_local(632, 206),
        to_local(566, 164),
    ]
    ear_l_mask = polygon_mask((cw, ch), ear_l_poly, feather=2.2)
    ear_r_mask = polygon_mask((cw, ch), ear_r_poly, feather=2.2)
    ear_l_img = extract_layer(crop, ear_l_mask)
    ear_r_img = extract_layer(crop, ear_r_mask)

    # 主体擦除已独立到背后层的尾巴、头顶呆毛、以及两只耳朵尖部（避免抖动时出现双耳重影）
    body = erase_from_base(crop, tail_mask)
    body = erase_from_base(body, ahoge_mask)
    # 耳朵只擦除上三分之二，根部留给主体做无缝衬底！
    ear_l_tip = polygon_mask(
        (cw, ch),
        [to_local(302, 85), to_local(436, 118), to_local(408, 166), to_local(334, 204), to_local(302, 180)],
        feather=2.5,
    )
    ear_r_tip = polygon_mask(
        (cw, ch),
        [to_local(554, 112), to_local(688, 56), to_local(694, 166), to_local(630, 188), to_local(570, 152)],
        feather=2.5,
    )
    body = erase_from_base(body, ear_l_tip)
    body = erase_from_base(body, ear_r_tip)

    # 4. 提取高清左右异色瞳虹膜贴图（左玫红、右金黄），用于在眼眶内平滑追随鼠标
    # 精确中心（基于 1024x1024 原图像素核对）
    lx, ly, lrx, lry = 434, 364, 30, 32
    rx, ry, rrx, rry = 569, 354, 30, 32

    def crop_iris(cx: int, cy: int, rad_x: int, rad_y: int) -> Image.Image:
        box = (cx - rad_x, cy - rad_y, cx + rad_x, cy + rad_y)
        patch = clean.crop(box)
        m = Image.new("L", patch.size, 0)
        d = ImageDraw.Draw(m)
        d.ellipse((3, 3, patch.width - 4, patch.height - 4), fill=255)
        m = m.filter(ImageFilter.GaussianBlur(radius=2.0))
        patch.putalpha(m)
        return patch

    iris_l = crop_iris(lx, ly, lrx, lry)
    iris_r = crop_iris(rx, ry, rrx, rry)

    # 保留原画满血高清分辨率（不再缩到 460px，确保高分屏下发丝与异色瞳刀锋般锐利）
    target_h = ch
    target_w = cw

    def save_scaled(img: Image.Image, name: str) -> None:
        img.save(out_dir / name)

    save_scaled(body, "body_base.png")
    save_scaled(tail_img, "tail.png")
    save_scaled(ahoge_img, "ahoge.png")
    save_scaled(ear_l_img, "ear_left.png")
    save_scaled(ear_r_img, "ear_right.png")
    iris_l.save(out_dir / "iris_left.png")
    iris_r.save(out_dir / "iris_right.png")

    # 采样真实奶油肤色与深紫睫毛色
    raw_rgb = np.array(raw.convert("RGB"))
    skin_patch = raw_rgb[375:402, 485:525]
    skin_rgb = np.median(skin_patch.reshape(-1, 3), axis=0).astype(int).tolist()

    rig_meta = {
        "version": 1,
        "source_image": "猫猫基准图.png",
        "canvas_size": [target_w, target_h],
        "skin_rgb": skin_rgb,
        "lash_rgb": [76, 44, 72],
        "anchors": {
            "tail": to_norm(422, 792),
            "ahoge": to_norm(494, 136),
            "ear_left": to_norm(385, 178),
            "ear_right": to_norm(605, 160),
            "neck": to_norm(506, 468),
        },
        "eyes": {
            "left": {
                "center": to_norm(lx, ly),
                "rx": round(lrx / cw, 4),
                "ry": round(lry / ch, 4),
            },
            "right": {
                "center": to_norm(rx, ry),
                "rx": round(rrx / cw, 4),
                "ry": round(rry / ch, 4),
            },
        },
        "mouth": {
            "center": to_norm(510, 426),
            "rx": round(24 / cw, 4),
            "ry": round(18 / ch, 4),
        },
        "cheeks": {
            "left": to_norm(418, 404),
            "right": to_norm(588, 396),
            "rx": round(28 / cw, 4),
            "ry": round(14 / ch, 4),
        },
    }
    (out_dir / "rig.json").write_text(json.dumps(rig_meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"RIG_BUILT: {out_dir} ({target_w}x{target_h}), skin={skin_rgb}")


if __name__ == "__main__":
    main()
