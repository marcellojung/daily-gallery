@echo off
rem Daily Gallery setup for Windows. Keep this file ASCII only.
setlocal
set PYTHONUTF8=1
chcp 65001 >nul
cd /d "%~dp0"
py -3 --version >nul 2>nul
if not errorlevel 1 (
  py -3 setup.py %*
  goto done
)
python --version >nul 2>nul
if not errorlevel 1 (
  python setup.py %*
  goto done
)
echo Python 3.9 or later is required.
echo Open PowerShell, run this command, then run this file again:
echo.
echo   winget install --id Python.Python.3.13
echo.
:done
if not defined CI pause
