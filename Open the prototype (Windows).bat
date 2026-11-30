@echo off
rem Double-click on Windows. The first time it sets itself up (a minute or two, needs the internet once).
cd /d "%~dp0"
if not exist .venv (
  echo Setting up. This happens once and takes a minute or two.
  py -3 -m venv .venv || python -m venv .venv
  .venv\Scripts\python -m pip install -q -r requirements.txt
)
rem A folder set up by an earlier version: the packages that serve the pages, once.
.venv\Scripts\python -c "import fastapi, uvicorn, python_multipart" >nul 2>&1 || .venv\Scripts\python -m pip install -q -r requirements.txt
rem With a key file (.env) in this folder, new questions can be sent to the AI. That needs the AI packages, once.
if exist .env (
  .venv\Scripts\python -c "import google.genai" >nul 2>&1 || .venv\Scripts\python -m pip install -q -r requirements-ai.txt
)
.venv\Scripts\python -m calder_abm.db data\calder_abm.db >nul 2>&1
if errorlevel 1 (
  echo Building the account list. A few seconds.
  set CALDER_AI=saved
  .venv\Scripts\python -m calder_abm.pipeline >nul
  set CALDER_AI=
)
echo.
echo Open http://127.0.0.1:8760 in your browser. Leave this window open while you use it.
echo.
.venv\Scripts\python -m server --port 8760
pause
