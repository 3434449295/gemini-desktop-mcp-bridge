@echo off
setlocal
cd /d "%~dp0" || exit /b 1
echo Gemini Desktop MCP Bridge - local setup and offline checks
echo Requires Python 3.12 with the Windows py launcher.
if exist ".venv\Scripts\python.exe" goto check
py -3.12 -m venv .venv || goto fail
:check
".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info[:2] != (3, 12) or sys.prefix == sys.base_prefix)" || goto fail
".venv\Scripts\python.exe" -m pip --version >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m ensurepip || goto fail
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
".venv\Scripts\python.exe" -m unittest -v test_bridge test_sessions test_web_bridge test_mcp_http_server || goto fail
echo.
echo Ready. Next steps (default Web mode):
echo   1. .\.venv\Scripts\python.exe bridge.py --init-ext
echo   2. Load unpacked "extension" folder in edge://extensions or chrome://extensions
echo   3. .\.venv\Scripts\python.exe bridge.py "Use multiply to calculate 17 times 23."
echo   (Fallback Desktop mode: add --transport desktop)
if /i not "%~1"=="--no-pause" pause
exit /b 0
:fail
echo Setup failed. Check Python 3.12, the local .venv and the errors above.
if /i not "%~1"=="--no-pause" pause
exit /b 1
