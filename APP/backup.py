"""Inventario Cooporativo - módulo de backup.

Tres fuentes de información, de menor a mayor detalle:
1. La foto actual del reporte "Protected VMs" de Veeam ONE (ya importada como fuente 'veeam').
2. Fotos propias: en cada importación se guarda el estado de backup de cada VM (tabla backup_fotos),
   así se arma historia aunque Veeam ONE no la entregue.
3. Los reportes de historia de Veeam ONE (sesiones): Workload Protection History (por VM),
   Job History (por job) y Agent Backup Job and Policy History (agente, proxies de backup).
Todo se guarda sólo en la base local.
"""
import json
import re
from datetime import date, datetime, timedelta

import db

NOMBRES = {
    "veeam_wph": "Veeam · Workload Protection History",
    "veeam_jobs": "Veeam · Job History",
    "veeam_agent": "Veeam · Agent Backup Job and Policy History",
}
TITULOS = [  # el título del reporte está en las primeras filas de la primera hoja
    ("agent backup job and policy history", "veeam_agent"),
    ("workload protection history", "veeam_wph"),
    ("job history (veeam backup for microsoft 365)", None),   # backup de correo: no se usa
    ("job history", "veeam_jobs"),
]

ESQUEMA = """
CREATE TABLE IF NOT EXISTS veeam_sesiones (
    id INTEGER PRIMARY KEY,
    fuente TEXT NOT NULL,         -- veeam_wph, veeam_jobs, veeam_agent
    objeto TEXT,                  -- VM o equipo (vacío en Job History)
    clave TEXT,                   -- clave de equipo derivada del objeto
    job TEXT,
    inicio TEXT,                  -- yyyy-mm-dd HH:MM
    fin TEXT,
    estado TEXT,                  -- OK, Advertencia, Fallido, En curso
    motivo TEXT,
    transferido_gb REAL,
    tamano_gb REAL,
    extra TEXT,
    UNIQUE (fuente, objeto, job, inicio)
);
CREATE INDEX IF NOT EXISTS ix_ses_clave ON veeam_sesiones(clave);

CREATE TABLE IF NOT EXISTS backup_fotos (
    fecha TEXT NOT NULL,          -- fecha de la bajada Protected VMs (yyyy-mm-dd)
    clave TEXT NOT NULL,
    estado TEXT,                  -- estado del control Backup ese día
    ultimo_punto TEXT,
    PRIMARY KEY (fecha, clave)
);

CREATE TABLE IF NOT EXISTS backup_avisos (
    fuente TEXT PRIMARY KEY,
    aviso TEXT,
    sesiones INTEGER,
    periodo TEXT,
    fecha TEXT
);
"""

COLS = {   # nombres posibles de cada dato en el detalle de los reportes
    "objeto": ("object name", "vm name", "computer name", "computer", "workload", "object", "machine name", "hostname"),
    "job": ("job name", "job", "job/policy name", "job / policy", "policy name", "backup job/policy", "job or policy"),
    "inicio": ("start time", "session start time", "start", "session start", "date"),
    "fin": ("finish time", "end time", "stop time", "session end time", "end"),
    "estado": ("backup status", "status", "result", "session status", "session result", "state"),
    "motivo": ("failure reason", "error", "reason", "details", "warning/error"),
    "transferido": ("data transferred, gb", "transferred (gb)", "transferred data (gb)", "transferred", "data transferred (gb)"),
    "tamano": ("actual total backup size, gb", "total backup size (gb)", "total backup size", "backup size (gb)", "restore point size (gb)"),
}
OBLIGATORIAS = ("inicio", "estado")


def preparar(con):
    con.executescript(ESQUEMA)


def norm_estado(v):
    s = str(v or "").strip().lower()
    if not s:
        return None
    if s.startswith(("success", "succeeded", "ok", "éxito", "exito", "correct")):
        return "OK"
    if s.startswith(("warn", "advert")):
        return "Advertencia"
    if s.startswith(("fail", "error", "fall")):
        return "Fallido"
    if s.startswith(("running", "in progress", "en curso", "working")):
        return "En curso"
    return str(v).strip()


