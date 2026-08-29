@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

echo ============================================
echo  重建微信 AI 自动回复插件运行环境
echo  （仅当 .runtime 缺失或损坏时才需要运行）
echo ============================================

if exist ".runtime\py312\python.exe" goto :deps

echo [1/3] 下载便携 Python 3.12 ...
if not exist ".runtime" mkdir ".runtime"
curl.exe -sL -o ".runtime\python-3.12.9-embed-amd64.zip" "https://www.python.org/ftp/python/3.12.9/python-3.12.9-embed-amd64.zip"
if errorlevel 1 (
    echo 下载失败，请检查网络后重试。
    pause
    exit /b 1
)

echo [2/3] 解压到 .runtime\py312 ...
powershell -NoProfile -Command "Expand-Archive -Force -Path '.runtime\python-3.12.9-embed-amd64.zip' -DestinationPath '.runtime\py312'"

echo [3/3] 启用 site-packages ...
powershell -NoProfile -Command "$p='.runtime\py312\python312._pth'; $c=(Get-Content $p -Raw); $c=$c -replace '#import site','import site'; [System.IO.File]::WriteAllText((Resolve-Path $p), $c, (New-Object System.Text.UTF8Encoding $false))"

:deps
echo 安装依赖（wxauto4、openai，来自官方 PyPI）...
curl.exe -sL -o ".runtime\get-pip.py" "https://bootstrap.pypa.io/get-pip.py"
".runtime\py312\python.exe" ".runtime\get-pip.py" --no-warn-script-location
".runtime\py312\python.exe" -m pip install -r requirements.txt -i https://pypi.org/simple
if errorlevel 1 (
    echo 依赖安装失败，请检查网络后重试。
    pause
    exit /b 1
)

echo 添加 tkinter 占位文件（便携版缺失，wxauto4 仅 import 不使用）...
echo # Minimal tkinter placeholder for portable python.> ".runtime\py312\Lib\site-packages\tkinter.py"

echo.
echo 环境搭建完成。运行 run.bat 即可启动。
pause
