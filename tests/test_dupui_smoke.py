"""重复文件窗口的分类与默认勾选测试。"""

from __future__ import annotations

import gc
import os
import shutil
import sys
import time
import tkinter as tk
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from disksizer.dupui import DupWindow

MB = 1024 * 1024
USER_ROOT = os.path.join(os.path.expanduser("~"), "Downloads", "_disksizer_duptest")


def make(path: str, size: int, seed: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    body = (seed * (size // len(seed) + 1))[:size]
    with open(path, "wb") as f:
        f.write(body)


def pump(win: tk.Misc, cond, timeout: float = 40.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        win.update()
        if cond():
            return True
        time.sleep(0.02)
    return False


class DupWindowTest(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.win = tk.Tk()
        except tk.TclError as exc:  # pragma: no cover
            self.skipTest(f"没有图形会话：{exc}")
        self.win.geometry("900x600+50+50")
        self.win.update()
        self.dlg = None

    def tearDown(self) -> None:
        try:
            if self.dlg is not None:
                self.dlg.cancel.set()
                self.dlg.destroy()
            self.win.destroy()
        except Exception:
            pass
        # 在主线程回收 Tk 对象，避免解释器退出时报 Tcl_AsyncDelete
        gc.collect()
        shutil.rmtree(USER_ROOT, ignore_errors=True)

    def _open(self, root: str) -> DupWindow:
        self.dlg = DupWindow(self.win, root)
        ok = pump(self.win, lambda: self.dlg.finished)
        self.assertTrue(ok, "查重超时")
        return self.dlg

    # ------------------------------------------------------------------
    def test_user_data_group_is_default_and_preselected(self):
        make(os.path.join(USER_ROOT, "a", "same.bin"), 2 * MB, b"A")
        make(os.path.join(USER_ROOT, "b", "same_copy.bin"), 2 * MB, b"A")

        d = self._open(USER_ROOT)
        # 默认筛选「仅可删」，应能看到这一组
        self.assertEqual(len(d.tree.get_children()), 1)
        row = d.tree.get_children()[0]
        values = d.tree.item(row, "values")
        self.assertEqual(values[0], "可删")

        # 选中后默认勾选除第一个外的副本
        d.tree.selection_set(row)
        d._on_select()
        self.win.update()
        self.assertEqual(len(d.files), 2)
        self.assertEqual(len(d.listbox.curselection()), 1)
        self.assertEqual(d.listbox.curselection()[0], 1)
        self.assertEqual(str(d.btn_del.cget("state")), "normal")

    def test_system_location_not_shown_by_default(self):
        # 临时目录位于 AppData 下，会被判为「不要动」
        import tempfile

        tmp = tempfile.mkdtemp(prefix="disksizer_sysdup_")
        try:
            make(os.path.join(tmp, "a", "x.bin"), 2 * MB, b"Z")
            make(os.path.join(tmp, "b", "y.bin"), 2 * MB, b"Z")

            d = self._open(tmp)
            self.assertEqual(d.cats[0].key, "system")
            # 默认「仅可删」→ 不显示
            self.assertEqual(len(d.tree.get_children()), 0)

            # 切到「全部」→ 显示，且标为不要动、不预选
            d.cmb_filter.set("全部")
            d._fill_tree()
            self.win.update()
            self.assertEqual(len(d.tree.get_children()), 1)
            row = d.tree.get_children()[0]
            self.assertEqual(d.tree.item(row, "values")[0], "不要动")
            d.cmb_filter.set("不要动")
            d._fill_tree()
            self.win.update()
            self.assertEqual(len(d.tree.get_children()), 1)

            d.tree.selection_set(d.tree.get_children()[0])
            d._on_select()
            self.win.update()
            self.assertEqual(len(d.listbox.curselection()), 0, "非用户数据组不应预选")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_summary_counts(self):
        make(os.path.join(USER_ROOT, "a", "same.bin"), 2 * MB, b"Q")
        make(os.path.join(USER_ROOT, "b", "same_copy.bin"), 2 * MB, b"Q")
        d = self._open(USER_ROOT)
        text = d.lbl_summary.cget("text")
        self.assertIn("可删 1 组", text)
        self.assertIn("不要动 0 组", text)

    def test_pick_shows_full_path(self):
        make(os.path.join(USER_ROOT, "a", "same.bin"), 2 * MB, b"P")
        make(os.path.join(USER_ROOT, "b", "same_copy.bin"), 2 * MB, b"P")
        d = self._open(USER_ROOT)
        row = d.tree.get_children()[0]
        d.tree.selection_set(row)
        d._on_select()
        self.win.update()

        d.listbox.selection_clear(0, "end")
        d.listbox.selection_set(0)
        d._on_pick()
        self.assertIn(d.files[0], d.lbl_pick.cget("text"))

        d.listbox.selection_set(1)
        d._on_pick()
        self.assertIn("2 个", d.lbl_pick.cget("text"))

    def test_group_header_mentions_digest(self):
        make(os.path.join(USER_ROOT, "a", "same.bin"), 2 * MB, b"R")
        make(os.path.join(USER_ROOT, "b", "same_copy.bin"), 2 * MB, b"R")
        d = self._open(USER_ROOT)
        row = d.tree.get_children()[0]
        d.tree.selection_set(row)
        d._on_select()
        self.win.update()
        head = d.lbl_group.cget("text")
        self.assertIn("内容完全相同", head)
        self.assertIn("指纹", head)
        self.assertRegex(head, r"指纹 [0-9a-f]{10}")

    def test_filter_controls_visible(self):
        """筛选下拉必须真的显示出来，不能被说明文字挤掉。"""
        make(os.path.join(USER_ROOT, "a", "same.bin"), 2 * MB, b"W")
        make(os.path.join(USER_ROOT, "b", "same_copy.bin"), 2 * MB, b"W")
        d = self._open(USER_ROOT)
        self.win.update()
        for widget, name in ((d.cmb_filter, "显示筛选"), (d.cmb, "最小文件"), (d.btn_start, "重新查找")):
            self.assertTrue(widget.winfo_ismapped(), f"{name} 没有显示")
            self.assertGreater(widget.winfo_width(), 20, f"{name} 宽度异常")
        self.assertEqual(d.cmb_filter.get(), "仅可删")


if __name__ == "__main__":
    unittest.main(verbosity=2)
