"""Verifica que los archivos que generan los recolectores (con datos FICTICIOS) los reconozca y lea la app.

Requiere PowerShell (pwsh o powershell). Ejecutar desde la raíz:  python tests/test_recolectores.py
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

RAIZ = pathlib.Path(__file__).resolve().parent.parent
T = pathlib.Path(tempfile.mkdtemp())
os.environ["INVENTARIO_RAW"] = str(T / "raw")
os.environ["INVENTARIO_DB"] = str(T / "DATABASE" / "inventario.db")
os.environ["INVENTARIO_CONFIG"] = str(T / "config.json")
(T / "config.json").write_text('{"dominios_propios": ["DEMO"]}', encoding="utf-8")
sys.path.insert(0, str(RAIZ / "APP"))
import importar  # noqa: E402

# En Windows se prueba con el PowerShell 5.1 que trae el sistema (el que usa la tarea programada del servidor)
ps = os.environ.get("PWSH") or shutil.which("powershell") or shutil.which("pwsh")
if not ps:
    print("SIN PowerShell: se omiten las pruebas de recolectores")
    sys.exit(0)
r = subprocess.run([ps, "-NoProfile", "-File", str(RAIZ / "tests" / "test_recolectores.ps1"), str(T / "raw")], capture_output=True, text=True)
print(r.stdout.strip())
_ver = subprocess.run([ps, "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"], capture_output=True, text=True).stdout.strip()
print(f"   (PowerShell {_ver})")
if r.returncode != 0:
    print(r.stderr)
    sys.exit(1)

ok = 0


def check(c, msg):
    global ok
    if not c:
        print("FALLA:", msg)
        sys.exit(1)
    ok += 1


esperado = {"Active_Directory.csv": ("ad", 2), "Vcenter.csv": ("vcenter", 1), "SentinelOne.csv": ("s1", 2),
            "PatchManager.csv": ("patch", 2), "nagios.csv": ("nagios", 2)}
for nombre, (fuente, n) in esperado.items():
    fu, filas, _ = importar.detectar(T / "raw" / nombre)
    check(fu == fuente, f"{nombre}: la app lo reconoce como {fuente} (dio {fu})")
    regs = importar.PARSERS[fuente](filas, {})
    check(len(regs) == n, f"{nombre}: {n} registros (dio {len(regs)})")
    if fuente in ("ad", "s1", "patch"):
        check(regs[0]["ultimo_contacto"], f"{nombre}: lee la fecha de último contacto")
    if fuente == "s1":
        check(regs[1]["estado"] == "Desinstalado" and regs[0]["detalle"]["Último usuario"] == "DEMO\\usuario", "SentinelOne: estado y último usuario")
    if fuente == "patch":
        check(regs[0]["estado"] == "Instalado satisfactoriamente", "Patch: estado que la app considera instalado")
    if fuente == "vcenter":
        check(regs[0]["estado"] == "Encendida" and regs[0]["clave_origen"] == "SRVDEMO01" and regs[0]["detalle"]["Ambiente"] == "Producción",
              "vCenter: encendida, nombre por DNS y atributo (la plantilla se excluye)")
    if fuente == "ad":
        check(regs[0]["ultimo_contacto"] == "2026-12-18 12:01", "AD: fecha exacta")

log = importar.importar()
check(any("Active Directory: 2 de 2 equipos con fecha" in l or "1 de 2" in l for l in log), "importación completa con los archivos de los recolectores")
shutil.rmtree(T, ignore_errors=True)
print(f"OK: {ok} pruebas de lectura de los archivos de recolectores")
