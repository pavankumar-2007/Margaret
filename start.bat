@echo off
rem Margret launcher for Windows. Double-click this file.
cd /d "%~dp0"
echo.
echo === Margret ===

set PY=python
where python >nul 2>nul
if errorlevel 1 set PY=py
where %PY% >nul 2>nul
if errorlevel 1 goto nopython

echo Installing the two small packages it needs (first run only)...
%PY% -m pip install -q -r requirements.txt

if exist .env goto haveenv
copy .env.example .env >nul
echo Created a .env file. Open it in Notepad to paste your Anthropic key, or leave it empty to use Ollama.
:haveenv

echo Starting the server. Leave this window open while you use the app.
start "" cmd /c "timeout /t 3 >nul & start http://localhost:5000"
%PY% app.py
pause
exit /b 0

:nopython
echo Python was not found. Install it from https://www.python.org/downloads/
echo and tick "Add Python to PATH" during setup, then double-click start.bat again.
pause
