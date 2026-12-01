"""DiskSizer —— 与系统交互的小工具。"""

from __future__ import annotations

import os
import subprocess
import sys


def open_folder(path: str) -> None:
    """用资源管理器打开目录。

    打包成 exe 后 ``os.startfile``（走 ShellExecute）可能返回 WinError 5，
    所以这里按「ShellExecute → explorer.exe → cmd start」逐级回退。
    """
    if not os.path.isdir(path):
        raise FileNotFoundError(path)

    target = os.path.normpath(path)
    problems: list[str] = []

    try:
        os.startfile(target)  # type: ignore[attr-defined]
        return
    except OSError as exc:
        problems.append(f"ShellExecute 失败：{exc}")

    try:
        subprocess.Popen(["explorer.exe", target])
        return
    except OSError as exc:
        problems.append(f"explorer.exe 失败：{exc}")

    try:
        subprocess.Popen(["cmd", "/c", "start", "", target], shell=False)
        return
    except OSError as exc:
        problems.append(f"cmd start 失败：{exc}")

    raise OSError("\n".join(problems))


def reveal(path: str) -> None:
    """在资源管理器里定位该目录。"""
    target = os.path.normpath(path)
    try:
        subprocess.Popen(["explorer.exe", "/select,", target])
    except OSError:
        subprocess.Popen(["explorer.exe", os.path.dirname(target)])


def trash(path: str) -> None:
    """移入回收站（可恢复）。"""
    from send2trash import send2trash

    send2trash(path)


def is_admin() -> bool:
    if sys.platform != "win32":
        return os.geteuid() == 0  # type: ignore[attr-defined]
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def disk_usage(path: str):
    """返回 (total, used, free)，失败时返回 None。"""
    import shutil

    try:
        return shutil.disk_usage(path)
    except OSError:
        return None
