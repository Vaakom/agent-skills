@echo off
setlocal
"C:\AI\Tools\yandex-books\venv\Scripts\python.exe" -I -B -X utf8 "%~dp0scripts\books.py" login
if errorlevel 1 (
  echo Login failed.
  pause
  exit /b 1
)
echo Login complete.
pause
