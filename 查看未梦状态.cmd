@echo off
rem WMTEWI R13-06 one-click STATUS (tunnel + core health + worker register/heartbeat + capability + pool snapshot)
chcp 65001 >nul
set "NO_PAUSE=0"
if /I "%~1"=="--no-pause" set "NO_PAUSE=1"
if /I "%~1"=="-NoPause" set "NO_PAUSE=1"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\r13_06_worker_ctl.ps1" status
set "RESULT=%ERRORLEVEL%"
if "%NO_PAUSE%"=="0" (
    echo.
    pause
)
exit /b %RESULT%
