"""Inventario Cooporativo - registro permanente de bajas.

Cada vez que un equipo se declara "Dado de baja" (Estados declarados o marcando varios en
Equipos) se guarda una ficha fija de cómo estaba ese día y la evidencia (última conexión en
cada aplicación). Después de cada importación se anota en qué fecha dejó de figurar en cada
aplicación y cuándo ya no figura en ninguna (baja confirmada). Si vuelve a aparecer, se avisa.

Este registro NO se depura: es el respaldo para responder "¿por qué y cuándo se dio de baja?".
Se guarda sólo en la base local (DATABASE), nunca en GitHub.
"""
import json
from datetime import datetime

import db

ESQUEMA = """
CREATE TABLE IF NOT EXISTS bajas_registro (
    id INTEGER PRIMARY KEY,
    clave TEXT NOT NULL,
    declarada TEXT NOT NULL,      -- yyyy-mm-dd HH:MM
    responsable TEXT,
    motivo TEXT,
    ficha TEXT,                   -- JSON: cómo estaba el equipo al declararlo
    evidencia TEXT,               -- JSON: última conexión y días por aplicación al declararlo
    figuraba TEXT,                -- JSON: aplicaciones en las que figuraba al declararlo
    salidas TEXT,                 -- JSON: aplicación -> fecha en que dejó de figurar
    confirmada TEXT,              -- fecha en que ya no figuraba en ninguna aplicación
    reaparecio TEXT,              -- fecha en que volvió a aparecer después de confirmada
    quitada TEXT,                 -- fecha en que se quitó la declaración (o venció)
    nota_quitada TEXT,
    origen TEXT                   -- 'declarada' o 'anterior' (ya estaba declarada al instalar el registro)
);
CREATE INDEX IF NOT EXISTS ix_bajas_clave ON bajas_registro(clave);
"""

APPS = [("ad", "Active Directory"), ("vcenter", "vCenter"), ("s1", "SentinelOne"),
        ("patch", "Patch Manager"), ("nagios", "Nagios"), ("veeam", "Veeam")]
NOMBRE_APP = dict(APPS)
CONEXION = [("s1", "SentinelOne"), ("patch", "Patch Manager"), ("ad", "AD")]


def ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def preparar(con):
    con.executescript(ESQUEMA)
    _registrar_anteriores(con)


def _figura(e):
    """Aplicaciones en las que figura hoy un equipo (fila de equipos o None)."""
    if e is None:
        return []
    return [k for k, _ in APPS if e[f"en_{k}"]]


def _ficha(con, clave):
    e = con.execute("SELECT * FROM equipos WHERE clave=?", (clave,)).fetchone()
    if e is None:
        return None, {}, []
    serie = con.execute("SELECT serie FROM registros WHERE clave=? AND serie IS NOT NULL AND serie<>'' LIMIT 1", (clave,)).fetchone()
    ficha = {"Equipo": e["nombre"] or clave, "Hostname": e["hostname"], "VM (vCenter)": e["vm_nombre"],
             "Serie": serie[0] if serie else None, "IP": e["ip"], "Sucursal": e["sucursal"],
             "Categoría": e["categoria"] + (" (VM)" if e["virtual"] else "") if e["categoria"] else None,
             "Sistema operativo": e["so"], "Dominio": e["dominio"], "OU (AD)": e["ou"],
             "Último usuario": e["ultimo_usuario"], "Estado en AD": e["ad_estado"], "Estado de la VM": e["vm_estado"],
             "Último encendido de la VM": e["vm_encendido"], "Brechas": e["faltantes"]}
    ficha = {k: v for k, v in ficha.items() if v not in (None, "")}
    hoy = datetime.now()
    evidencia = {}
    for fu, app in CONEXION:
        u = con.execute("SELECT MAX(ultimo_contacto) FROM registros WHERE clave=? AND fuente=?", (clave, fu)).fetchone()[0]
        if not e[f"en_{fu}"]:
            evidencia[app] = {"fecha": None, "dias": None, "texto": "no figura"}
            continue
        dias = None
        if u:
            try:
                dias = max(0, (hoy - datetime.strptime(u, "%Y-%m-%d %H:%M")).days)
            except ValueError:
                pass
        evidencia[app] = {"fecha": u, "dias": dias,
                          "texto": "sin fecha" if dias is None else ("hoy" if dias == 0 else f"hace {dias} días")}
    return ficha, evidencia, _figura(e)


def texto_evidencia(evidencia):
    """'SentinelOne: hace 120 días · Patch Manager: hace 95 días · AD: no figura'."""
    return " · ".join(f"{app}: {v.get('texto')}" for app, v in (evidencia or {}).items())


