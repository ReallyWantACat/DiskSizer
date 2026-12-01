"""DiskSizer 入口。

    python run.py                 # 打开桌面窗口
    python run.py "C:\\"          # 打开窗口并扫描指定目录
    python run.py --cli C:\\ --top 20
    python run.py --selftest-open C:\\Users   # 自检：只测「打开文件夹」链路，结果写文件
"""

from __future__ import annotations

import os
import sys

# 让 `python run.py` 与 PyInstaller 打包后都能 import 到 disksizer 包
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)


def _selftest_open(target: str) -> int:
    """在冻结环境里逐条验证「打开文件夹」的链路，结果写文件。

    打包后的 exe 没有控制台，结果写到 exe 同目录的 open_selftest.txt。
    """
    import subprocess

    from disksizer.shell import open_folder

    lines = [f"target={target}"]

    # 诊断：进程的完整性级别 / 是否在 AppContainer 内
    try:
        r = subprocess.run(
            ["whoami", "/groups"],
            capture_output=True, text=True, encoding="gbk", errors="replace",
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
        for ln in (r.stdout or "").splitlines():
            low = ln.lower()
            if "label" in low or "标签" in ln or "appcontainer" in low:
                lines.append("TOKEN: " + " ".join(ln.split()))
    except Exception as exc:  # noqa: BLE001
        lines.append(f"TOKEN: probe failed {type(exc).__name__}: {exc}")

    try:
        os.startfile(target)  # type: ignore[attr-defined]
        lines.append("os.startfile: OK")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"os.startfile: FAIL {type(exc).__name__}: {exc}")

    # 关键实验：先把主线程初始化为 STA 再调 ShellExecute，看是否绕开 WinError 5
    try:
        import ctypes

        hr = ctypes.windll.ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
        lines.append(f"CoInitializeEx: hr=0x{hr & 0xFFFFFFFF:08x}")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"CoInitializeEx: FAIL {type(exc).__name__}: {exc}")

    try:
        os.startfile(target)  # type: ignore[attr-defined]
        lines.append("os.startfile after CoInit: OK")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"os.startfile after CoInit: FAIL {type(exc).__name__}: {exc}")

    try:
        subprocess.Popen(["explorer.exe", os.path.normpath(target)])
        lines.append("explorer.exe: spawned")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"explorer.exe: FAIL {type(exc).__name__}: {exc}")

    try:
        open_folder(target)
        lines.append("open_folder: OK")
        ok = True
    except Exception as exc:  # noqa: BLE001
        lines.append(f"open_folder: FAIL {type(exc).__name__}: {exc}")
        ok = False

    base = os.path.dirname(os.path.abspath(sys.executable))
    log = os.path.join(base, "open_selftest.txt")
    try:
        with open(log, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass
    return 0 if ok else 1


def main() -> int:
    argv = sys.argv[1:]

    if "--selftest-open" in argv:
        i = argv.index("--selftest-open")
        target = argv[i + 1] if i + 1 < len(argv) else "C:\\"
        return _selftest_open(target)

    if "--cli" in argv:
        from disksizer.cli import main as cli_main

        return cli_main([a for a in argv if a != "--cli"])

    try:
        from disksizer.ui import main as ui_main
    except ImportError as e:  # 界面还没就绪时给出可用的退路
        print(f"界面模块不可用（{e}）。\n可以用命令行版：python run.py --cli \"C:\\\" --top 20")
        return 1

    return ui_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
