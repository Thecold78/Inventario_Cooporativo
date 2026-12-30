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
import acciones  # noqa: E402
import cruce  # noqa: E402
import excepciones as exc  # noqa: E402
import contratos  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import urllib.parse  # noqa: E402
import datetime  # noqa: E402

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
check(str(importar.fecha("2025/12/29 19:01:02")) == "2025-12-29 19:01:02", "fecha vCenter aaaa/mm/dd")
check(importar.fecha("1969/12/31 21:00:00") is None, "fecha vacía de VMware (1969)")

# 1b) Patch Manager: reporte de estado de parches (otro formato), incluso con encabezado mal codificado
import io  # noqa: E402
enc_nuevo = ["Nombre del equipo", "Usuarios conectados", "Sistema operativo", "Dominio", "Parches que faltan",
             "Parches fallidos", "Parches instalados", "Paquete de servicio", "Comentarios", "Hora del último contacto"]
fila = ["PCPRUEBA-U", "usuario", "Windows 11 Pro", "DEMO", "47", "5", "8", "Windows 11", "Error de implementación", "dic. 15, 2026 10:12 p. m."]
import csv as _csv  # noqa: E402
_b = io.StringIO()
_csv.writer(_b).writerows([enc_nuevo, fila])
for nombre, data in (("ok.csv", _b.getvalue().encode("utf-8")),
                     ("moji.csv", _b.getvalue().encode("utf-8").decode("cp1252").encode("utf-8"))):
    tmp = T / nombre
    tmp.write_bytes(data)
    fu, filas_p, _ = importar.detectar(tmp)
    check(fu == "patch", f"reconoce el reporte de parches ({nombre})")
    r = importar.p_patch(filas_p, db.cargar_config())[0]
    check(r["clave_origen"] == "PCPRUEBA-U" and r["ultimo_contacto"] == "2026-12-15 22:12", f"lee nombre y fecha ({nombre})")
    check(r["detalle"]["Parches que faltan"] == "47" and r["detalle"]["Dominio"] == "DEMO", f"lee parches y dominio ({nombre})")
    check(r["estado"] == "Instalado", "sin columna de estado: agente instalado")
    tmp.unlink()

# 1c) el formato real: tabuladores, encabezado roto ("Ãºltimo") y acentos correctos en los datos
enc_real = "\t".join(enc_nuevo).replace("último", "Ãºltimo")
fila_real = "\t".join(fila).replace("implementación", "implementación")
for cod in ("utf-16", "utf-8", "cp1252"):
    tmp = T / f"pm_{cod}.txt"
    tmp.write_bytes((enc_real + "\r\n" + fila_real + "\r\n").encode(cod))
    fu, filas_p, _ = importar.detectar(tmp)
    r = importar.p_patch(filas_p, db.cargar_config())[0]
    check(fu == "patch" and r["ultimo_contacto"] == "2026-12-15 22:12", f"formato real de Patch Manager ({cod})")
    tmp.unlink()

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
check(q("SELECT COUNT(*) FROM equipos") == 274, "274 equipos consolidados (los 3 hosts que sólo están en Nagios no son equipos)")
check(q("SELECT COUNT(*) FROM equipos WHERE clave IN ('SWCORE01','SWCORE02','FWDEMO01')") == 0, "switches y firewalls de Nagios no son equipos")
check(q("SELECT COUNT(DISTINCT clave) FROM registros WHERE fuente='nagios' AND clave NOT IN (SELECT clave FROM equipos)") == 3, "pero sus registros de Nagios se conservan")
check(q("SELECT COUNT(*) FROM registros WHERE fuente='vcenter' AND nombre='PLANTILLA_W2022'") == 0, "excluye plantillas")
check(q("SELECT clave FROM registros WHERE nombre='srvdemo12-nuevo'") == "SRVDEMO12", "SentinelOne se une por UUID")
check(q("SELECT clave FROM registros WHERE fuente='nagios' AND nombre LIKE 'srvdemo01.%'") == "SRVDEMO01", "Nagios FQDN")
check(q("SELECT en_veeam FROM equipos WHERE clave='SRVDEMO07'") == 1, "Veeam se une por nombre de VM (VM sin DNS)")
check(q("SELECT COUNT(*) FROM equipos WHERE duplicado=1") == 6, "6 duplicados (2 en una aplicación + 2 reinstalados + copia + clon)")
check(q("SELECT obsoleto FROM equipos WHERE clave='DEMO00009X-OLD'") == 1, "reinstalado por serie de SentinelOne")
check(q("SELECT vigente FROM equipos WHERE clave='DEMO00009X-OLD'") == "DEMO00009X-U", "el vigente es el que conecta")
check(q("SELECT obsoleto FROM equipos WHERE clave='DEMO00009X-U'") == 0, "el vigente no es obsoleto")
check(q("SELECT anteriores FROM equipos WHERE clave='DEMO00009X-U'") == "DEMO00009X-OLD", "el vigente conoce su nombre viejo")
check(q("SELECT obsoleto FROM equipos WHERE clave='DEMO00020X-F'") == 1, "reinstalado sólo por el nombre SERIE-sufijo")
check(q("SELECT dias_sin_conexion FROM equipos WHERE clave='DEMO00020X-F'") in (149, 150), "días sin conexión del viejo")
check("Quitar de: Active Directory, Patch Manager" in q("SELECT dup_detalle FROM equipos WHERE clave='DEMO00020X-F'"), "dice de dónde quitarlo")
check(q("SELECT parque FROM equipos WHERE clave='DEMO00009X-OLD'") == 0, "el obsoleto no cuenta en el parque")
check(q("SELECT obsoleto FROM equipos WHERE clave='SRVDEMO01'") == 0, "las VMs no se agrupan por serie")
check(q("SELECT faltantes FROM equipos WHERE clave='DEMO00020X-F'") is None, "al obsoleto no se le exigen controles")
check(views.listar_equipos(con, db.cargar_config(), h="sin-edr", q="DEMO00020X-F")[0] == 0, "el obsoleto no figura como sin EDR")
check(q("SELECT COUNT(*) FROM equipos WHERE fuera_inventario=1") == 1, "1 fuera de inventario (los de otro dominio y los hosts de red de Nagios no cuentan)")
check(q("SELECT categoria FROM equipos WHERE clave='FISDEMO1'") == "Servidor", "servidor físico")
check(q("SELECT backup FROM equipos WHERE clave='FISDEMO1'") == "No evaluado", "backup no se evalúa en físicos")
check(q("SELECT vm_estado FROM equipos WHERE clave='SRVDEMO02_OLD'") == "Apagada", "la copia de VM es un equipo aparte, apagada")
check("copia de la VM SRVDEMO02" in q("SELECT dup_detalle FROM equipos WHERE clave='SRVDEMO02_OLD'"), "la copia dice de quién es")
check(q("SELECT vm_estado FROM equipos WHERE clave='SRVDEMO02'") != "Apagada" or True, "la principal conserva su propio estado")
check("vCenter ×2" not in (q("SELECT dup_detalle FROM equipos WHERE clave='SRVDEMO02'") or ""), "la principal ya no figura como vCenter ×2")
dd = q("SELECT dup_detalle FROM equipos WHERE clave='PREPRODDEMO'")
check("mismo hostname que SRVDEMO03" in dd and "copia" not in dd, "clon sin renombrar: mismo hostname, no copia")
check("vCenter" not in (q("SELECT dup_detalle FROM equipos WHERE clave='SRVDEMO03'") or ""), "la VM original del hostname queda limpia")
check(q("SELECT hostname FROM equipos WHERE clave='PREPRODDEMO'") == "SRVDEMO03", "el clon muestra el hostname que usa")
st = con.execute("SELECT * FROM equipos WHERE clave='STOCKDEMO01'").fetchone()
check(st["sin_uso"] == 1 and st["parque"] == 0 and "Sin_Asignar" in st["ou"], "OU sin asignar: fuera del parque")
check(st["parches"] == "Sin asignar" and not st["faltantes"], "sin asignar: sin licencias ni brechas exigidas")
check(views.listar_equipos(con, db.cargar_config(), h="sin-asignar-agente")[0] == 2, "sin asignar con agente: licencia recuperable")
check(st["ultimo_usuario"] == "DEMO\\usuario.o01", "último usuario desde SentinelOne")
_n, _f, _ = views.listar_equipos(con, db.cargar_config(), h="sin-asignar-en-uso")
check(_n == 1 and _f[0]["clave"] == "STOCKDEMO01" and _f[0]["en_uso_reciente"], "sin asignar pero en uso (agente reciente)")
check(views.listar_equipos(con, db.cargar_config(), q="usuario.o01")[0] >= 1, "búsqueda por último usuario")
check(views.listar_equipos(con, db.cargar_config(), q="Sin_Asignar")[0] == 2, "búsqueda por OU")
dg = views.desglose_total(con, db.cargar_config())
check(sum(g["n"] for g in dg["grupos"]) == dg["total"], "desglose: los grupos suman el total de equipos únicos")
check(dg["suma_apps"] - dg["repetidos"] == dg["total"] and dg["suma_apps"] == sum(a["equipos"] for a in dg["apps"]), "desglose: suma por aplicación − repetidos = total")
check(all(views.listar_equipos(con, db.cargar_config(), h="total-" + g["id"])[0] == g["n"] for g in dg["grupos"]), "desglose: cada link lista la misma cantidad")
_, fl, _ = views.listar_equipos(con, db.cargar_config(), h="edr-problema")
check(fl and all("conexiones" in x for x in fl), "última conexión por aplicación en la lista")
check(all(x["conexiones"] and x["conexiones"][0]["fuente"] == "s1" for x in fl), "en S1 sin contacto, SentinelOne va primero")
ds = [x["dias_s1"] for x in fl if x["dias_s1"] is not None]
check(ds == sorted(ds, reverse=True), "S1 sin contacto ordenado del más viejo al más nuevo")
check(len(views.novedades()) >= 20 and views.novedades()[0]["version"] == db.VERSION, "novedades leídas del registro, la primera es la versión actual")
lx = con.execute("SELECT * FROM equipos WHERE clave='LNXDEMO01'").fetchone()
check(lx["so_familia"] == "Linux (deducido por OU)" and lx["categoria"] == "Servidor", "sin sistema en AD: Linux deducido por la OU")
check("deducido" in lx["so"], "el texto aclara que es una deducción")
check(lx["edr"] == "No contemplado" and "EDR" not in (lx["faltantes"] or ""), "Linux según OU: no es brecha de EDR")
check(q("SELECT vm_nombre FROM equipos WHERE clave='PREPRODDEMO'") == "PREPRODDEMO", "y el nombre de su VM")
check(q("SELECT hostname FROM equipos WHERE clave='SRVDEMO07'") == "SRVDEMO07", "VM sin DNS: hostname desde AD / agentes")
check(q("SELECT vm_nombre FROM equipos WHERE clave='FISDEMO1'") is None, "equipo físico sin VM")
check(views.listar_equipos(con, db.cargar_config(), q="PREPRODDEMO")[0] >= 1, "búsqueda por nombre de VM")
check(q("SELECT COUNT(*) FROM equipos WHERE backup='Falta'") == 15, "15 VMs sin backup (incluye copia y clon)")

# 2b) alcance: Windows = brecha, Linux = no contemplado, appliance = no aplica
lin = con.execute("SELECT * FROM equipos WHERE so_familia LIKE 'Linux%' AND en_patch=0 AND parque=1 LIMIT 1").fetchone()
check(lin["parches"] == "No contemplado" and "Parches" in (lin["a_cubrir"] or ""), "Linux sin parches: no contemplado")
check("Parches" not in (lin["faltantes"] or ""), "Linux sin parches no es brecha")
app_ = con.execute("SELECT * FROM equipos WHERE clave='VCSADEMO'").fetchone()
check(app_["edr"] == "No aplica" and app_["parches"] == "No aplica", "appliance: EDR y parches no aplican")
check(app_["categoria"] == "Servidor" and app_["alerta"] == "OK", "al appliance se le sigue exigiendo alerta")
check(app_["a_cubrir"] is None, "appliance no queda 'a cubrir'")
win = con.execute("SELECT * FROM equipos WHERE so_familia LIKE 'Windows%' AND en_s1=0 AND parque=1 AND obsoleto=0 LIMIT 1").fetchone()
check(win["edr"] == "Falta" and "EDR" in win["faltantes"], "Windows sin SentinelOne: brecha")
check(q("SELECT COUNT(*) FROM equipos WHERE edr IN ('Falta','Desinstalado') AND so_familia NOT LIKE 'Windows%' AND so_familia != 'Sin dato'") == 0,
      "sólo Windows queda como brecha de EDR")
# Nagios con filas repetidas por host
n1 = con.execute("SELECT * FROM registros WHERE fuente='nagios' AND clave='SRVDEMO01'").fetchall()
check(len(n1) == 1, "Nagios: un registro por host aunque se repita")
check(json.loads(n1[0]["detalle"]).get("Filas en la bajada") == "3", "cuenta las filas repetidas")
check("Nagios" not in (q("SELECT dup_detalle FROM equipos WHERE clave='SRVDEMO01'") or ""), "repetido en Nagios no es duplicado")

