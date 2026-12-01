"""DiskSizer —— 重复文件的位置分类。

删文件的安全性主要取决于「它在哪」，而不是「它有多大」。这里把路径分成四类：

* ``user``   用户自己的数据目录（下载/桌面/文档/图片/视频/音乐）→ 建议删除
* ``cloud``  云同步目录（OneDrive）→ 删除会同步到云端，谨慎
* ``system`` 程序与系统目录（Program Files / Windows / AppData / ProgramData）→ 不要动
* ``other``  其他位置（自建目录、游戏存档等）→ 自行判断
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Iterable

USER_SUBDIRS = {
    "downloads",
    "desktop",
    "documents",
    "pictures",
    "videos",
    "music",
}

SYSTEM_ROOTS = {
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "$recycle.bin",
    "system volume information",
    "recovery",
    "perflogs",
    "inetpub",
    "xboxgames",
}


@dataclass(frozen=True)
class Category:
    key: str
    label: str          # 列表里显示的建议
    detail: str         # 说明
    safe_to_delete: bool


USER = Category("user", "可删", "用户数据目录，通常是副本", True)
CLOUD = Category("cloud", "云同步", "会同步删除到云端，谨慎", False)
SYSTEM = Category("system", "不要动", "程序/系统目录，删了可能让软件报错", False)
OTHER = Category("other", "其他", "非标准位置，需自行判断", False)

ALL = {c.key: c for c in (USER, CLOUD, SYSTEM, OTHER)}


def _parts(path: str) -> list[str]:
    norm = os.path.normpath(path)
    drive, rest = os.path.splitdrive(norm)
    bits = [b for b in rest.split(os.sep) if b]
    return [drive.rstrip(":")] + bits if drive else bits


def classify_path(path: str) -> Category:
    """给单个路径归类。"""
    parts = _parts(path)
    lowered = [p.lower() for p in parts]

    # 云同步优先：C:\Users\x\OneDrive\... 或 "OneDrive - 公司名"
    if any(p.startswith("onedrive") for p in lowered):
        return CLOUD

    # 跳过盘符
    idx = 1 if parts and len(parts[0]) == 1 else 0
    rest = lowered[idx:]

    if not rest:
        return OTHER

    top = rest[0]

    if top in SYSTEM_ROOTS:
        return SYSTEM

    if top == "users":
        # C:\Users\<name>\<sub>
        if len(rest) >= 3:
            sub = rest[2]
            if sub in USER_SUBDIRS:
                return USER
            if sub == "appdata":
                return SYSTEM
        return OTHER

    return OTHER


def classify_group(files: Iterable[str]) -> Category:
    """整组的建议：只要碰到程序/系统目录，就整组标记为「不要动」。"""
    cats = [classify_path(f) for f in files]
    if not cats:
        return OTHER
    keys = {c.key for c in cats}

    if "system" in keys:
        return SYSTEM
    if "cloud" in keys:
        return CLOUD
    if keys == {"user"}:
        return USER
    return OTHER
