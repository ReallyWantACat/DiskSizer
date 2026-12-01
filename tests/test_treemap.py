"""treemap 布局算法的单元测试。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from disksizer.scanner import Node
from disksizer.treemap import Block, layout, squarify


def _overlap(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    dx = min(ax + aw, bx + bw) - max(ax, bx)
    dy = min(ay + ah, by + bh) - max(ay, by)
    if dx <= 0 or dy <= 0:
        return 0.0
    return dx * dy


class SquarifyTest(unittest.TestCase):
    def test_area_preserved(self):
        areas = [6, 6, 4, 3, 2, 2, 1]
        rects = squarify(areas, 0, 0, 600, 400)
        self.assertEqual(len(rects), len(areas))
        total_area = sum(r[2] * r[3] for r in rects)
        self.assertAlmostEqual(total_area, 600 * 400, delta=1e-6)
        # 每块面积与输入面积成同一比例
        scale = 600 * 400 / sum(areas)
        for a, r in zip(areas, rects):
            self.assertAlmostEqual(r[2] * r[3], a * scale, delta=1e-6)

    def test_no_overlap_and_inside(self):
        areas = [9, 7, 5, 4, 3, 2, 2, 1, 1]
        rects = squarify(areas, 10, 20, 500, 300)
        for x, y, w, h in rects:
            self.assertGreaterEqual(x, 10 - 1e-6)
            self.assertGreaterEqual(y, 20 - 1e-6)
            self.assertLessEqual(x + w, 510 + 1e-6)
            self.assertLessEqual(y + h, 320 + 1e-6)
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                self.assertLess(_overlap(rects[i], rects[j]), 1e-6, f"{i} 与 {j} 重叠")

    def test_single_and_empty(self):
        self.assertEqual(len(squarify([1.0], 0, 0, 100, 50)), 1)
        self.assertEqual(squarify([], 0, 0, 100, 50), [])

    def test_tiny_area(self):
        rects = squarify([1000.0, 0.001], 0, 0, 100, 100)
        self.assertEqual(len(rects), 2)
        self.assertAlmostEqual(rects[0][2] * rects[0][3] + rects[1][2] * rects[1][3],
                               10000.0, delta=1e-3)


class LayoutTest(unittest.TestCase):
    def _nodes(self, sizes):
        return [Node(name=f"d{i}", path=f"C:\\d{i}", size=s, files=s // 100)
                for i, s in enumerate(sizes)]

    def test_basic(self):
        nodes = self._nodes([50, 30, 20])
        blocks = layout(nodes, (0, 0, 400, 200))
        self.assertEqual(len(blocks), 3)
        self.assertEqual([b.label for b in blocks], ["d0", "d1", "d2"])
        self.assertAlmostEqual(sum(b.area for b in blocks), 400 * 200, delta=1e-6)

    def test_merge_others(self):
        nodes = self._nodes(list(range(100, 0, -1)))
        blocks = layout(nodes, (0, 0, 400, 200), max_blocks=10)
        self.assertEqual(len(blocks), 10)
        self.assertIsNone(blocks[-1].node)
        self.assertTrue(blocks[-1].label.startswith("其他"))
        self.assertAlmostEqual(sum(b.area for b in blocks), 400 * 200, delta=1e-6)

    def test_zero_sizes_ignored(self):
        nodes = self._nodes([0, 0, 10])
        blocks = layout(nodes, (0, 0, 100, 100))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].label, "d2")

    def test_deterministic(self):
        nodes = self._nodes([10, 20, 30, 40])
        a = layout(nodes, (0, 0, 300, 200))
        b = layout(nodes, (0, 0, 300, 200))
        self.assertEqual([(x.x, x.y, x.w, x.h) for x in a],
                         [(x.x, x.y, x.w, x.h) for x in b])


if __name__ == "__main__":
    unittest.main(verbosity=2)
