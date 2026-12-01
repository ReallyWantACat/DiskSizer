"""DiskSizer —— squarified treemap 布局。

纯计算，不依赖 tkinter，可单独测试。算法来自 Bruls/Huizing/van Wijk (2000)：
把一组面积按「尽量接近正方形」的方式塞进矩形，比简单的条状切分好读得多。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from .scanner import Node

Rect = tuple[float, float, float, float]


@dataclass
class Block:
    x: float
    y: float
    w: float
    h: float
    node: Optional[Node]   # None 表示合并出来的「其他 N 项」
    size: int
    label: str

    @property
    def area(self) -> float:
        return self.w * self.h


def _worst(row: Sequence[float], side: float) -> float:
    """当前行的最差长宽比。越小越接近正方形。"""
    s = sum(row)
    if s <= 0:
        return float("inf")
    try:
        mx, mn = max(row), min(row)
    except ValueError:
        return float("inf")
    if mn <= 0:
        return float("inf")
    return max((side * side * mx) / (s * s), (s * s) / (side * side * mn))


def squarify(areas: Sequence[float], x: float, y: float, w: float, h: float) -> list[Rect]:
    """把一组「相对权重」铺满矩形 (x, y, w, h)。

    内部会把权重归一化成面积，所以调用方传字节数、百分比或像素面积都可以。
    返回与 ``areas`` 等长的矩形列表。
    """
    n = len(areas)
    if n == 0:
        return []
    if w <= 0 or h <= 0:
        return [(x, y, 0.0, 0.0)] * n

    total = float(sum(areas))
    if total <= 0:
        return [(x, y, 0.0, 0.0)] * n
    k = (w * h) / total
    areas = [a * k for a in areas]

    rects: list[Rect] = []
    i = 0
    while i < n:
        if w <= 1e-9 or h <= 1e-9:
            rects.extend([(x, y, 0.0, 0.0)] * (n - i))
            break
        side = min(w, h)
        row = [areas[i]]
        i += 1
        while i < n and _worst(row + [areas[i]], side) <= _worst(row, side):
            row.append(areas[i])
            i += 1

        rsum = sum(row)
        if rsum <= 0:
            rects.extend([(x, y, 0.0, 0.0)] * len(row))
            continue

        if w >= h:
            width = min(rsum / h, w)
            yy = y
            for a in row:
                rh = min((a / rsum) * h, y + h - yy)
                rects.append((x, yy, width, max(0.0, rh)))
                yy += rh
            x += width
            w = max(0.0, w - width)
        else:
            height = min(rsum / w, h)
            xx = x
            for a in row:
                rw = min((a / rsum) * w, x + w - xx)
                rects.append((xx, y, max(0.0, rw), height))
                xx += rw
            y += height
            h = max(0.0, h - height)
    return rects


def layout(
    nodes: Sequence[Node],
    rect: Rect,
    max_blocks: int = 300,
) -> list[Block]:
    """把一层子目录铺成 treemap 方块。

    子目录超过 ``max_blocks`` 时，尾部（最小的那些）合并成一块「其他 N 项」，
    避免一次画几万个矩形把界面卡死。
    """
    x, y, w, h = rect
    if w <= 0 or h <= 0:
        return []

    items = [n for n in nodes if n.size > 0]
    if not items:
        return []

    total = sum(n.size for n in items)

    merged: Optional[list[Node]] = None
    merged_size = 0
    if len(items) > max(1, max_blocks):
        keep = max(1, max_blocks) - 1
        merged = list(items[keep:])
        merged_size = sum(n.size for n in merged)
        items = list(items[:keep])

    sizes: list[int] = [n.size for n in items]
    if merged is not None and merged_size > 0:
        sizes.append(merged_size)

    if sum(sizes) <= 0:
        return []

    # squarify 内部会按权重归一化成面积，这里直接传字节数
    rects = squarify(sizes, x, y, w, h)

    blocks: list[Block] = []
    for idx, r in enumerate(rects):
        if idx < len(items):
            node = items[idx]
            blocks.append(Block(r[0], r[1], r[2], r[3], node, node.size, node.name))
        else:
            label = f"其他 {len(merged)} 项" if merged else "其他"
            blocks.append(Block(r[0], r[1], r[2], r[3], None, merged_size, label))
    return blocks
