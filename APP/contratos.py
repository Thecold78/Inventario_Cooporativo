"""Inventario Cooporativo - licencias contratadas (se cargan a mano desde la pantalla).

Se guardan en la base local (DATABASE), no en GitHub. Con ellas el reporte compara
contratadas contra en uso y contra lo que necesita el parque, y avisa si se agotan.
"""
from datetime import datetime

# Cómo cuenta cada herramienta sus licencias
TIPOS = {
    "Patch Manager": ["Estaciones", "Servidores"],
    "SentinelOne": ["Total"],
}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS contratos (
    herramienta TEXT NOT NULL,
    tipo TEXT NOT NULL,
    contratadas INTEGER,
    en_uso_consola INTEGER,       -- lo que muestra la consola (opcional)
    actualizado TEXT,
    PRIMARY KEY (herramienta, tipo)
);
"""


def preparar(con):
    con.executescript(ESQUEMA)


def _entero(v):
    try:
        v = str(v).strip().replace(".", "").replace(",", "")
        return int(v) if v else None
    except ValueError:
        return None


def guardar(con, herramienta, tipo, contratadas, en_uso_consola=None):
    if herramienta not in TIPOS or tipo not in TIPOS[herramienta]:
        raise ValueError(f"tipo desconocido: {herramienta} / {tipo}")
    preparar(con)
    con.execute("INSERT OR REPLACE INTO contratos VALUES (?,?,?,?,?)",
                (herramienta, tipo, _entero(contratadas), _entero(en_uso_consola),
                 datetime.now().strftime("%Y-%m-%d %H:%M")))
    con.commit()


def leer(con):
    preparar(con)
    return {(r["herramienta"], r["tipo"]): dict(r) for r in con.execute("SELECT * FROM contratos")}