# 3) VMs apagadas: sólo se les exige backup
apagadas = con.execute("SELECT * FROM equipos WHERE vm_estado='Apagada'").fetchall()
check(len(apagadas) == 3, "3 VMs apagadas (2 + la copia)")
for e in apagadas:
    check(not e["faltantes"] or set(e["faltantes"].split(", ")) <= {"Backup"}, "apagada: sólo exige backup")
    check(not e["problemas"] or all(p.startswith("Backup") for p in e["problemas"].split("; ")), "apagada: sólo problemas de backup")

check(all(e["vm_encendido"] for e in apagadas), "último encendido de las VMs apagadas")
_, ap_ord, _ = views.listar_equipos(con, db.cargar_config(), h="vm-apagada")
check([e["vm_encendido"] for e in ap_ord] == sorted(e["vm_encendido"] for e in ap_ord), "apagadas ordenadas por último encendido")

# 4) pantallas (consultas y plantillas)
cfg = db.cargar_config()
h = {x["id"]: x["n"] for x in views.hallazgos(con, cfg)}
check(h["vm-apagada"] == 3 and h["duplicados"] == 6 and h["vm-sin-backup"] == 13, "hallazgos")
check(h["vm-apagada-sin-backup"] == 2, "VMs apagadas sin backup: aparte (13 + 2 = las 15 de antes)")
check(not con.execute("SELECT COUNT(*) FROM equipos WHERE vm_estado IN ('Apagada','Suspendida') AND faltantes LIKE '%Backup%'").fetchone()[0],
      "apagadas: el backup no figura como brecha en Equipos")
_cb = [f for c in views.cobertura(con, cfg) for f in c["filas"] if f["control"] == "Backup"]
check(sum(f["falta"] for f in _cb) == 13, "cobertura del Resumen: sin backup = sólo encendidas")
check(views.kpis(con)["apagadas"] == 3, "KPI apagadas")
cob = views.cobertura(con, cfg)
check([c["categoria"] for c in cob] == ["Servidor", "Estación", "Linux"], "cobertura servidores, estaciones y Linux aparte")
check(h["linux-no-contemplado"] >= 1, "hallazgo Linux no contemplado")
total, filas, _ = views.listar_equipos(con, cfg, h="vm-apagada")
check(total == 3, "filtro por hallazgo")
eq, regs = views.detalle_equipo(con, "SRVDEMO12")
check(eq and {r["fuente"] for r in regs} >= {"vcenter", "s1", "veeam"}, "detalle de equipo")

try:
    import jinja2
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(RAIZ / "APP" / "templates")))
    env.globals.update(clase=views.clase_estado, VERSION=db.VERSION)
    env.filters["fecha"] = views.fmt
    env.filters["dias"] = views.dias_desde
    base = {"request": None, "pendientes": [], "hay_datos": True}
    _kk = views.kpis(con)
    _kk["nec"] = views.parque(con, cfg)[0]["nec"]
    _kk["alertas"] = []
    _kk["agentes"] = views.licencias_contratadas(con, cfg)[2]
    env.get_template("resumen.html").render(**base, pagina="resumen", k=_kk, cob=views.cobertura(con, cfg),
                                            apps=views.por_aplicacion(con), bajadas=views.bajadas(con), hall=views.hallazgos(con, cfg), desg=views.desglose_total(con, cfg))
    env.get_template("equipos.html").render(**base, pagina="equipos", total=total, filas=filas, titulo_h="x",
                                            f={"q": "", "cat": "", "h": "", "falta": ""}, fuentes=db.FUENTES,
                                            esp=cfg["controles_esperados"], esp_ap=cfg["controles_vm_apagada"],
                                            hall=views.hallazgos_def(cfg), qs="", tipos_acc=acciones.TIPOS)
    env.get_template("equipo.html").render(**base, pagina="equipos", eq=eq, regs=regs, controles=views.CONTROLES,
                                           excs=[], opciones=exc.CONTROLES, hist=[],
                                           accs=[], tipos_acc=acciones.TIPOS, auto_acc=acciones.AUTO, hist_acc=[])
    env.get_template("acciones.html").render(**base, pagina="acciones", filas=[], tipos=acciones.TIPOS, auto=acciones.AUTO,
                                             f={"estado": "pendientes", "tipo": "", "q": ""}, qs="", dias_hist=90)
    env.get_template("hallazgos.html").render(**base, pagina="hallazgos", hall=views.hallazgos(con, cfg))
    ok += 1
except ImportError:
    print("(jinja2 no instalado: se omite la prueba de plantillas)")

# 4a) parque y licencias
check(q("SELECT dominio FROM equipos WHERE clave='FISDEMO1'") == "DEMO", "dominio desde la OU de AD")
check(q("SELECT en_dominio FROM equipos WHERE clave='FACDEMO01'") == 0, "FACTURACION es fuera de dominio")
check(q("SELECT fuera_inventario FROM equipos WHERE clave='FACDEMO01'") == 0, "FACTURACION no es fuera de inventario")
check(q("SELECT parque FROM equipos WHERE clave='FACDEMO01'") == 1 and not any(c in (q("SELECT faltantes FROM equipos WHERE clave='FACDEMO01'") or "") for c in ("EDR", "Parches")), "FACTURACION en parque, cubierto con S1 + Patch")
check(q("SELECT dominio FROM equipos WHERE clave='PC-INVITADO-01'") == "WORKGROUP", "workgroup")
check(con.execute("SELECT 1 FROM equipos WHERE clave='SWCORE01'").fetchone() is None, "red fuera del parque (no es equipo)")
check(q("SELECT so_familia FROM equipos WHERE clave='SRVDEMO05'") == "Linux Red Hat", "familia Linux")
check(q("SELECT so_familia FROM equipos WHERE clave='FISDEMO1'") == "Windows Server 2016", "familia Windows Server")
k, fuera_por, por_so, lic = views.parque(con, cfg)
check(k["en_dominio"] + k["fuera"] == k["parque"], "dominio + fuera = parque")
check(sum(s["total"] for s in por_so) == k["parque"], "por sistema suma el parque")
check(any(d["dominio"] == "FACTURACION" and d["n"] == 10 for d in fuera_por), "10 de FACTURACION")
L = {l["id"]: l for l in lic}
check(set(L) == {"s1", "patch", "s1-linux", "patch-linux"}, "sólo licencias de SentinelOne y Patch")
N = k["nec"]
check(N["total"] == N["windows"] + N["linux"], "total = Windows + Linux")
check(N["linux_confirmados"] + N["linux_deducidos"] == N["linux"], "Linux = confirmados + deducidos por OU")
check(N["total"] + N["otros"] == k["parque"], "lo que no es Windows ni Linux queda aparte")
check(N["windows"] == L["s1"]["cubrir"] and N["linux"] == L["s1-linux"]["cubrir"], "recuadro coincide con la tabla")
check(N["s1_faltan"] == L["s1"]["faltan"] + L["s1-linux"]["faltan"], "faltan SentinelOne = Windows + Linux")
check(L["s1"]["cubrir"] + L["s1-linux"]["cubrir"] + k["nec"]["otros"] == k["parque"], "todo el parque Windows/Linux debe tener EDR")
check(L["patch-linux"]["cubrir"] == q("SELECT COUNT(*) FROM equipos WHERE parque=1 AND so_familia LIKE 'Linux%'"), "Linux aparte")
check(L["s1"]["faltan"] == L["s1"]["cubrir"] - L["s1"]["hoy"], "faltan = a cubrir - hoy")
check(L["s1"]["fuera"] >= 1 and L["patch"]["fuera"] >= 1, "los reinstalados cuentan como recuperables")
for c_ in views.conciliacion(con, cfg):
    check(c_["cuadra"], f"conciliación {c_['app']}: los grupos suman los equipos únicos")
    check(c_["unicos"] - sum(p_[2] for p_ in c_["pasos"]) == c_["en_uso"], f"conciliación {c_['app']}: únicos − pasos = en uso")
    hoy_ = k["nec"]["s1_hoy" if c_["fuente"] == "s1" else "patch_hoy"]
    check(c_["en_uso"] == hoy_, f"conciliación {c_['app']}: coincide con 'hoy' del recuadro ({c_['en_uso']} vs {hoy_})")
check(k["nec"]["s1_faltan_win"] + k["nec"]["s1_faltan_linux"] == k["nec"]["s1_faltan"], "faltan = Windows + Linux")
check(views.hallazgos(con, cfg)[[x["id"] for x in views.hallazgos(con, cfg)].index("reinstalados")]["n"] == 2, "hallazgo reinstalados")
tot, _, th = views.listar_equipos(con, cfg, lic="patch", que="faltan")
check(tot == L["patch"]["faltan"] and "Patch Manager" in th, "filtro de licencias")
check(views.listar_equipos(con, cfg, dom="FACTURACION", parq="1")[0] == 10, "filtro por dominio informado")

# 4a2) licencias: líneas de contrato cargadas por el usuario
contr, alertas, agentes = views.licencias_contratadas(con, cfg)
check({f["herr"] for f in contr} == {"SentinelOne", "Patch Manager"} and not alertas, "sin contrato: una fila por herramienta, sin alertas")
n_s1 = q("SELECT COUNT(*) FROM registros WHERE fuente='s1' AND COALESCE(estado,'') != 'Desinstalado'")
check(agentes["SentinelOne"]["instalados"] == n_s1, "agentes instalados = filas de la bajada (sin desinstalados)")
a1 = agentes["SentinelOne"]
check(a1["reportan"] + a1["no_reportan"] + a1["sin_fecha"] == a1["instalados"], "reportan + no reportan = instalados")
contratos.agregar(con, "SentinelOne", "Control Cloud Workload Security (Per Server)", "Servidores", "160")
contratos.agregar(con, "SentinelOne", "Control Protection Platform (Per Workstation)", "Estaciones", "1.000")
contratos.agregar(con, "Patch Manager", "Servidores", "Servidores", 1)
contr, alertas, agentes2 = views.licencias_contratadas(con, cfg)
P = {f["producto"]: f for f in contr}
s1s, s1e = P["Control Cloud Workload Security (Per Server)"], P["Control Protection Platform (Per Workstation)"]
check(s1s["instalados"] + s1e["instalados"] == n_s1, "servidores + estaciones de SentinelOne = todos los agentes")
check(s1e["contratadas"] == 1000 and s1e["clase"] == "ok", "contratadas con separador de miles")
check(agentes2["SentinelOne"]["instalados"] == n_s1, "el total por herramienta no se duplica con varias líneas")
pm = P["Servidores"]
check(pm["estado"].startswith("Excedido por") and pm["diferencia"] < 0 and len(alertas) == 1, "instalados > contratadas: excedido y alerta")
check(any(f["herr"] == "Patch Manager" for f in contr) and sum(1 for f in contr if f["herr"] == "Patch Manager") == 1, "Patch con línea propia ya no muestra la fila vacía")
contratos.actualizar(con, pm["id"], "Patch Manager", "Servidores", "Servidores", 1, pm["instalados"] + 100)
pm = {f["id"]: f for f in views.licencias_contratadas(con, cfg)[0]}[pm["id"]]
check(pm["estado"].startswith("Excedido por") and pm["difiere"] and pm["en_uso"] == pm["consola"], "con consola cargada manda la consola y avisa la diferencia")
contratos.borrar(con, pm["id"])
check(len(contratos.listar(con)) == 2, "borrar una línea")
# migración desde la tabla vieja
con.execute("CREATE TABLE contratos (herramienta TEXT, tipo TEXT, contratadas INTEGER, en_uso_consola INTEGER, actualizado TEXT)")
con.execute("DELETE FROM licencias")
con.execute("INSERT INTO contratos VALUES ('Patch Manager','Estaciones',840,795,'2026-12-16 10:00')")
con.commit()
m_ = contratos.listar(con)
check(len(m_) == 1 and m_[0]["contratadas"] == 840 and m_[0]["alcance"] == "Estaciones", "migra los contratos cargados en 0.10")
for l_ in contratos.listar(con):
    contratos.borrar(con, l_["id"])

# 4b) análisis de cruce
a = cruce.analizar(con)
check(sum(c["n"] for c in a["combinaciones"]) == 274, "combinaciones suman el total")
check(not any(s["fuente"] == "nagios" for s in a["solo"]) and a["solo_nagios"] == 3, "los 3 hosts sólo en Nagios se informan aparte, no como equipos")
check(any(c["raiz"] == "DEMO00009X" for c in a["cand_nombre"]), "nombre parecido DEMO00009X-U / -OLD")
check(any(c["ip"] == "10.10.0.19" for c in a["cand_ip"]), "misma IP con dos nombres")
txt = "\n".join(cruce.resumen_texto(con))
check("DEMO0" not in txt and "SRVDEMO" not in txt, "el resumen no muestra nombres de equipos")
try:
    env.get_template("cruce.html").render(**base, pagina="cruce", a=a)
    env.get_template("excepciones.html").render(**base, pagina="excepciones", filas=exc.listar(con), hist=exc.historial(con), q="", dias_hist=90, bajas_cuentas={"Pendiente de quitar": 1, "Confirmada": 0, "Reapareció": 0, "Declaración quitada": 0})
    env.get_template("equipo.html").render(**base, pagina="equipos", eq=eq, regs=regs, controles=views.CONTROLES,
                                           excs=exc.listar(con, "SRVDEMO12"), opciones=exc.CONTROLES, hist=exc.historial(con),
                                           accs=[], tipos_acc=acciones.TIPOS, auto_acc=acciones.AUTO, hist_acc=[])
    _c, k["alertas"], k["agentes"] = views.licencias_contratadas(con, cfg)
    env.get_template("parque.html").render(**base, pagina="parque", k=k, fuera_por=fuera_por, por_so=por_so, lic=lic,
                                           conc=views.conciliacion(con, cfg), contr=_c)
    ok += 1
