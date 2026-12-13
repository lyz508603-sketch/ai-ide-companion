"""骨骼裁图后的几何换算（纯数学，不依赖 Qt）。"""

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "engine"))

from rig_layout import part_rect  # noqa: E402


class PartRectTest(unittest.TestCase):
    def test_no_box_keeps_full_destination(self):
        self.assertEqual(part_rect(-100, -200, 200, 400, (654, 977), None), (-100, -200, 200, 400))
        self.assertEqual(part_rect(-100, -200, 200, 400, (654, 977), []), (-100, -200, 200, 400))

    def test_box_maps_proportionally_into_destination(self):
        # 画布 654x977，目标 327x488.5（等比一半），box 取画布右下角四分之一
        x, y, w, h = part_rect(10, 20, 327, 488.5, (654, 977), (327, 488.5, 327, 488.5))
        self.assertAlmostEqual(x, 10 + 163.5)
        self.assertAlmostEqual(y, 20 + 244.25)
        self.assertAlmostEqual(w, 163.5)
        self.assertAlmostEqual(h, 244.25)

    def test_full_canvas_box_equals_destination(self):
        self.assertEqual(
            part_rect(0, 0, 300, 450, (654, 977), (0, 0, 654, 977)),
            (0.0, 0.0, 300.0, 450.0),
        )

    def test_bad_box_or_canvas_falls_back_to_full_destination(self):
        self.assertEqual(part_rect(0, 0, 300, 450, (0, 0), (1, 2, 3, 4)), (0, 0, 300, 450))
        self.assertEqual(part_rect(0, 0, 300, 450, (654, 977), (1, 2, 3)), (0, 0, 300, 450))

    def test_rig_json_boxes_are_consistent_with_png_sizes(self):
        """裁过的资产必须自洽：box 落在画布内，且像素尺寸等于 box 尺寸。"""
        from PIL import Image

        checked = 0
        for rig_json in REPO_ROOT.glob("slots/pet/*/rig/rig.json"):
            meta = json.loads(rig_json.read_text(encoding="utf-8"))
            canvas = meta.get("canvas_size")
            if not canvas:
                continue
            for name, part in (meta.get("parts") or {}).items():
                box = (part or {}).get("box")
                if not box:
                    continue
                x, y, w, h = box
                self.assertGreaterEqual(x, 0)
                self.assertGreaterEqual(y, 0)
                self.assertLessEqual(x + w, canvas[0])
                self.assertLessEqual(y + h, canvas[1])
                img_path = rig_json.parent / f"{name}.png"
                if not img_path.is_file():
                    continue
                with Image.open(img_path) as img:
                    self.assertEqual(img.size, (w, h), f"{img_path.name} 与 box 尺寸不一致")
                checked += 1
        self.assertGreater(checked, 0, "没有找到任何裁剪过的部件，测试应至少覆盖一次")


if __name__ == "__main__":
    unittest.main()
