@echo off
setlocal
chcp 65001 >nul
set "SCRIPT_DIR=%~dp0"
set "ACTION=%~1"
set "CANDIDATE=R13-07"
set "BROWSER=-OpenBrowser"
set "NO_PAUSE=0"
shift
:args
if "%~1"=="" goto run
if /I "%~1"=="--r13-08" goto candidate
if /I "%~1"=="--r13-09" goto candidate09
if /I "%~1"=="--no-pause" goto quiet
if /I "%~1"=="-NoPause" goto quiet
if /I "%~1"=="--no-browser" goto silent
if /I "%~1"=="-NoBrowser" goto silent
echo Unsupported option.
exit /b 2
:candidate
set "CANDIDATE=R13-08"
shift
goto args
:candidate09
set "CANDIDATE=R13-09"
shift
goto args
:silent
set "BROWSER=-NoBrowser"
:quiet
set "NO_PAUSE=1"
shift
goto args
:run
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%r13_07_windows_cloud_ctl.ps1" %ACTION% -Candidate %CANDIDATE% %BROWSER%
set "RESULT=%ERRORLEVEL%"
if "%NO_PAUSE%"=="0" pause
exit /b %RESULT%