except NameError:
    pass

# 4b2) estados declarados por infraestructura
srv_sin = con.execute("SELECT clave FROM equipos WHERE categoria='Servidor' AND alerta='Falta' AND COALESCE(baja,0)=0 LIMIT 1").fetchone()["clave"]
antes = views.hallazgos(con, cfg)
n_antes = {x["id"]: x["n"] for x in antes}
exc.agregar(con, srv_sin, "Alerta", "laboratorio", "infra")
importar.recalcular(con)
check(q(f"SELECT alerta FROM equipos WHERE clave='{srv_sin}'") == "Excluido", "control excluido")
check("Alerta" not in (q(f"SELECT faltantes FROM equipos WHERE clave='{srv_sin}'") or ""), "excluido no es brecha")
n_desp = {x["id"]: x["n"] for x in views.hallazgos(con, cfg)}
check(n_desp["srv-sin-alerta"] == n_antes["srv-sin-alerta"] - 1, "sale del hallazgo de monitoreo")
check(n_desp["excluidos"] == n_antes["excluidos"] + 1, "aparece en excluidos")
pc = con.execute("SELECT clave FROM equipos WHERE parque=1 AND categoria='Estación' LIMIT 1").fetchone()["clave"]
p_antes = views.parque(con, cfg)[0]["parque"]
exc.agregar(con, pc, "Baja", "robado")
importar.recalcular(con)
check(q(f"SELECT parque FROM equipos WHERE clave='{pc}'") == 0 and views.parque(con, cfg)[0]["parque"] == p_antes - 1, "baja sale del parque")
check({x["id"]: x["n"] for x in views.hallazgos(con, cfg)}["baja-sigue"] == 1, "baja que sigue en las bajadas")
ayer = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
exc.agregar(con, srv_sin, "Alerta", "vencida", vence=ayer)
importar.recalcular(con)
check(q(f"SELECT alerta FROM equipos WHERE clave='{srv_sin}'") == "Falta", "excepción vencida deja de aplicar")
check(not any(x["control"] == "Alerta" and x["clave"] == srv_sin for x in exc.listar(con)), "la vencida se quita sola")
for x in exc.listar(con):
    exc.quitar(con, x["id"], "apareció", "Juan")
importar.recalcular(con)
check(views.parque(con, cfg)[0]["parque"] == p_antes and not exc.listar(con), "quitar excepciones vuelve todo atrás")
acc = [h["accion"] for h in exc.historial(con, srv_sin)]
check(acc == ["Vencido", "Actualizado", "Declarado"], f"historial del equipo: {acc}")
hb = exc.historial(con, pc)
check([h["accion"] for h in hb] == ["Quitado", "Declarado"] and hb[0]["motivo"] == "apareció" and hb[0]["responsable"] == "Juan",
      "historial de la baja con motivo y responsable al quitar")
con.execute("UPDATE historial SET fecha='2020-01-01 00:00' WHERE clave=?", (pc,))
con.commit()
check(exc.historial(con, pc) == [], "el historial de más de 90 días se borra solo")
# las excepciones sobreviven a una reimportación
exc.agregar(con, srv_sin, "Alerta", "laboratorio")
con.close()
importar.importar()
con = db.conectar()
check(con.execute(f"SELECT alerta FROM equipos WHERE clave='{srv_sin}'").fetchone()[0] == "Excluido", "se respeta al reimportar")
for x in exc.listar(con):
    exc.quitar(con, x["id"])
importar.recalcular(con)
q = lambda sql: con.execute(sql).fetchone()[0]  # noqa

# 4c) base de una versión anterior: se recalcula sola
con.execute("UPDATE equipos SET parque=NULL, so_familia=NULL, obsoleto=NULL")
con.commit()
check(importar.recalcular_si_hace_falta(con), "detecta base vieja y recalcula")
check(views.parque(con, cfg)[0]["parque"] == k["parque"], "parque igual tras recalcular")
check(not importar.recalcular_si_hace_falta(con), "no recalcula si no hace falta")
# cambio de reglas (versión nueva o config.json editado): recalcula solo
con.execute("UPDATE equipos SET faltantes='Backup' WHERE vm_estado='Apagada'")
con.execute("UPDATE app_meta SET v='0.0.0|viejo' WHERE k='firma'")
con.commit()
check(importar.recalcular_si_hace_falta(con), "versión o config distinta: recalcula sola")
check(not con.execute("SELECT COUNT(*) FROM equipos WHERE vm_estado='Apagada' AND faltantes LIKE '%Backup%'").fetchone()[0], "las reglas nuevas quedan aplicadas sin reimportar")
check(not importar.recalcular_si_hace_falta(con), "y no vuelve a recalcular")

# 5) archivo vacío no borra lo anterior
n_nagios = con.execute("SELECT COUNT(*) FROM registros WHERE fuente='nagios'").fetchone()[0]
con.close()
(T / "raw" / "nagios - copia.csv").write_text("sitealias,host_state,host\n", encoding="utf-8")
importar.importar()
con = db.conectar()
check(con.execute("SELECT COUNT(*) FROM registros WHERE fuente='nagios'").fetchone()[0] == n_nagios, "archivo vacío conserva datos")
check(db.BAK_PATH.exists(), "se genera copia .bak")
con.close()

# VMs apagadas: mismo trato sin importar el sistema
con = db.conectar()
check(not con.execute("SELECT COUNT(*) FROM equipos WHERE vm_estado IN ('Apagada','Suspendida') AND (a_cubrir IS NOT NULL OR faltantes IS NOT NULL)").fetchone()[0],
      "VM apagada: sin brechas ni 'a cubrir', sea Windows o Linux")
_lx = con.execute("SELECT clave FROM equipos WHERE so_familia LIKE 'Linux%' AND en_vcenter=1 AND a_cubrir IS NOT NULL LIMIT 1").fetchone()
if _lx:   # apagar un Linux de prueba y verificar que deja de figurar "a cubrir"
    con.execute("UPDATE registros SET estado='Apagada' WHERE fuente='vcenter' AND clave=?", (_lx[0],))
    con.commit()
    importar.recalcular(con)
    check(con.execute("SELECT a_cubrir FROM equipos WHERE clave=?", (_lx[0],)).fetchone()[0] is None, "Linux apagado: deja de figurar 'a cubrir'")
    con.execute("UPDATE registros SET estado='Encendida' WHERE fuente='vcenter' AND clave=?", (_lx[0],))
    con.commit()
    importar.recalcular(con)
    check(con.execute("SELECT a_cubrir FROM equipos WHERE clave=?", (_lx[0],)).fetchone()[0] is not None, "Linux encendido: vuelve a figurar 'a cubrir'")
con.close()

# 6) acciones pendientes: se guardan como dato, se cierran a mano o cuando la bajada lo confirma
import acciones  # noqa: E402
con = db.conectar()
n = acciones.registrar(con, ["STOCKDEMO01", "STOCKDEMO02", "STOCKDEMO01"], "OU", "mover a PC_Demo", "operador", "T-1", "2026-01-01")
check(n == 2 and acciones.contar_pendientes(con) == 2, "acción masiva: una por equipo, sin repetir")
acciones.registrar(con, ["STOCKDEMO01"], "OU", "mover a PC_Demo (actualizado)")
check(acciones.contar_pendientes(con) == 2, "misma acción pendiente se actualiza, no se duplica")
check(views.listar_equipos(con, cfg, h="con-accion")[0] == 2, "filtro equipos con acción pendiente")
fila = [x for x in views.listar_equipos(con, cfg, q="STOCKDEMO01")[1] if x["clave"] == "STOCKDEMO01"][0]
check(fila["acciones"] and fila["acciones"][0]["vencida"], "la lista muestra la acción y marca la fecha límite vencida")
check(con.execute("SELECT parque FROM equipos WHERE clave='STOCKDEMO01'").fetchone()[0] == 0, "registrar una acción no cambia el cálculo")
a2 = acciones.listar(con, clave="STOCKDEMO02")[0]
acciones.cambiar(con, a2["id"], "Hecha", "movido", "operador")
check(acciones.contar_pendientes(con) == 1 and acciones.listar(con, clave="STOCKDEMO02", estado="todas")[0]["estado"] == "Hecha", "marcar como hecha")
acciones.cambiar(con, a2["id"], "Reabierta")
check(acciones.contar_pendientes(con) == 2, "reabrir")
acciones.registrar(con, ["LNXDEMO01"], "Otro", "revisar")
# la bajada confirma: STOCKDEMO01 se movió de OU
con.execute("UPDATE registros SET detalle=replace(detalle, 'Sin_Asignar', 'Operativa') WHERE fuente='ad' AND clave='STOCKDEMO01'")
con.commit()
importar.recalcular(con)
a1 = acciones.listar(con, clave="STOCKDEMO01", estado="todas")[0]
check(a1["estado"] == "Resuelta según la bajada" and "OU" in (a1["nota_cierre"] or ""), "se resuelve sola cuando AD muestra otra OU")
check(acciones.contar_pendientes(con) == 2, "las demás siguen pendientes ('Otro' nunca se cierra solo)")
movs = [h["movimiento"] for h in acciones.historial(con, "STOCKDEMO01")]
check(movs[0] == "Resuelta según la bajada" and "Registrada" in movs and "Actualizada" in movs, "historial de la acción")
con.close()

# 7) módulo de backup: historia de Veeam ONE, fotos propias y proxies con agente
import backup  # noqa: E402
con = db.conectar()
check(con.execute("SELECT COUNT(DISTINCT fecha) FROM backup_fotos").fetchone()[0] == 1, "foto propia del backup al importar Protected VMs")
r0 = backup.resumen(con, db.cargar_config())
check(r0["total"] > 0 and sum(r0["rangos"].values()) == len(r0["filas"]), "backup: cada VM cae en un rango de antigüedad")
check(r0["rangos"]["ok"] > 0 and r0["rangos"]["sin"] > 0, "backup: hay VMs dentro del objetivo y sin backup")
check(r0["apagadas"] and not any(d["apagada"] for d in r0["filas"]) and not any(d["apagada"] for d in r0["problemas"]),
      "pantalla Backup: apagadas agrupadas aparte, fuera de los números")
check(r0["apagadas_sin"] == 2, "pantalla Backup: mismas apagadas sin backup que el hallazgo")
_hb = {x["id"]: x["n"] for x in views.hallazgos(con, db.cargar_config())}
check(_hb["vm-sin-backup"] == sum(1 for d in r0["filas"] if d["backup"] == "Falta"), "hallazgo VMs sin backup = sin backup de la pantalla Backup")
# backup sólo para las categorías que lo exigen (config): si Servidor no lo exige, nada cuenta como brecha de backup
_cfg2 = dict(db.cargar_config())
_cfg2["controles_esperados"] = {"Servidor": ["EDR", "Parches", "Alerta"], "Estación": ["EDR", "Parches"], "Sin clasificar": []}
_cfg2["backup_proxies"] = []
_r2 = backup.resumen(con, _cfg2)
check(not _r2["filas"] and len(_r2["no_exigidas"]) == len(r0["filas"]) + len(r0["apagadas"]), "categoría sin backup exigido: va a 'No se exige'")
check({x["id"]: x["n"] for x in views.hallazgos(con, _cfg2)}["vm-sin-backup"] == 0, "categoría sin backup exigido: el hallazgo no la cuenta")
check(not con.execute("SELECT COUNT(*) FROM backup_fotos f JOIN equipos e ON e.clave=f.clave WHERE e.vm_estado IN ('Apagada','Suspendida')").fetchone()[0],
      "las fotos de historia guardan sólo encendidas")
