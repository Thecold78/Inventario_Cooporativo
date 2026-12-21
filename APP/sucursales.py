"""Inventario Cooporativo - sucursales y redes.

Cada equipo se ubica en una sucursal según su IP. El usuario asigna redes (CIDR) a sucursales en la
pantalla "Mapa de sucursales"; la aplicación detecta sola las redes /24 presentes en las bajadas.
- IP dentro de una red asignada -> esa sucursal (si cae en dos rangos, gana el más específico).
- IP que no cae en ninguna red asignada -> "Sin asignar".
- Equipo sin IP en ninguna bajada -> "Sin IP".
Se guarda sólo en la base local (tabla sucursales_red).
"""
import ipaddress
import re
from datetime import datetime

SIN_ASIGNAR = "Sin asignar"
SIN_IP = "Sin IP"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS sucursales_red (
    red TEXT PRIMARY KEY,         -- CIDR normalizado, ej. 192.168.6.0/24
    sucursal TEXT NOT NULL,
    nota TEXT,
    actualizado TEXT,
    responsable TEXT
);
"""


def preparar(con):
    con.executescript(ESQUEMA)


def primera_ip(texto):
    """La primera IPv4 válida de un campo (algunas herramientas informan varias separadas por coma)."""
    for parte in re.split(r"[,;\s]+", str(texto or "")):
        try:
            ip = ipaddress.ip_address(parte.strip())
            if ip.version == 4 and not ip.is_loopback and not ip.is_link_local and str(ip) != "0.0.0.0":
                return ip
        except ValueError:
            continue
    return None


def red24(texto):
    ip = primera_ip(texto)
    return str(ipaddress.ip_network(f"{ip}/24", strict=False)) if ip else None


def normalizar(red):
    """'192.168.6.' / '192.168.6.0' / '192.168.6.0/24' / '192.168.6.x' -> '192.168.6.0/24'."""
    s = (red or "").strip().replace("x", "0").replace("*", "0")
    if not s:
        raise ValueError("red vacía")
    if "/" not in s:
        s = s.rstrip(".")
        partes = s.split(".")
        s = ".".join(partes + ["0"] * (4 - len(partes))) + "/" + str(8 * min(len(partes), 3) if len(partes) < 4 else 24)
    return str(ipaddress.ip_network(s, strict=False))


def reglas(con):
    preparar(con)
    out = []
    for r in con.execute("SELECT red, sucursal FROM sucursales_red"):
        try:
            out.append((ipaddress.ip_network(r["red"]), r["sucursal"]))
        except ValueError:
            continue
    return sorted(out, key=lambda x: -x[0].prefixlen)   # el rango más específico primero


def sucursal(ip_texto, regl):
    ip = primera_ip(ip_texto)
    if not ip:
        return SIN_IP
    return next((nombre for red, nombre in regl if ip in red), SIN_ASIGNAR)


def guardar(con, red, nombre, nota="", responsable=""):
    preparar(con)
    red = normalizar(red)
    nombre = (nombre or "").strip()
    if not nombre:
        con.execute("DELETE FROM sucursales_red WHERE red=?", (red,))
    else:
        con.execute("""INSERT INTO sucursales_red (red, sucursal, nota, actualizado, responsable) VALUES (?,?,?,?,?)
                       ON CONFLICT(red) DO UPDATE SET sucursal=excluded.sucursal, nota=excluded.nota,
                       actualizado=excluded.actualizado, responsable=excluded.responsable""",
                    (red, nombre, (nota or "").strip() or None, datetime.now().strftime("%Y-%m-%d %H:%M"),
                     (responsable or "").strip() or None))
    con.commit()
    return red


def redes(con):
    """Redes /24 detectadas en los equipos + rangos definidos a mano, con equipos y sucursal asignada."""
    preparar(con)
    regl = reglas(con)
    definidas = {r["red"]: dict(r) for r in con.execute("SELECT * FROM sucursales_red")}
    cuenta = {}
    for r in con.execute("SELECT ip, parque, sucursal FROM equipos WHERE ip IS NOT NULL AND ip <> ''"):
        n = red24(r["ip"])
        if n:
            c = cuenta.setdefault(n, {"equipos": 0, "parque": 0})
            c["equipos"] += 1
            c["parque"] += r["parque"] or 0
    out = []
    for n in sorted(set(cuenta) | set(definidas), key=lambda x: ipaddress.ip_network(x)):
        d = definidas.get(n)
        heredada, rango = None, None
        if not d:   # puede estar cubierta por un rango más grande (ej. /16)
            net = ipaddress.ip_network(n)
            rango, heredada = next(((str(red), nombre) for red, nombre in regl if red.version == 4 and net.subnet_of(red)), (None, None))
        out.append({"red": n, "equipos": cuenta.get(n, {}).get("equipos", 0), "parque": cuenta.get(n, {}).get("parque", 0),
                    "sucursal": d["sucursal"] if d else None, "por_rango": heredada, "rango": rango,
                    "nota": d["nota"] if d else None, "actualizado": d["actualizado"] if d else None,
                    "responsable": d["responsable"] if d else None, "manual": bool(d) and n not in cuenta,
                    "cubre": [] })
    for r in out:   # en cada rango, cuántas redes detectadas quedan cubiertas por él
        if r["sucursal"]:
            r["cubre"] = [x["red"] for x in out if x["rango"] == r["red"]]
    return out


def nombres(con):
    import unicodedata
    preparar(con)
    alfa = lambda s: unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()  # noqa: E731
    return sorted((r[0] for r in con.execute("SELECT DISTINCT sucursal FROM sucursales_red")), key=alfa)


def renombrar(con, viejo, nuevo, responsable=""):
    """Cambia el nombre de una sucursal en todas sus redes. Si el nombre nuevo ya existe, las une. Devuelve cuántas redes cambió."""
    preparar(con)
    viejo, nuevo = (viejo or "").strip(), (nuevo or "").strip()
    if not viejo or not nuevo or viejo == nuevo:
        return 0
    n = con.execute("UPDATE sucursales_red SET sucursal=?, actualizado=?, responsable=COALESCE(?, responsable) WHERE sucursal=?",
                    (nuevo, datetime.now().strftime("%Y-%m-%d %H:%M"), (responsable or "").strip() or None, viejo)).rowcount
    con.commit()
    return n


def quitar(con, red):
    """Quita la asignación de una red o rango. Devuelve la red normalizada."""
    preparar(con)
    red = normalizar(red)
    con.execute("DELETE FROM sucursales_red WHERE red=?", (red,))
    con.commit()
    return red


class YaExiste(ValueError):
    def __init__(self, red, sucursal):
        super().__init__(f"{red} ya está creada (asignada a {sucursal})")
        self.red, self.sucursal = red, sucursal


def agregar(con, red, nombre, nota="", responsable=""):
    """Alta de una red o rango nuevo: si ya existe (aunque se escriba distinto), no la toca y avisa."""
    preparar(con)
    red = normalizar(red)
    if not (nombre or "").strip():
        raise ValueError("falta el nombre de la sucursal")
    previa = con.execute("SELECT sucursal FROM sucursales_red WHERE red=?", (red,)).fetchone()
    if previa:
        raise YaExiste(red, previa[0])
    return guardar(con, red, nombre, nota, responsable)
