import re
"""Inventario Cooporativo - consultas que alimentan las pantallas."""
import json
from datetime import datetime, timedelta

import contratos
import acciones
import backup as backup_mod
import db

PRENDIDA = "COALESCE(vm_estado,'') NOT IN ('Apagada','Suspendida')"

CONTROLES = [("EDR", "edr", "SentinelOne"), ("Parches", "parches", "Patch Manager"),
             ("Alerta", "alerta", "Nagios"), ("Backup", "backup", "Veeam")]

OK = {"OK", "Activo", "Encendida"}
NEUTRO = {"No evaluado", "No aplica", "Excluido", "Sin asignar", "Por agente (sin datos)", "No compatible", "Sin actualizaciones"}
NO_CONTEMPLADO = {"No contemplado"}
FALTA = {"Falta", "No está"}


def clase_estado(e):
    if e in OK:
        return "ok"
    if e in FALTA or e is None:
        return "falta"
    if e in NEUTRO:
        return "na"
    if e in NO_CONTEMPLADO:
        return "nc"
    return "prob"


def where_hallazgo(hid, where):
    """Los equipos dados de baja sólo aparecen en su propio hallazgo."""
    return where if hid == "baja-sigue" else f"({where}) AND COALESCE(baja,0)=0"


# "En uso": el equipo muestra actividad en otra fuente (Patch Manager o AD) o es una VM encendida, o está aislado a propósito
EN_USO = ("COALESCE(edr,'')='Aislado' OR COALESCE(vm_estado,'')='Encendida' OR EXISTS (SELECT 1 FROM registros r WHERE r.clave=equipos.clave "
          "AND r.fuente IN ('patch','ad') AND r.ultimo_contacto >= '{desde}')")

# Hallazgos que existen para enlaces (por ejemplo desde Parque y licencias) pero no se listan en la pantalla Hallazgos
OCULTOS = {"edr-problema"}

# Pantalla Hallazgos agrupada por tema (0.33.0). Lo que no figure acá cae en el último tema.
TEMAS = [
    ("SentinelOne (EDR)", ["sin-edr", "edr-en-uso", "edr-sin-uso", "lic-recuperable-s1", "s1-no-compatible"]),
    ("Parches (Patch Manager)", ["sin-parches", "parches-problema", "lic-recuperable-patch", "patch-no-compatible"]),
    ("Monitoreo (Nagios)", ["srv-sin-alerta", "monitor-caido"]),
    ("Backup (Veeam)", ["vm-sin-backup", "backup-problema", "vm-apagada-sin-backup"]),
    ("Sistemas operativos y soporte", ["so-sin-soporte", "so-por-vencer", "so-sin-definir", "linux-no-contemplado"]),
    ("Inventario y Active Directory", ["fuera-inventario", "reinstalados", "duplicados", "ad-deshabilitado-activo", "ad-inactivo", "vm-apagada", "sin-clasificar"]),
    ("Equipos en stock (OU sin asignar)", ["sin-asignar-en-uso", "sin-asignar-agente", "sin-asignar"]),
    ("Seguimiento", ["con-accion", "baja-sigue", "excluidos"]),
]
_SEV_ORDEN = {"critico": 0, "serio": 1, "advertencia": 2, "info": 3}


def hallazgos_por_tema(hall):
    por_id = {h["id"]: h for h in hall}
    usados, out = set(), []
    for titulo, ids in TEMAS:
        items = [por_id[i] for i in ids if i in por_id]
        usados.update(ids)
        if titulo == TEMAS[-1][0]:
            items += [h for h in hall if h["id"] not in usados]
        if items:
            items.sort(key=lambda h: (_SEV_ORDEN.get(h["sev"], 9), ids.index(h["id"]) if h["id"] in ids else 99))
            out.append({"titulo": titulo, "lista": items, "con_equipos": sum(1 for h in items if h["n"]),
                        "peor": min((h["sev"] for h in items if h["n"]), key=lambda s: _SEV_ORDEN.get(s, 9), default=None)})
    return out


