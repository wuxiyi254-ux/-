@echo off
chcp 65001 >nul
title 微信回复助手 v1.2.0
color 0A
mode con cols=80 lines=30

echo.
echo    ╔══════════════════════════════════════════╗
echo    ║                                          ║
echo    ║       微 信 回 复 助 手   v1.2.0       ║
echo    ║       多 AI 接入 · 关键词回复 · 智能值班 ║
echo    ║                                          ║
echo    ╚══════════════════════════════════════════╝
echo.
echo    正在启动，请稍候...
echo.

"%~dp0微信回复助手.exe"

echo.
echo    程序已退出。
pause
