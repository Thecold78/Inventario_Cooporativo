"""Pruebas de Inventario Cooporativo con datos FICTICIOS en una carpeta temporal.

Ejecutar desde la raíz del repositorio:  python tests/test_inventario.py
No toca raw\\ ni DATABASE\\ reales.
"""
import os
import pathlib
import sys
import tempfile

T = pathlib.Path(tempfile.mkdtemp())
os.environ["INVENTARIO_RAW"] = str(T / "raw")
os.environ["INVENTARIO_DB"] = str(T / "DATABASE" / "inventario.db")
os.environ["INVENTARIO_CONFIG"] = str(T / "config.json")
(T / "config.json").write_text('{"dominios_propios": ["DEMO"], "dias_parque_activo": 90}', encoding="utf-8")
RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "APP"))
sys.path.insert(0, str(RAIZ / "tests"))

import datos_prueba  # noqa: E402
import db  # noqa: E402
import importar  # noqa: E402
import views  # noqa: E402
import cruce  # noqa: E402

ok = 0


def check(cond, msg):
    global ok
    if not cond:
        print("FALLA:", msg)
        sys.exit(1)
    ok += 1


# 1) normalización
check(importar.clave_equipo("srv01.empresa.local") == "SRV01", "quita el dominio")
check(importar.clave_equipo("VITAL\\pc01") == "PC01", "quita el prefijo de dominio")
check(importar.clave_equipo("N/A") is None, "N/A es vacío")
check(importar.norm_uuid("VMware-42 01 ce 6b e3 f7 0e 06-ac 62 0f aa a0 7a 37 2f")
      == importar.norm_uuid("4201ce6b-e3f7-0e06-ac62-0faaa07a372f"), "UUID SentinelOne = vCenter")
check(importar.norm_uuid("5CD62329VZ") is None, "una serie física no es UUID")
check(str(importar.fecha("oct. 13, 2026 07:41 p. m.")) == "2026-10-13 19:41:00", "fecha Patch Manager")
check(str(importar.fecha("Dec 15, 2026 04:44:56 PM")) == "2026-12-15 16:44:56", "fecha SentinelOne")
check(str(importar.fecha("5/12/2026 16:10")) == "2026-12-05 16:10:00", "fecha AD d/m/aaaa")

# 2) importación completa
datos_prueba.generar(T / "raw")
(T / "raw" / "LEEME.txt").write_text("texto", encoding="utf-8")
(T / "raw" / "otra_cosa.csv").write_text("a,b\n1,2\n", encoding="utf-8")
log = importar.importar()
texto = "\n".join(log)
check("LEEME" not in texto, "LEEME se ignora")
check("otra_cosa.csv: se ignora" in texto, "archivo desconocido se informa")
for app in ("Active Directory", "vCenter", "SentinelOne", "Patch Manager", "Nagios", "Veeam"):
    check(f"OK {app}" in texto, f"importa {app}")

con = db.conectar()
q = lambda sql: con.execute(sql).fetchone()[0]  # noqa
check(q("SELECT COUNT(*) FROM equipos") == 270, "270 equipos consolidados")
check(q("SELECT COUNT(*) FROM registros WHERE fuente='vcenter' AND nombre='PLANTILLA_W2022'") == 0, "excluye plantillas")
check(q("SELECT clave FROM registros WHERE nombre='srvdemo12-nuevo'") == "SRVDEMO12", "SentinelOne se une por UUID")
check(q("SELECT clave FROM registros WHERE fuente='nagios' AND nombre LIKE 'srvdemo01.%'") == "SRVDEMO01", "Nagios FQDN")
check(q("SELECT en_veeam FROM equipos WHERE clave='SRVDEMO07'") == 1, "Veeam se une por nombre de VM (VM sin DNS)")
check(q("SELECT COUNT(*) FROM equipos WHERE duplicado=1") == 4, "4 duplicados")
check(q("SELECT dup_detalle FROM equipos WHERE clave='DEMO00009X-OLD'").startswith("Misma serie"), "duplicado por serie")
check(q("SELECT COUNT(*) FROM equipos WHERE fuera_inventario=1") == 15, "15 fuera de inventario (incluye 10 de otro dominio)")
check(q("SELECT categoria FROM equipos WHERE clave='SWCORE01'") == "Sin clasificar", "switch sin clasificar")
check(q("SELECT categoria FROM equipos WHERE clave='FISDEMO1'") == "Servidor", "servidor físico")
check(q("SELECT backup FROM equipos WHERE clave='FISDEMO1'") == "No evaluado", "backup no se evalúa en físicos")
check(q("SELECT COUNT(*) FROM equipos WHERE backup='Falta'") == 12, "12 VMs sin backup")

# 3) VMs apagadas: sólo se les exige backup
apagadas = con.execute("SELECT * FROM equipos WHERE vm_estado='Apagada'").fetchall()
check(len(apagadas) == 2, "2 VMs apagadas")
for e in apagadas:
    check(not e["faltantes"] or set(e["faltantes"].split(", ")) <= {"Backup"}, "apagada: sólo exige backup")
    check(not e["problemas"] or all(p.startswith("Backup") for p in e["problemas"].split("; ")), "apagada: sólo problemas de backup")

# 4) pantallas (consultas y plantillas)
cfg = db.cargar_config()
h = {x["id"]: x["n"] for x in views.hallazgos(con, cfg)}
check(h["vm-apagada"] == 2 and h["duplicados"] == 4 and h["vm-sin-backup"] == 12, "hallazgos")
check(views.kpis(con)["apagadas"] == 2, "KPI apagadas")
check(len(views.cobertura(con, cfg)) == 2, "cobertura servidores y estaciones")
total, filas, _ = views.listar_equipos(con, cfg, h="vm-apagada")
check(total == 2, "filtro por hallazgo")
eq, regs = views.detalle_equipo(con, "SRVDEMO12")
check(eq and {r["fuente"] for r in regs} >= {"vcenter", "s1", "veeam"}, "detalle de equipo")