def _num(v):
    try:
        return round(float(str(v).replace(",", ".")), 2)
    except (TypeError, ValueError):
        return None


def _fecha(v):
    import importar
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d 00:00")
    return importar.iso(importar.fecha(v))


def tipo_reporte(path):
    """Devuelve la fuente (veeam_wph, veeam_jobs, veeam_agent) si el Excel es un reporte de historia de Veeam ONE."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        for i, r in enumerate(ws.iter_rows(values_only=True, max_row=8)):
            for c in r:
                if isinstance(c, str):
                    t = c.strip().lower()
                    for titulo, fuente in TITULOS:
                        if t == titulo:
                            return fuente or "ignorar"
    finally:
        wb.close()
    return None


def leer_historia(path):
    """Lee un reporte de historia: devuelve (filas de sesión, info) con info = aviso, período y si dice 'No data available'."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    info = {"aviso": None, "periodo": None, "sin_datos": False}
    filas = []
    try:
        for ws in wb.worksheets:
            mapa, encabezado = None, None
            for r in ws.iter_rows(values_only=True):
                celdas = [(i, c) for i, c in enumerate(r) if c is not None and str(c).strip() != ""]
                if not celdas:
                    continue
                textos = [str(c).strip() for _, c in celdas]
                t0 = textos[0].lower()
                if t0.startswith("the report data might be outdated"):
                    info["aviso"] = " ".join(textos[0].split())
                    continue
                if t0 in ("interval:", "reporting period:", "period:") and len(textos) > 1:
                    info["periodo"] = textos[1]
                    continue
                if t0 == "no data available":
                    info["sin_datos"] = True
                    continue
                # ¿es una fila de encabezados del detalle?
                bajos = {str(c).strip().lower(): i for i, c in celdas if isinstance(c, str)}
                m = {}
                for campo, nombres in COLS.items():
                    for n in nombres:
                        if n in bajos:
                            m[campo] = bajos[n]
                            break
                if all(k in m for k in OBLIGATORIAS) and len(celdas) >= 3 and ("objeto" in m or "job" in m):
                    mapa, encabezado = m, tuple(textos)
                    continue
                if not mapa or len(celdas) < 2 or tuple(textos) == encabezado:
                    continue   # títulos de grupo (servidor, job) o encabezados repetidos
                g = lambda k: r[mapa[k]] if k in mapa and mapa[k] < len(r) else None  # noqa
                inicio = _fecha(g("inicio"))
                if not inicio:
                    continue
                filas.append({"objeto": (str(g("objeto")).strip() if g("objeto") else None),
                              "job": (str(g("job")).strip() if g("job") else None),
                              "inicio": inicio, "fin": _fecha(g("fin")), "estado": norm_estado(g("estado")),
                              "motivo": (str(g("motivo")).strip() if g("motivo") not in (None, "", "-") else None),
                              "transferido_gb": _num(g("transferido")), "tamano_gb": _num(g("tamano"))})
    finally:
        wb.close()
    return filas, info


