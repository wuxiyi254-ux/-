@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo 启动微信回复助手...
if exist "..\\.runtime\\py312\\python.exe" (
    "..\\.runtime\\py312\\python.exe" main.py %*
) else (
    echo [错误] 未找到便携 Python（.runtime\py312），请先运行 setup.bat 或手动安装依赖。
    echo 你可以用系统 Python 运行：python main.py
)
pause
