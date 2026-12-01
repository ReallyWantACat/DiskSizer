"""路径分类的单元测试。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from disksizer.classify import CLOUD, OTHER, SYSTEM, USER, classify_group, classify_path


class ClassifyPathTest(unittest.TestCase):
    def test_user_data(self):
        cases = [
            r"C:\Users\s2020\Downloads\SOTP\a.zip",
            r"C:\Users\s2020\Desktop\a.txt",
            r"C:\Users\s2020\Documents\a.docx",
            r"C:\Users\s2020\Pictures\a.jpg",
            r"C:\Users\s2020\Videos\a.mp4",
            r"C:\Users\s2020\Music\a.mp3",
        ]
        for p in cases:
            self.assertIs(classify_path(p), USER, p)

    def test_system(self):
        cases = [
            r"C:\Program Files\MATLAB\a.dll",
            r"C:\Program Files (x86)\Microsoft\Copilot\a.bin",
            r"C:\Windows\System32\a.dll",
            r"C:\ProgramData\a\b.bin",
            r"C:\Users\s2020\AppData\Local\a\b.bin",
            r"C:\$Recycle.Bin\a.bin",
        ]
        for p in cases:
            self.assertIs(classify_path(p), SYSTEM, p)

    def test_cloud(self):
        self.assertIs(classify_path(r"C:\Users\s2020\OneDrive\Documents\a.docx"), CLOUD)
        self.assertIs(classify_path(r"C:\Users\s2020\OneDrive - Corp\Desktop\a.txt"), CLOUD)

    def test_other(self):
        cases = [
            r"C:\work\a.bin",
            r"C:\Users\s2020\Saved Games\暗区突围\a.sav",
            r"C:\styles\a.png",
        ]
        for p in cases:
            self.assertIs(classify_path(p), OTHER, p)

    def test_case_insensitive(self):
        self.assertIs(classify_path(r"c:\program files\x\a.dll"), SYSTEM)
        self.assertIs(classify_path(r"C:\USERS\s2020\DOWNLOADS\a.zip"), USER)


class ClassifyGroupTest(unittest.TestCase):
    def test_all_user_is_safe(self):
        g = [r"C:\Users\s2020\Downloads\a.zip", r"C:\Users\s2020\Desktop\a.zip"]
        self.assertIs(classify_group(g), USER)
        self.assertTrue(USER.safe_to_delete)

    def test_any_system_blocks(self):
        g = [r"C:\Users\s2020\Downloads\a.zip", r"C:\Program Files\x\a.zip"]
        self.assertIs(classify_group(g), SYSTEM)
        self.assertFalse(SYSTEM.safe_to_delete)

    def test_cloud_blocks(self):
        g = [r"C:\Users\s2020\Downloads\a.zip", r"C:\Users\s2020\OneDrive\a.zip"]
        self.assertIs(classify_group(g), CLOUD)

    def test_mixed_user_and_other(self):
        g = [r"C:\Users\s2020\Downloads\a.zip", r"C:\work\a.zip"]
        self.assertIs(classify_group(g), OTHER)

    def test_empty(self):
        self.assertIs(classify_group([]), OTHER)


if __name__ == "__main__":
    unittest.main(verbosity=2)
