"""DiskSizer —— 并行磁盘扫描器。

设计要点
--------
* 后序聚合：每个目录先统计直属文件，子目录完成后把总量累加给父级。
* 线程池 + 队列：32 核机器上开 16~24 个 worker，目录任务动态分发，
  不用递归，天然避免深层目录爆栈。
* 跳过 reparse point（junction / 符号链接），避免 ``C:\\Documents and Settings``
  这类链接被重复计算甚至死循环。
* 长路径：Windows MAX_PATH 260 限制，访问时统一加 ``\\\\?\\`` 前缀，对外仍用短路径。
* 容错：``System Volume Information``、其他用户目录会抛 PermissionError，
  只计数 + 记录，绝不打断整盘扫描。
* 内存：只记录 >= 5 MB 的单个文件（百万级小文件不进内存）。
"""

from __future__ import annotations

import os
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

IS_WINDOWS = os.name == "nt"

# 只把这些大小的文件记进内存，用于「最大文件」列表；小文件只计数量。
MIN_FILE_RECORD = 5 * 1024 * 1024

FILE_ATTRIBUTE_REPARSE_POINT = 0x400

MAX_ERROR_SAMPLES = 100


def long_path(p: str) -> str:
    """给路径加 Windows 长路径前缀，突破 260 字符限制。"""
    if not IS_WINDOWS:
        return p
    if p.startswith("\\\\?\\"):
        return p
    if p.startswith("\\\\"):
        return "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + p


def short_path(p: str) -> str:
    """去掉长路径前缀，得到给人看的路径。"""
    if not IS_WINDOWS:
        return p
    if p.startswith("\\\\?\\UNC\\"):
        return "\\\\" + p[8:]
    if p.startswith("\\\\?\\"):
        return p[4:]
    return p


@dataclass
class Node:
    """一个目录节点。"""

    name: str
    path: str
    parent: Optional["Node"] = field(default=None, repr=False)

    # 直属文件
    own_size: int = 0
    own_files: int = 0

    # 聚合后总量（自己 + 所有子目录）
    size: int = 0
    files: int = 0
    dirs: int = 0

    children: list["Node"] = field(default_factory=list)
    top_files: list[tuple[int, str]] = field(default_factory=list)  # (字节, 文件名)

    # ---- 便捷属性 ----
    @property
    def depth(self) -> int:
        d, n = 0, self.parent
        while n is not None:
            d += 1
            n = n.parent
        return d

    def ancestors(self) -> list["Node"]:
        out, n = [], self
        while n is not None:
            out.append(n)
            n = n.parent
        return list(reversed(out))

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"<Node {self.name!r} {self.size} bytes>"


@dataclass
class ScanStats:
    files: int = 0
    dirs: int = 0
    bytes: int = 0
    elapsed: float = 0.0
    errors: int = 0                 # 读不了的条目数
    junctions: int = 0              # 跳过的 reparse point 数
    inaccessible: list[str] = field(default_factory=list)   # 无权限目录样本


