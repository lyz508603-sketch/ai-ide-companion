"""纯几何：把「画布坐标里的一个矩形」映射到「屏幕上桌宠占用的矩形」里。

骨骼图（rig）里每个部件原来是整张画布大小的 PNG，但尾巴、呆毛、耳朵实际只占很小一块。
裁掉透明边之后，必须知道这块原来在画布里的哪个位置，才能画回原位 —— 这里只做这一件事，
不依赖 Qt，方便单测。
"""

from typing import Iterable, Sequence


def part_rect(
    dest_x: float,
    dest_y: float,
    dest_w: float,
    dest_h: float,
    canvas: Sequence[float],
    box: Iterable[float] | None,
) -> tuple[float, float, float, float]:
    """canvas 坐标下的 box=[x,y,w,h] → 目标绘制矩形 (x, y, w, h)。

    box 为空或非法时返回整块 dest（即旧的「整张画布一个 PNG」行为）。
    """
    if not box:
        return dest_x, dest_y, dest_w, dest_h

    coords = list(box)
    if len(coords) != 4:
        return dest_x, dest_y, dest_w, dest_h

    x, y, w, h = (float(v) for v in coords)
    cw = float(canvas[0]) if canvas and canvas[0] else 0.0
    ch = float(canvas[1]) if canvas and len(canvas) > 1 and canvas[1] else 0.0
    if cw <= 0 or ch <= 0 or w <= 0 or h <= 0:
        return dest_x, dest_y, dest_w, dest_h

    kx = dest_w / cw
    ky = dest_h / ch
    return dest_x + x * kx, dest_y + y * ky, w * kx, h * ky
