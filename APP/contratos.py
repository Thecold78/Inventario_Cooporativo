"""Inventario Cooporativo - licencias contratadas, cargadas desde la pantalla.

Cada línea es un producto del contrato: herramienta (SentinelOne / Patch Manager), nombre
del producto tal como figura en el contrato, alcance (Estaciones, Servidores o Todos),
cantidad contratada y, opcional, lo que muestra la consola. Se guardan en la base local
(DATABASE), no en GitHub.
"""
from datetime import datetime

HERRAMIENTAS = ["SentinelOne", "Patch Manager"]
ALCANCES = ["Estaciones", "Servidores", "Todos"]

ESQUEMA = """
CREATE TABLE IF NOT EXISTS licencias (
    id INTEGER PRIMARY KEY,
    herramienta TEXT NOT NULL,
    producto TEXT,
    alcance TEXT NOT NULL,
    contratadas INTEGER,
    en_uso_consola INTEGER,
    actualizado TEXT
);
"""


def preparar(con):
    con.executescript(ESQUEMA)
    # Migración desde la versión 0.10 (tabla contratos con tipos fijos)
    viejo = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='contratos'").fetchone()
    if viejo and not con.execute("SELECT COUNT(*) FROM licencias").fetchone()[0]:
        for r in con.execute("SELECT * FROM contratos WHERE contratadas IS NOT NULL").fetchall():
            alcance = r["tipo"] if r["tipo"] in ALCANCES else "Todos"
            con.execute("INSERT INTO licencias (herramienta, producto, alcance, contratadas, en_uso_consola, actualizado) "
                        "VALUES (?,?,?,?,?,?)", (r["herramienta"], f"{r['herramienta']} {r['tipo'].lower()}", alcance,
                                                 r["contratadas"], r["en_uso_consola"], r["actualizado"]))
        con.execute("DROP TABLE contratos")
        con.commit()


def _entero(v):
    try:
        v = str(v if v is not None else "").strip().replace(".", "").replace(",", "")
        return int(v) if v else None
    except ValueError:
        return None


def _validar(herramienta, alcance):
    if herramienta not in HERRAMIENTAS:
        raise ValueError(f"herramienta desconocida: {herramienta}")
    if alcance not in ALCANCES:
        raise ValueError(f"alcance desconocido: {alcance}")


def agregar(con, herramienta, producto, alcance, contratadas, en_uso_consola=None):
    _validar(herramienta, alcance)
    preparar(con)
    con.execute("INSERT INTO licencias (herramienta, producto, alcance, contratadas, en_uso_consola, actualizado) "
                "VALUES (?,?,?,?,?,?)", (herramienta, (producto or "").strip() or None, alcance, _entero(contratadas),
                                         _entero(en_uso_consola), datetime.now().strftime("%Y-%m-%d %H:%M")))
    con.commit()


def actualizar(con, lic_id, herramienta, producto, alcance, contratadas, en_uso_consola=None):
    _validar(herramienta, alcance)
    preparar(con)
    con.execute("UPDATE licencias SET herramienta=?, producto=?, alcance=?, contratadas=?, en_uso_consola=?, actualizado=? "
                "WHERE id=?", (herramienta, (producto or "").strip() or None, alcance, _entero(contratadas),
                               _entero(en_uso_consola), datetime.now().strftime("%Y-%m-%d %H:%M"), int(lic_id)))
    con.commit()


def borrar(con, lic_id):
    preparar(con)
    con.execute("DELETE FROM licencias WHERE id=?", (int(lic_id),))
    con.commit()


def listar(con):
    preparar(con)
    orden = {h: i for i, h in enumerate(HERRAMIENTAS)}
    filas = [dict(r) for r in con.execute("SELECT * FROM licencias")]
    return sorted(filas, key=lambda r: (orden.get(r["herramienta"], 9), ALCANCES.index(r["alcance"]), r["id"]))
