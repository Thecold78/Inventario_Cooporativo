@echo off
rem Inventario Cooporativo - instalacion completa en el servidor (sin Internet).
rem Descomprimir el paquete completo y ejecutar este archivo con clic derecho -> "Ejecutar como administrador".
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0servidor\instalar.ps1"
echo.
pause
