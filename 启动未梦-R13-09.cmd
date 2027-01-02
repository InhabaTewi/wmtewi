@echo off
call "%~dp0scripts\r13_07_windows_cloud_entry.cmd" start --r13-09 %*
exit /b %ERRORLEVEL%
