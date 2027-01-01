@echo off
rem WMTEWI R13-06 one-click START (SSH tunnel + core health + worker + register/heartbeat + capability + web)
rem 双击人工启动默认在服务就绪后打开一次 Web 入口；传入 --no-browser 或 -NoBrowser 时静默不弹浏览器且不阻塞。
chcp 65001 >nul
set "EXTRA_ARG=-OpenBrowser"
set "NO_PAUSE=0"
if /I "%~1"=="--no-browser" (
    set "EXTRA_ARG=-NoBrowser"
    set "NO_PAUSE=1"
)
if /I "%~1"=="-NoBrowser" (
    set "EXTRA_ARG=-NoBrowser"
    set "NO_PAUSE=1"
)
if /I "%~1"=="--no-pause" set "NO_PAUSE=1"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\r13_06_worker_ctl.ps1" start %EXTRA_ARG%
set "RESULT=%ERRORLEVEL%"
if "%NO_PAUSE%"=="0" (
    echo.
    pause
)
exit /b %RESULT%