class Scanner:
    """把一棵目录树扫成一个 Node 树。"""

    def __init__(
        self,
        root: str,
        workers: Optional[int] = None,
        progress_cb: Optional[Callable[[int, int, float], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        record_min: int = MIN_FILE_RECORD,
    ) -> None:
        self.root_path = os.path.abspath(root)
        self.progress_cb = progress_cb
        self.cancel = cancel_event or threading.Event()
        self.record_min = record_min

        if workers is None:
            workers = max(4, min(24, (os.cpu_count() or 8)))
        self.workers = workers

        self._q: "queue.Queue[Optional[Node]]" = queue.Queue()
        self._lock = threading.Lock()
        self._pending = 0
        self._done = threading.Event()

        self._files = 0
        self._bytes = 0
        self.stats = ScanStats()
        self._t0 = 0.0

    # ------------------------------------------------------------------ 公开
    def run(self) -> tuple[Node, ScanStats]:
        if not os.path.isdir(self.root_path):
            raise NotADirectoryError(f"不是有效目录：{self.root_path}")

        name = os.path.basename(self.root_path.rstrip("\\/")) or self.root_path
        root = Node(name=name, path=self.root_path)

        self._t0 = time.perf_counter()
        self._pending = 1
        self._q.put(root)

        monitor = None
        if self.progress_cb is not None:
            monitor = threading.Thread(target=self._monitor, daemon=True)
            monitor.start()

        threads = [
            threading.Thread(target=self._worker, daemon=True) for _ in range(self.workers)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self._done.set()
        if monitor is not None:
            monitor.join(timeout=1.0)

        self._aggregate(root)

        self.stats.elapsed = time.perf_counter() - self._t0
        self.stats.files = root.files
        self.stats.dirs = root.dirs
        self.stats.bytes = root.size
        return root, self.stats

    # ------------------------------------------------------------------ 内部
    def _monitor(self) -> None:
        while not self._done.wait(0.2):
            try:
                self.progress_cb(self._files, self._bytes, time.perf_counter() - self._t0)  # type: ignore[misc]
            except Exception:
                pass

    def _worker(self) -> None:
        while True:
            if self.cancel.is_set():
                return
            try:
                node = self._q.get(timeout=0.2)
            except queue.Empty:
                with self._lock:
                    if self._pending == 0:
                        return
                continue
            if node is None:
                return
            try:
                self._scan_one(node)
            except Exception:  # 最后一道防线：单个目录出错不能拖垮整盘
                with self._lock:
                    self.stats.errors += 1
            finally:
                with self._lock:
                    self._pending -= 1
                    finished = self._pending == 0
                if finished:
                    for _ in range(self.workers):
                        self._q.put(None)

    def _scan_one(self, node: Node) -> None:
        own_size = 0
        own_files = 0
        subdir_names: list[str] = []
        big_files: list[tuple[int, str]] = []
        errors = 0
        junctions = 0

        lp = long_path(node.path)
        try:
            with os.scandir(lp) as it:
                for entry in it:
                    if self.cancel.is_set():
                        break
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            # 符号链接目录直接跳过；junction 由属性位兜底
                            if entry.is_symlink():
                                junctions += 1
                                continue
                            st = entry.stat(follow_symlinks=False)
                            attrs = getattr(st, "st_file_attributes", 0)
                            if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
                                junctions += 1
                                continue
                            subdir_names.append(entry.name)
                        else:
                            st = entry.stat(follow_symlinks=False)
                            size = st.st_size
                            own_size += size
                            own_files += 1
                            if size >= self.record_min:
                                big_files.append((size, entry.name))
                    except OSError:
                        errors += 1
        except PermissionError:
            with self._lock:
                if len(self.stats.inaccessible) < MAX_ERROR_SAMPLES:
                    self.stats.inaccessible.append(node.path)
                self.stats.errors += 1
            return
        except OSError:
            with self._lock:
                self.stats.errors += 1
            return

        node.own_size = own_size
        node.own_files = own_files
        big_files.sort(key=lambda x: x[0], reverse=True)
        node.top_files = big_files[:8]

        children: list[Node] = []
        for nm in subdir_names:
            child = Node(name=nm, path=os.path.join(node.path, nm), parent=node)
            children.append(child)
        node.children = children

        with self._lock:
            self._files += own_files
            self._bytes += own_size
            self.stats.errors += errors
            self.stats.junctions += junctions
            self._pending += len(children)

        for child in children:
            self._q.put(child)

    def _aggregate(self, root: Node) -> None:
        """自底向上累加总量，并让子节点按大小降序。"""
        order: list[Node] = []
        stack = [root]
        while stack:
            n = stack.pop()
            order.append(n)
            stack.extend(n.children)

        for n in reversed(order):
            total = n.own_size
            files = n.own_files
            dirs = 0
            for c in n.children:
                total += c.size
                files += c.files
                dirs += 1 + c.dirs
            n.size = total
            n.files = files
            n.dirs = dirs
            n.children.sort(key=lambda c: c.size, reverse=True)


def scan(
    root: str,
    workers: Optional[int] = None,
    progress_cb: Optional[Callable[[int, int, float], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> tuple[Node, ScanStats]:
    """一行调用的扫描入口。"""
    return Scanner(
        root, workers=workers, progress_cb=progress_cb, cancel_event=cancel_event
    ).run()
