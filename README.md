# Inventario Cooporativo

App web local (FastAPI + SQLite) que lee las bajadas de las distintas aplicaciones (Active Directory, vCenter, SentinelOne, Patch Manager, Nagios y Veeam) y muestra qué equipos están cubiertos por cada una, cuáles están duplicados, cuáles no tienen alerta o backup y los hallazgos.

- Estado actual y pendientes: [docs/ESTADO.md](docs/ESTADO.md)
- Flujo de trabajo local + GitHub con PowerShell: [docs/FLUJO_DE_TRABAJO.md](docs/FLUJO_DE_TRABAJO.md) (`.\inventario.ps1 estado`)
- Código: `APP/` (`main.py`, `db.py`, `views.py`, `importar.py`, `templates/`, `static/`) · reglas: `config.json`
- Arranque: `iniciar_inventario.bat` (http://127.0.0.1:8001) · Importación: `importar_datos.bat` · Diagnóstico: `diagnostico.bat`
- Las bajadas van en `raw/` y **no se versionan** (datos confidenciales). Ver `raw/LEEME.txt`.
