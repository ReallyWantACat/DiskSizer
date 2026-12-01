# DiskSizer · 磁盘空间透视

A small Windows desktop tool that shows how much space every folder really takes —
folder list + treemap, drive switcher, recycle-bin cleanup and a content-based duplicate finder.

用 Python + tkinter 写的本地磁盘空间分析工具：十几秒扫完一整块盘，用文件夹列表和方格图
看清空间被谁占用，并支持安全清理。

![icon](disksizer/assets/disksizer-256.png)

---

## 功能

**看清空间**

- 整盘扫描：多线程遍历，80 万个文件约 11–15 秒
- 文件夹列表：按大小排序，显示大小 / 占比 / 文件数，占比越高颜色越醒目
- 方格图（squarified treemap）：面积正比于占用，一眼看出大头
- 下钻：双击进入子目录，面包屑 / `Backspace` 返回
- 筛选：按名称过滤、只看大于某个体积的文件夹
- 详情栏：选中目录的路径、占比、文件数、该目录下最大的文件

**动手清理**

- 打开文件夹 / 在资源管理器定位 / 复制路径
- 移入回收站：二次确认，明确告知将释放多少空间，可恢复
- 重复文件检测：按内容比对，并按所在位置给出「可删 / 不要动」建议

**多盘支持**

- 顶部下拉切换 C: / D: 等本地磁盘，记住上次选择

---

## 下载

不需要 Python 环境，直接下载单文件程序：

**[⬇ 下载 DiskSizer.exe（v1.0.0）](https://github.com/ReallyWantACat/DiskSizer/releases/latest/download/DiskSizer.exe)**

双击运行即可，首次启动会解压到临时目录（约 2–3 秒）。

> 程序没有做代码签名，首次运行时 Windows 可能提示「未知发布者」，选择「仍要运行」即可。

## 从源码运行

```powershell
pip install -r requirements.txt
python run.py            # 打开窗口，默认扫描系统盘
python run.py "D:\"      # 指定盘符或目录
```

命令行版（不开窗口）：

```powershell
python run.py --cli C:\ --top 20 --files
python run.py --cli D:\ --top 10 --json out.json
```

### 打包成 exe

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1                 # 目录版，启动快
powershell -ExecutionPolicy Bypass -File build.ps1 -SingleFile     # 单文件版，方便分享
```

- 目录版产物在 `dist\DiskSizer\DiskSizer.exe`，不解压、启动快。
- 单文件版产物是 `dist\DiskSizer.exe`（约 10.7 MB），首次启动会解压到临时目录。
- 可选参数 `-Deploy "D:\Tools\DiskSizer"` 在打包后复制到指定位置。

---

## 使用说明

| 操作 | 效果 |
|---|---|
| 单击方块 / 列表行 | 选中，详情栏显示大小、占比、最大文件 |
| 双击方块 / 列表行 | 进入该文件夹 |
| `Backspace` / 「↑ 上一级」 | 返回上一层 |
| 点面包屑 | 跳到任意上层 |
| 「过滤」框 | 按名称筛选当前层 |
| 「最小」下拉 | 只看 ≥ 100 MB / 500 MB / 1 GB / 5 GB |
| `F5` / 「重新扫描」 | 重新扫描 |
| 「移入回收站」 | 删除选中文件夹（二次确认，可从回收站恢复） |

### 重复文件检测

先按大小分组，只对同大小的文件计算头部 64 KB 指纹，仍撞车的才计算全文件 BLAKE2b，
所以昂贵操作只作用于极少数候选。

结果按「可省空间」排序，并按所在位置分类：

| 建议 | 判定 | 默认勾选 |
|---|---|---|
| ✓ 可删 | 组内全部副本都在 下载/桌面/文档/图片/视频/音乐 | 是（除第一个外） |
| ⛔ 不要动 | 组内有副本在 Program Files / Windows / AppData / ProgramData | 否 |
| ☁ 云同步 | 涉及 OneDrive，删除会同步到云端 | 否 |
| ? 其他位置 | 自建目录、游戏存档等 | 否 |

**注意**：内容相同不等于可以随便删。安装目录里的重复文件往往是程序运行必需的副本，
删了会出错；判定「可删」只是按位置给的保守建议，删除前请自己确认。

---

## 几个实现上的坑

这些是开发过程中真实踩到的，写在代码注释里，也记在这里：

1. **长路径**：Windows 260 字符限制，访问时统一加 `\\?\` 前缀。
2. **junction / 符号链接**：`C:\Documents and Settings` 这类链接跟进去会重复计算甚至死循环，
   必须按 reparse point 属性跳过。
3. **无权限目录**：`System Volume Information`、其他用户目录会抛 `PermissionError`，
   只计数、不中断，界面上提示「有 N 个目录无权限」。
4. **低完整性目录**：如果把 exe 放在带 `Mandatory Label\Low` 的目录里，进程会被降权运行，
   结果是「打开文件夹」和「移入回收站」全部报 `WinError 5`，`explorer.exe` 甚至报 `0xc0000142`。
   解决办法是把可执行文件放在普通目录，必要时执行
   `icacls <目录> /setintegritylevel (OI)(CI)M`。
5. **PyInstaller 单文件模式**：`--onefile` 每次启动都要把内容解压到 `%TEMP%`，
   某些环境下会被安全策略拦下（`Could not create temporary directory`），
   因此本项目使用 `--onedir`。

---

## 项目结构

```
disksizer/
  scanner.py     并行扫描、后序聚合、容错
  model.py       格式化与树查询
  treemap.py     squarified treemap 布局（纯计算，可单测）
  ui.py          主窗口
  drives.py      驱动器枚举与上次选择记忆
  dupfind.py     重复文件算法
  classify.py    重复文件的路径分类
  dupui.py       重复文件窗口
  cli.py         命令行版
  shell.py       打开 / 定位 / 回收站 / 管理员判断
  assets/        图标
tests/           treemap、扫描、查重、分类、驱动器、界面冒烟测试
run.py           入口
build.ps1        PyInstaller 打包
```

## 测试

```powershell
python -m unittest discover -s tests
```

44 项测试，覆盖 treemap 布局（面积守恒、无重叠）、扫描聚合、重复文件、路径分类、
驱动器枚举，以及会真实创建 Tk 窗口的界面冒烟测试。

## 已知限制

- 只有 Windows 版（大量使用 Win32 路径与 shell 行为）
- 非管理员运行时，系统保护目录不计入，总量会比实际偏小
- 没有做扫描结果缓存，每次启动都重新扫描

## 作者

**WYJ**（GitHub: [@ReallyWantACat](https://github.com/ReallyWantACat)）
邮箱：2998426991@qq.com

## License

MIT
