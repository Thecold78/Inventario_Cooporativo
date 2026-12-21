"""Inventario Cooporativo - estados declarados por infraestructura (excepciones).

Un operador declara que un equipo no requiere un control (por ejemplo, monitoreo) o que
está dado de baja. Se guarda en la base local (DATABASE), no en GitHub, y se respeta en
cada importación. Puede tener vencimiento: vencida, deja de aplicarse.
"""
from datetime import date, datetime, timedelta

import bajas
import db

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

CREATE TABLE IF NOT EXISTS historial (
    id INTEGER PRIMARY KEY,
    fecha TEXT NOT NULL,          -- yyyy-mm-dd HH:MM
    clave TEXT NOT NULL,
    control TEXT NOT NULL,
    accion TEXT NOT NULL,         -- Declarado, Actualizado, Quitado, Vencido
    motivo TEXT,
    responsable TEXT,
    detalle TEXT
);
CREATE INDEX IF NOT EXISTS ix_hist_clave ON historial(clave);
"""


def ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def registrar(con, clave, control, accion, motivo=None, responsable=None, detalle=None):
    con.execute("INSERT INTO historial (fecha, clave, control, accion, motivo, responsable, detalle) VALUES (?,?,?,?,?,?,?)",
                (ahora(), clave, control, accion, (motivo or "").strip() or None, (responsable or "").strip() or None, detalle))


def depurar(con):
    """Mantiene sólo los últimos dias_historial días (90 por defecto)."""
    dias = db.cargar_config().get("dias_historial", 90)
    limite = (datetime.now() - timedelta(days=dias)).strftime("%Y-%m-%d %H:%M")
    con.execute("DELETE FROM historial WHERE fecha < ?", (limite,))


def preparar(con):
    con.executescript(ESQUEMA)


def agregar(con, clave, control, motivo="", responsable="", vence=None):
    if control not in CONTROLES:
        raise ValueError(f"control desconocido: {control}")
    if vence:
        date.fromisoformat(vence)   # valida el formato yyyy-mm-dd
    preparar(con)
    previa = con.execute("SELECT id FROM excepciones WHERE clave=? AND control=?", (clave, control)).fetchone()
    con.execute("DELETE FROM excepciones WHERE clave=? AND control=?", (clave, control))
    con.execute("INSERT INTO excepciones (clave, control, motivo, responsable, creada, vence) VALUES (?,?,?,?,?,?)",
                (clave, control, (motivo or "").strip() or None, (responsable or "").strip() or None,
                 ahora(), vence or None))
    registrar(con, clave, control, "Actualizado" if previa else "Declarado", motivo, responsable,
              f"vence {vence}" if vence else None)
    if control == "Baja":   # registro permanente: ficha del equipo y evidencia de hoy
        bajas.registrar(con, clave, motivo, responsable)
    depurar(con)
    con.commit()


def quitar(con, exc_id, motivo="", responsable=""):
    preparar(con)
    r = con.execute("SELECT * FROM excepciones WHERE id=?", (int(exc_id),)).fetchone()
    if r:
        registrar(con, r["clave"], r["control"], "Quitado", motivo, responsable)
        if r["control"] == "Baja":
            bajas.quitar(con, r["clave"], ("Quitada" + (f" por {responsable.strip()}" if (responsable or "").strip() else "")
                                           + (f": {motivo.strip()}" if (motivo or "").strip() else "")))
    con.execute("DELETE FROM excepciones WHERE id=?", (int(exc_id),))
    depurar(con)
    con.commit()


def procesar_vencidas(con):
    """Las excepciones vencidas dejan de aplicar: se anotan en el historial y se quitan."""
    hoy = date.today().isoformat()
    vencidas = con.execute("SELECT * FROM excepciones WHERE vence IS NOT NULL AND vence < ?", (hoy,)).fetchall()
    for r in vencidas:
        registrar(con, r["clave"], r["control"], "Vencido", r["motivo"], r["responsable"], f"venció el {r['vence']}")
        if r["control"] == "Baja":
            bajas.quitar(con, r["clave"], f"la declaración venció el {r['vence']}")
        con.execute("DELETE FROM excepciones WHERE id=?", (r["id"],))
    if vencidas:
        depurar(con)
        con.commit()
    return len(vencidas)


def historial(con, clave=None, q="", sin_bajas=False):
    preparar(con)
    depurar(con)
    con.commit()
    sql, args = "SELECT * FROM historial WHERE 1=1", []
    if sin_bajas:   # las bajas tienen su propio registro permanente (pantalla Registro de bajas)
        sql += " AND control<>'Baja'"
    if clave:
        sql += " AND clave=?"
        args.append(clave)
    if q:
        sql += " AND (clave LIKE ? OR motivo LIKE ? OR responsable LIKE ? OR accion LIKE ?)"
        args += [f"%{q}%"] * 4
    filas = []
    for r in con.execute(sql + " ORDER BY fecha DESC, id DESC", args):
        d = dict(r)
        d["descripcion"] = CONTROLES.get(d["control"], d["control"])
        filas.append(d)
    return filas


def vigente(row, hoy=None):
    hoy = hoy or date.today().isoformat()
    return not row["vence"] or row["vence"] >= hoy


def activas(con):
    """{clave: {control: fila}} sólo con las excepciones no vencidas."""
    preparar(con)
    procesar_vencidas(con)
    out = {}
    for r in con.execute("SELECT * FROM excepciones"):
        if vigente(r):
            out.setdefault(r["clave"], {})[r["control"]] = dict(r)
    return out


def listar(con, clave=None):
    preparar(con)
    procesar_vencidas(con)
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