def registrar(con, clave, motivo=None, responsable=None, origen="declarada"):
    """Abre un registro de baja con la ficha de hoy. Si ya hay uno abierto (declaración vigente), lo actualiza."""
    preparar_tabla(con)
    ficha, evidencia, figuraba = _ficha(con, clave)
    abierto = con.execute("SELECT * FROM bajas_registro WHERE clave=? AND quitada IS NULL ORDER BY id DESC LIMIT 1",
                          (clave,)).fetchone()
    if abierto:
        con.execute("UPDATE bajas_registro SET motivo=COALESCE(?, motivo), responsable=COALESCE(?, responsable) WHERE id=?",
                    ((motivo or "").strip() or None, (responsable or "").strip() or None, abierto["id"]))
        return abierto["id"]
    cur = con.execute("""INSERT INTO bajas_registro (clave, declarada, responsable, motivo, ficha, evidencia, figuraba,
                         salidas, confirmada, origen) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                      (clave, ahora(), (responsable or "").strip() or None, (motivo or "").strip() or None,
                       json.dumps(ficha or {"Equipo": clave}, ensure_ascii=False),
                       json.dumps(evidencia, ensure_ascii=False), json.dumps(figuraba), "{}",
                       ahora() if not figuraba else None, origen))
    return cur.lastrowid


def preparar_tabla(con):
    con.executescript(ESQUEMA)


def _registrar_anteriores(con):
    """Bajas declaradas antes de existir el registro: se les abre uno (con la ficha de hoy, si el equipo sigue)."""
    try:
        filas = con.execute("""SELECT x.clave, x.motivo, x.responsable, x.creada FROM excepciones x
                               WHERE x.control='Baja' AND NOT EXISTS
                               (SELECT 1 FROM bajas_registro b WHERE b.clave=x.clave AND b.quitada IS NULL)""").fetchall()
    except Exception:  # noqa - la tabla de excepciones todavía no existe
        return
    for r in filas:
        i = registrar(con, r["clave"], r["motivo"], r["responsable"], origen="anterior")
        if r["creada"]:
            con.execute("UPDATE bajas_registro SET declarada=? WHERE id=?", (r["creada"], i))
    if filas:
        con.commit()


def quitar(con, clave, nota):
    """Se quitó (o venció) la declaración: el registro queda, marcado como quitado."""
    preparar_tabla(con)
    con.execute("UPDATE bajas_registro SET quitada=?, nota_quitada=? WHERE clave=? AND quitada IS NULL",
                (ahora(), (nota or "").strip() or None, clave))


def seguir(con):
    """Después de importar o recalcular: anota de qué aplicaciones salió cada baja y si ya no figura en ninguna."""
    preparar_tabla(con)
    cambios = 0
    for b in con.execute("SELECT * FROM bajas_registro WHERE quitada IS NULL").fetchall():
        e = con.execute("SELECT * FROM equipos WHERE clave=?", (b["clave"],)).fetchone()
        hoy_figura = _figura(e)
        salidas = json.loads(b["salidas"] or "{}")
        nuevas = {}
        for app in json.loads(b["figuraba"] or "[]"):
            if app not in hoy_figura and app not in salidas:
                nuevas[app] = ahora()
            elif app in hoy_figura and app in salidas:
                nuevas[app] = None            # volvió a esa aplicación
        if nuevas:
            salidas.update(nuevas)
            salidas = {k: v for k, v in salidas.items() if v}
            con.execute("UPDATE bajas_registro SET salidas=? WHERE id=?", (json.dumps(salidas), b["id"]))
            cambios += 1
        if not hoy_figura and not b["confirmada"]:
            con.execute("UPDATE bajas_registro SET confirmada=?, reaparecio=NULL WHERE id=?", (ahora(), b["id"]))
            cambios += 1
        elif hoy_figura and b["confirmada"] and not b["reaparecio"]:
            con.execute("UPDATE bajas_registro SET reaparecio=? WHERE id=?", (ahora(), b["id"]))
            cambios += 1
    return cambios


def estado(b):
    if b["quitada"]:
        return "Declaración quitada"
    if b["confirmada"] and b["reaparecio"]:
        return "Reapareció"
    if b["confirmada"]:
        return "Confirmada"
    return "Pendiente de quitar"


def _decorar(con, b):
    d = dict(b)
    d["ficha"] = json.loads(b["ficha"] or "{}")
    d["evidencia"] = json.loads(b["evidencia"] or "{}")
    d["evidencia_txt"] = texto_evidencia(d["evidencia"])
    figuraba = json.loads(b["figuraba"] or "[]")
    salidas = json.loads(b["salidas"] or "{}")
    d["figuraba"] = [NOMBRE_APP[a] for a in figuraba]
    d["salidas"] = [(NOMBRE_APP[a], salidas[a]) for a in figuraba if a in salidas]
    d["sigue_en"] = [NOMBRE_APP[a] for a in figuraba if a not in salidas]
    if not b["quitada"]:
        e = con.execute("SELECT * FROM equipos WHERE clave=?", (b["clave"],)).fetchone()
        d["sigue_en"] = [NOMBRE_APP[a] for a in _figura(e)]
    d["estado"] = estado(b)
    x = None if b["quitada"] else con.execute("SELECT id FROM excepciones WHERE clave=? AND control='Baja'", (b["clave"],)).fetchone()
    d["exc_id"] = x[0] if x else None
    return d


ESTADOS = ["Pendiente de quitar", "Confirmada", "Reapareció", "Declaración quitada"]


def listar(con, q="", estado_f="", clave=None):
    preparar_tabla(con)
    filas = [_decorar(con, b) for b in con.execute(
        "SELECT * FROM bajas_registro" + (" WHERE clave=?" if clave else "") + " ORDER BY declarada DESC, id DESC",
        (clave,) if clave else ())]
    if estado_f:
        filas = [f for f in filas if f["estado"] == estado_f]
    if q:
        ql = q.strip().lower()
        filas = [f for f in filas if ql in (f["clave"] + " " + " ".join(str(v) for v in f["ficha"].values()) + " "
                                            + (f["motivo"] or "") + " " + (f["responsable"] or "")).lower()]
    return filas


def contar(con):
    preparar_tabla(con)
    c = {e: 0 for e in ESTADOS}
    for b in con.execute("SELECT * FROM bajas_registro").fetchall():
        c[estado(b)] += 1
    return c


CAMPOS_CSV = ["Equipo", "Hostname", "VM (vCenter)", "Serie", "IP", "Sucursal", "Categoría", "Sistema operativo",
              "Dominio", "OU (AD)", "Último usuario", "Estado en AD"]
