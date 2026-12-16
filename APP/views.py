"""Inventario Cooporativo - consultas que alimentan las pantallas."""
import json
from datetime import datetime

import contratos
import db

PRENDIDA = "COALESCE(vm_estado,'') NOT IN ('Apagada','Suspendida')"

CONTROLES = [("EDR", "edr", "SentinelOne"), ("Parches", "parches", "Patch Manager"),
             ("Alerta", "alerta", "Nagios"), ("Backup", "backup", "Veeam")]

OK = {"OK", "Activo", "Encendida"}
NEUTRO = {"No evaluado", "No aplica", "Excluido"}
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


def hallazgos_def(cfg):
    d, dad = cfg["dias_sin_contacto"], cfg["dias_ad_inactivo"]
    usuarios = "categoria IN ('Servidor','Estación')"
    pr = " AND " + PRENDIDA + " AND COALESCE(obsoleto,0)=0"
    return [
        ("srv-sin-alerta", "Servidores sin monitoreo", "No figuran en Nagios: si se caen, nadie se entera.", "critico",
         "categoria='Servidor' AND alerta='Falta'" + pr),
        ("vm-sin-backup", "VMs sin backup", "Están en vCenter pero no tienen job en Veeam, o Veeam las informa sin backup.", "critico",
         "backup='Falta'"),
        ("sin-edr", "Equipos sin SentinelOne", "Servidores y estaciones sin agente EDR o con el agente desinstalado.", "critico",
         f"edr IN ('Falta','Desinstalado') AND {usuarios}" + pr),
        ("backup-problema", "Backup fallido, con advertencia o fuera de RPO", "El último job falló, terminó con advertencias o el último punto de restauración es viejo.", "serio",
         "backup IN ('Fallido','Desactualizado','Advertencia')"),
        ("monitor-caido", "Hosts caídos en Nagios", "Nagios los informa DOWN o inalcanzables.", "serio",
         "alerta IN ('Caído','Inalcanzable')" + pr),
        ("edr-problema", "SentinelOne sin contacto o aislado", f"El agente no reporta hace más de {d} días o está aislado de la red.", "serio",
         "edr IN ('Sin contacto','Aislado')" + pr),
        ("sin-parches", "Equipos sin agente de parches", "Servidores y estaciones que no están en Patch Manager.", "serio",
         f"parches='Falta' AND {usuarios}" + pr),
        ("parches-problema", "Agente de parches con error o sin contacto", f"Agente mal instalado o sin contacto hace más de {d} días.", "advertencia",
         "parches IN ('Agente con error','Sin contacto')" + pr),
        ("reinstalados", "Equipos reinstalados que siguen cargados", "Misma serie con otro nombre: el registro viejo no conecta y ocupa una licencia. Quitarlo de las aplicaciones indicadas.", "serio",
         "obsoleto=1"),
        ("duplicados", "Equipos duplicados", "El mismo equipo aparece más de una vez en una aplicación, o la misma serie tiene dos nombres.", "advertencia",
         "duplicado=1"),
        ("fuera-inventario", "Fuera de inventario", "Aparecen en alguna herramienta pero no en Active Directory ni en vCenter.", "advertencia",
         "fuera_inventario=1"),
        ("ad-deshabilitado-activo", "Deshabilitados en AD que siguen activos", "Cuenta deshabilitada, pero el equipo sigue en SentinelOne o Patch Manager.", "advertencia",
         "ad_estado='Deshabilitado' AND (en_s1=1 OR en_patch=1)"),
        ("vm-apagada", "VMs apagadas o suspendidas", "Apagadas en vCenter: sólo se les exige backup. Ordenadas por último encendido (las más viejas primero): revisar si se pueden dar de baja.", "info",
         "vm_estado IN ('Apagada','Suspendida')"),
        ("ad-inactivo", "Cuentas de equipo inactivas en AD", f"Habilitadas, sin inicio de sesión hace más de {dad} días.", "info",
         "ad_estado='Inactivo'"),
        ("linux-no-contemplado", "Linux sin EDR o parches (no contemplado)", "Sistemas Linux que hoy no están en el alcance de SentinelOne / Patch Manager. No es una brecha: es lo que habría que cubrir.", "info",
         "a_cubrir IS NOT NULL AND parque=1"),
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
        where = where_hallazgo(hid, where)
        n = con.execute(f"SELECT COUNT(*) FROM equipos WHERE {where}").fetchone()[0]
        out.append({"id": hid, "titulo": titulo, "desc": desc, "sev": sev, "n": n})
    return out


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
            filtro = (" AND COALESCE(obsoleto,0)=0 AND COALESCE(baja,0)=0" if nombre in cfg.get("controles_vm_apagada", ["Backup"])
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
        n = con.execute("SELECT COUNT(DISTINCT clave) FROM registros WHERE fuente=?", (k,)).fetchone()[0]
        r = con.execute("SELECT COUNT(*) FROM registros WHERE fuente=?", (k,)).fetchone()[0]
        out.append({"fuente": k, "nombre": nombre, "rol": rol, "equipos": n, "registros": r, "pct": 100 * n / tot})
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
LICENCIAS = [
    # id, herramienta, qué cuenta, universo a cubrir, cubierto hoy, contemplado en la licencia actual
    ("s1", "SentinelOne", "Windows (estaciones y servidores)",
     "parque=1 AND " + WINDOWS, "en_s1=1 AND edr != 'Desinstalado'", True),
    ("patch", "Patch Manager", "Windows (estaciones y servidores)",
     "parque=1 AND " + WINDOWS, "en_patch=1", True),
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
        grupos = dict(con.execute(f"""
            SELECT CASE WHEN COALESCE(obsoleto,0)=1 THEN 'reinst'
                        WHEN COALESCE(baja,0)=1 THEN 'baja'
                        WHEN {desinst} THEN 'desinst'
                        WHEN COALESCE(parque,0)=0 THEN 'inactivo'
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
            ("menos", "Appliance / sistema sin licencia", g("otro"), None),
        ]
        out.append({"fuente": fuente, "app": nombre, "filas": filas, "unicos": unicos, "repetidas": filas - unicos,
                    "pasos": [p_ for p_ in pasos if p_ and p_[2]],
                    "win": g("win"), "linux": g("linux"), "en_uso": g("win") + g("linux"),
                    "cuadra": unicos == sum(grupos.values())})
    return out


AGENTE = {"SentinelOne": "en_s1=1 AND COALESCE(edr,'') != 'Desinstalado'", "Patch Manager": "en_patch=1"}
CAT_TIPO = {"Estaciones": "categoria != 'Servidor'", "Servidores": "categoria = 'Servidor'", "Total": "1=1"}


def licencias_contratadas(con):
    """Contratadas vs en uso vs lo que necesita el parque, por herramienta y tipo de licencia."""
    q = lambda sql: con.execute(sql).fetchone()[0]  # noqa
    cargadas = contratos.leer(con)
    filas, alertas = [], []
    for herr, tipos in contratos.TIPOS.items():
        ag = AGENTE[herr]
        for tipo in tipos:
            cat = CAT_TIPO[tipo]
            necesarias = q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND {WINDOWS} AND {cat}")
            linux = q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND {LINUX} AND {cat}")
            en_bajada = q(f"SELECT COUNT(*) FROM equipos WHERE {ag} AND {cat}")
            recuperables = q(f"SELECT COUNT(*) FROM equipos WHERE {ag} AND {cat} AND COALESCE(parque,0)=0")
            c = cargadas.get((herr, tipo), {})
            contratadas, consola = c.get("contratadas"), c.get("en_uso_consola")
            en_uso = consola if consola is not None else en_bajada
            f = {"herr": herr, "tipo": tipo, "contratadas": contratadas, "consola": consola, "en_bajada": en_bajada,
                 "en_uso": en_uso, "necesarias": necesarias, "linux": linux, "recuperables": recuperables,
                 "actualizado": c.get("actualizado")}
            if contratadas:
                f["disponibles"] = contratadas - en_uso
                f["ocupacion"] = round(100 * en_uso / contratadas)
                f["saldo"] = contratadas - necesarias
                if en_uso >= contratadas:
                    f["estado"], f["clase"] = "Agotadas", "falta"
                elif f["saldo"] < 0:
                    f["estado"], f["clase"] = f"No alcanzan: faltan {-f['saldo']}", "falta"
                elif f["ocupacion"] >= 90:
                    f["estado"], f["clase"] = f"Quedan {f['disponibles']}", "prob"
                else:
                    f["estado"], f["clase"] = "Alcanzan", "ok"
                if f["clase"] != "ok":
                    alertas.append(f"{herr} {tipo.lower()}: {f['estado'].lower()} "
                                   f"({en_uso} en uso de {contratadas} contratadas; el parque necesita {necesarias})")
            else:
                f["estado"], f["clase"] = "Sin cargar", "na"
            filas.append(f)
    return filas, alertas


def filtro_lic(lid, que):
    """que: cubrir | hoy | faltan | fuera (licencias en uso fuera del parque)."""
    for i, _, _, univ, cub, _ in LICENCIAS:
        if i == lid:
            return {"cubrir": univ, "hoy": f"({univ}) AND {cub}", "faltan": f"({univ}) AND NOT ({cub})",
                    "fuera": f"parque=0 AND {cub}"}[que]
    return None


def parque(con, cfg):
    q = lambda sql, *a: con.execute(sql, a).fetchone()[0]  # noqa
    k = {
        "parque": q("SELECT COUNT(*) FROM equipos WHERE parque=1"),
        "en_dominio": q("SELECT COUNT(*) FROM equipos WHERE parque=1 AND en_dominio=1"),
        "fuera": q("SELECT COUNT(*) FROM equipos WHERE parque=1 AND en_dominio=0"),
        "inactivos": q("SELECT COUNT(*) FROM equipos WHERE parque=0 AND activo=0 AND COALESCE(obsoleto,0)=0 AND NOT (cant_fuentes=1 AND en_nagios=1)"),
        "red": q("SELECT COUNT(*) FROM equipos WHERE cant_fuentes=1 AND en_nagios=1"),
        "reinstalados": q("SELECT COUNT(*) FROM equipos WHERE obsoleto=1"),
        "dias": cfg.get("dias_parque_activo", 90),
        "propios": ", ".join(cfg.get("dominios_propios", [])),
    }
    k["pct_dom"] = round(100 * k["en_dominio"] / k["parque"]) if k["parque"] else 0
    fuera_por = [dict(r) for r in con.execute(
        "SELECT COALESCE(dominio,'Sin dominio') AS dominio, COUNT(*) AS n FROM equipos WHERE parque=1 AND en_dominio=0 GROUP BY 1 ORDER BY 2 DESC")]
    por_so = [dict(r) for r in con.execute("""
        SELECT so_familia AS so, COUNT(*) AS total, SUM(en_dominio) AS dom, COUNT(*) - SUM(en_dominio) AS fuera,
               SUM(categoria='Servidor') AS srv, SUM(categoria='Estación') AS est, SUM(en_vcenter) AS vms
        FROM equipos WHERE parque=1 GROUP BY so_familia ORDER BY total DESC""")]
    nec = {
        "windows": q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND {WINDOWS}"),
        "linux": q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND {LINUX}"),
        "otros": q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND NOT {WINDOWS} AND NOT {LINUX}"),
    }
    nec["total"] = nec["windows"] + nec["linux"]
    for herr, cub in (("s1", "en_s1=1 AND edr != 'Desinstalado'"), ("patch", "en_patch=1")):
        nec[f"{herr}_hoy"] = q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND ({WINDOWS} OR {LINUX}) AND {cub}")
        nec[f"{herr}_faltan"] = nec["total"] - nec[f"{herr}_hoy"]
        nec[f"{herr}_faltan_win"] = q(f"SELECT COUNT(*) FROM equipos WHERE parque=1 AND {WINDOWS} AND NOT ({cub})")
        nec[f"{herr}_faltan_linux"] = nec[f"{herr}_faltan"] - nec[f"{herr}_faltan_win"]
    k["nec"] = nec
    lic = []
    for lid, herr, cuenta, univ, cub, contemplado in LICENCIAS:
        a = q(f"SELECT COUNT(*) FROM equipos WHERE {univ}")
        h = q(f"SELECT COUNT(*) FROM equipos WHERE ({univ}) AND {cub}")
        fu = q(f"SELECT COUNT(*) FROM equipos WHERE parque=0 AND {cub}") if contemplado else None
        lic.append({"id": lid, "herr": herr, "cuenta": cuenta, "cubrir": a, "hoy": h, "faltan": a - h,
                    "fuera": fu, "contemplado": contemplado})
    return k, fuera_por, por_so, lic


def listar_equipos(con, cfg, q="", cat="", h="", falta="", limite=2000, dom="", parq="", sof="", lic="", que=""):
    where, args = ["1=1"], []
    if q:
        where.append("(clave LIKE ? OR nombre LIKE ? OR ip LIKE ? OR so LIKE ?)")
        args += [f"%{q}%"] * 4
    if cat:
        where.append("categoria=?")
        args.append(cat)
    titulo_h = None
    if h:
        for hid, titulo, _, _, w in hallazgos_def(cfg):
            if hid == h:
                where.append(f"({where_hallazgo(hid, w)})")
                titulo_h = titulo
    if falta in ("ad", "vcenter", "s1", "patch", "nagios", "veeam"):
        where.append(f"en_{falta}=0")
    if parq in ("1", "0"):
        where.append(f"parque={int(parq)}")
    if dom == "en":
        where.append("en_dominio=1")
    elif dom == "fuera":
        where.append("en_dominio=0")
    elif dom:
        where.append("COALESCE(dominio,'Sin dominio')=?")
        args.append(dom)
    if sof:
        where.append("so_familia=?")
        args.append(sof)
    if lic and que:
        w = filtro_lic(lic, que)
        if w:
            where.append(f"({w})")
            nombres = {"cubrir": "a cubrir", "hoy": "cubiertos hoy", "faltan": "sin licencia", "fuera": "en uso fuera del parque"}
            d = {i: f"{n} · {c}" for i, n, c, *_ in LICENCIAS}
            titulo_h = f"{d[lic]}: {nombres[que]}"
    orden = "(faltantes IS NULL AND problemas IS NULL), CASE categoria WHEN 'Servidor' THEN 0 WHEN 'Estación' THEN 1 ELSE 2 END, clave"
    if h == "reinstalados":
        orden = "dias_sin_conexion DESC, clave"
    elif h == "vm-apagada":
        orden = "vm_encendido IS NULL, vm_encendido, clave"
    sql = " AND ".join(where)
    total = con.execute(f"SELECT COUNT(*) FROM equipos WHERE {sql}", args).fetchone()[0]
    filas = [dict(r) for r in con.execute(
        f"SELECT * FROM equipos WHERE {sql} ORDER BY {orden} LIMIT {int(limite)}", args)]
    return total, filas, titulo_h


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
