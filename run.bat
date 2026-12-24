@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First run: setting up, this takes a minute...
  py -3 -m venv .venv || python -m venv .venv || goto :failed
)
".venv\Scripts\python.exe" -c "import flask, numpy, webview" 2>nul || ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :failed
start "" ".venv\Scripts\pythonw.exe" desktop.py
exit /b
:failed
echo.
echo Setup failed. The message above should say why.
pause