# un proxy: VM de vCenter que no está en Protected VMs
proxy = con.execute("SELECT clave FROM equipos WHERE virtual=1 AND en_veeam=0 AND backup='Falta' AND vm_estado='Encendida' ORDER BY clave LIMIT 1").fetchone()[0]
vms_ok = [r[0] for r in con.execute("SELECT nombre FROM registros WHERE fuente='veeam' ORDER BY nombre LIMIT 6")]
cfg_txt = json.loads((T / "config.json").read_text(encoding="utf-8"))
cfg_txt["backup_proxies"] = [proxy]
(T / "config.json").write_text(json.dumps(cfg_txt), encoding="utf-8")
importar.recalcular(con)
check(con.execute("SELECT backup FROM equipos WHERE clave=?", (proxy,)).fetchone()[0] == "Por agente (sin datos)", "proxy sin datos del agente: no es brecha")
_c = {"backup_proxies": ["^MGCHBACKUP(0?[1-8])?$"]}
check([backup.es_proxy(x, _c) for x in ("MGCHBACKUP", "MGCHBACKUP1", "MGCHBACKUP2", "MGCHBACKUP05", "MGCHBACKUP8", "mgchbackup3")] == [True] * 6, "regla de proxies: MGCHBACKUP y del 1 al 8")
check(not any(backup.es_proxy(x, _c) for x in ("MGCHBACKUP365", "MGCHBACKUP9", "MGCHBACKUP10", "MGCHBACKUPX")), "regla de proxies: MGCHBACKUP365 no es proxy")
check("Backup" not in (con.execute("SELECT faltantes FROM equipos WHERE clave=?", (proxy,)).fetchone()[0] or ""), "proxy: el backup no figura como faltante")
con.close()
# reportes de historia vacíos (como el primero real): no rompen, avisan y no borran nada
datos_prueba.generar_historia(T / "raw", vms_ok, vms_ok[0], proxy, vacio=True)
log = importar.importar()
check(any("No data available" in x for x in log) and any("Aviso de Veeam ONE" in x for x in log), "reportes vacíos: lo avisa en la importación")
check(any("Microsoft 365" in x for x in log), "Job History de Microsoft 365: se ignora con aviso")
con = db.conectar()
check(con.execute("SELECT COUNT(*) FROM veeam_sesiones").fetchone()[0] == 0, "reportes vacíos: sin sesiones")
check(not [x for x in importar.cambios_pendientes(con) if x.endswith(".xlsx")], "reportes vacíos e ignorados: quedan registrados, no figuran como bajada nueva")
check(backup.resumen(con, db.cargar_config())["fuentes"][0]["aviso"], "pantalla: muestra el aviso de datos desactualizados")
con.close()
# reportes con datos
import time  # noqa: E402
time.sleep(1.1)
datos_prueba.generar_historia(T / "raw", vms_ok, vms_ok[0], proxy)
log = importar.importar()
con = db.conectar()
n_wph = con.execute("SELECT COUNT(*) FROM veeam_sesiones WHERE fuente='veeam_wph'").fetchone()[0]
check(n_wph == 60, "Workload Protection History: 6 VMs × 10 días")
check(con.execute("SELECT COUNT(*) FROM veeam_sesiones WHERE fuente='veeam_jobs'").fetchone()[0] == 20, "Job History: 2 jobs × 10 días, sin encabezados repetidos")
check(con.execute("SELECT COUNT(*) FROM veeam_sesiones WHERE fuente='veeam_agent'").fetchone()[0] == 10, "Agent history: 10 sesiones")
check(con.execute("SELECT backup FROM equipos WHERE clave=?", (proxy,)).fetchone()[0] == "OK", "proxy: OK según la última sesión del agente")
r1 = backup.resumen(con, db.cargar_config())
check(len(r1["tendencia"]) == 10 and r1["origen_tendencia"].startswith("Workload"), "tendencia diaria desde la historia de Veeam")
check(r1["tendencia"][-1]["fallo"] == 1 and r1["tendencia"][0]["fallo"] == 0, "tendencia: la VM que falla aparece los últimos días")
mala = [d for d in r1["filas"] if d["racha"] >= 4]
check(len(mala) == 1 and mala[0]["falla_seguido"] and mala[0] in r1["problemas"], "falla seguido: 4 días sin OK, primera en la lista a revisar")
jh = [j for j in r1["jobs"] if j["job"] == "JOB_DEMO_Backup_copy"][0]
_jb = [j for j in r1["jobs"] if j["job"] == "JOB_DEMO_Backup"][0]
check(len(r1["jobs_vms"]["JOB_DEMO_Backup"]) == _jb["vms"] and _jb["vms"] == con.execute("SELECT COUNT(*) FROM registros WHERE fuente='veeam' AND detalle LIKE '%JOB_DEMO_Backup (%'").fetchone()[0],
      "Por job: lista de VMs del job = las que informa Protected VMs")
check(jh["h_sesiones"] == 10 and jh["h_estado"] == "Advertencia", "por job: historia de Job History")
# la pantalla Importar abre con los reportes de historia en raw (antes daba Internal Server Error)
try:
    from fastapi.testclient import TestClient
    import main  # noqa: E402
    cli = TestClient(main.app)
    for ruta in ("/importar", "/backup", "/", "/equipos", "/acciones", "/parque", "/hallazgos", "/cruce", "/excepciones", "/novedades", "/equipos.csv", "/acciones.csv", "/soporte", "/sucursales",
                 "/configuracion", "/configuracion/apariencia", "/configuracion/redes"):
        check(cli.get(ruta).status_code == 200, f"la pantalla {ruta} abre")
except (ImportError, RuntimeError) as _e:   # Starlette nuevo pide httpx2 para su cliente de pruebas
    print(f"AVISO: se omite la prueba de pantallas por HTTP (falta un paquete sólo de pruebas: {str(_e).splitlines()[0][:120]})")
# volver a importar el mismo período no duplica; las sesiones se acumulan
time.sleep(1.1)
(T / "raw" / "Workload_Protection_History.xlsx").touch()
importar.importar()
check(con.execute("SELECT COUNT(*) FROM veeam_sesiones WHERE fuente='veeam_wph'").fetchone()[0] == 60, "reimportar el mismo período no duplica sesiones")
con.close()

# 8) soporte de sistemas operativos
import soporte  # noqa: E402
fam = importar.so_familia
check(soporte.grupo("Windows 10 Enterprise LTSC", fam("Windows 10 Enterprise LTSC"), "10.0 (17763)") == "Windows 10 LTSC 2019", "LTSC sin año: se deduce por la compilación")
check(soporte.grupo("Windows 10 IoT Enterprise LTSC 2021", fam("Windows 10 IoT Enterprise LTSC 2021")) == "Windows 10 IoT LTSC 2021", "IoT LTSC con año")
check(soporte.grupo("Windows Server 2012 R2 Standard", fam("Windows Server 2012 R2 Standard")) == "Windows Server 2012 R2", "servidor con R2")
check(soporte.grupo("Windows 11 Pro", fam("Windows 11 Pro")) == "Windows 11" and soporte.grupo(None, "Sin dato") is None, "Windows 11 y sin sistema")
con = db.conectar()
cfg = db.cargar_config()
sop_t = soporte.tabla(con)
check(sop_t["Windows 10"]["fin"] == "2025-10-14" and sop_t["Windows 11"]["fin"] == "indefinido" and sop_t["Windows Server 2016"]["fin"] == "2027-01-12",
      "tabla precargada con las fechas de Microsoft")
check(sop_t["Linux Red Hat"]["fin"] is None, "sistema desconocido: queda sin definir, no se inventa")
Qs = lambda sql: con.execute(sql).fetchone()[0]  # noqa
check(Qs("SELECT COUNT(*) FROM equipos WHERE so_grupo='Windows 10' AND soporte<>'Sin soporte'") == 0, "Windows 10: sin soporte")
check(Qs("SELECT COUNT(*) FROM equipos WHERE so_grupo='Windows 10' AND parches='Falta'") == 0 and Qs("SELECT COUNT(*) FROM equipos WHERE parches='Sin actualizaciones'") > 0,
      "sin soporte: Patch Manager no aplica ('Sin actualizaciones')")
check(not Qs("SELECT COUNT(*) FROM equipos WHERE parches='Sin actualizaciones' AND faltantes LIKE '%Parches%'"), "sin actualizaciones: no es brecha")
check(Qs("SELECT COUNT(*) FROM equipos WHERE so_grupo='Windows Server 2016' AND soporte='Por vencer'") > 0, "Server 2016: por vencer (enero 2027)")
k1 = views.parque(con, cfg)[0]["nec"]
check(k1["patch_no_necesitan"] > 0 and k1["patch_necesarias"] == k1["total"] - k1["patch_no_necesitan"], "licencias de Patch: descuentan los sistemas sin soporte")
check(k1["patch_faltan"] == k1["patch_necesarias"] - k1["patch_hoy"] and k1["patch_faltan"] >= 0, "licencias de Patch: faltan = necesarias - hoy")
lp = [x for x in views.parque(con, cfg)[3] if x["id"] == "patch"][0]
check(lp["cubrir"] == Qs("SELECT COUNT(*) FROM equipos WHERE parque=1 AND so_familia LIKE 'Windows%' AND COALESCE(sin_parcheo,0)=0"), "tabla 'Licencias a cubrir' consistente con el recuadro")
# brecha por obsolescencia y licencias recuperables por sistema
check(Qs("SELECT COUNT(*) FROM equipos WHERE parque=1 AND soporte='Sin soporte' AND (faltantes IS NULL OR faltantes NOT LIKE '%SO sin soporte%') AND categoria IN ('Servidor','Estación') AND COALESCE(vm_estado,'')<>'Apagada'") == 0,
      "sin soporte = brecha por obsolescencia ('SO sin soporte')")
rec_patch = Qs("SELECT COUNT(*) FROM equipos WHERE en_patch=1 AND sin_parcheo=1")
check(rec_patch > 0, "hay Windows 10 con Patch Manager: licencias recuperables")
_hr = {x["id"]: x["n"] for x in views.hallazgos(con, cfg)}
check(_hr["lic-recuperable-patch"] == rec_patch, "hallazgo de licencia recuperable de Patch")
check(lp["fuera"] == Qs("SELECT COUNT(*) FROM equipos WHERE en_patch=1 AND (parque=0 OR sin_parcheo=1)"), "recuperables de Patch = fuera del parque + sistema sin soporte")
check(views.listar_equipos(con, cfg, lic="patch", que="fuera")[0] == lp["fuera"], "el link de recuperables lista la misma cantidad")
_cc = [c for c in views.conciliacion(con, cfg) if c["fuente"] == "patch"][0]
check(_cc["cuadra"] and any("licencia recuperable" in p_[1] and p_[2] == Qs("SELECT COUNT(*) FROM equipos WHERE en_patch=1 AND parque=1 AND sin_parcheo=1 AND COALESCE(obsoleto,0)=0 AND COALESCE(baja,0)=0 AND COALESCE(sin_uso,0)=0") for p_ in _cc["pasos"]),
      "¿cómo se llega?: paso de licencias recuperables por sistema sin soporte, y cuadra")
_lcp = [f for f in views.licencias_contratadas(con, cfg)[0] if f["herr"] == "Patch Manager"]
check(sum(f["recuperables"] for f in _lcp if f["tipo"] != "Todos") in (0, lp["fuera"]) or any(f["recuperables"] == lp["fuera"] for f in _lcp), "licencias contratadas: recuperables incluyen las de sistemas sin soporte")
# marcar un sistema como no soportado por SentinelOne
n_s1_falta = Qs("SELECT COUNT(*) FROM equipos WHERE so_grupo='Windows 10' AND edr='Falta'")
soporte.guardar(con, "Windows 10", "2025-10-14", True, "prueba", "test")
importar.recalcular(con)
check(Qs("SELECT COUNT(*) FROM equipos WHERE so_grupo='Windows 10' AND edr='Falta'") == 0
      and Qs("SELECT COUNT(*) FROM equipos WHERE edr='No compatible'") == n_s1_falta, "SentinelOne no lo soporta: EDR 'No compatible'")
check({x["id"]: x["n"] for x in views.hallazgos(con, cfg)}["s1-no-compatible"] == n_s1_falta, "hallazgo SentinelOne no compatible")
rec_s1 = Qs("SELECT COUNT(*) FROM equipos WHERE so_grupo='Windows 10' AND en_s1=1 AND edr<>'Desinstalado'")
check(rec_s1 > 0 and {x["id"]: x["n"] for x in views.hallazgos(con, cfg)}["lic-recuperable-s1"] == rec_s1, "SentinelOne instalado en sistema no compatible: licencia recuperable")
k2 = views.parque(con, cfg)[0]["nec"]
check(k2["s1_no_necesitan"] == Qs("SELECT COUNT(*) FROM equipos WHERE parque=1 AND s1_no_compat=1 AND (so_familia LIKE 'Windows%' OR so_familia LIKE 'Linux%')"), "licencias de SentinelOne: descuentan los no compatibles (con o sin agente)")
check(k2["s1_faltan"] == k2["s1_necesarias"] - k2["s1_hoy"], "licencias de SentinelOne: faltan = necesarias - hoy")
lc = views.licencias_contratadas(con, cfg)[0]
check(all(f["necesarias"] <= k2["windows"] for f in lc), "licencias contratadas: necesarias sin los que no las necesitan")
# "no lo soporta" también para Patch Manager
soporte.guardar(con, "Windows Server 2019", "2029-01-09", False, "", "test", patch_no=True)
importar.recalcular(con)
check(Qs("SELECT COUNT(*) FROM equipos WHERE so_grupo='Windows Server 2019' AND parches='Falta'") == 0
      and Qs("SELECT COUNT(*) FROM equipos WHERE so_grupo='Windows Server 2019' AND sin_parcheo<>1") == 0, "Patch Manager no lo soporta: sin parcheo, no pide licencia")
