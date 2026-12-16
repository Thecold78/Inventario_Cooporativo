@echo off
title Inventario Cooporativo
cd /d "%~dp0APP"
if exist "%~dp0.apagado" del "%~dp0.apagado"
set PY=C:\Users\dmedina\AppData\Local\Python\bin\python.exe
if not exist "%PY%" set PY=python

"%PY%" -c "import fastapi, uvicorn, jinja2, openpyxl" >nul 2>&1
if errorlevel 1 (
  echo Faltan librerias. Instalando...
  "%PY%" -m pip install -r requirements.txt
)

echo Cerrando instancias anteriores en el puerto 8001...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }"
timeout /t 2 /nobreak >nul
echo Iniciando Inventario Cooporativo. Se abrira el navegador en unos segundos...
start "" /min powershell -NoProfile -Command "Start-Sleep 4; Start-Process 'http://127.0.0.1:8001/'"
"%PY%" -m uvicorn main:app --host 127.0.0.1 --port 8001
if exist "%~dp0.apagado" (
  del "%~dp0.apagado"
  exit
)
echo.
echo La aplicacion se detuvo. Si ves un error arriba, copialo y pasamelo.
pause
