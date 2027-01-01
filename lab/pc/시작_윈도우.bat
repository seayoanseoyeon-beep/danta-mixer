@echo off
set PYTHONUTF8=1
cd /d "%~dp0"
set PY=py -3
%PY% --version >nul 2>nul || set PY=python
%PY% --version >nul 2>nul || (
  echo 파이썬이 없습니다. 열리는 페이지에서 설치하고 Add python.exe to PATH 를 체크하세요.
  start https://www.python.org/downloads/
  pause
  exit /b
)
if not exist ".venv\Scripts\python.exe" (
  echo 처음 한 번만 준비합니다. 1~2분 걸립니다.
  %PY% -m venv .venv
)
".venv\Scripts\python.exe" -c "import numpy, requests" 2>nul || ".venv\Scripts\python.exe" -m pip install -q numpy requests
".venv\Scripts\python.exe" run.py
pause
