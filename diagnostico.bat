@echo off
cd /d "%~dp0APP"
set PY=C:\Users\dmedina\AppData\Local\Python\bin\python.exe
if not exist "%PY%" set PY=python
"%PY%" importar.py --diagnostico
pause