def hallazgos_def(cfg):
    d, dad = cfg["dias_sin_contacto"], cfg["dias_ad_inactivo"]
    du = cfg.get("dias_uso_reciente", 7)
    desde_uso = (datetime.now() - timedelta(days=du)).strftime("%Y-%m-%d %H:%M")
    desde_d = (datetime.now() - timedelta(days=d)).strftime("%Y-%m-%d %H:%M")
    usuarios = "categoria IN ('Servidor','Estación')"
    pr = " AND " + PRENDIDA + " AND COALESCE(obsoleto,0)=0"
    return [
        ("srv-sin-alerta", "Servidores sin monitoreo", "No figuran en Nagios: si se caen, nadie se entera.", "critico",
         "categoria='Servidor' AND alerta='Falta'" + pr),
        ("vm-sin-backup", "VMs sin backup", "Servidores virtuales encendidos que no tienen job en Veeam, o Veeam los informa sin backup. A las estaciones (PCs) no se les exige backup.", "critico",
         "backup='Falta' AND " + backup_mod.sql_categorias(cfg) + ("" if "Backup" in cfg.get("controles_vm_apagada", []) else " AND " + PRENDIDA)),
        ("vm-apagada-sin-backup", "VMs apagadas sin backup", "VMs apagadas o suspendidas sin punto de restauración. No se cuentan como brecha; revisar si alguna debería conservar backup.", "info",
         "backup='Falta' AND " + backup_mod.sql_categorias(cfg) + " AND NOT (" + PRENDIDA + ") AND COALESCE(obsoleto,0)=0 AND COALESCE(baja,0)=0"),
        ("sin-edr", "Equipos sin SentinelOne", "Servidores y estaciones Windows del parque activo sin agente EDR o con el agente desinstalado.", "critico",
         f"edr IN ('Falta','Desinstalado') AND {usuarios} AND parque=1" + pr),
        ("backup-problema", "Backup fallido, con advertencia o fuera de RPO", "El último job falló, terminó con advertencias o el último punto de restauración es viejo.", "serio",
         "backup IN ('Fallido','Desactualizado','Advertencia')"),
        ("monitor-caido", "Hosts caídos en Nagios", "Nagios los informa DOWN o inalcanzables.", "serio",
         "alerta IN ('Caído','Inalcanzable')" + pr),
        ("edr-en-uso", "SentinelOne sin contacto, equipo en uso", f"El agente no reporta hace más de {d} días (o está aislado), pero el equipo sigue vivo: Patch Manager o AD lo vieron en los últimos {d} días, o es una VM encendida. Revisar el agente.", "serio",
         f"edr IN ('Sin contacto','Aislado')" + pr + f" AND ({EN_USO.format(desde=desde_d)})"),
        ("edr-sin-uso", "SentinelOne sin contacto, equipo sin uso", f"El agente no reporta hace más de {d} días y ninguna otra fuente muestra actividad reciente: probablemente el equipo ya no existe. Darlo de baja en SentinelOne y liberar la licencia.", "advertencia",
         f"edr IN ('Sin contacto','Aislado')" + pr + f" AND NOT ({EN_USO.format(desde=desde_d)})"),
        ("edr-problema", "SentinelOne sin contacto o aislado (todos)", f"El agente no reporta hace más de {d} días o está aislado de la red.", "serio",
         "edr IN ('Sin contacto','Aislado')" + pr),
        ("sin-parches", "Equipos sin agente de parches", "Servidores y estaciones Windows del parque activo que no están en Patch Manager.", "serio",
         f"parches='Falta' AND {usuarios} AND parque=1" + pr),
        ("parches-problema", "Agente de parches con error o sin contacto", f"Agente mal instalado o sin contacto hace más de {d} días.", "advertencia",
         "parches IN ('Agente con error','Sin contacto')" + pr),
        ("reinstalados", "Equipos reinstalados que siguen cargados", "Misma serie con otro nombre: el registro viejo no conecta y ocupa una licencia. Quitarlo de las aplicaciones indicadas.", "serio",
         "obsoleto=1"),
        ("duplicados", "Equipos duplicados", "El mismo equipo aparece más de una vez en una aplicación, o la misma serie tiene dos nombres.", "advertencia",
         "duplicado=1"),
        ("fuera-inventario", "Fuera de inventario", "Aparecen en alguna herramienta pero no en Active Directory ni en vCenter. No incluye los equipos fuera de dominio (por ejemplo FACTURACION), que por diseño solo están en SentinelOne o Patch Manager.", "advertencia",
         "fuera_inventario=1"),
        ("ad-deshabilitado-activo", "Deshabilitados en AD que siguen activos", "Cuenta deshabilitada, pero el equipo sigue en SentinelOne o Patch Manager.", "advertencia",
         "ad_estado='Deshabilitado' AND (en_s1=1 OR en_patch=1)"),
        ("vm-apagada", "VMs apagadas o suspendidas", "Apagadas en vCenter: no se les exige ningún control (tampoco backup; ver el hallazgo de VMs apagadas sin backup). Ordenadas por último encendido (las más viejas primero): revisar si se pueden dar de baja.", "info",
         "vm_estado IN ('Apagada','Suspendida')"),
        ("ad-inactivo", "Cuentas de equipo inactivas en AD", f"Habilitadas, sin inicio de sesión hace más de {dad} días.", "info",
         "ad_estado='Inactivo'"),
        ("linux-no-contemplado", "Linux sin EDR o parches (no contemplado)", "Sistemas Linux que hoy no están en el alcance de SentinelOne / Patch Manager. No es una brecha: es lo que habría que cubrir.", "info",
         "a_cubrir IS NOT NULL AND parque=1"),
        ("so-sin-soporte", "Sistema operativo sin soporte", "Brecha por obsolescencia: equipos del parque con un sistema que Microsoft ya no actualiza (según la pantalla Soporte de sistemas). Patch Manager no aplica ni pide licencia; si tienen el agente, esa licencia es recuperable.", "critico",
         "parque=1 AND soporte='Sin soporte'"),
        ("so-por-vencer", "Soporte del sistema por vencer", "Equipos del parque cuyo sistema pierde el soporte de Microsoft en los próximos meses (dias_soporte_por_vencer).", "advertencia",
         "parque=1 AND soporte='Por vencer'"),
        ("so-sin-definir", "Sistemas sin fin de soporte definido", "Equipos con un sistema operativo que todavía no se clasificó en la pantalla Soporte de sistemas.", "info",
         "soporte='Sin definir'"),
        ("lic-recuperable-patch", "Licencia de Patch Manager recuperable (sistema sin soporte o no compatible)", "Tienen el agente de Patch Manager pero su sistema ya no recibe actualizaciones de Microsoft o está marcado como no soportado por Patch Manager: esa licencia se puede liberar.", "advertencia",
         "en_patch=1 AND COALESCE(sin_parcheo,0)=1"),
        ("lic-recuperable-s1", "Licencia de SentinelOne recuperable (sistema no compatible)", "Tienen el agente de SentinelOne pero su sistema está marcado como no soportado por SentinelOne: esa licencia se puede liberar.", "advertencia",
         "en_s1=1 AND COALESCE(edr,'') != 'Desinstalado' AND COALESCE(s1_no_compat,0)=1"),
        ("patch-no-compatible", "Patch Manager no compatible con el sistema", "Equipos sin Patch Manager porque su sistema está marcado como no soportado por Patch Manager: no piden licencia de parches; la brecha es el sistema.", "info",
         "parches='No compatible'"),
        ("s1-no-compatible", "SentinelOne no compatible con el sistema", "Equipos sin SentinelOne porque su sistema no está soportado por SentinelOne: no piden licencia de EDR; la brecha es la obsolescencia del sistema.", "info",
         "edr='No compatible'"),
        ("con-accion", "Con acción pendiente", "Equipos con una acción registrada que todavía no se hizo (mover de OU, quitar agente, dar de baja...). Ver la pantalla Acciones.", "info",
         "EXISTS (SELECT 1 FROM acciones a WHERE a.clave=equipos.clave AND a.estado='Pendiente')"),
        ("sin-asignar-en-uso", "En OU sin asignar pero en uso", f"Están en la OU de equipos sin asignar, pero SentinelOne o Patch Manager los vio en los últimos {du} días. Revisar el último usuario: probablemente se entregaron y falta moverlos de OU.", "advertencia",
         f"COALESCE(sin_uso,0)=1 AND EXISTS (SELECT 1 FROM registros r WHERE r.clave=equipos.clave AND r.fuente IN ('s1','patch') AND r.ultimo_contacto >= '{desde_uso}')"),
        ("sin-asignar-agente", "En OU sin asignar con agente instalado", "Están en una OU de equipos sin asignar (en stock): no necesitan licencia, pero tienen SentinelOne o Patch Manager. Licencia recuperable.", "advertencia",
         "COALESCE(sin_uso,0)=1 AND (en_s1=1 OR en_patch=1)"),
        ("sin-asignar", "Equipos en OU sin asignar", "Equipos en stock según su OU de AD: fuera del parque, sin licencias ni controles exigidos.", "info",
         "COALESCE(sin_uso,0)=1"),
        ("baja-sigue", "Dados de baja que siguen en las bajadas", "Infraestructura los declaró dados de baja, pero todavía figuran en alguna aplicación: quitarlos de ahí.", "info",
         "baja=1"),
        ("excluidos", "Controles excluidos por infraestructura", "Equipos con un control declarado como 'no requiere' (no cuentan como brecha). Revisar de vez en cuando.", "info",
         "excluidos IS NOT NULL AND COALESCE(baja,0)=0"),
        ("sin-clasificar", "Equipos sin clasificar", "No se pudo saber si son servidores o estaciones (sin sistema operativo en ninguna fuente).", "info",
         "categoria='Sin clasificar'"),
    ]


def hallazgos(con, cfg):
    out = []
    for hid, titulo, desc, sev, where in hallazgos_def(cfg):
        if hid in OCULTOS:
            continue
        where = where_hallazgo(hid, where)
        n = con.execute(f"SELECT COUNT(*) FROM equipos WHERE {where}").fetchone()[0]
        out.append({"id": hid, "titulo": titulo, "desc": desc, "sev": sev, "n": n})
    return out


