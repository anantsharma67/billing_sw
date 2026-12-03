@echo off
cd /d %~dp0
if not exist venv (
  python -m venv venv
  venv\Scripts\pip install -r requirements.txt
)
start "" cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:5000"
venv\Scripts\python app.py
