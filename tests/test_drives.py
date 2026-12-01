"""驱动器枚举与配置记忆的单元测试。"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from disksizer.drives import (
    default_root,
    list_drives,
    load_last_drive,
    save_last_drive,
)


class ListDrivesTest(unittest.TestCase):
    def test_returns_local_drives(self):
        drives = list_drives()
        self.assertGreaterEqual(len(drives), 1)
        for d in drives:
            self.assertTrue(d.letter.endswith(":"), d.letter)
            self.assertTrue(d.letter.endswith(":") and len(d.letter) == 2)
            self.assertGreater(d.total, 0)
            self.assertGreaterEqual(d.used, 0)
            self.assertGreaterEqual(d.free, 0)
            self.assertLessEqual(d.used + d.free, d.total + 1)

    def test_system_drive_first(self):
        drives = list_drives()
        system = (os.environ.get("SystemDrive") or "C:").upper()
        if any(d.letter == system for d in drives):
            self.assertEqual(drives[0].letter, system)

    def test_label(self):
        d = list_drives()[0]
        self.assertIn("剩余", d.label)
        self.assertIn(d.letter, d.label)


class ConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="disksizer_cfg_")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_save_and_load(self):
        self.assertIsNone(load_last_drive(self.tmp))
        save_last_drive("D:\\", self.tmp)
        self.assertEqual(load_last_drive(self.tmp), "D:\\")

    def test_overwrite(self):
        save_last_drive("C:\\", self.tmp)
        save_last_drive("D:\\", self.tmp)
        self.assertEqual(load_last_drive(self.tmp), "D:\\")

    def test_corrupt_config_is_ignored(self):
        path = os.path.join(self.tmp, "config.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertIsNone(load_last_drive(self.tmp))

    def test_default_root_uses_last_drive(self):
        drives = list_drives()
        target = drives[-1].root
        save_last_drive(target, self.tmp)
        self.assertEqual(default_root(self.tmp).upper(), os.path.abspath(target).upper())

    def test_default_root_ignores_missing_drive(self):
        save_last_drive("Z:\\", self.tmp)
        root = default_root(self.tmp)
        self.assertTrue(os.path.isdir(root))
        self.assertNotEqual(root.upper(), "Z:\\")


if __name__ == "__main__":
    unittest.main(verbosity=2)
