@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"

echo ============================================
echo   微信回复助手 - 打包脚本（控制台版）
echo ============================================
if not exist "%PY%" (
    echo [错误] 未找到完整版 Python（含 tkinter）：%PY%
    echo 请先安装 Python 3.12，或修改本脚本中的 PY 路径。
    pause
    exit /b 1
)

echo [1/2] 开始打包（约 1~3 分钟，请稍候）...
"%PY%" -m PyInstaller --noconfirm --clean ^
  --onefile ^
  --name "wechat-reply-assistant" ^
  --icon "assets\app.ico" ^
  --collect-all wxauto4 ^
  --collect-all comtypes ^
  --collect-submodules comtypes ^
  --hidden-import pythoncom --hidden-import win32com ^
  --hidden-import win32gui --hidden-import win32process --hidden-import win32clipboard ^
  --hidden-import comtypes --hidden-import psutil ^
  "main.py"

echo.
echo [2/2] 校验产物...
if exist "dist\wechat-reply-assistant.exe" (
    if exist "dist\微信回复助手.exe" del "dist\微信回复助手.exe"
    ren "dist\wechat-reply-assistant.exe" "微信回复助手.exe"
    echo 打包成功！输出文件：dist\微信回复助手.exe
    dir "dist\微信回复助手.exe" | findstr "微信回复助手"
) else (
    echo [错误] 打包失败，请查看上方错误信息。
)
echo.
pause
