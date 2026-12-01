"""DiskSizer —— 无界面命令行入口（M1 验证用）。

用法::

    python run.py --cli C:\\Program Files --top 15
    python run.py --cli C:\\            --json out.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from .model import format_count, format_size, percent
from .scanner import Node, scan


def _progress(files: int, size: int, elapsed: float) -> None:
    sys.stderr.write(
        f"\r  扫描中  {format_count(files):>10} 文件   {format_size(size):>10}   {elapsed:5.1f}s"
    )
    sys.stderr.flush()


def node_to_dict(node: Node) -> dict:
    return {
        "name": node.name,
        "path": node.path,
        "size": node.size,
        "files": node.files,
        "dirs": node.dirs,
        "top_files": [{"size": s, "name": n} for s, n in node.top_files],
        "children": [node_to_dict(c) for c in node.children],
    }


def print_report(root: Node, stats, top: int, show_files: bool) -> None:
    total = root.size or 1
    print()
    print(f"目录   {root.path}")
    print(
        f"总计   {format_size(root.size)}   "
        f"文件 {format_count(root.files)}   子目录 {format_count(root.dirs)}   "
        f"用时 {stats.elapsed:.2f}s"
    )
    extra = []
    if stats.junctions:
        extra.append(f"跳过链接 {stats.junctions}")
    if stats.errors:
        extra.append(f"读取失败 {stats.errors}")
    if extra:
        print("状态   " + "   ".join(extra))
    if stats.inaccessible:
        print("无权限 " + "；".join(stats.inaccessible[:3]))
    print()

    print(f"Top {top} 子目录")
    print(f"  {'':>3} {'大小':>10} {'占比':>7} {'文件数':>12}  名称")
    for i, child in enumerate(root.children[:top], 1):
        print(
            f"  {i:>3} {format_size(child.size):>10} {percent(child.size, total):>6.1f}% "
            f"{format_count(child.files):>12}  {child.name}"
        )

    if show_files:
        files = sorted(
            ((s, n, c.path) for c in root.children for s, n in c.top_files),
            reverse=True,
        )[:top]
        if files:
            print()
            print(f"Top {len(files)} 大文件（仅 >= 5 MB 被记录）")
            for i, (s, n, p) in enumerate(files, 1):
                print(f"  {i:>3} {format_size(s):>10}  {n}")


def main(argv: list[str] | None = None) -> int:
    # Windows 控制台/管道默认可能是 GBK，统一按 UTF-8 输出，避免中文乱码
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass

    ap = argparse.ArgumentParser(prog="disksizer", description="看清每个文件夹占多少空间")
    ap.add_argument("path", nargs="?", default="C:\\", help="要扫描的目录，默认 C:\\")
    ap.add_argument("--top", type=int, default=20, help="列出前 N 个子目录")
    ap.add_argument("--files", action="store_true", help="同时列出最大的文件")
    ap.add_argument("--json", metavar="FILE", help="把完整结果写成 JSON")
    ap.add_argument("--workers", type=int, default=None, help="扫描线程数")
    ap.add_argument("--quiet", action="store_true", help="不显示进度")
    args = ap.parse_args(argv)

    cb = None if args.quiet else _progress
    t0 = time.perf_counter()
    try:
        root, stats = scan(args.path, workers=args.workers, progress_cb=cb)
    except NotADirectoryError as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2
    if not args.quiet:
        sys.stderr.write("\r" + " " * 70 + "\r")

    print_report(root, stats, args.top, args.files)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(node_to_dict(root), f, ensure_ascii=False)
        print(f"\nJSON 已写入 {args.json}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