def guardar_sesiones(con, fuente, filas, info):
    """Agrega las sesiones nuevas (no borra las anteriores: así la historia crece aunque cada reporte cubra 30 días)."""
    import importar
    preparar(con)
    n0 = con.execute("SELECT COUNT(*) FROM veeam_sesiones WHERE fuente=?", (fuente,)).fetchone()[0]
    con.executemany("""INSERT OR REPLACE INTO veeam_sesiones (fuente, objeto, clave, job, inicio, fin, estado, motivo,
                       transferido_gb, tamano_gb) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    [(fuente, f["objeto"], importar.clave_equipo(f["objeto"]) if f["objeto"] else None, f["job"], f["inicio"],
                      f["fin"], f["estado"], f["motivo"], f["transferido_gb"], f["tamano_gb"]) for f in filas])
    con.execute("INSERT OR REPLACE INTO backup_avisos VALUES (?,?,?,?,?)",
                (fuente, info.get("aviso"), len(filas), info.get("periodo"), datetime.now().strftime("%Y-%m-%d %H:%M")))
    depurar(con)
    n1 = con.execute("SELECT COUNT(*) FROM veeam_sesiones WHERE fuente=?", (fuente,)).fetchone()[0]
    return n1 - n0


def depurar(con):
    dias = db.cargar_config().get("dias_historial_backup", 120)
    limite = (datetime.now() - timedelta(days=dias)).strftime("%Y-%m-%d")
    con.execute("DELETE FROM veeam_sesiones WHERE inicio < ?", (limite,))
    con.execute("DELETE FROM backup_fotos WHERE fecha < ?", (limite,))


def guardar_foto(con, fecha):
    """Foto del estado de backup de cada equipo evaluado, con la fecha de la bajada Protected VMs."""
    preparar(con)
    con.execute("DELETE FROM backup_fotos WHERE fecha=?", (fecha,))
    con.execute("""INSERT INTO backup_fotos (fecha, clave, estado, ultimo_punto)
                   SELECT ?, e.clave, e.backup,
                          (SELECT MAX(r.ultimo_contacto) FROM registros r WHERE r.clave=e.clave AND r.fuente='veeam')
                   FROM equipos e WHERE e.backup NOT IN ('No evaluado','No aplica')
                     AND COALESCE(e.vm_estado,'') NOT IN ('Apagada','Suspendida')
                     AND """ + sql_categorias(db.cargar_config(), "e."), (fecha,))
    depurar(con)


def categorias_con_backup(cfg):
    """Categorías a las que se les exige backup (config: controles_esperados). Hoy: sólo Servidor."""
    return [c for c, ctrls in cfg.get("controles_esperados", {}).items() if "Backup" in ctrls]


def sql_categorias(cfg, alias=""):
    cats = categorias_con_backup(cfg) or ["(ninguna)"]
    return f"{alias}categoria IN ({','.join(repr(c) for c in cats)})"


def es_proxy(clave, cfg):
    """backup_proxies acepta nombres/prefijos (MGCHBACKUP7) o expresiones regulares (^MGCHBACKUP0?[2-8]$)."""
    for p in cfg.get("backup_proxies", []):
        if not p:
            continue
        if any(ch in p for ch in "^$[]()?*+|\\"):
            if re.fullmatch(p.strip("^$"), clave, re.IGNORECASE):
                return True
        elif clave.upper().startswith(p.upper()):
            return True
    return False


def estado_agente(con, clave):
    """Última sesión del agente para un equipo (proxies de backup): (estado, inicio) o (None, None)."""
    preparar(con)
    # el backup con agente puede venir en el reporte del agente o en Workload Protection History (workload tipo Computer)
    r = con.execute("SELECT estado, inicio FROM veeam_sesiones WHERE fuente IN ('veeam_agent','veeam_wph') AND clave=? "
                    "AND estado<>'En curso' ORDER BY inicio DESC LIMIT 1", (clave,)).fetchone()
    return (r["estado"], r["inicio"]) if r else (None, None)


# --------------------------------------------------------------------------
# Pantalla
# --------------------------------------------------------------------------
def _horas(desde, hasta):
    try:
        return max(0, int((hasta - datetime.strptime(desde, "%Y-%m-%d %H:%M")).total_seconds() // 3600))
    except (TypeError, ValueError):
        return None


def _jobs(detalle):
    """'Job A (Backup · Success) | Job B (...)' -> ['Job A', 'Job B']"""
    txt = (json.loads(detalle or "{}") or {}).get("Jobs") or ""
    return [re.sub(r"\s*\([^()]*\)\s*$", "", j).strip() for j in txt.split(" | ") if j.strip()]


def resumen(con, cfg):
    preparar(con)
    rpo, critico = cfg.get("backup_rpo_horas", 24), cfg.get("backup_rpo_critico_horas", 48)
    seguidas = cfg.get("backup_fallas_seguidas", 3)
    imp = con.execute("SELECT * FROM importaciones WHERE fuente='veeam'").fetchone()
    foto_fecha = datetime.fromtimestamp(imp["mtime"]) if imp else datetime.now()

    filas = []
    for e in con.execute("""SELECT e.*, (SELECT MAX(r.ultimo_contacto) FROM registros r WHERE r.clave=e.clave AND r.fuente='veeam') ult,
                                   (SELECT r.detalle FROM registros r WHERE r.clave=e.clave AND r.fuente='veeam' LIMIT 1) det
                            FROM equipos e
                            WHERE e.backup NOT IN ('No evaluado','No aplica') AND COALESCE(e.obsoleto,0)=0 AND COALESCE(e.baja,0)=0"""):
        d = dict(e)
        d["horas"] = _horas(d["ult"], foto_fecha)
        d["jobs"] = _jobs(d["det"])
        det = json.loads(d["det"] or "{}") or {}
        d["puntos"], d["motivo_veeam"] = det.get("Puntos de restauración"), det.get("Motivo")
        if d["backup"] == "Excluido":
            d["rango"] = "excluido"
        elif d["backup"].startswith("Por agente"):
            d["rango"] = "agente"
        elif d["horas"] is None:
            d["rango"] = "sin"
        elif d["horas"] <= rpo:
            d["rango"] = "ok"
        elif d["horas"] <= critico:
            d["rango"] = "atrasado"
        else:
            d["rango"] = "critico"
        d["proxy"] = es_proxy(d["clave"], cfg)
        d["apagada"] = d["vm_estado"] in ("Apagada", "Suspendida")
        d["exigido"] = d["categoria"] in categorias_con_backup(cfg) or d["proxy"]
        filas.append(d)

    # fallas seguidas: según las fotos propias y, si hay, según las sesiones reales por día
    fotos = {}
    for r in con.execute("SELECT clave, fecha, estado FROM backup_fotos ORDER BY fecha DESC"):
        fotos.setdefault(r["clave"], []).append(r["estado"])
    ses_dia = {}
    for r in con.execute("""SELECT clave, substr(inicio,1,10) dia, estado FROM veeam_sesiones
                            WHERE fuente IN ('veeam_wph','veeam_agent') AND clave IS NOT NULL AND estado<>'En curso'
                            ORDER BY inicio"""):
        ses_dia.setdefault(r["clave"], {})[r["dia"]] = r["estado"]   # la última sesión del día es la que vale
    alias = {}   # nombre de VM de vCenter -> clave del equipo (las sesiones vienen con el nombre de la VM)
    for r in con.execute("SELECT clave, vm_nombre FROM equipos WHERE vm_nombre IS NOT NULL"):
        alias[re.sub(r"[^A-Z0-9]", "", r["vm_nombre"].upper())] = r["clave"]
    for k in list(ses_dia):
        c = alias.get(re.sub(r"[^A-Z0-9]", "", k))
        if c and c != k:
            ses_dia.setdefault(c, {}).update(ses_dia.pop(k))
    for d in filas:
        racha = 0
        dias = ses_dia.get(d["clave"])
        if dias:
            for dia in sorted(dias, reverse=True):
                if dias[dia] == "OK":
                    break
                racha += 1
            d["racha_fuente"] = "días con sesión fallida o con advertencia (historia de Veeam)"
            d["ult_ok"] = max((dia for dia, est in dias.items() if est == "OK"), default=None)
        else:
            for est in fotos.get(d["clave"], []):
                if est == "OK" or est == "Excluido" or (est or "").startswith("Por agente"):
                    break
                racha += 1
            d["racha_fuente"] = "importaciones seguidas sin backup OK (fotos propias)"
            d["ult_ok"] = None
        d["racha"] = racha
        d["falla_seguido"] = racha >= seguidas

    filas_ap = filas
    no_exigidas = sorted([d for d in filas if not d["exigido"]], key=lambda d: (d["categoria"], d["backup"] == "OK", d["clave"]))
    apagadas = sorted([d for d in filas if d["exigido"] and d["apagada"]], key=lambda d: (d["backup"] != "Falta", d["clave"]))
    filas = [d for d in filas if d["exigido"] and not d["apagada"]]   # se evalúan sólo servidores encendidos
    estados = {}
    for d in filas:
        estados[d["backup"]] = estados.get(d["backup"], 0) + 1
    rangos = {k: sum(1 for d in filas if d["rango"] == k) for k in ("ok", "atrasado", "critico", "sin", "agente", "excluido")}
    evaluables = [d for d in filas if d["rango"] not in ("excluido",)]

    # por job (según Protected VMs)
    jobs = {}
    for d in filas_ap:   # todas las VMs que respalda cada job (también apagadas o que no son servidores)
        for j in d["jobs"] or (["(sin job)"] if d["backup"] in ("Falta",) and d["exigido"] and not d["apagada"] else []):
            x = jobs.setdefault(j, {"job": j, "vms": 0, "ok": 0, "prob": 0, "peor": None, "lista": []})
            x["lista"].append(d)
            x["vms"] += 1
            if d["backup"] == "OK":
                x["ok"] += 1
            else:
                x["prob"] += 1
            if d["horas"] is not None and (x["peor"] is None or d["horas"] > x["peor"]):
                x["peor"] = d["horas"]
    # Job History: última sesión y % de éxito por job
    hist_jobs = {}
    for r in con.execute("SELECT job, estado, inicio, transferido_gb FROM veeam_sesiones WHERE fuente='veeam_jobs' AND job IS NOT NULL ORDER BY inicio"):
        x = hist_jobs.setdefault(r["job"], {"sesiones": 0, "ok": 0, "ultima": None, "ultimo_estado": None})
        x["sesiones"] += 1
        x["ok"] += r["estado"] == "OK"
        x["ultima"], x["ultimo_estado"] = r["inicio"], r["estado"]
    for j, x in jobs.items():
        h = hist_jobs.get(j)
        if h:
            x.update({"h_sesiones": h["sesiones"], "h_pct": round(100 * h["ok"] / h["sesiones"]), "h_ultima": h["ultima"], "h_estado": h["ultimo_estado"]})
    for j, h in hist_jobs.items():   # jobs que están en la historia pero no en Protected VMs
        if j not in jobs:
            jobs[j] = {"job": j, "vms": None, "ok": None, "prob": None, "peor": None, "lista": [], "h_sesiones": h["sesiones"],
                       "h_pct": round(100 * h["ok"] / h["sesiones"]), "h_ultima": h["ultima"], "h_estado": h["ultimo_estado"]}

    # tendencia: % de VMs con backup OK por día (sesiones reales si hay; si no, fotos propias)
    tendencia, origen = [], None
    if con.execute("SELECT COUNT(*) FROM veeam_sesiones WHERE fuente='veeam_wph'").fetchone()[0]:
        origen = "Workload Protection History (última sesión de cada VM por día)"
        por_dia = {}
        for r in con.execute("""SELECT substr(inicio,1,10) dia, objeto, estado FROM veeam_sesiones
                                WHERE fuente='veeam_wph' AND estado<>'En curso' ORDER BY inicio"""):
            por_dia.setdefault(r["dia"], {})[r["objeto"]] = r["estado"]
        for dia in sorted(por_dia)[-30:]:
            v = list(por_dia[dia].values())
            tendencia.append({"dia": dia, "total": len(v), "ok": v.count("OK"), "adv": v.count("Advertencia"),
                              "fallo": sum(1 for x in v if x not in ("OK", "Advertencia"))})
    else:
        fechas = [r[0] for r in con.execute("SELECT DISTINCT fecha FROM backup_fotos ORDER BY fecha DESC LIMIT 30")]
        if fechas:
            origen = "fotos propias (una por cada bajada Protected VMs importada)"
        for f in sorted(fechas):
            v = [r[0] for r in con.execute("SELECT estado FROM backup_fotos WHERE fecha=? AND estado NOT IN ('Excluido') "
                                           "AND estado NOT LIKE 'Por agente%'", (f,))]
            tendencia.append({"dia": f, "total": len(v), "ok": v.count("OK"), "adv": v.count("Advertencia"),
                              "fallo": sum(1 for x in v if x not in ("OK", "Advertencia"))})
    for t in tendencia:
        t["pct"] = round(100 * t["ok"] / t["total"]) if t["total"] else 0
        t["p_ok"] = 100 * t["ok"] / t["total"] if t["total"] else 0
        t["p_adv"] = 100 * t["adv"] / t["total"] if t["total"] else 0
        t["p_fallo"] = 100 * t["fallo"] / t["total"] if t["total"] else 0

    proxies = []
    for d in filas_ap:
        if d["proxy"]:
            est, ini = estado_agente(con, d["clave"])
            proxies.append({**d, "agente_estado": est, "agente_inicio": ini})
    for r in con.execute("SELECT clave FROM equipos WHERE clave NOT IN (SELECT clave FROM equipos WHERE backup NOT IN ('No evaluado','No aplica'))"):
        if es_proxy(r["clave"], cfg):
            est, ini = estado_agente(con, r["clave"])
            proxies.append({"clave": r["clave"], "backup": "No evaluado", "agente_estado": est, "agente_inicio": ini})

    fuentes = []
    for k, nombre in NOMBRES.items():
        a = con.execute("SELECT * FROM backup_avisos WHERE fuente=?", (k,)).fetchone()
        n = con.execute("SELECT COUNT(*), MIN(inicio), MAX(inicio) FROM veeam_sesiones WHERE fuente=?", (k,)).fetchone()
        fuentes.append({"fuente": k, "nombre": nombre, "cargado": bool(a), "aviso": a["aviso"] if a else None,
                        "ultimo_periodo": a["periodo"] if a else None, "ultimas_sesiones": a["sesiones"] if a else None,
                        "sesiones": n[0], "desde": n[1], "hasta": n[2]})

    problemas = sorted([d for d in filas if d["rango"] in ("atrasado", "critico", "sin") or d["backup"] not in ("OK", "Excluido")
                        and not d["backup"].startswith("Por agente") or d["falla_seguido"]],
                       key=lambda d: (-(d["racha"] or 0), -(d["horas"] if d["horas"] is not None else 10 ** 6)))
    return {"filas": filas, "problemas": problemas, "estados": estados, "rangos": rangos, "total": len(evaluables),
            "pct_ok": round(100 * rangos["ok"] / max(1, len(evaluables) - rangos["agente"])),
            "jobs": sorted(jobs.values(), key=lambda x: (-(x["prob"] or 0), x["job"])),
            "jobs_vms": {j["job"]: sorted(j["lista"], key=lambda d: (d["backup"] == "OK", d["clave"])) for j in jobs.values()},
            "tendencia": tendencia, "origen_tendencia": origen, "proxies": proxies, "fuentes": fuentes,
            "foto_fecha": foto_fecha.strftime("%d/%m/%Y %H:%M") if imp else None,
            "rpo": rpo, "critico": critico, "seguidas": seguidas,
            "n_fotos": con.execute("SELECT COUNT(DISTINCT fecha) FROM backup_fotos").fetchone()[0],
            "apagadas": apagadas, "apagadas_sin": sum(1 for d in apagadas if d["backup"] == "Falta"),
            "no_exigidas": no_exigidas, "no_exigidas_con": sum(1 for d in no_exigidas if d["backup"] not in ("Falta",)),
            "cats_backup": categorias_con_backup(cfg)}