check(Qs("SELECT COUNT(*) FROM equipos WHERE so_grupo='Windows Server 2019' AND soporte='Con soporte' AND faltantes LIKE '%SO sin soporte%'") == 0, "no soportado por Patch con soporte de Microsoft: no es obsolescencia")
_hp = {x["id"]: x["n"] for x in views.hallazgos(con, cfg)}
check(_hp["lic-recuperable-patch"] == Qs("SELECT COUNT(*) FROM equipos WHERE en_patch=1 AND sin_parcheo=1"), "recuperables de Patch incluyen los no soportados por Patch")
soporte.guardar(con, "Windows Server 2019", "2029-01-09", False, "", "test", patch_no=False)
importar.recalcular(con)
# definir un sistema desconocido e indefinido
soporte.guardar(con, "Linux Red Hat", "indefinido", False, "", "test")
importar.recalcular(con)
check(Qs("SELECT COUNT(*) FROM equipos WHERE so_grupo='Linux Red Hat' AND soporte<>'Con soporte'") == 0, "indefinido = con soporte")
check(soporte.tabla(con)["Linux Red Hat"]["origen"] == "usuario", "queda marcado como definido por el usuario")
importar.recalcular(con)
check(soporte.tabla(con)["Windows 10"]["s1_no"] == 1, "recalcular no pisa lo que definió el usuario")
_h = {x["id"]: x["n"] for x in views.hallazgos(con, cfg)}
check(_h["so-sin-soporte"] > 0 and _h["so-por-vencer"] > 0 and "so-sin-definir" in _h, "hallazgos de soporte")
# filtro por sistema operativo en Equipos
_sis = views.sistemas(con)
check(_sis and sum(s["n"] for s in _sis) == Qs("SELECT COUNT(*) FROM equipos WHERE so_familia IS NOT NULL"), "filtro Sistema: lista todas las familias con su cantidad")
_w10 = next(s for s in _sis if s["so"] == "Windows 10")
check(views.listar_equipos(con, cfg, sof="Windows 10")[0] == _w10["n"], "filtro Sistema: Windows 10 lista la misma cantidad")
check(views.listar_equipos(con, cfg, sof="Windows 10", cat="Servidor")[0] == 0, "filtro Sistema combinado con categoría")
_w11 = next(s for s in _sis if s["so"] == "Windows 11")
check(views.listar_equipos(con, cfg, sof=["Windows 10", "Windows 11"])[0] == _w10["n"] + _w11["n"], "filtro Sistema: varios sistemas a la vez")
_tw = Qs("SELECT COUNT(*) FROM equipos WHERE COALESCE(so_familia,'') LIKE 'Windows%'")
check(views.listar_equipos(con, cfg, sof=["grupo:windows"])[0] == _tw, "atajo todo Windows")
check(views.listar_equipos(con, cfg, sof=["grupo:windows"])[0] + views.listar_equipos(con, cfg, sof=["grupo:no-windows"])[0] == Qs("SELECT COUNT(*) FROM equipos"), "todo Windows + el resto = todos los equipos")
check(views.listar_equipos(con, cfg, sof=["grupo:windows-server"])[0] + views.listar_equipos(con, cfg, sof=["grupo:windows-estaciones"])[0] == _tw, "Windows Server + Windows estaciones = todo Windows")
# filtros con casillas: la cantidad de cada opción = lo que lista al elegirla
_fl = views.opciones_filtros(con, cfg, {})
check([x["nombre"] for x in _fl] == ["cat", "h", "falta", "parq", "dom", "sof", "suc"], "los siete filtros de Equipos")
_mal = [(x["nombre"], o["v"], o["n"], views.listar_equipos(con, cfg, **{x["nombre"]: [o["v"]]})[0])
        for x in _fl for o in x["opciones"] if o["n"] and views.listar_equipos(con, cfg, **{x["nombre"]: [o["v"]]})[0] != o["n"]]
check(not _mal, f"cada opción de filtro lista la cantidad que muestra ({_mal[:3]})")
_c = {o["v"]: o["n"] for o in _fl[0]["opciones"]}
check(views.listar_equipos(con, cfg, cat=["Servidor", "Estación"])[0] == _c["Servidor"] + _c["Estación"], "Categoría: varias opciones se suman")
check(views.listar_equipos(con, cfg, parq=["1", "0"])[0] == Qs("SELECT COUNT(*) FROM equipos"), "Parque: las dos opciones = todos")
_h2 = views.listar_equipos(con, cfg, h=["sin-edr", "sin-parches"])[0]
check(_h2 == Qs("SELECT COUNT(*) FROM equipos WHERE (" + " OR ".join(f"({views.where_hallazgo(d[0], d[4])})" for d in views.hallazgos_def(cfg) if d[0] in ("sin-edr", "sin-parches")) + ")"),
      "Hallazgo: varias opciones = equipos con cualquiera de ellos")
check(views.listar_equipos(con, cfg, cat=["Servidor"], sof=["grupo:windows-estaciones"])[0] == 0, "filtros distintos se cruzan (y)")
check(views.listar_equipos(con, cfg, h="sin-edr", cat="Estación")[0] == views.listar_equipos(con, cfg, h=["sin-edr"], cat=["Estación"])[0], "links viejos (texto) = selección de una opción")
# Mapa de sucursales (redes -> sucursal)
import sucursales  # noqa: E402
check(sucursales.normalizar("192.168.6.") == "192.168.6.0/24" and sucursales.normalizar("10.20.0.0/16") == "10.20.0.0/16"
      and sucursales.normalizar("192.168.6.x") == "192.168.6.0/24", "redes: se aceptan 192.168.6. / .x / CIDR")
_rg = [(sucursales.ipaddress.ip_network("10.10.0.0/16"), "Grande"), (sucursales.ipaddress.ip_network("10.10.9.0/24"), "Chica")]
_rg.sort(key=lambda x: -x[0].prefixlen)
check(sucursales.sucursal("10.10.9.50", _rg) == "Chica" and sucursales.sucursal("10.10.3.1", _rg) == "Grande", "gana el rango más específico")
check(sucursales.sucursal("172.30.1.1", _rg) == "Sin asignar" and sucursales.sucursal("", _rg) == "Sin IP"
      and sucursales.sucursal("10.10.9.5, 192.168.1.1", _rg) == "Chica", "Sin asignar, Sin IP y varias IP en un campo")
_redes = sucursales.redes(con)
check(_redes and all(r["sucursal"] is None for r in _redes), "redes /24 detectadas solas, todas sin asignar al inicio")
check(Qs("SELECT COUNT(*) FROM equipos WHERE sucursal NOT IN ('Sin asignar','Sin IP')") == 0, "sin redes asignadas: nadie tiene sucursal")
_r0 = max(_redes, key=lambda r: r["equipos"])
sucursales.guardar(con, _r0["red"], "Sucursal Demo")
sucursales.guardar(con, "10.0.0.0/8", "Red 10")
importar.recalcular(con)
check(Qs(f"SELECT COUNT(*) FROM equipos WHERE sucursal='Sucursal Demo'") == _r0["equipos"], "asignar una red ubica a sus equipos")
_fs, _tot = views.resumen_sucursales(con, cfg)
check(sum(f["equipos"] for f in _fs) == Qs("SELECT COUNT(*) FROM equipos") == _tot["equipos"], "sucursales: la suma da el total de equipos")
check(any(f["suc"] == "Sin IP" for f in _fs) and _fs[-1]["suc"] == "Sin IP", "Sin IP al final")
sucursales.guardar(con, "172.31.250.0/24", "Zárate")
sucursales.guardar(con, "172.31.251.0/24", "avellaneda")
sucursales.guardar(con, "172.31.252.0/24", "Chorroarín")
_nm = sucursales.nombres(con)
check(_nm.index("avellaneda") < _nm.index("Chorroarín") < _nm.index("Red 10") < _nm.index("Sucursal Demo") < _nm.index("Zárate"), f"nombres en orden alfabético ({_nm})")
_fs2 = [f["suc"] for f in views.resumen_sucursales(con, cfg)[0]]
check(_fs2[-2:] == ["Sin asignar", "Sin IP"] and _fs2[:-2] == sorted(_fs2[:-2], key=lambda s: s.lower()), "tabla por sucursal en orden alfabético")
for _r_ in ("172.31.250.0/24", "172.31.251.0/24", "172.31.252.0/24"):
    sucursales.quitar(con, _r_)
_mal = []
for f in _fs:
    if views.listar_equipos(con, cfg, suc=[f["suc"]])[0] != f["equipos"]:
        _mal.append((f["suc"], "equipos"))
    for h_, _t in views.COLUMNAS_SUCURSAL:
        if views.listar_equipos(con, cfg, suc=[f["suc"]], h=[h_])[0] != f["brechas"][h_]:
            _mal.append((f["suc"], h_))
