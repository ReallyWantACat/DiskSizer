"""重复文件检测的单元测试。"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from disksizer.dupfind import find_duplicates

MB = 1024 * 1024


def make(path: str, size: int, seed: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    body = (seed * (size // len(seed) + 1))[:size]
    with open(path, "wb") as f:
        f.write(body)


class DupFindTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="disksizer_dup_")
        # 两个同内容 2 MB 文件
        make(os.path.join(self.tmp, "a", "one.bin"), 2 * MB, b"A")
        make(os.path.join(self.tmp, "b", "two.bin"), 2 * MB, b"A")
        # 同大小但内容不同
        make(os.path.join(self.tmp, "c", "three.bin"), 2 * MB, b"B")
        # 不同大小
        make(os.path.join(self.tmp, "d", "four.bin"), 3 * MB, b"C")
        # 小于阈值，应被忽略
        make(os.path.join(self.tmp, "e", "tiny.bin"), 1024, b"D")
        make(os.path.join(self.tmp, "e", "tiny2.bin"), 1024, b"D")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_finds_exact_duplicates(self):
        groups = find_duplicates(self.tmp, min_size=1 * MB)
        self.assertEqual(len(groups), 1)
        g = groups[0]
        self.assertEqual(g.size, 2 * MB)
        self.assertEqual(len(g.files), 2)
        names = sorted(os.path.basename(p) for p in g.files)
        self.assertEqual(names, ["one.bin", "two.bin"])
        self.assertEqual(g.wasted, 2 * MB)

    def test_respects_min_size(self):
        groups = find_duplicates(self.tmp, min_size=1)
        names = sorted(
            os.path.basename(p) for g in groups for p in g.files
        )
        self.assertIn("tiny.bin", names)
        self.assertIn("tiny2.bin", names)

    def test_progress_and_cancel(self):
        events = []
        find_duplicates(self.tmp, min_size=1,
                        progress_cb=lambda d, t, p, u: events.append((p, u, d, t)))
        phases = {p for p, _, _, _ in events}
        self.assertIn("收集文件", phases)
        self.assertIn("比对头部", phases)
        self.assertIn("全文件校验", phases, "重复文件必须触发全文件校验阶段")

        byte_events = [(d, t) for p, u, d, t in events if u == "bytes"]
        self.assertTrue(byte_events, "全文件校验应按字节报告进度")
        done, total = byte_events[-1]
        self.assertEqual(done, total)
        self.assertGreater(total, 0)
        # 进度单调不减
        self.assertEqual(byte_events, sorted(byte_events))

        import threading

        ev = threading.Event()
        ev.set()
        self.assertEqual(find_duplicates(self.tmp, min_size=1, cancel_event=ev), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
