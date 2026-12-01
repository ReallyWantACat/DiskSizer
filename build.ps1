# 打包 DiskSizer 为可双击运行的目录（PyInstaller onedir）
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File build.ps1
#   powershell -ExecutionPolicy Bypass -File build.ps1 -Deploy "D:\Tools\DiskSizer"
#
# 为什么用 --onedir 而不是 --onefile：
#   单文件模式每次启动都要把内容解压到 %TEMP%，部分环境下会被安全策略拦下，
#   报 "Could not create temporary directory"。目录版不解包，启动更快也更稳。
param(
    [string]$Deploy = ""
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

python -m PyInstaller `
    --noconfirm --clean --onedir --windowed `
    --name DiskSizer `
    --icon "disksizer\assets\disksizer.ico" `
    --add-data "disksizer\assets\disksizer.ico;disksizer\assets" `
    --add-data "disksizer\assets\disksizer-256.png;disksizer\assets" `
    --hidden-import disksizer.ui `
    --hidden-import disksizer.dupui `
    --hidden-import disksizer.cli `
    --hidden-import disksizer.drives `
    --hidden-import disksizer.classify `
    --hidden-import disksizer.treemap `
    run.py

$built = Join-Path $PSScriptRoot "dist\DiskSizer"
$exe = Join-Path $built "DiskSizer.exe"
if (-not (Test-Path $exe)) {
    Write-Error "打包失败：没有找到 $exe"
}
$mb = [math]::Round((Get-ChildItem $built -Recurse -File | Measure-Object Length -Sum).Sum / 1MB, 1)
Write-Host "打包完成：$exe（$mb MB）"

if ($Deploy) {
    if (Get-Process DiskSizer -ErrorAction SilentlyContinue) {
        Write-Warning "DiskSizer 正在运行，请先退出再部署"
        exit 1
    }
    if (Test-Path $Deploy) { Remove-Item $Deploy -Recurse -Force }
    Copy-Item $built $Deploy -Recurse -Force
    Write-Host "已复制到：$Deploy"
}