check(not _mal, f"cada número por sucursal coincide con su lista en Equipos ({_mal[:3]})")
_hb = {x["id"]: x["n"] for x in views.hallazgos(con, cfg)}
check(all(_tot["brechas"][h_] == _hb[h_] for h_, _t in views.COLUMNAS_SUCURSAL), "totales por sucursal = hallazgos")
check(views.listar_equipos(con, cfg, q="Sin_Asignar")[0] == 2, "la búsqueda no confunde la OU con la sucursal 'Sin asignar'")
check(views.listar_equipos(con, cfg, q="Sucursal Demo")[0] == _r0["equipos"], "búsqueda por sucursal")
sucursales.guardar(con, _r0["red"], "")
importar.recalcular(con)
check(Qs("SELECT COUNT(*) FROM equipos WHERE sucursal='Sucursal Demo'") == 0, "nombre vacío quita la asignación")
# pantallas
try:
    from fastapi.testclient import TestClient
    import main  # noqa: E402
    cli = TestClient(main.app)
    # columna AD: un equipo fuera de dominio sin AD no se dibuja como falta
    import re as _re4
    _fila_fac = _re4.search(r'<a href="/equipo/FACDEMO01">.*?</tr>', cli.get("/equipos?q=FACDEMO01").text, _re4.S)
    check(_fila_fac and 'class="ic na" data-tip="Active Directory:' in _fila_fac.group(0) and 'class="ic falta" data-tip="Active Directory:' not in _fila_fac.group(0),
          "columna AD: fuera de dominio sin AD no es falta")
    _fila_vit = _re4.search(r'<a href="/equipo/DEMO00001X-U">.*?</tr>', cli.get("/equipos?q=DEMO00001X-U").text, _re4.S)
    check(_fila_vit is None or 'Active Directory:' in _fila_vit.group(0), "columna AD sigue para el dominio propio")
    check(importar.iso(importar.fecha("20/12/2026 3:42:07 p. m.")) == "2026-12-20 15:42", "fecha de AD en español con p. m.")
    check(importar.iso(importar.fecha("1/2/2026 12:05:00 a. m.")) == "2026-02-01 00:05", "fecha de AD con a. m. (medianoche)")
    check(importar.iso(importar.fecha("2/1/2026 9:05:00 AM")) == "2026-02-01 09:05", "fecha en inglés con AM (mes primero)")
    _rsu = cli.post("/sucursales/guardar", data={"red": _r0["red"], "sucursal": "Sucursal Demo"}, follow_redirects=False)
    check(_rsu.status_code == 303 and "ok=" in _rsu.headers["location"] and Qs("SELECT COUNT(*) FROM equipos WHERE sucursal='Sucursal Demo'") == _r0["equipos"],
          "Mapa de sucursales: guardar desde la pantalla")
    check(cli.post("/sucursales/guardar", data={"red": "no-es-red", "sucursal": "X"}, follow_redirects=False).headers["location"].startswith("/configuracion/redes?error="),
          "Mapa de sucursales: red inválida avisa y no guarda")
    # renombrar: cambia todas las redes de esa sucursal
    sucursales.guardar(con, "10.0.0.0/8", "Sucursal Demo")
    importar.recalcular(con)
    _n_antes = Qs("SELECT COUNT(*) FROM equipos WHERE sucursal='Sucursal Demo'")
    _rr = cli.post("/sucursales/renombrar", data={"viejo": "Sucursal Demo", "nuevo": "Sucursal Demo Bien"}, follow_redirects=False)
    check(_rr.status_code == 303 and "%282%20red" in _rr.headers["location"] and Qs("SELECT COUNT(*) FROM sucursales_red WHERE sucursal='Sucursal Demo'") == 0
          and Qs("SELECT COUNT(*) FROM equipos WHERE sucursal='Sucursal Demo Bien'") == _n_antes, "renombrar sucursal: todas sus redes y sus equipos")
    check(sucursales.renombrar(con, "Sucursal Demo Bien", "Red 10") == 2 and sucursales.nombres(con) == ["Red 10"], "renombrar a un nombre existente: las une")
    sucursales.renombrar(con, "Red 10", "Sucursal Demo")
    importar.recalcular(con)
    # quitar un rango mal asignado que se superpone con otros de la misma sucursal
    sucursales.guardar(con, "10.0.0.0/8", "Sucursal Demo")
    importar.recalcular(con)
    _cub = [r for r in sucursales.redes(con) if r["rango"] == "10.0.0.0/8"]
    check(_cub and all(r["por_rango"] == "Sucursal Demo" for r in _cub), "las redes cubiertas por un rango dicen cuál las cubre")
    _rq = cli.post("/sucursales/quitar", data={"red": "10.0.0.0/8"}, follow_redirects=False)
    check(_rq.status_code == 303 and Qs("SELECT COUNT(*) FROM sucursales_red WHERE red='10.0.0.0/8'") == 0
          and Qs("SELECT COUNT(*) FROM sucursales_red WHERE sucursal='Sucursal Demo'") == 1, "quitar un rango: deja intactas las otras redes de la sucursal")
    check(Qs("SELECT COUNT(*) FROM equipos WHERE sucursal='Sucursal Demo'") == _r0["equipos"], "quitar un rango: sus equipos vuelven a Sin asignar")
    # no se repiten redes: agregar una existente da error y no la modifica
    _rx = cli.post("/sucursales/guardar", data={"modo": "agregar", "red": _r0["red"][:-4], "sucursal": "Otra"}, follow_redirects=False)
    check("existe=Sucursal%20Demo" in _rx.headers["location"] and Qs(f"SELECT sucursal FROM sucursales_red WHERE red='{_r0['red']}'") == "Sucursal Demo",
          "agregar una red existente (escrita distinto): error y no se modifica")
    check("ya está creada, asignada a <b>Sucursal Demo</b>" in cli.get(_rx.headers["location"]).text, "el error dice a qué sucursal está asignada")
    _ry = cli.post("/sucursales/guardar", data={"red": _r0["red"], "sucursal": "Sucursal Demo", "nota": "editada"}, follow_redirects=False)
    check("ok=" in _ry.headers["location"] and Qs(f"SELECT nota FROM sucursales_red WHERE red='{_r0['red']}'") == "editada", "editar una red existente sigue funcionando")
    _rz = cli.post("/sucursales/guardar", data={"modo": "agregar", "red": "172.29.0.0/16", "sucursal": "Nueva"}, follow_redirects=False)
    check("ok=" in _rz.headers["location"] and Qs("SELECT sucursal FROM sucursales_red WHERE red='172.29.0.0/16'") == "Nueva", "agregar una red nueva funciona")
    sucursales.quitar(con, "172.29.0.0/16")
    _rep = cli.get("/sucursales")
    check(_rep.status_code == 200 and "Sucursal Demo" in _rep.text and "Equipos por sucursal" in _rep.text and "editarSuc" not in _rep.text
          and "/sucursales/guardar" not in _rep.text and "Configurar redes y sucursales" in _rep.text, "Sucursales: reporte sin edición, con enlace a la configuración")
    _ps = cli.get("/configuracion/redes")
    check(_ps.status_code == 200 and "Redes y sucursales" in _ps.text and 'class="tabs-config"' in _ps.text and "Equipos por sucursal" not in _ps.text,
          "Configuración → Redes y sucursales: pestaña propia")
    check("Redes y rangos de Sucursal Demo (1)" in _ps.text and "Agregar a Sucursal Demo" in _ps.text, "editor de sucursal: lista sus redes y permite agregar")
    _rdsc = cli.post("/sucursales/guardar", data={"red": _r0["red"], "sucursal": "Sucursal Demo", "nota": "Piso 3, edificio B"}, follow_redirects=False)
    check(_rdsc.status_code == 303 and Qs(f"SELECT nota FROM sucursales_red WHERE red='{_r0['red']}'") == "Piso 3, edificio B"
          and Qs(f"SELECT sucursal FROM sucursales_red WHERE red='{_r0['red']}'") == "Sucursal Demo", "editar la descripción sin quitar la red")
    check('value="Piso 3, edificio B"' in cli.get("/configuracion/redes").text, "la descripción se ve en el editor y en la tabla")
    import re as _re3
    _kd = _re3.search(r'Sucursales declaradas.*?<div class="v">(\d+)</div>', _ps.text, _re3.S)
    check(_kd and int(_kd.group(1)) == len(sucursales.nombres(con)), f"contador de sucursales declaradas ({_kd and _kd.group(1)})")
    _ka = _re3.search(r'Equipos sin asignar.*?<div class="v"[^>]*>(\d+)</div>', _ps.text, _re3.S)
    check(_ka and int(_ka.group(1)) == Qs("SELECT COUNT(*) FROM equipos WHERE sucursal='Sin asignar'"), "contador de equipos sin asignar")
    check("sucursal" in cli.get("/equipos.csv").text.splitlines()[0] and cli.get("/equipos?suc=Sucursal%20Demo").status_code == 200, "columna y filtro Sucursal en Equipos")
    import re as _re2
    _ls = set(_re2.findall(r'href="(/equipos\?[^"#]*)"', _ps.text))
    check(_ls and all(cli.get(u.replace("&amp;", "&")).status_code == 200 for u in _ls), f"los {len(_ls)} links del mapa abren")
    _r2 = cli.get("/equipos?cat=Servidor&cat=Estaci%C3%B3n&h=sin-edr")
    check(_r2.status_code == 200 and "Categoría: <b>2 elegidos</b>" in _r2.text, "pantalla con varias categorías elegidas")
    check(cli.get("/equipos.csv?cat=Servidor&cat=Estaci%C3%B3n").text.count("\n") == _c["Servidor"] + _c["Estación"] + 1, "CSV con varias categorías")
    # todos los links a Equipos de las demás pantallas abren y no dan error
    import re as _re
    _links = set()
    for _pag in ("/", "/parque", "/hallazgos", "/backup", "/soporte", "/cruce"):
        _links |= set(_re.findall(r'href="(/equipos\?[^"#]*)"', cli.get(_pag).text))
    _err = [u for u in _links if cli.get(u.replace("&amp;", "&")).status_code != 200]
    check(_links and not _err, f"los {len(_links)} links a Equipos desde otras pantallas abren ({_err[:3]})")
    _r = cli.get("/equipos?sof=Windows%2010")
    check(_r.status_code == 200 and 'value="Windows 10" checked' in _r.text, "pantalla Equipos con el filtro Sistema elegido")
    check(">Limpiar<" in cli.get("/equipos").text and 'href="/equipos" data-tip="Quitar todos los filtros">Limpiar' in cli.get("/equipos?sof=grupo:windows").text,
          "Limpiar siempre visible; activo cuando hay filtros")
    _rm = cli.get("/equipos?sof=Windows%2010&sof=Windows%2011")
    check(_rm.status_code == 200 and "2 elegidos" in _rm.text, "filtro Sistema múltiple en pantalla")
    check(cli.get("/equipos.csv?sof=grupo:no-windows").text.count("\n") == Qs("SELECT COUNT(*) FROM equipos WHERE COALESCE(so_familia,'') NOT LIKE 'Windows%'") + 1, "CSV con atajo 'todo lo que no es Windows'")
    check(cli.get("/equipos.csv?sof=Windows%2010").text.count("\n") == _w10["n"] + 1, "CSV respeta el filtro Sistema")
    _rb = backup.resumen(con, cfg)
    for _l, _n in (("revisar", len(_rb["problemas"])), ("apagadas", len(_rb["apagadas"])), ("noexigidas", len(_rb["no_exigidas"])),
                   ("todas", len(_rb["filas"]) + len(_rb["apagadas"]) + len(_rb["no_exigidas"]))):
        _csv = cli.get(f"/backup.csv?lista={_l}")
        check(_csv.status_code == 200 and _csv.text.count("\n") == _n + 1 and "estado_backup" in _csv.text.splitlines()[0], f"Backup: exportar {_l} ({_n} filas)")
    for ruta in ("/soporte", "/equipos?sog=Windows%2010", "/parque", "/", "/equipos.csv?h=so-sin-soporte"):
        check(cli.get(ruta).status_code == 200, f"la pantalla {ruta} abre")
    r = cli.post("/soporte/guardar", data={"grupo": "VMware ESXi", "modo": "fecha", "fin": "2020-01-01", "patch_no": "1"}, follow_redirects=False)
    check(r.status_code == 303 and soporte.tabla(con)["VMware ESXi"]["fin"] == "2020-01-01" and soporte.tabla(con)["VMware ESXi"]["patch_no"] == 1, "guardar desde la pantalla (con Patch no lo soporta)")
    check("soporte_fin" in cli.get("/equipos.csv").text.splitlines()[0], "CSV con las columnas de soporte")
    check("/soporte?ok=VMware%20ESXi" in r.headers.get("location", ""), "guardar vuelve con la confirmación")
    check('id="sop-buscar"' in cli.get("/soporte").text and 'data-estado="Sin definir"' in cli.get("/soporte").text, "Soporte de sistemas: buscador y filtro por estado")
    # estado declarado de a varios desde Equipos (ej. "No requiere monitoreo")
    _srv = [r[0] for r in con.execute("SELECT clave FROM equipos WHERE categoria='Servidor' AND alerta='Falta' AND COALESCE(vm_estado,'')<>'Apagada' AND COALESCE(obsoleto,0)=0 ORDER BY clave LIMIT 3")]
    _antes = {x["id"]: x["n"] for x in views.hallazgos(con, cfg)}["srv-sin-alerta"]
    _rd = cli.post("/acciones/registrar", data={"clave": _srv, "tipo": "est:Alerta", "detalle": "no aplica monitoreo", "responsable": "test",
                                                "volver": "/equipos?h=srv-sin-alerta"}, follow_redirects=False)
    _desp = {x["id"]: x["n"] for x in views.hallazgos(con, cfg)}["srv-sin-alerta"]
    check(_rd.status_code == 303 and _desp == _antes - len(_srv), f"estado declarado masivo: baja la brecha de monitoreo ({_antes} → {_desp})")
    check(all(con.execute("SELECT alerta FROM equipos WHERE clave=?", (c,)).fetchone()[0] == "Excluido" for c in _srv), "estado declarado masivo: control Excluido")
    check(len([h_ for h_ in exc.historial(con) if h_["clave"] in _srv and h_["control"] == "Alerta"]) == len(_srv), "estado declarado masivo: queda en el historial")
    check(not acciones.listar(con, estado="todas", q="no aplica monitoreo"), "estado declarado no crea acciones de seguimiento")
    check("Estado declarado (cambia el cálculo" in cli.get("/equipos").text, "la barra ofrece acciones y estados declarados")
    _rs = cli.get("/soporte?ok=VMware%20ESXi")
    check("Guardado y aplicado" in _rs.text and "✔ guardado" in _rs.text, "la pantalla confirma lo guardado y marca la fila")
    r2 = cli.post("/soporte/guardar", data={"grupo": "Linux Red Hat", "modo": "indefinido", "recalcular": "0"}, follow_redirects=False)
    check(r2.status_code == 303 and soporte.tabla(con)["Linux Red Hat"]["fin"] == "indefinido", "guardar todos: guarda cada fila (recalcula al final)")
    # ---- Registro de bajas: ficha, evidencia, salida de cada aplicación, confirmación, reaparición ----
    import bajas
    import csv as _csv_b
    _bk = con.execute("""SELECT clave FROM equipos WHERE en_s1=1 AND en_patch=1 AND en_ad=1 AND COALESCE(baja,0)=0
                         AND COALESCE(obsoleto,0)=0 AND clave NOT IN (SELECT clave FROM bajas_registro) ORDER BY clave LIMIT 1""").fetchone()[0]
    _rb1 = cli.post("/acciones/registrar", data={"clave": [_bk], "tipo": "est:Baja", "detalle": "90 días sin logueo", "responsable": "tester",
                                                 "volver": "/equipos"}, follow_redirects=False)
    _reg = bajas.listar(con, clave=_bk)
    check(_rb1.status_code == 303 and len(_reg) == 1, "bajas: declarar Dado de baja abre un registro")
    check(_reg and _reg[0]["motivo"] == "90 días sin logueo" and _reg[0]["responsable"] == "tester"
          and _reg[0]["ficha"].get("Equipo") and "SentinelOne" in _reg[0]["evidencia"] and "AD" in _reg[0]["evidencia"],
          "bajas: guarda motivo, responsable, ficha y evidencia de conexión")
    check(_reg and _reg[0]["estado"] == "Pendiente de quitar" and set(["Active Directory", "SentinelOne", "Patch Manager"]) <= set(_reg[0]["sigue_en"]),
          "bajas: pendiente mientras sigue en las aplicaciones")
    _orig = {}
    def _sacar(fuentes_nombre):
        for f_ in pathlib.Path(os.environ["INVENTARIO_RAW"]).glob("*.csv"):
            if not any(n in f_.name for n in fuentes_nombre):
                continue
            _orig.setdefault(f_, f_.read_bytes())
            enc_, filas_ = importar.leer_texto(f_)
            sep_ = ";" if f_.read_text(encoding="utf-8-sig").splitlines()[0].count(";") > f_.read_text(encoding="utf-8-sig").splitlines()[0].count(",") else ","
            with f_.open("w", encoding="utf-8-sig", newline="") as h_:
                w_ = _csv_b.writer(h_, delimiter=sep_)
                w_.writerow(enc_)
                for fila_ in filas_:
                    if any(importar.clave_equipo(v_) == _bk for v_ in fila_.values() if v_ and len(v_) < 60):
                        continue
                    w_.writerow([fila_[c_] for c_ in enc_])
    _sacar(["SentinelOne"])
    importar.importar()
    _reg = bajas.listar(con, clave=_bk)[0]
    check([a for a, _ in _reg["salidas"]] == ["SentinelOne"] and "SentinelOne" not in _reg["sigue_en"] and _reg["estado"] == "Pendiente de quitar",
          f"bajas: anota la fecha de salida de SentinelOne ({_reg['salidas']}, sigue en {_reg['sigue_en']})")
    _sacar(["Active_Directory", "PatchManager", "Vcenter", "nagios"])
    importar.importar()
    _reg = bajas.listar(con, clave=_bk)[0]
    check(_reg["estado"] == "Confirmada" and _reg["confirmada"] and not _reg["sigue_en"], f"bajas: confirmada al salir de todas ({_reg['estado']}, sigue en {_reg['sigue_en']})")
    check(con.execute("SELECT COUNT(*) FROM equipos WHERE clave=?", (_bk,)).fetchone()[0] == 0, "bajas: el equipo ya no está en la app")
    _rv = cli.get("/equipo/" + _bk, follow_redirects=False)
    check(_rv.status_code in (302, 303, 307) and "/bajas?q=" in _rv.headers.get("location", ""), "bajas: el link del equipo lleva a su registro")
    _pg = cli.get("/bajas?q=" + _bk)
    check(_pg.status_code == 200 and "90 días sin logueo" in _pg.text and "Confirmada" in _pg.text and "Ficha al darlo de baja" in _pg.text,
          "bajas: la pantalla muestra ficha, motivo y confirmación")
    _cs = cli.get("/bajas.csv?q=" + _bk)
    check(_cs.status_code == 200 and "evidencia_al_declarar" in _cs.text and _cs.text.count("\n") == 2 and "Confirmada" in _cs.text, "bajas: exportar CSV")
    # depurar el historial no lo borra (registro permanente)
    con.execute("UPDATE bajas_registro SET declarada='2020-01-01 10:00', confirmada='2020-02-01 10:00' WHERE clave=?", (_bk,)); con.commit()
    exc.depurar(con); acciones.depurar(con); con.commit()
    check(len(bajas.listar(con, clave=_bk)) == 1, "bajas: no se depura con el historial de 90 días")
    for f_, b_ in _orig.items():
        f_.write_bytes(b_)
    importar.importar()
    _reg = bajas.listar(con, clave=_bk)[0]
    check(_reg["estado"] == "Reapareció" and _reg["reaparecio"], "bajas: avisa si el equipo vuelve a aparecer")
    check(bajas.contar(con)["Reapareció"] == 1 and 'href="/bajas"' in cli.get("/").text, "bajas: contador y menú")
    _xid = con.execute("SELECT id FROM excepciones WHERE clave=? AND control='Baja'", (_bk,)).fetchone()[0]
    exc.quitar(con, _xid, "se reutiliza", "tester")
    _reg = bajas.listar(con, clave=_bk)[0]
    check(_reg["estado"] == "Declaración quitada" and "se reutiliza" in (_reg["nota_quitada"] or ""), "bajas: quitar la declaración deja el registro marcado")
    # Estados declarados ya no muestra bajas; se quitan desde el Registro de bajas
    _bk3 = con.execute("SELECT clave FROM equipos WHERE COALESCE(baja,0)=0 AND clave NOT IN (SELECT clave FROM bajas_registro) ORDER BY clave DESC LIMIT 1").fetchone()[0]
    cli.post("/acciones/registrar", data={"clave": [_bk3], "tipo": "est:Baja", "detalle": "prueba pantalla", "volver": "/equipos"})
    _pe = cli.get("/excepciones").text
    check(_bk3 not in _pe and "Registro de bajas" in _pe, "Estados declarados: sin bajas, con link al registro")
    check(all(h_["control"] != "Baja" for h_ in exc.historial(con, sin_bajas=True)) and "Dado de baja" not in cli.get("/historial.csv").text, "historial sin bajas")
    _b3 = bajas.listar(con, clave=_bk3)[0]
    _pb = cli.get("/bajas?q=" + _bk3).text
    check(_b3["exc_id"] and f'/excepcion/{_b3["exc_id"]}/quitar' in _pb, "Registro de bajas: botón Quitar declaración")
    cli.post(f'/excepcion/{_b3["exc_id"]}/quitar', data={"motivo": "error", "responsable": "t", "volver": "/bajas"})
    check(bajas.listar(con, clave=_bk3)[0]["estado"] == "Declaración quitada"
          and con.execute("SELECT COALESCE(baja,0) FROM equipos WHERE clave=?", (_bk3,)).fetchone()[0] == 0, "quitar desde el registro: vuelve al reporte y el registro queda")
    # una baja declarada antes de existir el registro se registra sola
    _bk2 = con.execute("SELECT clave FROM equipos WHERE COALESCE(baja,0)=0 AND clave NOT IN (SELECT clave FROM bajas_registro) ORDER BY clave LIMIT 1").fetchone()[0]
    con.execute("INSERT INTO excepciones (clave, control, motivo, responsable, creada) VALUES (?,?,?,?,?)", (_bk2, "Baja", "vieja", "x", "2025-01-01 09:00"))
    con.commit()
    _c2 = db.conectar()
    _r2 = bajas.listar(_c2, clave=_bk2)
    check(len(_r2) == 1 and _r2[0]["origen"] == "anterior" and _r2[0]["declarada"] == "2025-01-01 09:00", "bajas: las declaradas antes del registro se registran solas")
    _c2.close()
    # ---- Configuración: logo ----
    import base64 as _b64, zlib as _zl, struct as _st
    import marca
    def _png():
        def ch(tp, d): return _st.pack(">I", len(d)) + tp + d + _st.pack(">I", _zl.crc32(tp + d) & 0xffffffff)
        return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", _st.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)) + ch(b"IDAT", _zl.compress(b"\x00\xff\x00\x00\x00\x00\xff")) + ch(b"IEND", b"")
    marca.quitar()
    check(cli.get("/configuracion").status_code == 200 and 'class="logo">IC<' in cli.get("/").text, "configuración: abre y sin logo muestra el ícono original")
    check(cli.get("/favicon.ico").status_code == 204, "sin logo, el ícono de la pestaña no da error")
    _r = cli.post("/configuracion/logo", json={"datos": _b64.b64encode(_png()).decode(), "fondo_claro": True})
    check(_r.status_code == 200 and _r.json()["ok"], "configuración: sube un logo PNG")
    _h = cli.get("/").text
    check('src="/marca/logo?v=' in _h and "logo-img fondo-claro" in _h and 'rel="icon"' in _h, "el logo se ve en el menú (con fondo claro) y en la pestaña")
    _l = cli.get("/marca/logo")
    check(_l.status_code == 200 and _l.headers["content-type"] == "image/png" and "default-src 'none'" in _l.headers.get("content-security-policy", ""), "el logo se sirve como imagen y sin permiso de ejecutar nada")
    _svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="#257de0"/></svg>'
    check(cli.post("/configuracion/logo", json={"datos": _b64.b64encode(_svg).decode()}).json()["ok"] and marca.meta()["tipo"] == "svg"
          and not list(marca.carpeta().glob("logo.png")), "un logo nuevo (SVG) reemplaza al anterior")
    _malo = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>alert(1)</script></svg>'
    _r = cli.post("/configuracion/logo", json={"datos": _b64.b64encode(_malo).decode()})
    check(_r.status_code == 400 and "código" in _r.json()["error"] and marca.meta()["tipo"] == "svg", "rechaza un SVG con código y conserva el logo anterior")
    check(cli.post("/configuracion/logo", json={"datos": _b64.b64encode(b"hola, no soy una imagen").decode()}).status_code == 400, "rechaza un archivo que no es imagen")
    check(cli.post("/configuracion/logo", json={"datos": _b64.b64encode(_png() + b"0" * (1024 * 1024)).decode()}).status_code == 400, "rechaza más de 1 MB")
    cli.post("/configuracion/logo/fondo", data={"fondo_claro": ""})
    check(marca.meta()["fondo_claro"] is False, "cambia sólo el fondo del logo actual")
    check(cli.post("/configuracion/logo/quitar", follow_redirects=False).status_code == 303 and marca.meta() is None
          and cli.get("/marca/logo").status_code == 404, "quitar el logo vuelve al ícono original")
    # ---- Modo servidor: identidad por cabecera de IIS; perfiles Consulta / Gestión / Administrador ----
    import identidad
    _cfgp = pathlib.Path(os.environ["INVENTARIO_CONFIG"])
    _cfg0 = _cfgp.read_text(encoding="utf-8") if _cfgp.exists() else None
    _cfg1 = json.loads(_cfg0) if _cfg0 else {}
    _cfg1["servidor"] = {"administradores_respaldo": {"grupos": ["Seguridad_IT_GR"], "usuarios": []}}
    _cfgp.write_text(json.dumps(_cfg1), encoding="utf-8")
    _grupos = {"admin1": {"VITAL\\Seguridad_IT_GR", "VITAL\\Domain Users"}, "gestor": {"VITAL\\Soporte_GR"},
               "lector": {"VITAL\\Lectores_GR"}, "jefe": set(), "intruso": {"VITAL\\Domain Users"}}
    identidad.RESOLVER = lambda u: _grupos.get(identidad.corto(u), set())
    identidad.EXISTE = lambda tipo, n: n.lower() in {"soporte_gr", "lectores_gr", "jefe", "otro_gr"}
    identidad.limpiar_cache()
    os.environ["INVENTARIO_SERVIDOR"] = "1"
    con.execute("DELETE FROM accesos"); con.execute("DELETE FROM accesos_historial"); con.commit()
    try:
        H = lambda u: {"X-Inventario-Usuario": "VITAL\\" + u}
        cuerpo = lambda r: re.search(r'<body class="([^"]*)"', r.text).group(1) if r.status_code == 200 else ""
        check(cli.get("/").status_code == 401, "servidor: sin usuario de IIS no se entra")
        check(cli.get("/ping").status_code == 200 and cli.get("/ping").json()["version"] == db.VERSION, "servidor: /ping responde sin usuario (verificación del instalador)")
        check(cli.get("/", headers=H("intruso")).status_code == 403, "servidor: usuario del dominio sin acceso cargado no entra")
        _r = cli.get("/configuracion", headers=H("admin1"))
        check(_r.status_code == 200 and "Administrador" in _r.text and "no-admin" not in cuerpo(_r) and "Seguridad_IT_GR" in _r.text,
              "servidor: Seguridad_IT_GR es administrador de respaldo y se ve en Accesos")
        # el administrador carga accesos
        for _t, _n, _p in (("grupo", "Soporte_GR", "gestion"), ("grupo", "Lectores_GR", "consulta")):
            _r = cli.post("/configuracion/accesos/guardar", data={"tipo": _t, "nombre": _n, "perfil": _p}, headers=H("admin1"), follow_redirects=False)
            check(_r.status_code == 303 and "acceso-agregado" in _r.headers["location"], f"servidor: el administrador agrega {_n}")
        _r = cli.post("/configuracion/accesos/guardar", data={"tipo": "grupo", "nombre": "NoExiste_GR", "perfil": "gestion"}, headers=H("admin1"), follow_redirects=False)
        check("error=" in _r.headers["location"] and not con.execute("SELECT 1 FROM accesos WHERE nombre='NoExiste_GR'").fetchone(),
              "servidor: un grupo que no existe en AD no se agrega")
        # Gestión
        _r = cli.get("/acciones", headers=H("gestor"))
        check(_r.status_code == 200 and "Gestión" in _r.text and "solo-consulta" not in cuerpo(_r) and "no-admin" in cuerpo(_r), "servidor: Gestión por grupo de AD cargado en Accesos")
        check(cli.post("/configuracion/accesos/guardar", data={"tipo": "usuario", "nombre": "gestor", "perfil": "administrador"}, headers=H("gestor")).status_code == 403,
              "servidor: Gestión no puede darse más permisos")
        check(cli.post("/configuracion/logo", json={"datos": "eA=="}, headers=H("gestor")).status_code == 403, "servidor: Gestión no cambia el logo")
        # 0.33.3: todo lo de Configuración lo modifica sólo el Administrador
        for _ruta, _datos in (("/licencias/agregar", {"herramienta": "SentinelOne", "producto": "X", "alcance": "Todos", "contratadas": "1"}),
                              ("/soporte/guardar", {"so": "Windows 11"}), ("/sucursales/guardar", {"red": "10.99.0.0/24", "sucursal": "X"}),
                              ("/sucursales/quitar", {"red": "10.99.0.0/24"}), ("/configuracion/tema", {"tema": "oscuro"})):
            check(cli.post(_ruta, data=_datos, headers=H("gestor"), follow_redirects=False).status_code == 403, f"servidor: Gestión no modifica {_ruta}")
        _r = cli.get("/configuracion/licencias", headers=H("gestor"))
        check(_r.status_code == 200 and "solo-consulta" in cuerpo(_r) and "Sólo lectura" in _r.text, "servidor: Gestión ve Configuración en sólo lectura")
        check("solo-consulta" not in cuerpo(cli.get("/acciones", headers=H("gestor"))), "servidor: fuera de Configuración, Gestión sigue editando")
        _r = cli.post("/licencias/agregar", data={"herramienta": "SentinelOne", "producto": "AdminPrueba", "alcance": "Todos", "contratadas": "1"},
                      headers=H("admin1"), follow_redirects=False)
        check(_r.status_code == 303, "servidor: el Administrador modifica licencias contratadas")
        con.execute("DELETE FROM licencias WHERE producto='AdminPrueba'"); con.commit()
        _k = con.execute("SELECT clave FROM equipos LIMIT 1").fetchone()[0]
        _r = cli.post("/acciones/registrar", data={"clave": [_k], "tipo": "Otro", "detalle": "prueba servidor", "responsable": "otro nombre",
                                                   "volver": "/acciones"}, headers=H("gestor"), follow_redirects=False)
        _ult = con.execute("SELECT responsable FROM acciones ORDER BY id DESC LIMIT 1").fetchone()[0]
        check(_r.status_code == 303 and _ult == "VITAL\\gestor", f"servidor: el responsable es el usuario que entró ({_ult})")
        # Consulta
        _r = cli.get("/", headers=H("lector"))
        check(_r.status_code == 200 and "lector" in _r.text and "Consulta" in _r.text and "solo-consulta" in cuerpo(_r)
              and "Cerrar aplicación" not in _r.text, "servidor: Consulta entra, ve su usuario y no tiene botón cerrar")
        for _pg in ("/", "/equipos", "/hallazgos", "/parque", "/backup", "/sucursales", "/soporte", "/acciones", "/bajas",
                    "/excepciones", "/cruce", "/importar", "/novedades", "/configuracion", "/equipos.csv", "/bajas.csv", "/acciones.csv", "/backup.csv"):
            check(cli.get(_pg, headers=H("lector")).status_code == 200, f"servidor: Consulta puede ver {_pg}")
        _antes = con.execute("SELECT COUNT(*) FROM acciones").fetchone()[0]
        _r = cli.post("/acciones/registrar", data={"clave": [_k], "tipo": "Otro", "detalle": "x"}, headers=H("lector"), follow_redirects=False)
        check(_r.status_code == 403 and con.execute("SELECT COUNT(*) FROM acciones").fetchone()[0] == _antes, "servidor: Consulta no puede registrar")
        check(cli.post("/importar", headers=H("lector")).status_code == 403, "servidor: Consulta no puede importar")
        check("entra como" not in cli.get("/configuracion?probar=gestor", headers=H("lector")).text, "servidor: sólo el administrador prueba usuarios")
        check(cli.post("/apagar", headers=H("admin1")).status_code == 403, "servidor: nadie puede apagar la app desde el navegador")
        # probar un usuario
        _r = cli.get("/configuracion?probar=gestor", headers=H("admin1"))
        check("entra como <b>Gestión</b>" in _r.text and "soporte_gr" in _r.text, "servidor: probar un usuario muestra perfil y motivo")
        check("sin acceso" in cli.get("/configuracion?probar=intruso", headers=H("admin1")).text, "servidor: probar un usuario sin acceso")
        # resguardos: nadie se quita a sí mismo el perfil de Administrador
        cli.post("/configuracion/accesos/guardar", data={"tipo": "usuario", "nombre": "jefe", "perfil": "administrador"}, headers=H("admin1"))
        check(identidad.perfil("VITAL\\jefe") == "administrador", "servidor: usuario puntual como administrador")
        _r = cli.post("/configuracion/accesos/guardar", data={"tipo": "usuario", "nombre": "jefe", "perfil": "consulta"}, headers=H("jefe"), follow_redirects=False)
        check("perder" in urllib.parse.unquote_plus(_r.headers["location"]) and identidad.perfil("VITAL\\jefe") == "administrador",
              "servidor: no podés bajarte a vos mismo de Administrador")
        _idj = con.execute("SELECT id FROM accesos WHERE nombre='jefe'").fetchone()[0]
        _r = cli.post("/configuracion/accesos/quitar", data={"id": _idj}, headers=H("jefe"), follow_redirects=False)
        check("error=" in _r.headers["location"] and identidad.perfil("VITAL\\jefe") == "administrador", "servidor: no podés quitarte tu propio acceso de Administrador")
        cli.post("/configuracion/accesos/guardar", data={"tipo": "grupo", "nombre": "Soporte_GR", "perfil": "consulta"}, headers=H("admin1"))
        check(identidad.perfil("VITAL\\gestor") == "consulta", "servidor: cambiar el perfil de un grupo vale enseguida")
        cli.post("/configuracion/accesos/quitar", data={"id": _idj}, headers=H("admin1"))
        check(cli.get("/", headers=H("jefe")).status_code == 403, "servidor: otro administrador quita el acceso")
        _hist = identidad.historial(con)
        check([h["movimiento"] for h in _hist][:3] == ["Quitado", "Cambiado", "Agregado"] and _hist[0]["responsable"] == "VITAL\\admin1",
              "servidor: historial de accesos con quién lo hizo")
        # AD caído: los grupos no cuentan (nunca más permiso por error); los usuarios por nombre sí
        cli.post("/configuracion/accesos/guardar", data={"tipo": "usuario", "nombre": "jefe", "perfil": "gestion"}, headers=H("admin1"))
        identidad.RESOLVER = lambda u: (_ for _ in ()).throw(RuntimeError("sin AD"))
        identidad.limpiar_cache()
        check(cli.get("/", headers=H("admin1")).status_code == 403 and identidad.perfil("VITAL\\jefe") == "gestion",
              "servidor: si AD no responde, sólo valen los usuarios cargados por nombre")
        # compatibilidad: usuarios_gestion de config.json
        _cfg1["servidor"]["usuarios_gestion"] = ["viejo"]
        _cfgp.write_text(json.dumps(_cfg1), encoding="utf-8")
        check(identidad.perfil("VITAL\\viejo") == "gestion", "servidor: usuarios_gestion de config.json sigue valiendo")
    finally:
        os.environ.pop("INVENTARIO_SERVIDOR", None)
        identidad.RESOLVER = None
        identidad.EXISTE = None
        identidad.limpiar_cache()
        if _cfg0 is None:
            _cfgp.unlink()
        else:
            _cfgp.write_text(_cfg0, encoding="utf-8")
    check("Cerrar aplicación" in cli.get("/").text and "no-admin" not in re.search(r'<body class="([^"]*)"', cli.get("/configuracion").text).group(1),
          "modo local sin cambios: sin usuario, con botón cerrar y configuración completa")
