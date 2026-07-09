@echo off
setlocal EnableExtensions

cd /d "%~dp0"

if /I not "%~1"=="--hidden" (
  wscript.exe //nologo "%~dp0run_silent.vbs"
  exit /b 0
)

if not exist "logs" mkdir "logs"
set "RUN_LAST=%~dp0logs\run_last.log"
set "RUN_LOG=%~dp0logs\run_%RANDOM%_%RANDOM%.log"

echo [%date% %time%] Starting zhimao_qianchuan_console > "%RUN_LOG%"
echo Project directory: %cd% >> "%RUN_LOG%"

echo Closing previous instance on port 8765 if present... >> "%RUN_LOG%"
for /f "tokens=5" %%P in ('netstat -ano -p tcp ^| findstr /R /C:":8765 .*LISTENING"') do (
  if not "%%P"=="" (
    echo Killing previous PID %%P >> "%RUN_LOG%"
    taskkill /PID %%P /T /F >> "%RUN_LOG%" 2>&1
  )
)
timeout /t 1 /nobreak >nul

if not exist ".venv\Scripts\python.exe" (
  echo ERROR: .venv\Scripts\python.exe not found. >> "%RUN_LOG%"
  copy /y "%RUN_LOG%" "%RUN_LAST%" >nul 2>&1
  exit /b 1
)

echo Python: %~dp0.venv\Scripts\python.exe >> "%RUN_LOG%"

".venv\Scripts\python.exe" -c "import eel" >> "%RUN_LOG%" 2>&1
if errorlevel 1 (
  echo ERROR: Python package eel is not available in .venv. >> "%RUN_LOG%"
  copy /y "%RUN_LOG%" "%RUN_LAST%" >nul 2>&1
  exit /b 1
)

echo Starting app... >> "%RUN_LOG%"
copy /y "%RUN_LOG%" "%RUN_LAST%" >nul 2>&1

".venv\Scripts\python.exe" "main.py" >> "%RUN_LOG%" 2>&1
set "EXIT_CODE=%ERRORLEVEL%"

echo App exited with code %EXIT_CODE%. >> "%RUN_LOG%"
copy /y "%RUN_LOG%" "%RUN_LAST%" >nul 2>&1
exit /b %EXIT_CODE%
