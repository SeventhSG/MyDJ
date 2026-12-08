@echo off
rem Starts MyDJ (dev build). If it is already open, does nothing.
tasklist /FI "IMAGENAME eq mydj.exe" | find /I "mydj.exe" >nul && exit /b 0
cd /d "%~dp0..\app"
npm run tauri dev -- -- -j 4
