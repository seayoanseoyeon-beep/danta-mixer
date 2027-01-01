#!/bin/bash
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then echo "파이썬이 없습니다. 열리는 페이지에서 설치한 뒤 다시 실행하세요."; open https://www.python.org/downloads/; read -r; exit; fi
[ -x .venv/bin/python ] || { echo "처음 한 번만 준비합니다. 1~2분 걸립니다."; python3 -m venv .venv; }
.venv/bin/python -c "import numpy, requests" 2>/dev/null || .venv/bin/python -m pip install -q numpy requests
.venv/bin/python run.py