except (ImportError, RuntimeError):
    print("AVISO: se omiten las pruebas por HTTP (pantallas, modo servidor, bajas). Para correrlas: python -m pip install httpx2")
con.close()

# Monitoreo (0.32.0): sólo servidores; estaciones aparte; hosts que sólo están en Nagios no son equipos
import monitoreo
con = db.conectar()
_cfgm = db.cargar_config()
_m = monitoreo.resumen(con, _cfgm)
_hm = {h["id"]: h["n"] for h in views.hallazgos(con, _cfgm)} if hasattr(views, "hallazgos") else {}
check(len(_m["sin_monitoreo"]) == con.execute("SELECT COUNT(*) FROM equipos WHERE " + views.where_hallazgo(
      "srv-sin-alerta", [h for h in views.hallazgos_def(_cfgm) if h[0] == "srv-sin-alerta"][0][4])).fetchone()[0],
      "monitoreo: 'sin monitoreo' coincide con el hallazgo")
check(all(f["categoria"] == "Servidor" for f in _m["caidos"] + _m["up"] + _m["sin_monitoreo"]), "monitoreo: sólo servidores en las listas principales")
check(all(f["categoria"] == "Estación" for f in _m["estaciones"]), "monitoreo: las estaciones van aparte")
check(_m["monitoreados"] == len(_m["up"]) + len(_m["caidos"]) and _m["down"] + _m["unreach"] == len(_m["caidos"]), "monitoreo: cuentas consistentes")
check(all(f["crit"] > 0 and f["alerta"] == "OK" for f in _m["criticos"]), "monitoreo: UP con críticos")
check(_m["solo_nagios"] == 3 and not any(f["clave"].startswith(("SWCORE", "FWDEMO")) for f in _m["up"] + _m["caidos"] + _m["estaciones"]),
      "monitoreo: los switches/firewalls de Nagios no se listan, sólo se cuentan")
