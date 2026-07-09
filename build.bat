@echo off
chcp 65001 > nul
setlocal

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
)

".venv\Scripts\python.exe" -m pip install -r requirements.txt
".venv\Scripts\python.exe" -m pip install pyinstaller
".venv\Scripts\python.exe" -m playwright install chromium

".venv\Scripts\pyinstaller.exe" --noconfirm packaging\zhimao_qianchuan_console.spec

echo.
echo Build finished. Check dist\zhimao_qianchuan_console
pause
