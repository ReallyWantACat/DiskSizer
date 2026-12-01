"""DiskSizer —— 重复文件检测。

思路（先便宜后昂贵，避免对全盘做哈希）：
1. 遍历收集 >= min_size 的文件，按大小分组；
2. 只有同大小且数量 > 1 的才进入候选；
3. 先算前 64 KB 的 BLAKE2b，仍撞车再算全文件；
4. 按「可省空间」排序。
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Iterator, Optional

from .scanner import IS_WINDOWS, FILE_ATTRIBUTE_REPARSE_POINT, long_path, short_path

PARTIAL = 64 * 1024
CHUNK = 1024 * 1024


@dataclass
class DupGroup:
    size: int
    files: list[str]
    digest: str = ""          # 内容指纹（BLAKE2b 前 10 位十六进制），用于展示

    @property
    def wasted(self) -> int:
        """删掉多余副本能省下的空间。"""
        return self.size * (len(self.files) - 1)

    @property
    def name(self) -> str:
        """这一组里文件的名字（同名才可能成组，取第一个即可）。"""
        return os.path.basename(self.files[0]) if self.files else ""


def _iter_files(root: str) -> Iterator[tuple[str, int]]:
    """遍历文件，跳过 junction / 符号链接目录。"""
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(long_path(d)) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if e.is_symlink():
                                continue
                            st = e.stat(follow_symlinks=False)
                            if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                                continue
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            yield short_path(e.path), e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue


def _digest(path: str, full: bool) -> bytes:
    h = hashlib.blake2b(digest_size=16)
    with open(long_path(path), "rb") as f:
        if not full:
            h.update(f.read(PARTIAL))
        else:
            while True:
                b = f.read(CHUNK)
                if not b:
                    break
                h.update(b)
    return h.digest()


def find_duplicates(
    root: str,
    min_size: int = 1024 * 1024,
    progress_cb: Optional[Callable[[int, int, str, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> list[DupGroup]:
    """返回按可省空间降序排列的重复文件组。

    ``progress_cb(done, total, phase, unit)``：
      * unit="files" 时按文件计数，total=0 表示总量未知；
      * unit="bytes" 时按字节，用于全文件校验阶段（读盘最慢的一段）。
    """
    cancel = cancel_event or threading.Event()
    last_emit = [0.0]

    def report(done: int, total: int, phase: str, unit: str = "files") -> None:
        if not progress_cb:
            return
        now = time.monotonic()
        # 节流：同一阶段最多 12 次/秒，避免刷屏；首尾必发
        if done not in (0, total) and now - last_emit[0] < 0.08:
            return
        last_emit[0] = now
        try:
            progress_cb(done, total, phase, unit)
        except Exception:
            pass

    # 1. 按大小分组
    by_size: dict[int, list[str]] = defaultdict(list)
    seen = 0
    for path, size in _iter_files(root):
        if cancel.is_set():
            return []
        seen += 1
        if seen == 1 or seen % 5000 == 0:
            report(seen, 0, "收集文件")
        if size >= min_size:
            by_size[size].append(path)

    cand = {s: p for s, p in by_size.items() if len(p) > 1}
    if not cand:
        return []

    total_cand = sum(len(p) for p in cand.values())
    done = 0

    # 2. 前 64 KB 指纹
    by_partial: dict[tuple[int, bytes], list[str]] = defaultdict(list)
    for size, paths in cand.items():
        for p in paths:
            if cancel.is_set():
                return []
            done += 1
            report(done, total_cand, "比对头部")
            try:
                by_partial[(size, _digest(p, full=False))].append(p)
            except OSError:
                continue

    # 3. 全文件指纹：只有头部撞车的才走到这里，但可能要读好几个 GB
    pending = [(size, paths) for (size, _), paths in by_partial.items() if len(paths) > 1]
    total_bytes = sum(size * len(paths) for size, paths in pending)
    done_bytes = 0
    if total_bytes:
        report(0, total_bytes, "全文件校验", "bytes")

    groups: list[DupGroup] = []
    for size, paths in pending:
        by_full: dict[bytes, list[str]] = defaultdict(list)
        for p in paths:
            if cancel.is_set():
                return []
            h = hashlib.blake2b(digest_size=16)
            try:
                with open(long_path(p), "rb") as f:
                    while True:
                        chunk = f.read(CHUNK)
                        if not chunk:
                            break
                        h.update(chunk)
                        done_bytes += len(chunk)
                        report(min(done_bytes, total_bytes), total_bytes, "全文件校验", "bytes")
            except OSError:
                done_bytes += size
                report(min(done_bytes, total_bytes), total_bytes, "全文件校验", "bytes")
                continue
            by_full[h.digest()].append(p)

        for dg, ps in by_full.items():
            if len(ps) > 1:
                groups.append(DupGroup(size=size, files=sorted(ps), digest=dg.hex()[:10]))

    if total_bytes:
        report(total_bytes, total_bytes, "全文件校验", "bytes")

    groups.sort(key=lambda g: g.wasted, reverse=True)
    return groups
