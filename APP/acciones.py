"""Inventario Cooporativo - acciones pendientes sobre equipos (seguimiento).

Un operador anota qué hay que hacer con un equipo (moverlo de OU, quitarle el agente,
darlo de baja...). La aplicación NO ejecuta nada: sólo guarda el dato, su estado y el
historial. Algunas acciones se dan por resueltas solas cuando una bajada nueva lo confirma.
Se guarda en la base local (DATABASE), nunca en GitHub.
"""
from datetime import date, datetime, timedelta

import db

TIPOS = {
    "OU": "Mover de OU",
    "QuitarAgente": "Quitar agente (liberar licencia)",
    "Instalar": "Instalar agente",
    "Baja": "Dar de baja",
    "Otro": "Otro",
}
# Cómo se confirma cada tipo con las bajadas (None = sólo a mano)
AUTO = {
    "OU": "cuando AD lo muestra fuera de la OU sin asignar",
    "QuitarAgente": "cuando ya no figura en SentinelOne ni en Patch Manager",
    "Instalar": "cuando tiene SentinelOne y Patch Manager",
    "Baja": "cuando ya no figura en ninguna bajada",
    "Otro": None,
}
ABIERTA = "Pendiente"
CERRADAS = ("Hecha", "Descartada", "Resuelta según la bajada")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS acciones (
    id INTEGER PRIMARY KEY,
    clave TEXT NOT NULL,
    tipo TEXT NOT NULL,           -- OU, QuitarAgente, Instalar, Baja, Otro
    detalle TEXT,
    responsable TEXT,
    ticket TEXT,
    limite TEXT,                  -- fecha límite yyyy-mm-dd o NULL
    estado TEXT NOT NULL,         -- Pendiente, Hecha, Descartada, Resuelta según la bajada
    creada TEXT,                  -- yyyy-mm-dd HH:MM
    cerrada TEXT,
    nota_cierre TEXT
);
CREATE INDEX IF NOT EXISTS ix_acc_clave ON acciones(clave);
CREATE INDEX IF NOT EXISTS ix_acc_estado ON acciones(estado);