try:
    import jinja2
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(RAIZ / "APP" / "templates")))
    env.globals.update(clase=views.clase_estado, VERSION=db.VERSION)
    env.filters["fecha"] = views.fmt
    base = {"request": None, "pendientes": [], "hay_datos": True}
    env.get_template("resumen.html").render(**base, pagina="resumen", k=views.kpis(con), cob=views.cobertura(con, cfg),
                                            apps=views.por_aplicacion(con), bajadas=views.bajadas(con), hall=views.hallazgos(con, cfg))
    env.get_template("equipos.html").render(**base, pagina="equipos", total=total, filas=filas, titulo_h="x",
                                            f={"q": "", "cat": "", "h": "", "falta": ""}, fuentes=db.FUENTES,
                                            esp=cfg["controles_esperados"], esp_ap=cfg["controles_vm_apagada"],
                                            hall=views.hallazgos_def(cfg), qs="")
    env.get_template("equipo.html").render(**base, pagina="equipos", eq=eq, regs=regs, controles=views.CONTROLES)
    env.get_template("hallazgos.html").render(**base, pagina="hallazgos", hall=views.hallazgos(con, cfg))
    ok += 1
except ImportError:
    print("(jinja2 no instalado: se omite la prueba de plantillas)")

# 4a) parque y licencias
check(q("SELECT dominio FROM equipos WHERE clave='FISDEMO1'") == "DEMO", "dominio desde la OU de AD")
check(q("SELECT en_dominio FROM equipos WHERE clave='FACDEMO01'") == 0, "FACTURACION es fuera de dominio")
check(q("SELECT dominio FROM equipos WHERE clave='PC-INVITADO-01'") == "WORKGROUP", "workgroup")
check(q("SELECT parque FROM equipos WHERE clave='SWCORE01'") == 0, "red fuera del parque")
check(q("SELECT so_familia FROM equipos WHERE clave='SRVDEMO05'") == "Linux Red Hat", "familia Linux")
check(q("SELECT so_familia FROM equipos WHERE clave='FISDEMO1'") == "Windows Server 2016", "familia Windows Server")
k, fuera_por, por_so, lic = views.parque(con, cfg)
check(k["en_dominio"] + k["fuera"] == k["parque"], "dominio + fuera = parque")
check(sum(s["total"] for s in por_so) == k["parque"], "por sistema suma el parque")
check(any(d["dominio"] == "FACTURACION" and d["n"] == 10 for d in fuera_por), "10 de FACTURACION")
L = {l["id"]: l for l in lic}
check(set(L) == {"s1", "patch", "s1-linux", "patch-linux"}, "sólo licencias de SentinelOne y Patch")
check(L["s1"]["cubrir"] + L["s1-linux"]["cubrir"] == k["parque"], "todo el parque debe tener EDR")
check(L["patch-linux"]["cubrir"] == q("SELECT COUNT(*) FROM equipos WHERE parque=1 AND so_familia LIKE 'Linux%'"), "Linux aparte")
check(L["s1"]["faltan"] == L["s1"]["cubrir"] - L["s1"]["hoy"], "faltan = a cubrir - hoy")
tot, _, th = views.listar_equipos(con, cfg, lic="patch", que="faltan")
check(tot == L["patch"]["faltan"] and "Patch Manager" in th, "filtro de licencias")
check(views.listar_equipos(con, cfg, dom="FACTURACION", parq="1")[0] == 10, "filtro por dominio informado")

# 4b) análisis de cruce
a = cruce.analizar(con)
check(sum(c["n"] for c in a["combinaciones"]) == 270, "combinaciones suman el total")
check(any(s["fuente"] == "nagios" and s["n"] == 3 for s in a["solo"]), "3 equipos sólo en Nagios (red)")
check(any(c["raiz"] == "DEMO00009X" for c in a["cand_nombre"]), "nombre parecido DEMO00009X-U / -OLD")
check(any(c["ip"] == "10.10.0.19" for c in a["cand_ip"]), "misma IP con dos nombres")
txt = "\n".join(cruce.resumen_texto(con))
check("DEMO0" not in txt and "SRVDEMO" not in txt, "el resumen no muestra nombres de equipos")
try:
    env.get_template("cruce.html").render(**base, pagina="cruce", a=a)
    env.get_template("parque.html").render(**base, pagina="parque", k=k, fuera_por=fuera_por, por_so=por_so, lic=lic)
    ok += 1
except NameError:
    pass

# 4c) base de una versión anterior: se recalcula sola
con.execute("UPDATE equipos SET parque=NULL, so_familia=NULL")
con.commit()
check(importar.recalcular_si_hace_falta(con), "detecta base vieja y recalcula")
check(views.parque(con, cfg)[0]["parque"] == k["parque"], "parque igual tras recalcular")
check(not importar.recalcular_si_hace_falta(con), "no recalcula si no hace falta")

# 5) archivo vacío no borra lo anterior
n_nagios = con.execute("SELECT COUNT(*) FROM registros WHERE fuente='nagios'").fetchone()[0]
con.close()
(T / "raw" / "nagios - copia.csv").write_text("sitealias,host_state,host\n", encoding="utf-8")
importar.importar()
con = db.conectar()
check(con.execute("SELECT COUNT(*) FROM registros WHERE fuente='nagios'").fetchone()[0] == n_nagios, "archivo vacío conserva datos")
check(db.BAK_PATH.exists(), "se genera copia .bak")
con.close()

print(f"OK: {ok} pruebas pasaron (versión {db.VERSION})")
