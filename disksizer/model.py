"""DiskSizer —— 树模型与格式化工具。"""

from __future__ import annotations

from typing import Iterable, Iterator

from .scanner import Node

UNITS = ("B", "KB", "MB", "GB", "TB")


def format_size(size: float) -> str:
    """人类可读的大小，1024 进制。"""
    if size is None:
        return "-"
    neg = size < 0
    size = float(abs(size))
    for unit in UNITS:
        if size < 1024 or unit == UNITS[-1]:
            if unit == "B":
                s = f"{int(size)} {unit}"
            else:
                s = f"{size:.2f} {unit}"
            return ("-" + s) if neg else s
        size /= 1024.0
    return f"{size:.2f} TB"  # pragma: no cover


def format_count(n: int) -> str:
    return f"{n:,}"


def percent(part: int, whole: int) -> float:
    if not whole:
        return 0.0
    return 100.0 * part / whole


def walk(node: Node) -> Iterator[Node]:
    """先序遍历。"""
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


def find(root: Node, path: str) -> Node | None:
    """按路径找节点（大小写不敏感，Windows 语义）。"""
    target = path.rstrip("\\/").lower()
    for n in walk(root):
        if n.path.rstrip("\\/").lower() == target:
            return n
    return None


def top_by_size(nodes: Iterable[Node], k: int = 10) -> list[Node]:
    return sorted(nodes, key=lambda n: n.size, reverse=True)[:k]


def relative(node: Node, base: Node) -> str:
    """返回相对 base 的展示路径，如 ``Users › s2020``。"""
    chain = []
    n: Node | None = node
    while n is not None and n is not base:
        chain.append(n.name)
        n = n.parent
    chain.reverse()
    return " › ".join(chain) if chain else node.name