# Cómo se forma el total de equipos únicos: cada equipo cae en un solo grupo (el primero que cumple)
GRUPOS_TOTAL = [
    ("parque", "En el parque activo", "Equipos en uso: los que piden licencia (recuadro de arriba) más los appliances y equipos sin sistema."),
    ("red", "Solo en Nagios (red)", "Switches, firewalls y otros dispositivos que solo están en la bajada de Nagios. No son equipos con sistema."),
    ("reinst", "Registros viejos de reinstalados", "Misma serie con otro nombre: el registro viejo sigue cargado en alguna aplicación."),
    ("baja", "Declarados dados de baja", "Marcados como dados de baja en Estados declarados, pero siguen en alguna bajada."),
    ("sinuso", "En OU sin asignar (en stock)", "Equipos guardados según su OU de AD."),
    ("inactivo", "Inactivos (sin actividad en el período)", "Sin conexión a AD, SentinelOne ni Patch Manager en el período del parque, y no son VMs encendidas."),
]
GRUPO_SQL = """CASE WHEN COALESCE(baja,0)=1 THEN 'baja'
                    WHEN COALESCE(obsoleto,0)=1 THEN 'reinst'
                    WHEN COALESCE(sin_uso,0)=1 THEN 'sinuso'
                    WHEN cant_fuentes=1 AND en_nagios=1 THEN 'red'
                    WHEN parque=1 THEN 'parque'
                    ELSE 'inactivo' END"""


def desglose_total(con, cfg):
    """Desglose del total de equipos únicos: por situación y por cantidad de aplicaciones en que aparece."""
    total = con.execute("SELECT COUNT(*) FROM equipos").fetchone()[0]
    n = dict(con.execute(f"SELECT {GRUPO_SQL}, COUNT(*) FROM equipos GROUP BY 1").fetchall())
    grupos = [{"id": g, "titulo": t, "desc": d, "n": n.get(g, 0)} for g, t, d in GRUPOS_TOTAL if g != "red" or n.get(g, 0)]
    por_cant = [{"apps": a, "n": c} for a, c in con.execute(
        "SELECT cant_fuentes, COUNT(*) FROM equipos GROUP BY cant_fuentes ORDER BY cant_fuentes")]
    suma_apps = sum(x["apps"] * x["n"] for x in por_cant)
    apps = por_aplicacion(con)
    solo_nagios = next((a["fuera"] for a in apps if a["fuente"] == "nagios"), 0)
    return {"total": total, "grupos": grupos, "por_cant": por_cant, "suma_apps": suma_apps, "solo_nagios": solo_nagios,
            "repetidos": suma_apps - total, "apps": apps,
            "filas": sum(a["registros"] for a in apps), "dias": cfg.get("dias_parque_activo", 90)}


def kpis(con):
    q = lambda sql: con.execute(sql).fetchone()[0]  # noqa
    return {
        "total": q("SELECT COUNT(*) FROM equipos"),
        "servidores": q("SELECT COUNT(*) FROM equipos WHERE categoria='Servidor'"),
        "estaciones": q("SELECT COUNT(*) FROM equipos WHERE categoria='Estación'"),
        "sin_clasificar": q("SELECT COUNT(*) FROM equipos WHERE categoria='Sin clasificar'"),
        "virtuales": q("SELECT COUNT(*) FROM equipos WHERE en_vcenter=1"),
        "apagadas": q("SELECT COUNT(*) FROM equipos WHERE vm_estado IN ('Apagada','Suspendida')"),
        "duplicados": q("SELECT COUNT(*) FROM equipos WHERE duplicado=1"),
        "reinstalados": q("SELECT COUNT(*) FROM equipos WHERE obsoleto=1"),
        "fuera": q("SELECT COUNT(*) FROM equipos WHERE fuera_inventario=1"),
        "completos": q("SELECT COUNT(*) FROM equipos WHERE faltantes IS NULL AND problemas IS NULL AND categoria!='Sin clasificar'"),
    }


