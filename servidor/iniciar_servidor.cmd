@echo off
rem Inventario Cooporativo - arranque en el servidor (lo ejecuta la tarea "Inventario Cooporativo - aplicacion").
rem Escucha SOLO en 127.0.0.1: se entra por IIS (https), nunca directo.
set INVENTARIO_SERVIDOR=1
cd /d "%~dp0..\APP"
python -m uvicorn main:app --host 127.0.0.1 --port 8001 --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-access-log >> "%~dp0..\servidor\app.log" 2>&1
