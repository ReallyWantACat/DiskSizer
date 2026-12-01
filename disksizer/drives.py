"""DiskSizer —— 驱动器枚举与「上次选择」记忆。"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from typing import Optional

import psutil

from .model import format_size


@dataclass(frozen=True)
class DriveInfo:
    letter: str      # "C:"
    root: str        # "C:\\"
    total: int
    used: int
    free: int

    @property
    def label(self) -> str:
        return f"{self.letter}  剩余 {format_size(self.free)} / {format_size(self.total)}"


def _system_letter() -> str:
    return (os.environ.get("SystemDrive") or "C:").upper()


def list_drives() -> list[DriveInfo]:
    """列出可清理的本地磁盘（跳过光驱和读不到容量的）。"""
    try:
        parts = psutil.disk_partitions(all=False)
    except Exception:
        parts = []

    out: list[DriveInfo] = []
    seen: set[str] = set()

    for p in parts:
        device = p.device or ""
        letter = device[:2].upper()
        if len(device) < 2 or not letter.endswith(":"):
            continue
        if letter in seen:
            continue
        if "cdrom" in (p.opts or "").lower():
            continue
        try:
            usage = shutil.disk_usage(device)
        except OSError:
            continue
        if usage.total <= 0:
            continue
        seen.add(letter)
        out.append(
            DriveInfo(
                letter=letter,
                root=os.path.abspath(device),
                total=usage.total,
                used=usage.used,
                free=usage.free,
            )
        )

    out.sort(key=lambda d: (d.letter != _system_letter(), d.letter))
    return out


# ------------------------------------------------------------------ 配置
def _config_path(config_dir: Optional[str] = None) -> str:
    base = config_dir or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "DiskSizer"
    )
    return os.path.join(base, "config.json")


def load_last_drive(config_dir: Optional[str] = None) -> Optional[str]:
    try:
        with open(_config_path(config_dir), "r", encoding="utf-8") as f:
            data = json.load(f)
        value = data.get("last_drive")
        return value if isinstance(value, str) and value else None
    except Exception:
        return None


def save_last_drive(root: str, config_dir: Optional[str] = None) -> None:
    path = _config_path(config_dir)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"last_drive": root}, f, ensure_ascii=False)
    except Exception:
        pass


def default_root(config_dir: Optional[str] = None) -> str:
    """启动时用哪个盘：优先上次的，其次系统盘，最后 C:\\。"""
    drives = list_drives()
    letters = {d.root.upper() for d in drives}

    last = load_last_drive(config_dir)
    if last and os.path.isdir(last) and last.upper() in letters:
        return last

    for d in drives:
        if d.letter == _system_letter():
            return d.root
    if drives:
        return drives[0].root
    return "C:\\"