CREATE TABLE IF NOT EXISTS acciones_hist (
    id INTEGER PRIMARY KEY,
    fecha TEXT NOT NULL,
    accion_id INTEGER,
    clave TEXT NOT NULL,
    tipo TEXT NOT NULL,
    movimiento TEXT NOT NULL,     -- Registrada, Hecha, Descartada, Reabierta, Resuelta según la bajada
    nota TEXT,
    responsable TEXT
);
CREATE INDEX IF NOT EXISTS ix_acch_clave ON acciones_hist(clave);
"""


def ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _t(s):
    return (s or "").strip() or None


def preparar(con):
    con.executescript(ESQUEMA)


def _hist(con, a, movimiento, nota=None, responsable=None):
    con.execute("INSERT INTO acciones_hist (fecha, accion_id, clave, tipo, movimiento, nota, responsable) VALUES (?,?,?,?,?,?,?)",
                (ahora(), a["id"], a["clave"], a["tipo"], movimiento, _t(nota), _t(responsable)))


def depurar(con):
    """Las acciones cerradas y el historial se guardan dias_historial días (90 por defecto). Las pendientes, siempre."""
    dias = db.cargar_config().get("dias_historial", 90)
    limite = (datetime.now() - timedelta(days=dias)).strftime("%Y-%m-%d %H:%M")
    con.execute("DELETE FROM acciones WHERE estado<>? AND cerrada < ?", (ABIERTA, limite))
    con.execute("DELETE FROM acciones_hist WHERE fecha < ?", (limite,))


def registrar(con, claves, tipo, detalle="", responsable="", ticket="", limite=None):
    """Registra la misma acción para uno o varios equipos. Si el equipo ya tiene una pendiente
    del mismo tipo, la actualiza en lugar de duplicarla. Devuelve cuántas registró."""
    if tipo not in TIPOS:
        raise ValueError(f"tipo de acción desconocido: {tipo}")
    if limite:
        date.fromisoformat(limite)
    preparar(con)
    n = 0
    for clave in dict.fromkeys(c.strip() for c in claves if c and c.strip()):
        previa = con.execute("SELECT * FROM acciones WHERE clave=? AND tipo=? AND estado=?", (clave, tipo, ABIERTA)).fetchone()
        if previa:
            # lo que se deja en blanco conserva el valor anterior
            con.execute("""UPDATE acciones SET detalle=COALESCE(?, detalle), responsable=COALESCE(?, responsable),
                           ticket=COALESCE(?, ticket), limite=COALESCE(?, limite) WHERE id=?""",
                        (_t(detalle), _t(responsable), _t(ticket), limite or None, previa["id"]))
            _hist(con, previa, "Actualizada", detalle, responsable)
        else:
            cur = con.execute("""INSERT INTO acciones (clave, tipo, detalle, responsable, ticket, limite, estado, creada)
                                 VALUES (?,?,?,?,?,?,?,?)""",
                              (clave, tipo, _t(detalle), _t(responsable), _t(ticket), limite or None, ABIERTA, ahora()))
            _hist(con, {"id": cur.lastrowid, "clave": clave, "tipo": tipo}, "Registrada", detalle, responsable)
        n += 1
    depurar(con)
    con.commit()
    return n


def cambiar(con, acc_id, estado, nota="", responsable=""):
    """Hecha, Descartada o Reabierta (vuelve a Pendiente)."""
    preparar(con)
    a = con.execute("SELECT * FROM acciones WHERE id=?", (int(acc_id),)).fetchone()
    if not a:
        return
    if estado == "Reabierta":
        con.execute("UPDATE acciones SET estado=?, cerrada=NULL, nota_cierre=NULL WHERE id=?", (ABIERTA, a["id"]))
    elif estado in ("Hecha", "Descartada"):
        con.execute("UPDATE acciones SET estado=?, cerrada=?, nota_cierre=? WHERE id=?", (estado, ahora(), _t(nota), a["id"]))
    else:
        raise ValueError(estado)
    _hist(con, a, estado, nota, responsable)
    depurar(con)
    con.commit()


def verificar(con):
    """Después de cada importación o recálculo: da por resueltas las acciones que las bajadas confirman."""
    preparar(con)
    resueltas = 0
    for a in con.execute("SELECT * FROM acciones WHERE estado=? AND tipo<>'Otro'", (ABIERTA,)).fetchall():
        e = con.execute("SELECT * FROM equipos WHERE clave=?", (a["clave"],)).fetchone()
        nota = None
        if a["tipo"] == "Baja" and e is None:
            nota = "ya no figura en ninguna bajada"
        elif e is not None and a["tipo"] == "OU" and e["ou"] and not e["sin_uso"]:
            nota = f"AD lo muestra en la OU {e['ou']}"
        elif a["tipo"] == "QuitarAgente" and (e is None or (not e["en_s1"] and not e["en_patch"])):
            nota = "ya no figura en SentinelOne ni en Patch Manager"
        elif e is not None and a["tipo"] == "Instalar" and e["en_s1"] and e["en_patch"]:
            nota = "ya figura en SentinelOne y en Patch Manager"
        if nota:
            con.execute("UPDATE acciones SET estado=?, cerrada=?, nota_cierre=? WHERE id=?",
                        ("Resuelta según la bajada", ahora(), nota, a["id"]))
            _hist(con, a, "Resuelta según la bajada", nota)
            resueltas += 1
    if resueltas:
        con.commit()
    return resueltas


def _decorar(r, hoy):
    d = dict(r)
    d["descripcion"] = TIPOS.get(d["tipo"], d["tipo"])
    d["auto"] = AUTO.get(d["tipo"])
    d["vencida"] = d["estado"] == ABIERTA and bool(d["limite"]) and d["limite"] < hoy
    return d


def listar(con, clave=None, estado="pendientes", tipo="", q=""):
    preparar(con)
    sql = """SELECT a.*, e.clave IS NOT NULL AS figura, e.ou, e.ultimo_usuario FROM acciones a
             LEFT JOIN equipos e ON e.clave = a.clave WHERE 1=1"""
    args = []
    if clave:
        sql += " AND a.clave=?"
        args.append(clave)
    if estado == "pendientes":
        sql += " AND a.estado=?"
        args.append(ABIERTA)
    elif estado == "cerradas":
        sql += " AND a.estado<>?"
        args.append(ABIERTA)
    if tipo:
        sql += " AND a.tipo=?"
        args.append(tipo)
    if q:
        sql += " AND (a.clave LIKE ? OR a.detalle LIKE ? OR a.responsable LIKE ? OR a.ticket LIKE ? OR e.ultimo_usuario LIKE ?)"
        args += [f"%{q}%"] * 5
    hoy = date.today().isoformat()
    orden = " ORDER BY a.estado<>'Pendiente', a.limite IS NULL, a.limite, a.creada DESC" if not clave else " ORDER BY a.estado<>'Pendiente', a.creada DESC"
    return [_decorar(r, hoy) for r in con.execute(sql + orden, args)]


def pendientes_por_equipo(con, claves):
    """{clave: [acciones pendientes]} para mostrar en la lista de equipos."""
    preparar(con)
    out, hoy = {}, date.today().isoformat()
    claves = list(claves)
    for i in range(0, len(claves), 500):
        parte = claves[i:i + 500]
        for r in con.execute(f"SELECT * FROM acciones WHERE estado=? AND clave IN ({','.join('?' * len(parte))})",
                             [ABIERTA] + parte):
            out.setdefault(r["clave"], []).append(_decorar(r, hoy))
    return out


def contar_pendientes(con):
    preparar(con)
    return con.execute("SELECT COUNT(*) FROM acciones WHERE estado=?", (ABIERTA,)).fetchone()[0]


def historial(con, clave=None):
    preparar(con)
    sql, args = "SELECT * FROM acciones_hist", []
    if clave:
        sql += " WHERE clave=?"
        args.append(clave)
    return [dict(r, descripcion=TIPOS.get(r["tipo"], r["tipo"])) for r in con.execute(sql + " ORDER BY fecha DESC, id DESC", args)]
