@echo off
call "%~dp0scripts\r13_07_windows_cloud_entry.cmd" stop --r13-08 %*
exit /b %ERRORLEVEL%
