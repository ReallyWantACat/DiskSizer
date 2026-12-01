# 打包 DiskSizer
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File build.ps1                  # 目录版，启动快，适合本地用
#   powershell -ExecutionPolicy Bypass -File build.ps1 -SingleFile      # 单文件版，方便分享
#   powershell -ExecutionPolicy Bypass -File build.ps1 -Deploy "D:\Tools\DiskSizer"
#
# 两种模式的区别：
#   目录版（--onedir）：产物是一个文件夹，不解压，启动快；适合自己长期使用。
#   单文件版（--onefile）：产物是一个 exe，首次启动要解压到 %TEMP%，慢 2-3 秒；
#                        适合发给别人。
param(
    [string]$Deploy = "",
    [switch]$SingleFile
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$mode = if ($SingleFile) { "--onefile" } else { "--onedir" }

python -m PyInstaller `
    --noconfirm --clean $mode --windowed `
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

if ($SingleFile) {
    $exe = Join-Path $PSScriptRoot "dist\DiskSizer.exe"
    if (-not (Test-Path $exe)) { Write-Error "打包失败：没有找到 $exe" }
    $mb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host "打包完成：$exe（$mb MB，单文件）"
    Write-Host "SHA256: $((Get-FileHash $exe -Algorithm SHA256).Hash)"
} else {
    $built = Join-Path $PSScriptRoot "dist\DiskSizer"
    $exe = Join-Path $built "DiskSizer.exe"
    if (-not (Test-Path $exe)) { Write-Error "打包失败：没有找到 $exe" }
    $mb = [math]::Round((Get-ChildItem $built -Recurse -File | Measure-Object Length -Sum).Sum / 1MB, 1)
    Write-Host "打包完成：$exe（整个目录 $mb MB）"
}

if ($Deploy) {
    if (Get-Process DiskSizer -ErrorAction SilentlyContinue) {
        Write-Warning "DiskSizer 正在运行，请先退出再部署"
        exit 1
    }
    $src = if ($SingleFile) { Join-Path $PSScriptRoot "dist\DiskSizer.exe" } else { Join-Path $PSScriptRoot "dist\DiskSizer" }
    if (Test-Path $Deploy) { Remove-Item $Deploy -Recurse -Force }
    Copy-Item $src $Deploy -Recurse -Force
    Write-Host "已复制到：$Deploy"
}
