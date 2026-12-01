"""DiskSizer —— 重复文件查找窗口。

默认只显示「建议删除」的组（全部位于用户数据目录），其余按位置分类标注，
避免误删安装目录里的副本。
"""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk
from typing import Optional

from .classify import CLOUD, OTHER, SYSTEM, USER, Category, classify_group
from .dupfind import DupGroup, find_duplicates
from .model import format_size

BG = "#ffffff"
BG_HEAD = "#f2f4f7"
FG_MUTED = "#6b7280"

THRESHOLDS = [
    ("≥ 1 MB", 1024**2),
    ("≥ 10 MB", 10 * 1024**2),
    ("≥ 100 MB", 100 * 1024**2),
]

FILTERS = [
    ("仅可删", "user"),
    ("全部", "all"),
    ("其他位置", "other"),
    ("不要动", "system"),
]

TAG_COLOR = {
    "user": "#1e7e34",
    "system": "#c0392b",
    "cloud": "#b9770e",
    "other": "#6b7280",
}


class DupWindow(tk.Toplevel):
    def __init__(self, master: tk.Misc, root_path: str) -> None:
        super().__init__(master)
        self.root_path = root_path

        self.groups: list[DupGroup] = []
        self.cats: list[Category] = []
        self.visible: list[int] = []          # 指向 self.groups 的下标
        self.current: Optional[DupGroup] = None
        self.current_cat: Category = OTHER
        self.files: list[str] = []

        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.cancel = threading.Event()
        self.running = False
        self.finished = False      # 本轮查找是否已经结束（成功或失败）

        self.title(f"重复文件 — {root_path}")
        self.geometry("1380x700")
        self.minsize(960, 560)
        self.configure(bg=BG)
        self.transient(master)

        self._small = tkfont.nametofont("TkDefaultFont").copy()
        self._small.configure(size=9)

        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(150, self._start)

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        top = tk.Frame(self, bg=BG)
        top.pack(side="top", fill="x", padx=12, pady=(10, 4))

        # 先 pack 右侧控件，说明文字最后 pack：空间不够时只压缩说明，不会挤掉筛选框
        self.btn_start = ttk.Button(top, text="重新查找", command=self._start)
        self.btn_start.pack(side="right")

        self.cmb = ttk.Combobox(top, values=[t[0] for t in THRESHOLDS],
                                state="readonly", width=9)
        self.cmb.current(0)
        self.cmb.pack(side="right", padx=6)
        tk.Label(top, text="最小", bg=BG, fg=FG_MUTED, font=self._small).pack(side="right")

        self.cmb_filter = ttk.Combobox(top, values=[f[0] for f in FILTERS],
                                       state="readonly", width=9)
        self.cmb_filter.current(0)
        self.cmb_filter.pack(side="right", padx=(6, 14))
        self.cmb_filter.bind("<<ComboboxSelected>>", lambda e: self._fill_tree())
        tk.Label(top, text="显示", bg=BG, fg=FG_MUTED, font=self._small).pack(side="right")

        tk.Label(
            top, text="只列建议删除的组（用户数据目录内）",
            bg=BG, fg=FG_MUTED, font=self._small,
        ).pack(side="left")

        tk.Label(
            self,
            text="按内容比对：字节数相同、且整份内容哈希相同才算重复。文件名和所在目录不同，同样是真重复。",
            bg=BG, fg=FG_MUTED, font=self._small, anchor="w",
        ).pack(side="top", fill="x", padx=12, pady=(0, 2))

        # 汇总条
        self.lbl_summary = tk.Label(self, text="", bg=BG, fg="#111827", font=self._small, anchor="w")
        self.lbl_summary.pack(side="top", fill="x", padx=12, pady=(0, 4))

        pane = ttk.Panedwindow(self, orient="horizontal")
        pane.pack(side="top", fill="both", expand=True, padx=12, pady=4)

        left = tk.Frame(pane, bg=BG)
        right = tk.Frame(pane, bg=BG)
        pane.add(left, weight=7)
        pane.add(right, weight=5)

        self.tree = ttk.Treeview(
            left,
            columns=("advice", "n", "size", "waste", "dir"),
            show="tree headings",
            selectmode="browse",
        )
        for col, text, w, anchor, stretch in (
            ("#0", "文件名（第一份）", 260, "w", False),
            ("advice", "建议", 58, "center", False),
            ("n", "份数", 42, "center", False),
            ("size", "单份", 76, "e", False),
            ("waste", "可省", 76, "e", False),
            ("dir", "所在目录", 300, "w", True),
        ):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=w, anchor=anchor, stretch=stretch)
        for key, color in TAG_COLOR.items():
            self.tree.tag_configure(key, foreground=color)

        vsb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        self.lbl_group = tk.Label(right, text="选中左边一行，这里列出这一组里的每个副本",
                                  bg=BG, fg=FG_MUTED, font=self._small, anchor="w",
                                  justify="left", wraplength=440)
        self.lbl_group.pack(anchor="w", fill="x")
        lb_frame = tk.Frame(right, bg=BG)
        lb_frame.pack(fill="both", expand=True, pady=4)
        self.listbox = tk.Listbox(lb_frame, selectmode="extended", activestyle="none",
                                  font=self._small)
        lsb = ttk.Scrollbar(lb_frame, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=lsb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")
        self.listbox.bind("<<ListboxSelect>>", self._on_pick)

        self.lbl_pick = tk.Label(right, text="", bg=BG, fg="#111827", font=self._small,
                                 anchor="w", justify="left", wraplength=560)
        self.lbl_pick.pack(fill="x", pady=(2, 0))

        bottom = tk.Frame(self, bg=BG_HEAD)
        bottom.pack(side="bottom", fill="x")
        self.lbl_status = tk.Label(bottom, text="准备查找…", bg=BG_HEAD, fg=FG_MUTED,
                                   font=self._small, anchor="w")
        self.lbl_status.pack(side="left", padx=(12, 8), pady=8)
        self.progress = ttk.Progressbar(bottom, mode="determinate", maximum=1, value=0)
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 10), pady=9)
        self.btn_del = ttk.Button(bottom, text="删除选中（回收站）", command=self._delete,
                                  state="disabled")
        self.btn_del.pack(side="right", padx=(6, 12), pady=6)
        ttk.Button(bottom, text="关闭", command=self._on_close).pack(side="right", pady=6)

    # --------------------------------------------------------------- 查找
    def _threshold(self) -> int:
        idx = self.cmb.current()
        return THRESHOLDS[idx][1] if 0 <= idx < len(THRESHOLDS) else THRESHOLDS[0][1]

    def _filter_key(self) -> str:
        idx = self.cmb_filter.current()
        return FILTERS[idx][1] if 0 <= idx < len(FILTERS) else "user"

    def _start(self) -> None:
        if self.running:
            return
        self.running = True
        self.finished = False
        self.btn_start.configure(state="disabled")
        self.btn_del.configure(state="disabled")
        self.cancel = threading.Event()
        self.tree.delete(*self.tree.get_children())
        self.listbox.delete(0, "end")
        self._stop_progress()
        self.groups = []
        self.cats = []
        self.visible = []
        self.lbl_summary.configure(text="")
        self._status("正在收集文件并计算指纹…")

        min_size = self._threshold()

        def cb(done: int, total: int, phase: str, unit: str) -> None:
            self.q.put(("progress", done, total, phase, unit))

        def work() -> None:
            try:
                groups = find_duplicates(
                    self.root_path, min_size=min_size, progress_cb=cb,
                    cancel_event=self.cancel,
                )
                self.q.put(("done", groups))
            except Exception as exc:  # noqa: BLE001
                self.q.put(("error", f"{type(exc).__name__}: {exc}"))

        threading.Thread(target=work, daemon=True).start()
        self.after(120, self._poll)

    def _poll(self) -> None:
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "progress":
                    _, done, total, phase, unit = msg
                    self._set_progress(done, total, unit)
                    if unit == "bytes":
                        tail = (f"{format_size(done)} / {format_size(total)}"
                                if total else format_size(done))
                    else:
                        tail = (f"{done:,} / {total:,}" if total
                                else f"已处理 {done:,} 个文件")
                    self._status(f"{phase}   {tail}")
                elif msg[0] == "done":
                    self._stop_progress()
                    self._on_done(msg[1])
                    return
                elif msg[0] == "error":
                    self.running = False
                    self.finished = True
                    self._stop_progress()
                    self.btn_start.configure(state="normal")
                    self._status("查找失败")
                    messagebox.showerror("查找失败", msg[1], parent=self)
                    return
        except queue.Empty:
            pass
        self.after(120, self._poll)

    def _reclassify(self) -> None:
        self.cats = [classify_group(g.files) for g in self.groups]

    def _on_done(self, groups: list[DupGroup]) -> None:
        self.running = False
        self.finished = True
        self.btn_start.configure(state="normal")
        self.groups = groups
        self._reclassify()
        self._fill_tree()
        self._update_summary()

        safe = [c for c in self.cats if c.safe_to_delete]
        if not groups:
            self._status("没有发现重复文件")
        elif not safe:
            self._status("没有「可删」的组，其余都在程序/系统或其他位置，建议保持原样")

    def _update_summary(self) -> None:
        if not self.groups:
            self.lbl_summary.configure(text="")
            return
        buckets: dict[str, list[int]] = {}
        for i, cat in enumerate(self.cats):
            buckets.setdefault(cat.key, []).append(i)

        def part(key: str, mark: str, name: str) -> str:
            idxs = buckets.get(key, [])
            if not idxs:
                return f"{mark} {name} 0 组"
            waste = sum(self.groups[i].wasted for i in idxs)
            return f"{mark} {name} {len(idxs)} 组 / 可省 {format_size(waste)}"

        text = "     ".join([
            part("user", "✓", "可删"),
            part("system", "⛔", "不要动"),
            part("cloud", "☁", "云同步"),
            part("other", "?", "其他位置"),
        ])
        self.lbl_summary.configure(text=text)

    def _fill_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        key = self._filter_key()
        self.visible = []

        for i, (g, cat) in enumerate(zip(self.groups, self.cats)):
            if key == "all":
                ok = True
            elif key == "user":
                ok = cat.safe_to_delete
            elif key == "system":
                ok = cat.key == "system"
            else:
                ok = cat.key in ("other", "cloud")
            if not ok:
                continue
            self.visible.append(i)
            self.tree.insert(
                "", "end", iid=str(len(self.visible) - 1),
                text=" " + g.name,
                values=(cat.label, len(g.files), format_size(g.size),
                        format_size(g.wasted), os.path.dirname(g.files[0])),
                tags=(cat.key,),
            )

        if self.visible:
            self.tree.selection_set("0")
            self.tree.focus("0")
        else:
            self.listbox.delete(0, "end")
            self.current = None
            self.btn_del.configure(state="disabled")
            if not self.running and self.groups:
                cur = FILTERS[self.cmb_filter.current()][0]
                waste = sum(g.wasted for g in self.groups)
                self._status(
                    f"「{cur}」里没有内容；本次共找到 {len(self.groups)} 组 / 可省 "
                    f"{format_size(waste)}，把上面的「显示」切到「全部」或其他分类就能看到"
                )

    def _on_select(self, _evt=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        try:
            idx = self.visible[int(sel[0])]
        except (ValueError, IndexError):
            return
        self.current = self.groups[idx]
        self.current_cat = self.cats[idx]
        self._fill_files()

    def _on_pick(self, _evt=None) -> None:
        """在列表里点某一项时，把完整路径显示出来，方便核对。"""
        sel = list(self.listbox.curselection())
        if not sel:
            self.lbl_pick.configure(text="")
        elif len(sel) > 1:
            self.lbl_pick.configure(text=f"已选中 {len(sel)} 个，确认后将一并移入回收站")
        else:
            idx = sel[0]
            if 0 <= idx < len(self.files):
                self.lbl_pick.configure(text="选中：" + self.files[idx])

    def _fill_files(self) -> None:
        self.listbox.delete(0, "end")
        self.files = []
        if self.current is None:
            self.lbl_group.configure(text="选中左边一行，这里列出这一组里的每个副本")
            self.btn_del.configure(state="disabled")
            return
        self.files = list(self.current.files)
        for i, p in enumerate(self.files, 1):
            self.listbox.insert("end", f"{i}.  {p}")
        self.lbl_pick.configure(text="")

        names = {os.path.basename(p).lower() for p in self.files}
        head = (f"这一组共 {len(self.files)} 份，内容完全相同"
                f"（指纹 {self.current.digest or '—'}），第 1 个默认保留。")
        if len(names) > 1:
            head += "\n这几份的文件名不同，但内容完全一样，删掉多余的没有问题。"
        if self.current_cat.safe_to_delete:
            head += "\n已勾选第 1 个以外的副本，可自行调整。"
        else:
            head += f"\n该组位于「{self.current_cat.label}」，未预勾选。"
        self.lbl_group.configure(text=head)

        # 只有「可删」组才默认勾选副本；其余一律不预选，逼你手动确认
        if self.current_cat.safe_to_delete:
            for i in range(1, len(self.files)):
                self.listbox.selection_set(i)
        self.btn_del.configure(state="normal" if len(self.files) > 1 else "disabled")

    # --------------------------------------------------------------- 删除
    def _delete(self) -> None:
        idxs = list(self.listbox.curselection())
        if not idxs:
            messagebox.showinfo("没有选择", "请先在右侧选择要删除的副本。", parent=self)
            return
        if len(idxs) >= len(self.files):
            messagebox.showwarning(
                "至少保留一个", "这一组文件全被选中了，至少要保留一个副本。", parent=self
            )
            return

        targets = [self.files[i] for i in idxs]
        total = sum(self.current.size for _ in targets) if self.current else 0
        warn = ""
        if self.current_cat.key != "user":
            warn = f"\n注意：该组位于「{self.current_cat.label}」，{self.current_cat.detail}。"

        ok = messagebox.askyesno(
            "移入回收站",
            f"将把 {len(targets)} 个文件移入回收站：\n\n"
            + "\n".join(os.path.basename(t) for t in targets[:6])
            + ("\n…" if len(targets) > 6 else "")
            + f"\n\n预计释放 {format_size(total)}，回收站里可以恢复。{warn}",
            icon="warning",
            parent=self,
        )
        if not ok:
            return

        from send2trash import send2trash

        deleted: set[str] = set()
        failed: list[str] = []
        for t in targets:
            try:
                send2trash(t)
                deleted.add(t)
            except Exception:  # noqa: BLE001
                failed.append(t)

        for g in self.groups:
            g.files = [f for f in g.files if f not in deleted]
        self.groups = [g for g in self.groups if len(g.files) > 1]
        self._reclassify()
        self.current = None
        self.current_cat = OTHER
        self._fill_tree()
        self._update_summary()

        msg = f"已移入回收站 {len(deleted)} 个文件，释放 {format_size(total)}"
        if failed:
            msg += f"；{len(failed)} 个失败（可能被占用）"
        self._status(msg)

    def _status(self, text: str) -> None:
        self.lbl_status.configure(text=text)

    def _set_progress(self, done: int, total: int, unit: str) -> None:
        """有总量就走确定进度条，没有就走不确定（来回跑）的动画。"""
        if total > 0:
            if str(self.progress.cget("mode")) != "determinate":
                self.progress.stop()
                self.progress.configure(mode="determinate")
            self.progress.configure(maximum=total, value=min(done, total))
        else:
            if str(self.progress.cget("mode")) != "indeterminate":
                self.progress.configure(mode="indeterminate")
                self.progress.start(14)

    def _stop_progress(self) -> None:
        try:
            self.progress.stop()
            self.progress.configure(mode="determinate", maximum=1, value=0)
        except tk.TclError:
            pass

    def _on_close(self) -> None:
        self.cancel.set()
        self.destroy()