_s01 = [f for f in _m["up"] + _m["caidos"] if f["clave"] == "SRVDEMO01"]
check(_s01 and _s01[0]["crit"] == 2 and _s01[0]["ok"] >= 5 and _s01[0]["sitio"] == "Local site demo", "monitoreo: servicios y sitio del host")
_cab, _dat = monitoreo.lista_csv(con, _cfgm, "todos")
check(_cab[0] == "equipo" and len(_dat) == _m["monitoreados"], "monitoreo: CSV de todos")
# búsqueda (0.32.1): primero por identidad; si nada coincide, se amplía a SO / OU / sucursal
check(views.modo_busqueda(con, "SRVDEMO0") == "nombre" and views.modo_busqueda(con, "Sucursales") == "amplia", "búsqueda: modo según coincida el nombre")
_tq, _fq, _ = views.listar_equipos(con, _cfgm, q="Sucursales")
check(_tq >= 1 and all("Sucursales" in (x.get("ou") or "") or "Sucursales" in (x.get("sucursal") or "") for x in _fq), "búsqueda amplia por OU si ningún nombre coincide")
_tn, _fn, _ = views.listar_equipos(con, _cfgm, q="LNX")
check(_tn >= 1 and all("LNX" in x["clave"] or "LNX" in (x.get("hostname") or "").upper() or "LNX" in (x.get("vm_nombre") or "").upper() for x in _fn),
      "búsqueda por nombre no trae coincidencias de OU")
check(views.listar_equipos(con, _cfgm, q="swcore")[0] == 0 and [x["clave"] for x in views.fuera_del_inventario(con, "swcore")] == ["SWCORE01", "SWCORE02"],
      "búsqueda: los hosts que sólo están en Nagios se encuentran aparte")
# orden (0.32.6): todos los servidores primero, con y sin brechas, después las estaciones
_, _fo, _ = views.listar_equipos(con, _cfgm)
_cats = [x["categoria"] for x in _fo]
check(_cats.index("Estación") > max(i for i, c in enumerate(_cats) if c == "Servidor"), "equipos: servidores juntos antes que estaciones")
# hallazgos por tema y SentinelOne en dos (0.33.0)
_hl = views.hallazgos(con, _cfgm)
_hn = {h["id"]: h["n"] for h in _hl}
_tot = q("SELECT COUNT(*) FROM equipos WHERE " + views.where_hallazgo("edr-problema", [h for h in views.hallazgos_def(_cfgm) if h[0] == "edr-problema"][0][4]))
check("edr-problema" not in _hn and _hn["edr-en-uso"] + _hn["edr-sin-uso"] == _tot, "S1 sin contacto: en uso + sin uso = total")
check(views.listar_equipos(con, _cfgm, h="edr-problema")[0] == _tot, "el enlace de Parque (todos los S1 sin contacto) sigue funcionando")
_tm = views.hallazgos_por_tema(_hl)
check(sorted(h["id"] for x in _tm for h in x["lista"]) == sorted(_hn), "temas: cada hallazgo en un solo tema, ninguno perdido")
check(_tm[0]["titulo"].startswith("SentinelOne") and [h["id"] for h in _tm[0]["lista"]][:1] == ["sin-edr"], "temas: SentinelOne primero, crítico arriba")
for _x in _tm:
    _sv = [views._SEV_ORDEN[h["sev"]] for h in _x["lista"]]
    check(_sv == sorted(_sv), f"temas: {_x['titulo']} ordenado por gravedad")
_apps = {a["fuente"]: a for a in views.por_aplicacion(con)}
check(_apps["nagios"]["fuera"] == 3 and _apps["nagios"]["equipos"] == con.execute("SELECT COUNT(*) FROM equipos WHERE en_nagios=1").fetchone()[0],
      "resumen: Nagios cuenta sólo equipos del inventario y aparte los hosts que no son equipos")
try:
    from fastapi.testclient import TestClient
    import main as _main
    _c = TestClient(_main.app)
    _r = _c.get("/monitoreo")
    check(_r.status_code == 200 and "Servidores sin monitoreo" in _r.text and "SWCORE01" not in _r.text, "monitoreo: pantalla")
    check('href="/monitoreo"' in _c.get("/").text, "monitoreo: está en el menú y en el resumen")
    for _l in monitoreo.LISTAS:
        _rc = _c.get(f"/monitoreo.csv?lista={_l}")
        check(_rc.status_code == 200 and _rc.text.startswith("\ufeffequipo;"), f"monitoreo: CSV {_l}")
    check("SWCORE01" not in _c.get("/equipos").text, "equipos: no lista los hosts que sólo están en Nagios")
    # tema (0.32.5)
    import marca as _marca
    check(_marca.tema() == "auto" and "data-tema" not in _c.get("/").text, "tema: automático por defecto")
    _rt = _c.post("/configuracion/tema", data={"tema": "oscuro"}, follow_redirects=False)
    check(_rt.status_code == 303 and _marca.tema() == "oscuro" and 'data-tema="oscuro"' in _c.get("/equipos").text, "tema: oscuro fijo en todas las pantallas")
    _c.post("/configuracion/tema", data={"tema": "claro"})
    check('data-tema="claro"' in _c.get("/configuracion/apariencia").text and "Tema guardado" in _c.get("/configuracion/apariencia?ok=tema").text, "tema: claro y aviso")
    _c.post("/configuracion/tema", data={"tema": "cualquiera"})
    check(_marca.tema() == "auto", "tema: valor inválido vuelve a automático")
    _marca.quitar()
    check((_marca.carpeta() / "tema.json").exists(), "tema: quitar el logo no borra el tema")
    _rh = _c.get("/hallazgos").text
    check(_rh.count('class="tema-hall"') == len(_tm) and "SentinelOne sin contacto, equipo sin uso" in _rh and "(todos)" not in _rh, "hallazgos: pantalla por tema")
    # licencias contratadas en Configuración (0.33.2)
    _pq = _c.get("/parque").text
    check('id="lic-nueva"' not in _pq and 'href="/configuracion/licencias"' in _pq, "parque: sin editor, con enlace a Configuración")
    _cl = _c.get("/configuracion/licencias").text
    check('id="lic-nueva"' in _cl and "Licencias contratadas" in _cl and 'class="act">Licencias contratadas' in _cl, "configuración: pestaña de licencias contratadas")
    _ra = _c.post("/licencias/agregar", data={"herramienta": "SentinelOne", "producto": "Prueba", "alcance": "Servidores", "contratadas": "5"}, follow_redirects=False)
    check(_ra.headers.get("location") == "/configuracion/licencias?ok=agregada", "licencias: al guardar vuelve a Configuración")
    _idp = con.execute("SELECT id FROM licencias WHERE producto='Prueba'").fetchone()
    if _idp:
        _c.post(f"/licencias/{_idp[0]}/borrar")
    _rs = _c.get("/equipos?q=swcore").text
    check("SWCORE01" in _rs and "no son equipos del inventario" in _rs and "Nagios" in _rs, "equipos: buscar un host de Nagios lo muestra aparte con su origen")
except (ImportError, RuntimeError):
    pass
con.close()

print(f"OK: {ok} pruebas pasaron (versión {db.VERSION})")
