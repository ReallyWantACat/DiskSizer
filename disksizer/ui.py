"""DiskSizer —— tkinter 桌面界面。

布局::

    ┌ 标题 + 磁盘占用条 + 剩余空间 ──────────────────────────┐
    │ ↑上一级  C: › Users › s2020      过滤[____] 最小[全部▾] │
    ├ 文件夹列表（大小/占比/文件数）─┬ treemap 方块图 ────────┤
    │                                │                        │
    ├ 选中详情 + 打开/复制/回收站 ───┴────────────────────────┤
    └ 状态栏─────────────────────────────────────────────────┘
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk
from typing import Optional

from .drives import default_root, list_drives, save_last_drive
from .model import format_count, format_size, percent
from .scanner import Node, ScanStats, scan
from .treemap import Block, layout

# Tab20 系浅色调色板：黑字可读，色相互相区分
PALETTE = [
    "#aec7e8", "#ffbb78", "#ff9896", "#98df8a", "#c5b0d5",
    "#c49c94", "#f7b6d2", "#dbdb8d", "#9edae5", "#8c96c6",
    "#ffd92f", "#d6d6d6",
]

BG = "#ffffff"
BG_HEAD = "#f2f4f7"
FG_MUTED = "#6b7280"
FG_LINK = "#1a6fc4"
FG_ALERT = "#c0392b"

SIZE_FILTERS = [
    ("全部", 0),
    ("≥ 100 MB", 100 * 1024**2),
    ("≥ 500 MB", 500 * 1024**2),
    ("≥ 1 GB", 1024**3),
    ("≥ 5 GB", 5 * 1024**3),
]


class App:
    def __init__(self, win: tk.Tk, start_path: str) -> None:
        self.win = win
        self.start_path = start_path
        self.drives: list = []

        self.root_node: Optional[Node] = None
        self.current: Optional[Node] = None
        self.selected: Optional[Node] = None

        self.blocks: list[Block] = []
        self._row_nodes: dict[str, Node] = {}

        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.cancel = threading.Event()
        self.scanning = False

        self.min_size = 0
        self.filter_text = ""

        self._setup_fonts()
        self._build_ui()
        self.start_scan(start_path)

    # ------------------------------------------------------------ 外观初始化
    def _setup_fonts(self) -> None:
        families = set(tkfont.families(self.win))
        fam = next(
            (f for f in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI") if f in families),
            "TkDefaultFont",
        )
        self.font_family = fam
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            try:
                tkfont.nametofont(name).configure(family=fam, size=10)
            except tk.TclError:
                pass
        self.f_base = tkfont.Font(family=fam, size=10)
        self.f_bold = tkfont.Font(family=fam, size=10, weight="bold")
        self.f_small = tkfont.Font(family=fam, size=9)
        self.f_title = tkfont.Font(family=fam, size=13, weight="bold")
        self.f_block = tkfont.Font(family=fam, size=9)

    def _build_ui(self) -> None:
        win = self.win
        win.title("DiskSizer — 磁盘空间透视")
        win.geometry("1280x820")
        win.minsize(960, 600)
        win.configure(bg=BG)

        # ---------------- 顶部：标题 + 占用条 ----------------
        head = tk.Frame(win, bg=BG_HEAD, height=62)
        head.pack(side="top", fill="x")
        head.pack_propagate(False)

        self.lbl_title = tk.Label(
            head, text="磁盘空间透视", font=self.f_title, bg=BG_HEAD, fg="#111827"
        )
        self.lbl_title.pack(side="left", padx=(14, 8))

        self.cmb_drive = ttk.Combobox(head, state="readonly", width=26)
        self.cmb_drive.pack(side="left", padx=(0, 12), pady=10)
        self.cmb_drive.bind("<<ComboboxSelected>>", self._on_drive_change)

        self.usage = tk.Canvas(head, height=20, width=300, bg=BG_HEAD, highlightthickness=0)
        self.usage.pack(side="left", pady=8)
        self.usage.bind("<Configure>", lambda e: self._draw_usage())

        self.btn_rescan = ttk.Button(head, text="重新扫描", command=self._rescan)
        self.btn_rescan.pack(side="right", padx=14)

        self.btn_dup = ttk.Button(head, text="查重复文件", command=self._open_dup)
        self.btn_dup.pack(side="right", padx=(4, 0))

        # ---------------- 工具条：面包屑 + 过滤 ----------------
        bar = tk.Frame(win, bg=BG)
        bar.pack(side="top", fill="x", padx=10, pady=(8, 4))

        self.btn_up = ttk.Button(bar, text="↑ 上一级", width=9, command=self._go_up)
        self.btn_up.pack(side="left")

        self.crumb = tk.Frame(bar, bg=BG)
        self.crumb.pack(side="left", padx=10)

        self.lbl_filter = tk.Label(bar, text="过滤", bg=BG, fg=FG_MUTED, font=self.f_small)
        self.lbl_filter.pack(side="right", padx=(10, 4))
        self.entry_filter = ttk.Entry(bar, width=16)
        self.entry_filter.pack(side="right")
        self.entry_filter.bind("<KeyRelease>", self._on_filter_changed)

        self.cmb_size = ttk.Combobox(
            bar, values=[s[0] for s in SIZE_FILTERS], state="readonly", width=10
        )
        self.cmb_size.current(0)
        self.cmb_size.pack(side="right", padx=(10, 6))
        self.cmb_size.bind("<<ComboboxSelected>>", self._on_size_filter)

        # ---------------- 主体：列表 + treemap ----------------
        pane = ttk.Panedwindow(win, orient="horizontal")
        pane.pack(side="top", fill="both", expand=True, padx=10, pady=4)

        left = tk.Frame(pane, bg=BG)
        right = tk.Frame(pane, bg=BG)
        pane.add(left, weight=5)
        pane.add(right, weight=7)

        self.tree = ttk.Treeview(
            left,
            columns=("size", "pct", "files"),
            show="tree headings",
            selectmode="browse",
            height=20,
        )
        self.tree.heading("#0", text="文件夹")
        self.tree.heading("size", text="大小")
        self.tree.heading("pct", text="占比")
        self.tree.heading("files", text="文件数")
        self.tree.column("#0", width=224, minwidth=120, stretch=True)
        self.tree.column("size", width=108, anchor="e", stretch=False)
        self.tree.column("pct", width=74, anchor="e", stretch=False)
        self.tree.column("files", width=100, anchor="e", stretch=False)
        self.tree.tag_configure("hot", foreground=FG_ALERT)
        self.tree.tag_configure("warm", foreground="#b9770e")
        self.tree.tag_configure("muted", foreground=FG_MUTED)

        vsb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", self._on_tree_open)

        self.canvas = tk.Canvas(right, bg="#fbfbfc", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<Double-Button-1>", self._on_canvas_double)
        self.canvas.bind("<Motion>", self._on_canvas_motion)

        # ---------------- 状态栏（先 pack，才会贴在窗口最底部） ----------------
        self.status = tk.Frame(win, bg="#e9ecf1", height=26)
        self.status.pack(side="bottom", fill="x")
        self.status.pack_propagate(False)
        self.lbl_status = tk.Label(self.status, text="准备中…", bg="#e9ecf1", fg="#374151",
                                   font=self.f_small, anchor="w")
        self.lbl_status.pack(side="left", padx=10)
        self.lbl_right = tk.Label(self.status, text="", bg="#e9ecf1", fg=FG_MUTED,
                                  font=self.f_small, anchor="e")
        self.lbl_right.pack(side="right", padx=10)

        # ---------------- 详情栏（高度随内容自适应，避免高 DPI 下文字被裁） ----------------
        det = tk.Frame(win, bg=BG_HEAD)
        det.pack(side="bottom", fill="x")

        # 按钮单独占一行，避免把上面的文字行挤窄
        btnrow = tk.Frame(det, bg=BG_HEAD)
        btnrow.pack(side="bottom", fill="x", padx=10, pady=(2, 8))
        self.btn_open = ttk.Button(btnrow, text="打开文件夹", command=self._open_selected)
        self.btn_reveal = ttk.Button(btnrow, text="定位", command=self._reveal_selected)
        self.btn_copy = ttk.Button(btnrow, text="复制路径", command=self._copy_selected)
        self.btn_trash = ttk.Button(btnrow, text="移入回收站", command=self._trash_selected)
        for b in (self.btn_trash, self.btn_copy, self.btn_reveal, self.btn_open):
            b.pack(side="right", padx=3)

        self.lbl_path = tk.Label(det, text="", font=self.f_bold, bg=BG_HEAD, fg="#111827", anchor="w")
        self.lbl_path.pack(fill="x", padx=12, pady=(9, 0))

        self.lbl_stats = tk.Label(det, text="", font=self.f_base, bg=BG_HEAD, fg=FG_MUTED, anchor="w")
        self.lbl_stats.pack(fill="x", padx=12)

        self.lbl_files = tk.Label(det, text="", font=self.f_small, bg=BG_HEAD, fg=FG_MUTED, anchor="w")
        self.lbl_files.pack(fill="x", padx=12)

        win.bind("<BackSpace>", lambda e: self._go_up())
        win.bind("<F5>", lambda e: self._rescan())
        win.protocol("WM_DELETE_WINDOW", self._on_close)

        self._refresh_drive_list()
        self._update_buttons()

    # ---------------------------------------------------------------- 扫描
    def start_scan(self, path: str) -> None:
        if self.scanning:
            return
        self.scanning = True
        self.cancel = threading.Event()
        self.start_path = path
        self._set_status(f"正在扫描 {path} …")
        self._update_buttons()

        def cb(files: int, size: int, elapsed: float) -> None:
            self.q.put(("progress", files, size, elapsed))

        def work() -> None:
            try:
                root, stats = scan(path, progress_cb=cb, cancel_event=self.cancel)
                self.q.put(("done", root, stats))
            except Exception as exc:  # noqa: BLE001
                self.q.put(("error", f"{type(exc).__name__}: {exc}"))

        threading.Thread(target=work, daemon=True).start()
        self.win.after(100, self._poll)

    def _rescan(self) -> None:
        if self.scanning:
            return
        if self.root_node is not None:
            self.start_scan(self.root_node.path)
        else:
            self.start_scan(self.start_path)

    # ------------------------------------------------------------ 驱动器
    def _refresh_drive_list(self) -> None:
        """重新读取各盘容量，刷新下拉框并选中当前扫描的盘。"""
        self.drives = list_drives()
        self.cmb_drive.configure(values=[d.label for d in self.drives])
        letter = (os.path.splitdrive(self.start_path)[0] or "C:").upper()
        for i, d in enumerate(self.drives):
            if d.letter == letter:
                self.cmb_drive.current(i)
                break
        else:
            self.cmb_drive.set("")

    def _on_drive_change(self, _evt=None) -> None:
        idx = self.cmb_drive.current()
        if not (0 <= idx < len(self.drives)) or self.scanning:
            return
        target = self.drives[idx].root
        if self.root_node is not None and os.path.normpath(self.root_node.path).upper() == target.upper():
            return
        self.start_scan(target)

    def _open_dup(self) -> None:
        if self.root_node is None:
            return
        from .dupui import DupWindow

        for w in self.win.winfo_children():
            if isinstance(w, DupWindow) and w.winfo_exists():
                w.lift()
                w.focus_force()
                return
        DupWindow(self.win, self.root_node.path)

    def _poll(self) -> None:
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "progress":
                    _, files, size, elapsed = msg
                    self._set_status(
                        f"扫描中   {format_count(files)} 个文件   {format_size(size)}   {elapsed:.0f}s"
                    )
                elif kind == "done":
                    self._on_scan_done(msg[1], msg[2])
                    return
                elif kind == "error":
                    self.scanning = False
                    self._set_status("扫描失败")
                    self._update_buttons()
                    messagebox.showerror("扫描失败", msg[1])
                    return
        except queue.Empty:
            pass
        self.win.after(120, self._poll)

    def _on_scan_done(self, root: Node, stats: ScanStats) -> None:
        self.scanning = False
        self.root_node = root
        self.current = root
        self.selected = None
        self._update_buttons()

        self.lbl_title.configure(text=f"{root.path}  空间透视")
        save_last_drive(root.path)
        self._refresh_drive_list()
        drive = os.path.splitdrive(root.path)[0] or "C:"
        usage = None
        try:
            import shutil

            usage = shutil.disk_usage(drive + "\\")
        except OSError:
            pass
        self._usage = usage
        self._draw_usage()

        note = f"扫描完成   {format_size(root.size)}   {format_count(root.files)} 个文件   {stats.elapsed:.1f}s"
        if stats.errors:
            note += f"   有 {stats.errors} 个目录/条目无权限"
        self._set_status(note)
        self._refresh_all()

    # ---------------------------------------------------------------- 导航
    def enter(self, node: Optional[Node]) -> None:
        if node is None:
            return
        self.current = node
        self.selected = None
        self._refresh_all()

    def _go_up(self) -> None:
        if self.current is not None and self.current.parent is not None:
            self.enter(self.current.parent)

    def _on_tree_select(self, _evt=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        node = self._row_nodes.get(sel[0])
        if node is None:
            return
        self.selected = node
        self._draw_treemap()
        self._update_detail()

    def _on_tree_open(self, _evt=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        node = self._row_nodes.get(sel[0])
        if node is not None and node.children:
            self.enter(node)

    def _on_filter_changed(self, _evt=None) -> None:
        self.filter_text = self.entry_filter.get().strip()
        self._refresh_list()

    def _on_size_filter(self, _evt=None) -> None:
        idx = self.cmb_size.current()
        self.min_size = SIZE_FILTERS[idx][1] if 0 <= idx < len(SIZE_FILTERS) else 0
        self._refresh_list()

    def _children(self, node: Optional[Node]) -> list[Node]:
        if node is None:
            return []
        out = []
        low = self.filter_text.lower()
        for c in node.children:
            if self.min_size and c.size < self.min_size:
                continue
            if low and low not in c.name.lower():
                continue
            out.append(c)
        return out

    # ---------------------------------------------------------------- 刷新
    def _refresh_all(self) -> None:
        self._refresh_crumb()
        self._refresh_list()
        self._draw_treemap()
        self._update_detail()
        self._update_buttons()

    def _refresh_crumb(self) -> None:
        for w in self.crumb.winfo_children():
            w.destroy()
        if self.current is None:
            return
        chain = self.current.ancestors()
        if len(chain) > 5:
            chain = chain[:1] + chain[-3:]
            dots = True
        else:
            dots = False

        for i, node in enumerate(chain):
            if i:
                tk.Label(self.crumb, text="›", bg=BG, fg=FG_MUTED, font=self.f_base).pack(side="left")
            btn = tk.Button(
                self.crumb,
                text=node.name or node.path,
                relief="flat",
                bd=0,
                bg=BG,
                fg=FG_LINK,
                activebackground=BG,
                font=self.f_base,
                cursor="hand2",
                padx=3,
                pady=0,
                command=lambda n=node: self.enter(n),
            )
            btn.pack(side="left")

    def _refresh_list(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self._row_nodes.clear()
        if self.current is None:
            return
        total = self.current.size or 1
        kids = self._children(self.current)
        if not kids:
            return
        for i, node in enumerate(kids):
            pct = percent(node.size, total)
            tags = ()
            if pct >= 10:
                tags = ("hot",)
            elif pct >= 3:
                tags = ("warm",)
            iid = f"r{i}"
            self._row_nodes[iid] = node
            self.tree.insert(
                "",
                "end",
                iid=iid,
                text=" " + node.name,
                values=(format_size(node.size), f"{pct:.1f}%", format_count(node.files)),
                tags=tags,
            )
        # 尽量保持选中项
        if self.selected is not None:
            for iid, node in self._row_nodes.items():
                if node is self.selected:
                    self.tree.selection_set(iid)
                    self.tree.see(iid)
                    break

    def _on_canvas_resize(self, _evt=None) -> None:
        if getattr(self, "_redraw_job", None):
            self.win.after_cancel(self._redraw_job)
        self._redraw_job = self.win.after(60, self._draw_treemap)

    def _draw_treemap(self) -> None:
        self._redraw_job = None
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 30 or h < 30:
            return

        kids = self._children(self.current)
        self.blocks = []
        if not kids:
            c.create_text(
                w / 2, h / 2,
                text="此层没有可显示的文件夹" if self.current else "正在等待扫描结果…",
                fill="#9aa3af", font=self.f_base,
            )
            return

        self.blocks = layout(kids, (6.0, 6.0, w - 12.0, h - 12.0), max_blocks=300)
        for i, b in enumerate(self.blocks):
            selected = self.selected is not None and b.node is self.selected
            c.create_rectangle(
                b.x, b.y, b.x + b.w, b.y + b.h,
                fill=PALETTE[i % len(PALETTE)],
                outline="#111827" if selected else "#ffffff",
                width=3 if selected else 1,
            )
            if b.w < 64 or b.h < 22:
                continue
            self._draw_block_text(c, b)

    def _draw_block_text(self, c: tk.Canvas, b: Block) -> None:
        cx = b.x + b.w / 2
        pad = 6
        maxw = b.w - 2 * pad
        name = self._fit(b.label, maxw, self.f_block)
        size_txt = format_size(b.size)
        if b.h >= 42 and b.w >= 84:
            c.create_text(cx, b.y + b.h / 2 - 8, text=name, font=self.f_block, fill="#1f2937")
            c.create_text(cx, b.y + b.h / 2 + 8, text=size_txt, font=self.f_small, fill="#374151")
        else:
            c.create_text(
                cx, b.y + b.h / 2,
                text=self._fit(f"{b.label}  {size_txt}", maxw, self.f_small),
                font=self.f_small, fill="#1f2937",
            )

    def _fit(self, text: str, maxw: float, font: tkfont.Font) -> str:
        if maxw <= 4:
            return ""
        if font.measure(text) <= maxw:
            return text
        while text and font.measure(text + "…") > maxw:
            text = text[:-1]
        return text + "…" if text else ""

    def _update_detail(self) -> None:
        node = self.selected or self.current
        if node is None:
            return
        base = self.root_node.size if self.root_node else 1
        self.lbl_path.configure(text=node.path)

        pct_drive = percent(node.size, base) if base else 0.0
        pct_here = percent(node.size, self.current.size) if self.current and self.current.size else 0.0
        parts = [format_size(node.size), f"占本盘 {pct_drive:.1f}%"]
        if self.current is not None and self.current is not node:
            parts.append(f"占当前层 {pct_here:.1f}%")
        parts.append(f"{format_count(node.files)} 个文件")
        parts.append(f"{format_count(node.dirs)} 个子目录")
        self.lbl_stats.configure(text="   ·   ".join(parts))

        biggest = self._biggest_files(node, 5)
        if biggest:
            txt = "   ".join(f"{n}（{format_size(s)}）" for s, n in biggest)
            self.lbl_files.configure(text="最大文件：" + txt)
        else:
            self.lbl_files.configure(text="没有 ≥ 5 MB 的文件（小文件未单独记录）")

    def _biggest_files(self, node: Node, k: int) -> list[tuple[int, str]]:
        import heapq

        cand: list[tuple[int, str]] = []
        stack = [node]
        seen = 0
        while stack and seen < 200_000:
            n = stack.pop()
            seen += 1
            cand.extend(n.top_files)
            stack.extend(n.children)
        return heapq.nlargest(k, cand, key=lambda t: t[0])

    def _draw_usage(self) -> None:
        c = self.usage
        c.delete("all")
        w = max(c.winfo_width(), 1)
        h = max(c.winfo_height(), 1)
        usage = getattr(self, "_usage", None)
        if usage is None:
            try:
                import shutil

                drive = os.path.splitdrive(self.start_path)[0] or "C:"
                usage = shutil.disk_usage(drive + "\\")
                self._usage = usage
            except OSError:
                return

        total, used, free = usage
        pct = percent(used, total)
        c.create_rectangle(0, 4, w, h - 4, fill="#dfe3ea", outline="")
        color = "#2e9e5b" if pct < 80 else ("#e08c00" if pct < 90 else "#d13438")
        c.create_rectangle(0, 4, w * used / total, h - 4, fill=color, outline="")
        c.create_text(
            w / 2, h / 2,
            text=f"已用 {format_size(used)} / {format_size(total)}  {pct:.0f}%",
            font=self.f_small, fill="#1f2937",
        )

    def _update_buttons(self) -> None:
        state = "disabled" if self.scanning else "normal"
        self.btn_rescan.configure(state=state)
        self.btn_dup.configure(state="normal" if self.root_node is not None else "disabled")
        self.cmb_drive.configure(state="disabled" if self.scanning else "readonly")
        self.btn_up.configure(
            state="normal" if (self.current is not None and self.current.parent is not None) else "disabled"
        )
        has_sel = self.selected is not None
        for b in (self.btn_open, self.btn_reveal, self.btn_copy, self.btn_trash):
            b.configure(state="normal" if has_sel and not self.scanning else "disabled")

    def _set_status(self, text: str) -> None:
        self.lbl_status.configure(text=text)
        if self.root_node is not None:
            self.lbl_right.configure(text=self.root_node.path)

    # ---------------------------------------------------------------- 画布交互
    def _hit(self, x: int, y: int) -> Optional[Block]:
        for b in self.blocks:
            if b.x <= x <= b.x + b.w and b.y <= y <= b.y + b.h:
                return b
        return None

    def _on_canvas_click(self, ev) -> None:
        b = self._hit(ev.x, ev.y)
        if b is None or b.node is None:
            return
        self.selected = b.node
        self._draw_treemap()
        self._update_detail()
        for iid, node in self._row_nodes.items():
            if node is b.node:
                self.tree.selection_set(iid)
                self.tree.see(iid)
                break
        self._update_buttons()

    def _on_canvas_double(self, ev) -> None:
        b = self._hit(ev.x, ev.y)
        if b is not None and b.node is not None:
            self.enter(b.node)

    def _on_canvas_motion(self, ev) -> None:
        b = self._hit(ev.x, ev.y)
        self.canvas.configure(cursor="hand2" if (b and b.node) else "")

    # ---------------------------------------------------------------- 操作
    def _open_selected(self) -> None:
        node = self.selected
        if node is None:
            return
        try:
            from .shell import open_folder

            open_folder(node.path)
        except OSError as exc:
            messagebox.showerror("无法打开", f"{node.path}\n\n{exc}")

    def _reveal_selected(self) -> None:
        node = self.selected
        if node is None:
            return
        try:
            from .shell import reveal

            reveal(node.path)
        except OSError as exc:
            messagebox.showerror("无法定位", str(exc))

    def _copy_selected(self) -> None:
        node = self.selected
        if node is None:
            return
        self.win.clipboard_clear()
        self.win.clipboard_append(node.path)
        self._set_status(f"已复制：{node.path}")

    def _trash_selected(self) -> None:
        node = self.selected
        if node is None or node.parent is None:
            return
        ok = messagebox.askyesno(
            "移入回收站",
            f"确定把下面这个文件夹移入回收站吗？\n\n{node.path}\n\n"
            f"将释放约 {format_size(node.size)}（{format_count(node.files)} 个文件）。\n"
            f"回收站里可以恢复。",
            icon="warning",
        )
        if not ok:
            return
        try:
            from send2trash import send2trash

            send2trash(node.path)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("删除失败", f"{node.path}\n\n{exc}\n\n（可能有文件正在使用）")
            return
        self._detach(node)
        self.selected = None
        self._refresh_all()
        self._set_status(f"已移入回收站：{node.name}，释放 {format_size(node.size)}")

    def _detach(self, node: Node) -> None:
        parent = node.parent
        if parent is None:
            return
        try:
            parent.children.remove(node)
        except ValueError:
            pass
        d_size, d_files, d_dirs = node.size, node.files, node.dirs + 1
        n: Optional[Node] = parent
        while n is not None:
            n.size -= d_size
            n.files -= d_files
            n.dirs -= d_dirs
            n = n.parent
        node.parent = None

    def _on_close(self) -> None:
        self.cancel.set()
        self.win.destroy()


def _enable_dpi() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _asset(name: str) -> Optional[str]:
    """在源码运行 / PyInstaller 打包两种情况下都能找到资源。"""
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [os.path.join(here, "assets", name)]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "disksizer", "assets", name))
    candidates.append(os.path.join(here, "..", "disksizer", "assets", name))
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def _apply_icon(win: tk.Tk) -> None:
    """窗口左上角与任务栏图标。"""
    ico = _asset("disksizer.ico")
    if ico:
        try:
            win.iconbitmap(default=ico)
        except tk.TclError:
            pass
    png = _asset("disksizer-256.png")
    if png:
        try:
            photo = tk.PhotoImage(file=png)
            win.iconphoto(True, photo)
            win._icon_photo = photo  # 保持引用，否则会被回收
        except tk.TclError:
            pass


def main(argv: Optional[list[str]] = None) -> int:
    argv = argv or []
    path = argv[0] if argv else default_root()
    _enable_dpi()
    win = tk.Tk()
    _apply_icon(win)
    App(win, path)
    win.mainloop()
    return 0