def cobertura(con, cfg):
    """Por categoría y control: cubiertos / con problema / sin cobertura."""
    out = []
    for cat in ("Servidor", "Estación"):
        filas = []
        for nombre, col, app in CONTROLES:
            if nombre not in cfg["controles_esperados"].get(cat, []):
                continue
            ok = prob = falta = 0
            filtro = (" AND COALESCE(obsoleto,0)=0 AND COALESCE(baja,0)=0" if nombre in cfg.get("controles_vm_apagada", [])
                      else " AND COALESCE(obsoleto,0)=0 AND COALESCE(baja,0)=0 AND " + PRENDIDA)
            for (e, n) in con.execute(f"SELECT {col}, COUNT(*) FROM equipos WHERE categoria=?{filtro} GROUP BY {col}", (cat,)):
                c = clase_estado(e)
                if c == "ok":
                    ok += n
                elif c == "falta":
                    falta += n
                elif c == "prob":
                    prob += n
            tot = ok + prob + falta
            if tot:
                filas.append({"control": nombre, "app": app, "ok": ok, "prob": prob, "falta": falta, "tot": tot,
                              "pok": round(100 * ok / tot), "pprob": 100 * prob / tot, "pfalta": 100 * falta / tot,
                              "pok_exacto": 100 * ok / tot})
        if filas:
            out.append({"categoria": cat, "filas": filas})
    # Linux: avance de lo no contemplado (no baja la cobertura de arriba)
    filas = []
    for nombre, col, app in CONTROLES[:2]:
        tot = con.execute("SELECT COUNT(*) FROM equipos WHERE parque=1 AND so_familia LIKE 'Linux%'").fetchone()[0]
        ok = con.execute(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND so_familia LIKE 'Linux%' AND {col}='OK'").fetchone()[0]
        prob = con.execute(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND so_familia LIKE 'Linux%' AND {col} NOT IN ('OK','No contemplado')").fetchone()[0]
        nc = tot - ok - prob
        if tot:
            filas.append({"control": nombre, "app": app, "ok": ok, "prob": prob, "falta": 0, "nc": nc, "tot": tot,
                          "pok": round(100 * ok / tot), "pok_exacto": 100 * ok / tot, "pprob": 100 * prob / tot,
                          "pfalta": 0, "pnc": 100 * nc / tot})
    if filas:
        out.append({"categoria": "Linux", "filas": filas})
    return out


def por_aplicacion(con):
    tot = con.execute("SELECT COUNT(*) FROM equipos").fetchone()[0] or 1
    out = []
    for k, (nombre, rol) in db.FUENTES.items():
        # equipos del inventario que están en esta bajada (los hosts que sólo están en Nagios no son equipos)
        n = con.execute("SELECT COUNT(DISTINCT r.clave) FROM registros r JOIN equipos e ON e.clave=r.clave WHERE r.fuente=?", (k,)).fetchone()[0]
        fuera = con.execute("SELECT COUNT(DISTINCT clave) FROM registros WHERE fuente=? AND clave NOT IN (SELECT clave FROM equipos)", (k,)).fetchone()[0]
        r = con.execute("SELECT COUNT(*) FROM registros WHERE fuente=?", (k,)).fetchone()[0]
        out.append({"fuente": k, "nombre": nombre, "rol": rol, "equipos": n, "fuera": fuera, "registros": r, "pct": 100 * n / tot})
    mx = max((o["equipos"] for o in out), default=1) or 1
    for o in out:
        o["ancho"] = 100 * o["equipos"] / mx
    return out


def bajadas(con):
    imp = {r["fuente"]: dict(r) for r in con.execute("SELECT * FROM importaciones")}
    out = []
    for k, (nombre, rol) in db.FUENTES.items():
        r = imp.get(k)
        if r:
            fa = datetime.fromtimestamp(r["mtime"])
            dias = (datetime.now() - fa).days
            out.append({"nombre": nombre, "rol": rol, "archivo": r["archivo"], "filas": r["filas"],
                        "fecha_archivo": fa.strftime("%d/%m/%Y %H:%M"), "importado": fmt(r["importado_en"]),
                        "dias": dias, "vieja": dias > 7})
        else:
            out.append({"nombre": nombre, "rol": rol, "archivo": None})
    return out


def dias_desde(iso_txt):
    try:
        return (datetime.now() - datetime.strptime(iso_txt, "%Y-%m-%d %H:%M")).days
    except (TypeError, ValueError):
        return None


def fmt(iso_txt):
    if not iso_txt:
        return ""
    try:
        return datetime.strptime(iso_txt, "%Y-%m-%d %H:%M").strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return iso_txt


LINUX = "COALESCE(so_familia,'') LIKE 'Linux%'"
WINDOWS = "COALESCE(so_familia,'') LIKE 'Windows%'"
# Equipos que no necesitan licencia por el soporte del sistema (pantalla Soporte de sistemas)
NECESITA = {"SentinelOne": "COALESCE(s1_no_compat,0)=0", "Patch Manager": "COALESCE(sin_parcheo,0)=0"}
AGENTE_LIC = {"SentinelOne": "en_s1=1 AND COALESCE(edr,'') != 'Desinstalado'", "Patch Manager": "en_patch=1"}


def recuperable(herr):
    """Agente instalado que no hace falta: equipo fuera del parque, o sistema que no lo necesita (sin soporte / no compatible)."""
    return f"({AGENTE_LIC[herr]} AND (COALESCE(parque,0)=0 OR NOT ({NECESITA[herr]})))"
LICENCIAS = [
    # id, herramienta, qué cuenta, universo a cubrir, cubierto hoy, contemplado en la licencia actual
    ("s1", "SentinelOne", "Windows (estaciones y servidores)",
     "parque=1 AND " + WINDOWS + " AND COALESCE(s1_no_compat,0)=0", "en_s1=1 AND edr != 'Desinstalado'", True),
    ("patch", "Patch Manager", "Windows (estaciones y servidores)",
     "parque=1 AND " + WINDOWS + " AND COALESCE(sin_parcheo,0)=0", "en_patch=1", True),
    ("s1-linux", "SentinelOne", "Linux (hoy no contemplado)",
     "parque=1 AND " + LINUX, "en_s1=1 AND edr != 'Desinstalado'", False),
    ("patch-linux", "Patch Manager", "Linux (hoy no contemplado)",
     "parque=1 AND " + LINUX, "en_patch=1", False),
]


def conciliacion(con, cfg):
    """De las filas de cada bajada a las licencias en uso: cada paso con su cantidad."""
    dias = cfg.get("dias_parque_activo", 90)
    out = []
    for fuente, nombre, agente in (("s1", "SentinelOne", "en_s1=1 AND COALESCE(edr,'') != 'Desinstalado'"),
                                   ("patch", "Patch Manager", "en_patch=1")):
        filas = con.execute("SELECT COUNT(*) FROM registros WHERE fuente=?", (fuente,)).fetchone()[0]
        unicos = con.execute("SELECT COUNT(DISTINCT clave) FROM registros WHERE fuente=?", (fuente,)).fetchone()[0]
        desinst = "edr='Desinstalado'" if fuente == "s1" else "0"
        nosop = NECESITA[nombre]
        grupos = dict(con.execute(f"""
            SELECT CASE WHEN COALESCE(obsoleto,0)=1 THEN 'reinst'
                        WHEN COALESCE(baja,0)=1 THEN 'baja'
                        WHEN {desinst} THEN 'desinst'
                        WHEN COALESCE(sin_uso,0)=1 THEN 'sinuso'
                        WHEN COALESCE(parque,0)=0 THEN 'inactivo'
                        WHEN NOT ({nosop}) THEN 'nosop'
                        WHEN {WINDOWS} THEN 'win'
                        WHEN {LINUX} THEN 'linux'
                        ELSE 'otro' END AS g, COUNT(*)
            FROM equipos WHERE en_{fuente}=1 GROUP BY g""").fetchall())
        g = lambda k: grupos.get(k, 0)  # noqa
        pasos = [
            ("menos", "Registro viejo de un equipo reinstalado", g("reinst"), "/equipos?h=reinstalados"),
            ("menos", f"Sin actividad en {dias} días (inactivos)", g("inactivo"), f"/equipos?lic={fuente}&que=fuera"),
            ("menos", "Agente desinstalado", g("desinst"), "/equipos?h=sin-edr") if fuente == "s1" else None,
            ("menos", "Declarados dados de baja", g("baja"), "/equipos?h=baja-sigue"),
            ("menos", "En OU sin asignar (en stock)", g("sinuso"), "/equipos?h=sin-asignar-agente"),
            ("menos", ("SentinelOne no soporta el sistema" if fuente == "s1" else "Sistema sin soporte de Microsoft o no soportado por Patch Manager")
             + " · licencia recuperable", g("nosop"), f"/equipos?h=lic-recuperable-{fuente}"),
            ("menos", "Appliance / sistema sin licencia", g("otro"), None),
        ]
        out.append({"fuente": fuente, "app": nombre, "filas": filas, "unicos": unicos, "repetidas": filas - unicos,
                    "pasos": [p_ for p_ in pasos if p_ and p_[2]],
                    "win": g("win"), "linux": g("linux"), "en_uso": g("win") + g("linux"),
                    "cuadra": unicos == sum(grupos.values())})
    return out


AGENTE = {"SentinelOne": "en_s1=1 AND COALESCE(edr,'') != 'Desinstalado'", "Patch Manager": "en_patch=1"}
CAT_TIPO = {"Estaciones": "categoria != 'Servidor'", "Servidores": "categoria = 'Servidor'", "Todos": "1=1"}


FUENTE_HERR = {"SentinelOne": "s1", "Patch Manager": "patch"}


def licencias_contratadas(con, cfg=None):
    """Por herramienta y tipo: agentes instalados (lo que consume licencia), si reportan o no,
    contratadas, si nos pasamos y lo que necesita el parque."""
    cfg = cfg or db.cargar_config()
    dias = cfg.get("dias_sin_contacto", 30)
    limite = (datetime.now() - timedelta(days=dias)).strftime("%Y-%m-%d %H:%M")
    q = lambda sql, *a: con.execute(sql, a).fetchone()[0]  # noqa
    lineas = contratos.listar(con)
    # Herramientas sin contrato cargado: igual se muestran sus agentes
    for h in contratos.HERRAMIENTAS:
        if not any(l_["herramienta"] == h for l_ in lineas):
            lineas.append({"id": None, "herramienta": h, "producto": None, "alcance": "Todos", "contratadas": None,
                           "en_uso_consola": None, "actualizado": None})
    filas, alertas, tot = [], [], {}
    for c in lineas:
        herr, tipo = c["herramienta"], c["alcance"]
        fu = FUENTE_HERR[herr]
        if True:
            cat = CAT_TIPO[tipo].replace("categoria", "e.categoria")
            base = (f"FROM registros r JOIN equipos e ON e.clave = r.clave "
                    f"WHERE r.fuente='{fu}' AND COALESCE(r.estado,'') != 'Desinstalado' AND {cat}")
            instalados = q(f"SELECT COUNT(*) {base}")                      # agentes (filas): consumen licencia
            reportan = q(f"SELECT COUNT(*) {base} AND r.ultimo_contacto >= ?", limite)
            sin_fecha = q(f"SELECT COUNT(*) {base} AND r.ultimo_contacto IS NULL")
            equipos_ag = q(f"SELECT COUNT(DISTINCT r.clave) {base}")
            necesarias = q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND {WINDOWS} AND {CAT_TIPO[tipo]} AND {NECESITA[herr]}")
            linux = q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND {LINUX} AND {CAT_TIPO[tipo]}")
            recuperables = q(f"SELECT COUNT(*) FROM equipos WHERE {recuperable(herr)} AND {CAT_TIPO[tipo]}")
            contratadas, consola = c.get("contratadas"), c.get("en_uso_consola")
            f = {"id": c["id"], "producto": c["producto"], "herr": herr, "tipo": tipo, "contratadas": contratadas, "consola": consola,
                 "instalados": instalados, "equipos_ag": equipos_ag, "repetidos": instalados - equipos_ag,
                 "reportan": reportan, "no_reportan": instalados - reportan - sin_fecha, "sin_fecha": sin_fecha,
                 "necesarias": necesarias, "linux": linux, "recuperables": recuperables, "dias": dias,
                 "actualizado": c.get("actualizado")}
            # Para "¿nos pasamos?" manda la consola si se cargó (es lo que cuenta el fabricante)
            en_uso = consola if consola is not None else instalados
            f["en_uso"] = en_uso
            f["difiere"] = consola is not None and abs(consola - instalados) > max(5, 0.05 * consola)
            if contratadas:
                f["diferencia"] = contratadas - en_uso
                f["ocupacion"] = round(100 * en_uso / contratadas)
                f["saldo_parque"] = contratadas - necesarias
                if en_uso > contratadas:
                    f["estado"], f["clase"] = f"Excedido por {en_uso - contratadas}", "falta"
                elif en_uso == contratadas:
                    f["estado"], f["clase"] = "Agotadas", "falta"
                elif f["saldo_parque"] < 0:
                    f["estado"], f["clase"] = f"No alcanzan para el parque: faltan {-f['saldo_parque']}", "falta"
                elif f["ocupacion"] >= 90:
                    f["estado"], f["clase"] = f"Quedan {f['diferencia']}", "prob"
                else:
                    f["estado"], f["clase"] = f"Sobran {f['diferencia']}", "ok"
                if f["clase"] != "ok":
                    alertas.append(f"{c['producto'] or herr + ' ' + tipo.lower()}: {f['estado'].lower()} "
                                   f"({en_uso} en uso, {contratadas} contratadas)")
            else:
                f["estado"], f["clase"] = "Contrato sin cargar", "na"
            filas.append(f)
    for h in contratos.HERRAMIENTAS:
        fu = FUENTE_HERR[h]
        base = f"FROM registros WHERE fuente='{fu}' AND COALESCE(estado,'') != 'Desinstalado'"
        ins = q(f"SELECT COUNT(*) {base}")
        rep = q(f"SELECT COUNT(*) {base} AND ultimo_contacto >= ?", limite)
        sf = q(f"SELECT COUNT(*) {base} AND ultimo_contacto IS NULL")
        tot[h] = {"instalados": ins, "reportan": rep, "no_reportan": ins - rep - sf, "sin_fecha": sf}
    return filas, alertas, tot


def filtro_lic(lid, que):
    """que: cubrir | hoy | faltan | fuera (licencias en uso fuera del parque)."""
    for i, _, _, univ, cub, _ in LICENCIAS:
        if i == lid:
            herr = "SentinelOne" if i.startswith("s1") else "Patch Manager"
            return {"cubrir": univ, "hoy": f"({univ}) AND {cub}", "faltan": f"({univ}) AND NOT ({cub})",
                    "fuera": f"({cub}) AND (parque=0 OR NOT ({NECESITA[herr]}))"}[que]
    return None


def parque(con, cfg):
    q = lambda sql, *a: con.execute(sql, a).fetchone()[0]  # noqa
    k = {
        "parque": q("SELECT COUNT(*) FROM equipos WHERE parque=1"),
        "en_dominio": q("SELECT COUNT(*) FROM equipos WHERE parque=1 AND en_dominio=1"),
        "fuera": q("SELECT COUNT(*) FROM equipos WHERE parque=1 AND en_dominio=0"),
        "inactivos": q("SELECT COUNT(*) FROM equipos WHERE parque=0 AND activo=0 AND COALESCE(obsoleto,0)=0 AND COALESCE(sin_uso,0)=0 AND NOT (cant_fuentes=1 AND en_nagios=1)"),
        "red": q("SELECT COUNT(*) FROM equipos WHERE cant_fuentes=1 AND en_nagios=1"),
        "reinstalados": q("SELECT COUNT(*) FROM equipos WHERE obsoleto=1"),
        "sin_uso": q("SELECT COUNT(*) FROM equipos WHERE COALESCE(sin_uso,0)=1"),
        "dias": cfg.get("dias_parque_activo", 90),
        "propios": ", ".join(cfg.get("dominios_propios", [])),
    }
    k["pct_dom"] = round(100 * k["en_dominio"] / k["parque"]) if k["parque"] else 0
    k["soporte"] = {s: q("SELECT COUNT(*) FROM equipos WHERE parque=1 AND soporte=?", s)
                    for s in ("Con soporte", "Por vencer", "Sin soporte", "Sin definir")}
    k["soporte"]["sin dato"] = q("SELECT COUNT(*) FROM equipos WHERE parque=1 AND soporte IS NULL")
    fuera_por = [dict(r) for r in con.execute(
        "SELECT COALESCE(dominio,'Sin dominio') AS dominio, COUNT(*) AS n FROM equipos WHERE parque=1 AND en_dominio=0 GROUP BY 1 ORDER BY 2 DESC")]
    por_so = [dict(r) for r in con.execute("""
        SELECT so_familia AS so, COUNT(*) AS total, SUM(en_dominio) AS dom, COUNT(*) - SUM(en_dominio) AS fuera,
               SUM(categoria='Servidor') AS srv, SUM(categoria='Estación') AS est, SUM(en_vcenter) AS vms
        FROM equipos WHERE parque=1 GROUP BY so_familia ORDER BY total DESC""")]
    nec = {
        "windows": q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND {WINDOWS}"),
        "linux": q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND {LINUX}"),
        "linux_deducidos": q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND so_familia = 'Linux (deducido por OU)'"),
        "otros": q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND NOT {WINDOWS} AND NOT {LINUX}"),
    }
    nec["total"] = nec["windows"] + nec["linux"]
    nec["linux_confirmados"] = nec["linux"] - nec["linux_deducidos"]
    for herr, nombre, cub in (("s1", "SentinelOne", "en_s1=1 AND edr != 'Desinstalado'"), ("patch", "Patch Manager", "en_patch=1")):
        necesita = NECESITA[nombre]
        nec[f"{herr}_no_necesitan"] = q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND ({WINDOWS} OR {LINUX}) AND NOT ({necesita})")
        nec[f"{herr}_necesarias"] = nec["total"] - nec[f"{herr}_no_necesitan"]
        nec[f"{herr}_hoy"] = q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND ({WINDOWS} OR {LINUX}) AND {necesita} AND {cub}")
        nec[f"{herr}_faltan"] = nec[f"{herr}_necesarias"] - nec[f"{herr}_hoy"]
        nec[f"{herr}_faltan_win"] = q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND {WINDOWS} AND {necesita} AND NOT ({cub})")
        nec[f"{herr}_faltan_linux"] = nec[f"{herr}_faltan"] - nec[f"{herr}_faltan_win"]
    k["nec"] = nec
    lic = []
    for lid, herr, cuenta, univ, cub, contemplado in LICENCIAS:
        a = q(f"SELECT COUNT(*) FROM equipos WHERE {univ}")
        h = q(f"SELECT COUNT(*) FROM equipos WHERE ({univ}) AND {cub}")
        fu = q(f"SELECT COUNT(*) FROM equipos WHERE ({cub}) AND (parque=0 OR NOT ({NECESITA[herr]}))") if contemplado else None
        lic.append({"id": lid, "herr": herr, "cuenta": cuenta, "cubrir": a, "hoy": h, "faltan": a - h,
                    "fuera": fu, "contemplado": contemplado})
    return k, fuera_por, por_so, lic


# Atajos del filtro Sistema de Equipos: valor -> (texto, condición)
GRUPOS_SO = {
    "grupo:windows": ("Todo Windows", "COALESCE(so_familia,'') LIKE 'Windows%'"),
    "grupo:windows-server": ("Windows Server", "COALESCE(so_familia,'') LIKE 'Windows Server%'"),
    "grupo:windows-estaciones": ("Windows de estaciones (7, 10, 11…)", "COALESCE(so_familia,'') LIKE 'Windows%' AND COALESCE(so_familia,'') NOT LIKE 'Windows Server%'"),
    "grupo:linux": ("Todo Linux", "COALESCE(so_familia,'') LIKE 'Linux%'"),
    "grupo:no-windows": ("Todo lo que no es Windows", "COALESCE(so_familia,'') NOT LIKE 'Windows%'"),
}


def sistemas(con):
    """Familias de sistema operativo presentes, con cantidad de equipos (para el filtro de Equipos)."""
    return [dict(r) for r in con.execute(
        "SELECT so_familia AS so, COUNT(*) AS n FROM equipos WHERE so_familia IS NOT NULL GROUP BY so_familia "
        "ORDER BY so_familia LIKE 'Windows Server%' DESC, so_familia LIKE 'Windows%' DESC, so_familia")]


def _lista(x):
    """Un filtro puede llegar como texto (links viejos) o como lista (selección múltiple)."""
    return [v for v in ([x] if isinstance(x, str) else (x or [])) if v]


def opciones_filtros(con, cfg, f):
    """Opciones de cada filtro de Equipos con su cantidad de equipos (de mayor a menor), para los paneles con casillas."""
    q = lambda sql, *a: con.execute(sql, a).fetchone()[0]  # noqa
    ordenar = lambda ops: sorted(ops, key=lambda o: (-o["n"], o["label"]))  # noqa
    cats = [{"v": c, "label": c, "n": n} for c, n in con.execute("SELECT categoria, COUNT(*) FROM equipos GROUP BY categoria") if c]
    hall_ = [{"v": x["id"], "label": x["titulo"], "n": x["n"]} for x in hallazgos(con, cfg)]
    falta = [{"v": k, "label": f"No está en {v[0]}", "n": q(f"SELECT COUNT(*) FROM equipos WHERE en_{k}=0")} for k, v in db.FUENTES.items()]
    parq = [{"v": "1", "label": "En el parque (activos)", "n": q("SELECT COUNT(*) FROM equipos WHERE parque=1")},
            {"v": "0", "label": "Fuera del parque", "n": q("SELECT COUNT(*) FROM equipos WHERE COALESCE(parque,0)=0")}]
    dom = [{"v": "en", "label": "En dominio", "n": q("SELECT COUNT(*) FROM equipos WHERE en_dominio=1")},
           {"v": "fuera", "label": "Fuera de dominio", "n": q("SELECT COUNT(*) FROM equipos WHERE COALESCE(en_dominio,0)=0")}]
    dom += [{"v": d, "label": d, "n": n} for d, n in con.execute(
        "SELECT COALESCE(dominio,'Sin dominio'), COUNT(*) FROM equipos GROUP BY 1")]
    sucs = [{"v": s, "label": s, "n": n} for s, n in con.execute("SELECT COALESCE(sucursal,'Sin IP'), COUNT(*) FROM equipos GROUP BY 1")]
    so_g = [{"v": k, "label": v[0], "n": q(f"SELECT COUNT(*) FROM equipos WHERE {v[1]}"), "atajo": True} for k, v in GRUPOS_SO.items()]
    so_s = [{"v": s["so"], "label": s["so"], "n": s["n"]} for s in sistemas(con)]
    salida = []
    for nombre, titulo, ops in (("cat", "Categoría", ordenar(cats)), ("h", "Hallazgo", ordenar(hall_)),
                                ("falta", "No está en", ordenar(falta)), ("parq", "Parque", parq),
                                ("dom", "Dominio", dom[:2] + ordenar(dom[2:])), ("sof", "Sistema", so_g + ordenar(so_s)),
                                ("suc", "Sucursal", ordenar([s for s in sucs if s["v"] not in ("Sin asignar", "Sin IP")])
                                 + [s for s in sucs if s["v"] in ("Sin asignar", "Sin IP")])):
        sel = _lista(f.get(nombre))
        etiquetas = {o["v"]: o["label"] for o in ops}
        salida.append({"nombre": nombre, "titulo": titulo, "opciones": ops, "sel": sel,
                       "resumen": (etiquetas.get(sel[0], sel[0]) if len(sel) == 1 else f"{len(sel)} elegidos") if sel else ""})
    return salida


# Búsqueda: primero por identidad del equipo (nombre, hostname, VM, IP, usuario). Sólo si nada coincide se amplía
# a sistema operativo, OU y sucursal (si no, "suc" traería todo lo que está en la OU Server_Sucursales).
BUSQ_NOMBRE = "clave LIKE ? OR nombre LIKE ? OR hostname LIKE ? OR vm_nombre LIKE ? OR ip LIKE ? OR ultimo_usuario LIKE ?"
BUSQ_AMPLIA = "so LIKE ? OR ou LIKE ? OR (sucursal LIKE ? AND sucursal NOT IN ('Sin asignar','Sin IP'))"


def modo_busqueda(con, q):
    if not q:
        return ""
    hay = con.execute(f"SELECT 1 FROM equipos WHERE {BUSQ_NOMBRE} LIMIT 1", [f"%{q}%"] * BUSQ_NOMBRE.count("?")).fetchone()
    return "nombre" if hay else "amplia"


def fuera_del_inventario(con, q, limite=50):
    """Hosts que coinciden con la búsqueda pero no son equipos (hoy: los que sólo están en Nagios)."""
    if not q:
        return []
    out = {}
    for r in con.execute("SELECT fuente, clave, nombre, ip, estado, grupo, detalle FROM registros "
                         "WHERE clave NOT IN (SELECT clave FROM equipos) AND (clave LIKE ? OR nombre LIKE ? OR ip LIKE ?) "
                         "ORDER BY clave", [f"%{q}%"] * 3):
        d = out.setdefault(r["clave"], {"clave": r["clave"], "nombres": set(), "fuentes": [], "estado": "", "sitio": "", "ip": ""})
        d["nombres"].add(r["nombre"] or r["clave"])
        d["fuentes"].append(db.FUENTES.get(r["fuente"], (r["fuente"],))[0])
        d["estado"] = d["estado"] or (r["estado"] or "")
        d["sitio"] = d["sitio"] or (r["grupo"] or "")
        d["ip"] = d["ip"] or (r["ip"] or "")
    filas = list(out.values())[:limite]
    for d in filas:
        d["nombres"] = ", ".join(sorted(d["nombres"]))
        d["fuentes"] = ", ".join(dict.fromkeys(d["fuentes"]))
    return filas


def listar_equipos(con, cfg, q="", cat="", h="", falta="", limite=2000, dom="", parq="", sof="", lic="", que="", sog="", suc=""):
    where, args = ["1=1"], []
    cats, hs, faltas, doms, parqs, sucs = _lista(cat), _lista(h), _lista(falta), _lista(dom), _lista(parq), _lista(suc)
    if sucs:
        where.append(f"COALESCE(sucursal,'Sin IP') IN ({','.join('?' * len(sucs))})")
        args += sucs
    if sog:
        where.append("so_grupo=?")
        args.append(sog)
    if q:
        if modo_busqueda(con, q) == "nombre":
            where.append("(" + BUSQ_NOMBRE + ")")
            args += [f"%{q}%"] * BUSQ_NOMBRE.count("?")
        else:
            where.append("(" + BUSQ_NOMBRE + " OR " + BUSQ_AMPLIA + ")")
            args += [f"%{q}%"] * (BUSQ_NOMBRE.count("?") + BUSQ_AMPLIA.count("?"))
    if cats:
        where.append(f"categoria IN ({','.join('?' * len(cats))})")
        args += cats
    titulo_h = None
    if hs:   # varios hallazgos = equipos que cumplen cualquiera de ellos
        conds, titulos, defs = [], [], {d[0]: d for d in hallazgos_def(cfg)}
        for x in hs:
            if x.startswith("total-"):
                g = next((y for y in GRUPOS_TOTAL if y[0] == x[6:]), None)
                if g:
                    conds.append(f"({GRUPO_SQL})=?")
                    args.append(g[0])
                    titulos.append(f"Equipos únicos: {g[1].lower()}")
            elif x in defs:
                conds.append(f"({where_hallazgo(x, defs[x][4])})")
                titulos.append(defs[x][1])
        if conds:
            where.append("(" + " OR ".join(conds) + ")")
            titulo_h = " · o · ".join(titulos)
    h = hs[0] if len(hs) == 1 and not hs[0].startswith("total-") else ""   # el orden especial sólo con un hallazgo
    faltas = [x for x in faltas if x in ("ad", "vcenter", "s1", "patch", "nagios", "veeam")]
    if faltas:
        where.append("(" + " OR ".join(f"en_{x}=0" for x in faltas) + ")")
    parqs = [x for x in parqs if x in ("1", "0")]
    if len(parqs) == 1:
        where.append("COALESCE(parque,0)=" + str(int(parqs[0])))
    if doms:
        conds = []
        for d in doms:
            if d == "en":
                conds.append("en_dominio=1")
            elif d == "fuera":
                conds.append("COALESCE(en_dominio,0)=0")
            else:
                conds.append("COALESCE(dominio,'Sin dominio')=?")
                args.append(d)
        where.append("(" + " OR ".join(conds) + ")")
    sel = [s for s in ([sof] if isinstance(sof, str) else (sof or [])) if s]
    if sel:   # sistemas elegidos y/o grupos (selección múltiple)
        conds = []
        for s in sel:
            if s in GRUPOS_SO:
                conds.append(f"({GRUPOS_SO[s][1]})")
            else:
                conds.append("so_familia=?")
                args.append(s)
        where.append("(" + " OR ".join(conds) + ")")
    if lic and que:
        w = filtro_lic(lic, que)
        if w:
            where.append(f"({w})")
            nombres = {"cubrir": "a cubrir", "hoy": "cubiertos hoy", "faltan": "sin licencia", "fuera": "licencias recuperables"}
            d = {i: f"{n} · {c}" for i, n, c, *_ in LICENCIAS}
            titulo_h = f"{d[lic]}: {nombres[que]}"
    # servidores primero (juntos, con y sin brechas), después estaciones; dentro de cada grupo, con brechas primero
    orden = "CASE categoria WHEN 'Servidor' THEN 0 WHEN 'Estación' THEN 1 ELSE 2 END, (faltantes IS NULL AND problemas IS NULL), clave"
    if h == "reinstalados":
        orden = "dias_sin_conexion DESC, clave"
    elif h == "vm-apagada":
        orden = "vm_encendido IS NULL, vm_encendido, clave"
    sql = " AND ".join(where)
    total = con.execute(f"SELECT COUNT(*) FROM equipos WHERE {sql}", args).fetchone()[0]
    # Orden por antigüedad de la conexión en los hallazgos de "sin contacto"
    fuente_orden = {"edr-problema": "s1", "edr-en-uso": "s1", "edr-sin-uso": "s1", "parches-problema": "patch", "ad-inactivo": "ad"}.get(h)
    if h in ("sin-asignar-en-uso", "sin-asignar-agente", "sin-asignar"):   # los que se conectaron más recientemente primero
        orden = ("(SELECT MAX(r.ultimo_contacto) FROM registros r WHERE r.clave=equipos.clave AND r.fuente IN ('s1','patch')) IS NULL, "
                 "(SELECT MAX(r.ultimo_contacto) FROM registros r WHERE r.clave=equipos.clave AND r.fuente IN ('s1','patch')) DESC, clave")
    if fuente_orden:
        orden = (f"(SELECT MAX(r.ultimo_contacto) FROM registros r WHERE r.clave=equipos.clave AND r.fuente='{fuente_orden}') IS NULL DESC, "
                 f"(SELECT MAX(r.ultimo_contacto) FROM registros r WHERE r.clave=equipos.clave AND r.fuente='{fuente_orden}'), clave")
    filas = [dict(r) for r in con.execute(
        f"SELECT * FROM equipos WHERE {sql} ORDER BY {orden} LIMIT {int(limite)}", args)]
    agregar_conexiones(con, cfg, filas, destacar=fuente_orden)
    pend = acciones.pendientes_por_equipo(con, [x["clave"] for x in filas])
    for x in filas:
        x["acciones"] = pend.get(x["clave"], [])
    return total, filas, titulo_h


CONEXION_FUENTES = [("s1", "SentinelOne", "dias_sin_contacto", 30), ("patch", "Patch Manager", "dias_sin_contacto", 30),
                    ("ad", "AD", "dias_ad_inactivo", 90)]


def agregar_conexiones(con, cfg, filas, destacar=None):
    """Agrega a cada equipo su última conexión por aplicación (SentinelOne, Patch Manager, AD) y hace cuántos días."""
    if not filas:
        return
    claves = [f["clave"] for f in filas]
    ult = {}
    for i in range(0, len(claves), 500):
        parte = claves[i:i + 500]
        for r in con.execute(f"SELECT clave, fuente, MAX(ultimo_contacto) u FROM registros WHERE fuente IN ('s1','patch','ad') "
                             f"AND clave IN ({','.join('?' * len(parte))}) GROUP BY clave, fuente", parte):
            ult[(r["clave"], r["fuente"])] = r["u"]
    hoy = datetime.now()
    for f in filas:
        lista = []
        for fu, app, clave_cfg, defecto in CONEXION_FUENTES:
            if (f["clave"], fu) not in ult:
                continue
            u = ult[(f["clave"], fu)]
            dias = None
            if u:
                try:
                    dias = max(0, (hoy - datetime.strptime(u, "%Y-%m-%d %H:%M")).days)
                except ValueError:
                    pass
            limite = cfg.get(clave_cfg, defecto)
            lista.append({"fuente": fu, "app": app, "fecha": fmt(u), "dias": dias,
                          "viejo": dias is None or dias > limite, "destacar": fu == destacar})
        if destacar:
            lista.sort(key=lambda x: not x["destacar"])
        f["conexiones"] = lista
        agentes = [x["dias"] for x in lista if x["fuente"] in ("s1", "patch") and x["dias"] is not None]
        f["en_uso_reciente"] = bool(f.get("sin_uso")) and bool(agentes) and min(agentes) <= cfg.get("dias_uso_reciente", 7)
        f["dias_s1"] = next((x["dias"] for x in lista if x["fuente"] == "s1"), None)
        f["dias_patch"] = next((x["dias"] for x in lista if x["fuente"] == "patch"), None)
        f["dias_ad"] = next((x["dias"] for x in lista if x["fuente"] == "ad"), None)


def detalle_equipo(con, clave):
    eq = con.execute("SELECT * FROM equipos WHERE clave=?", (clave,)).fetchone()
    if not eq:
        return None, []
    regs = []
    for r in con.execute("SELECT * FROM registros WHERE clave=? ORDER BY fuente, id", (clave,)):
        d = dict(r)
        d["app"] = db.FUENTES[d["fuente"]][0]
        d["detalle"] = json.loads(d["detalle"] or "{}")
        d["ultimo_contacto"] = fmt(d["ultimo_contacto"])
        regs.append(d)
    orden = list(db.FUENTES)
    regs.sort(key=lambda r: orden.index(r["fuente"]))
    return dict(eq), regs


def novedades():
    """Versiones y cambios, leídos de docs/ESTADO.md (el mismo registro que se versiona en GitHub)."""
    ruta = db.BASE / "docs" / "ESTADO.md"
    try:
        texto = ruta.read_text(encoding="utf-8")
    except OSError:
        return []
    salida = []
    for linea in texto.splitlines():
        m = re.match(r"^- (\d+\.\d+\.\d+): (.*)$", linea)
        if m:
            salida.append({"version": m.group(1), "texto": m.group(2)})
    return salida


def md(texto):
    """Negrita (**x**) y código (`x`) del registro de cambios, escapando el resto."""
    from markupsafe import Markup, escape
    s = str(escape(texto or ""))
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
    return Markup(s)


COLUMNAS_SUCURSAL = [("sin-edr", "Sin SentinelOne"), ("sin-parches", "Sin parches"), ("srv-sin-alerta", "Sin monitoreo"),
                     ("vm-sin-backup", "Sin backup"), ("so-sin-soporte", "SO sin soporte")]


def resumen_sucursales(con, cfg):
    """Una fila por sucursal (y Sin asignar / Sin IP) con equipos, parque y brechas; los conteos usan las
    mismas reglas que los hallazgos, así cada número coincide con su lista en Equipos."""
    defs = {d[0]: d for d in hallazgos_def(cfg)}
    cols = [f"SUM(CASE WHEN ({where_hallazgo(h, defs[h][4])}) THEN 1 ELSE 0 END)" for h, _ in COLUMNAS_SUCURSAL]
    sql = f"""SELECT COALESCE(sucursal,'Sin IP') suc, COUNT(*) equipos, SUM(parque=1) parque,
                     SUM(categoria='Servidor') srv, SUM(categoria='Estación') est,
                     SUM(parque=1 AND faltantes IS NULL AND problemas IS NULL) completos, {", ".join(cols)}
              FROM equipos GROUP BY 1"""
    filas = []
    for r in con.execute(sql):
        r = list(r)
        f = {"suc": r[0], "equipos": r[1], "parque": r[2] or 0, "srv": r[3] or 0, "est": r[4] or 0, "completos": r[5] or 0,
             "brechas": {h: (r[6 + i] or 0) for i, (h, _) in enumerate(COLUMNAS_SUCURSAL)}}
        f["pct"] = round(100 * f["completos"] / f["parque"]) if f["parque"] else None
        filas.append(f)
    esp = ("Sin asignar", "Sin IP")
    import unicodedata
    alfa = lambda s: unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()  # noqa: E731  (Chorroarín = chorroarin)
    filas.sort(key=lambda f: (f["suc"] in esp, f["suc"] == "Sin IP", alfa(f["suc"])))   # alfabético; Sin asignar y Sin IP al final
    total = {"equipos": sum(f["equipos"] for f in filas), "parque": sum(f["parque"] for f in filas),
             "srv": sum(f["srv"] for f in filas), "est": sum(f["est"] for f in filas),
             "brechas": {h: sum(f["brechas"][h] for f in filas) for h, _ in COLUMNAS_SUCURSAL}}
    return filas, total
