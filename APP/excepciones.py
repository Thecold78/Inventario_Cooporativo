"""Inventario Cooporativo - estados declarados por infraestructura (excepciones).

Un operador declara que un equipo no requiere un control (por ejemplo, monitoreo) o que
está dado de baja. Se guarda en la base local (DATABASE), no en GitHub, y se respeta en
cada importación. Puede tener vencimiento: vencida, deja de aplicarse.
"""
from datetime import date, datetime

CONTROLES = {
    "Alerta": "No requiere monitoreo (Nagios)",
    "Backup": "No requiere backup (Veeam)",
    "EDR": "No requiere SentinelOne",
    "Parches": "No requiere Patch Manager",
    "Baja": "Dado de baja (sale del reporte y del parque)",
}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS excepciones (
    id INTEGER PRIMARY KEY,
    clave TEXT NOT NULL,
    control TEXT NOT NULL,        -- Alerta, Backup, EDR, Parches o Baja
    motivo TEXT,
    responsable TEXT,
    creada TEXT,                  -- yyyy-mm-dd HH:MM
    vence TEXT                    -- yyyy-mm-dd o NULL (sin vencimiento)
);
CREATE INDEX IF NOT EXISTS ix_exc_clave ON excepciones(clave);
"""


def preparar(con):
    con.executescript(ESQUEMA)


def agregar(con, clave, control, motivo="", responsable="", vence=None):
    if control not in CONTROLES:
        raise ValueError(f"control desconocido: {control}")
    if vence:
        date.fromisoformat(vence)   # valida el formato yyyy-mm-dd
    preparar(con)
    con.execute("DELETE FROM excepciones WHERE clave=? AND control=?", (clave, control))
    con.execute("INSERT INTO excepciones (clave, control, motivo, responsable, creada, vence) VALUES (?,?,?,?,?,?)",
                (clave, control, (motivo or "").strip() or None, (responsable or "").strip() or None,
                 datetime.now().strftime("%Y-%m-%d %H:%M"), vence or None))
    con.commit()


def quitar(con, exc_id):
    preparar(con)
    con.execute("DELETE FROM excepciones WHERE id=?", (int(exc_id),))
    con.commit()


def vigente(row, hoy=None):
    hoy = hoy or date.today().isoformat()
    return not row["vence"] or row["vence"] >= hoy


def activas(con):
    """{clave: {control: fila}} sólo con las excepciones no vencidas."""
    preparar(con)
    out = {}
    for r in con.execute("SELECT * FROM excepciones"):
        if vigente(r):
            out.setdefault(r["clave"], {})[r["control"]] = dict(r)
    return out


def listar(con, clave=None):
    preparar(con)
    sql = """SELECT x.*, e.clave IS NOT NULL AS figura, e.categoria, e.so FROM excepciones x
             LEFT JOIN equipos e ON e.clave = x.clave"""
    args = ()
    if clave:
        sql += " WHERE x.clave=?"
        args = (clave,)
    filas = []
    for r in con.execute(sql + " ORDER BY x.creada DESC", args):
        d = dict(r)
        d["vigente"] = vigente(r)
        d["descripcion"] = CONTROLES.get(d["control"], d["control"])
        filas.append(d)
    return filas
