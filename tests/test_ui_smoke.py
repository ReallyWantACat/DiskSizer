"""界面冒烟测试：真实创建 Tk 窗口，程序化点击方块、下钻、过滤。

需要一个可用的桌面会话；用临时目录构造已知大小的树，断言数字与交互行为。
"""

from __future__ import annotations

import gc
import os
import shutil
import sys
import tempfile
import time
import tkinter as tk
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from disksizer.ui import App

MB = 1024 * 1024


def make_file(path: str, size: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)


class _Evt:
    def __init__(self, x: float, y: float) -> None:
        self.x = int(x)
        self.y = int(y)


class UiSmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="disksizer_test_")
        # a = 3 MB + sub 4 MB, b = 2 MB, c = 1 MB  → 总计 10 MB
        make_file(os.path.join(self.tmp, "a", "big.bin"), 3 * MB)
        make_file(os.path.join(self.tmp, "a", "sub", "deeper.bin"), 4 * MB)
        make_file(os.path.join(self.tmp, "b", "mid.bin"), 2 * MB)
        make_file(os.path.join(self.tmp, "c", "small.bin"), 1 * MB)

        try:
            self.win = tk.Tk()
        except tk.TclError as exc:  # pragma: no cover
            self.skipTest(f"没有可用的图形会话：{exc}")
        self.win.geometry("1100x700+40+40")
        self.win.update()
        self.app = App(self.win, self.tmp)

        deadline = time.time() + 30
        while self.app.scanning and time.time() < deadline:
            self.win.update()
            time.sleep(0.02)
        self.win.update()
        self.assertFalse(self.app.scanning, "扫描超时")

    def tearDown(self) -> None:
        try:
            self.app.cancel.set()
            # 等后台扫描线程退出，避免它在解释器关闭时才释放 Tk 对象
            for _ in range(100):
                if not self.app.scanning:
                    break
                self.win.update()
                time.sleep(0.02)
            self.win.destroy()
        except Exception:
            pass
        # 在主线程上回收，避免 "Tcl_AsyncDelete: async handler deleted by the wrong thread"
        gc.collect()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------------
    def test_scan_totals(self):
        root = self.app.root_node
        self.assertIsNotNone(root)
        self.assertEqual(root.size, 10 * MB)
        self.assertEqual(root.files, 4)
        self.assertEqual(root.dirs, 4)  # a, a/sub, b, c
        self.assertEqual([c.name for c in root.children], ["a", "b", "c"])

    def test_tree_rows(self):
        rows = self.app.tree.get_children()
        self.assertEqual(len(rows), 3)
        values = [self.app.tree.item(r, "values") for r in rows]
        self.assertEqual(values[0][0], "7.00 MB")   # a: 3 + 4
        self.assertEqual(values[1][0], "2.00 MB")
        self.assertEqual(values[2][0], "1.00 MB")

    def test_treemap_blocks_and_click(self):
        self.assertGreaterEqual(len(self.app.blocks), 3)
        block = next(b for b in self.app.blocks if b.label == "a")
        ev = _Evt(block.x + block.w / 2, block.y + block.h / 2)
        self.assertIs(self.app._hit(ev.x, ev.y), block)

        self.app._on_canvas_click(ev)
        self.win.update()
        self.assertIsNotNone(self.app.selected)
        self.assertEqual(self.app.selected.name, "a")
        self.assertIn("a", self.app.lbl_path.cget("text"))
        self.assertIn("7.00 MB", self.app.lbl_stats.cget("text"))

    def test_drill_down_and_back(self):
        block = next(b for b in self.app.blocks if b.label == "a")
        ev = _Evt(block.x + block.w / 2, block.y + block.h / 2)
        self.app._on_canvas_double(ev)
        self.win.update()
        self.assertEqual(self.app.current.name, "a")

        names = [self.app.tree.item(r, "text").strip() for r in self.app.tree.get_children()]
        self.assertIn("sub", names)

        self.app._go_up()
        self.win.update()
        self.assertEqual(self.app.current.name, os.path.basename(self.tmp))

    def test_size_filter(self):
        self.app.cmb_size.set("≥ 500 MB")
        self.app._on_size_filter()
        self.win.update()
        # 10 MB 的树，过滤 500 MB 之后一个都不剩
        self.assertEqual(len(self.app.tree.get_children()), 0)

        self.app.cmb_size.set("≥ 2 MB")
        self.app.min_size = 2 * MB
        self.app._refresh_list()
        self.win.update()
        rows = [self.app.tree.item(r, "text").strip() for r in self.app.tree.get_children()]
        self.assertEqual(rows, ["a", "b"])

    def test_text_filter(self):
        self.app.entry_filter.insert(0, "b")
        self.app._on_filter_changed()
        self.win.update()
        rows = [self.app.tree.item(r, "text").strip() for r in self.app.tree.get_children()]
        self.assertEqual(rows, ["b"])

    def test_detach_recomputes_ancestors(self):
        root = self.app.root_node
        node = next(c for c in root.children if c.name == "c")
        self.app._detach(node)
        self.assertEqual(root.size, 9 * MB)
        self.assertEqual(root.files, 3)
        self.assertEqual([c.name for c in root.children], ["a", "b"])

    # ------------------------------------------------------------------ 驱动器
    def test_drive_selector_present(self):
        drives = self.app.drives
        self.assertGreaterEqual(len(drives), 1)
        values = [str(v) for v in self.app.cmb_drive.cget("values")]
        self.assertEqual(len(values), len(drives))
        self.assertIn("剩余", values[0])

        idx = self.app.cmb_drive.current()
        self.assertGreaterEqual(idx, 0)
        # 当前扫描的目录所在的盘应该被选中
        letter = os.path.splitdrive(self.tmp)[0].upper()
        self.assertEqual(drives[idx].letter, letter)

    def test_drive_switch_requests_scan(self):
        if len(self.app.drives) < 2:
            self.skipTest("只有一个盘")
        calls = []
        original = self.app.start_scan
        self.app.start_scan = lambda p: calls.append(p)  # type: ignore[assignment]
        try:
            self.app.cmb_drive.current(1)
            self.app._on_drive_change()
        finally:
            self.app.start_scan = original  # type: ignore[assignment]
        self.assertEqual(calls, [self.app.drives[1].root])


if __name__ == "__main__":
    unittest.main(verbosity=2)
