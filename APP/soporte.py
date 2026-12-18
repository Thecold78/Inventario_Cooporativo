"""Inventario Cooporativo - soporte de sistemas operativos.

La aplicación no puede saber sola cuándo Microsoft deja de dar soporte: lo define el usuario,
sistema por sistema, en la pantalla "Soporte de sistemas" (tabla soporte_so, base local).
La lista de sistemas sale sola de las bajadas; los conocidos vienen precargados con las fechas
oficiales del ciclo de vida de Microsoft (verificadas el 18/12/2026) y se pueden cambiar.

Efectos:
- Fin de soporte vencido -> el sistema ya no recibe actualizaciones: Patch Manager no aplica
  (parches = "Sin actualizaciones": no es brecha ni pide licencia).
- Marca "SentinelOne no lo soporta" -> EDR = "No compatible": no pide licencia de EDR.
- Marca "Patch Manager no lo soporta" -> Parches = "No compatible": no pide licencia de parches.
- En los dos casos, si el equipo tiene el agente instalado, esa licencia es recuperable.
"""
import re
from datetime import date, datetime, timedelta

FUENTE_FECHAS = "https://learn.microsoft.com/lifecycle/products/"
VERIFICADO = "2026-12-18"

# grupo -> (fin de soporte 'aaaa-mm-dd' | 'indefinido', SentinelOne no lo soporta)
PRECARGA = {
    # Servidores
    "Windows Server 2003": ("2015-07-14", True),
    "Windows Server 2003 R2": ("2015-07-14", True),
    "Windows Server 2008": ("2020-01-14", True),
    "Windows Server 2008 R2": ("2020-01-14", True),
    "Windows Server 2012": ("2023-10-10", True),
    "Windows Server 2012 R2": ("2023-10-10", True),
    "Windows Server 2016": ("2027-01-12", False),
    "Windows Server 2019": ("2029-01-09", False),
    "Windows Server 2022": ("2031-10-14", False),
    "Windows Server 2025": ("2034-11-14", False),
    # Estaciones
    "Windows XP": ("2014-04-08", True),
    "Windows Vista": ("2017-04-11", True),
    "Windows 7": ("2020-01-14", False),
    "Windows 8": ("2016-01-12", False),
    "Windows 8.1": ("2023-01-10", False),
    "Windows 10": ("2025-10-14", False),
    "Windows 10 LTSB 2016": ("2026-10-13", False),
    "Windows 10 LTSC 2019": ("2029-01-09", False),
    "Windows 10 LTSC 2021": ("2027-01-12", False),
    "Windows 10 IoT LTSC 2021": ("2032-01-13", False),
    "Windows 11": ("indefinido", False),
    "Windows 11 LTSC 2024": ("2034-10-10", False),
}
LTSC_BUILD = {"14393": "LTSB 2016", "17763": "LTSC 2019", "19044": "LTSC 2021", "26100": "LTSC 2024"}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS soporte_so (
    grupo TEXT PRIMARY KEY,       -- sistema operativo agrupado (ej. Windows Server 2016)
    fin TEXT,                     -- aaaa-mm-dd, 'indefinido' o NULL (sin definir)
    s1_no INTEGER DEFAULT 0,      -- 1 = SentinelOne no lo soporta
    patch_no INTEGER DEFAULT 0,   -- 1 = Patch Manager no lo soporta
    nota TEXT,
    origen TEXT,                  -- 'precargado' o 'usuario'
    actualizado TEXT,
    responsable TEXT
);
"""


def preparar(con):
    con.executescript(ESQUEMA)
    if "patch_no" not in {r[1] for r in con.execute("PRAGMA table_info(soporte_so)")}:   # base de la versión 0.20
        con.execute("ALTER TABLE soporte_so ADD COLUMN patch_no INTEGER DEFAULT 0")


def grupo(so, familia, version=None):
    """Grupo de soporte: la familia de sistema, separando las ediciones LTSC/LTSB de Windows 10/11 (otro ciclo de vida)."""
    if not so or familia in ("Sin dato",):
        return None
    s = so.lower()
    m = re.search(r"windows\s*(10|11)\b", s)
    if m and re.search(r"ltsc|ltsb", s):
        anio = re.search(r"(?:ltsc|ltsb)\s*(20\d\d)", s)
        if anio:
            nombre = ("LTSB " if "ltsb" in s else "LTSC ") + anio.group(1)
        else:
            build = re.search(r"\((\d{5})\)|\.(\d{5})", version or "")
            nombre = LTSC_BUILD.get(next((g for g in build.groups() if g), ""), "LTSC") if build else "LTSC"
        iot = "IoT " if "iot" in s else ""
        return f"Windows {m.group(1)} {iot}{nombre}"
    if familia == "Windows Server (otro)" and "or later" in s:
        y = re.search(r"(20\d\d)", s)
        return f"Windows Server {y.group(1)} o posterior (vCenter)" if y else familia
    return familia


def asegurar_grupos(con, grupos):
    """Agrega a la tabla los sistemas nuevos que aparecen en las bajadas (precargados si se conocen)."""
    preparar(con)
    existentes = {r[0] for r in con.execute("SELECT grupo FROM soporte_so")}
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    for g in sorted(set(grupos) - existentes - {None}):
        fin, s1_no = PRECARGA.get(g, (None, False))
        con.execute("INSERT INTO soporte_so (grupo, fin, s1_no, nota, origen, actualizado) VALUES (?,?,?,?,?,?)",
                    (g, fin, int(s1_no), f"Microsoft, verificado el {VERIFICADO}" if fin else None,
                     "precargado" if fin else None, ahora))


def tabla(con):
    preparar(con)
    return {r["grupo"]: dict(r) for r in con.execute("SELECT * FROM soporte_so")}


def estado(fila, cfg, hoy=None):
    """(estado, fin) para un grupo: Con soporte, Por vencer, Sin soporte o Sin definir."""
    if not fila or not fila.get("fin"):
        return "Sin definir", None
    if fila["fin"] == "indefinido":
        return "Con soporte", None
    hoy = hoy or date.today()
    try:
        fin = date.fromisoformat(fila["fin"])
    except ValueError:
        return "Sin definir", None
    if fin < hoy:
        return "Sin soporte", fila["fin"]
    if fin <= hoy + timedelta(days=cfg.get("dias_soporte_por_vencer", 180)):
        return "Por vencer", fila["fin"]
    return "Con soporte", fila["fin"]


def guardar(con, grupo_, fin, s1_no, nota="", responsable="", patch_no=False):
    preparar(con)
    fin = (fin or "").strip()
    if fin and fin != "indefinido":
        date.fromisoformat(fin)
    con.execute("""INSERT INTO soporte_so (grupo, fin, s1_no, patch_no, nota, origen, actualizado, responsable) VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(grupo) DO UPDATE SET fin=excluded.fin, s1_no=excluded.s1_no, patch_no=excluded.patch_no,
                   nota=excluded.nota, origen='usuario', actualizado=excluded.actualizado, responsable=excluded.responsable""",
                (grupo_, fin or None, int(bool(s1_no)), int(bool(patch_no)), (nota or "").strip() or None, "usuario",
                 datetime.now().strftime("%Y-%m-%d %H:%M"), (responsable or "").strip() or None))
    con.commit()


def listar(con, cfg):
    """Filas para la pantalla: cada sistema con su definición y cuántos equipos tiene."""
    preparar(con)
    cuenta = {r["so_grupo"]: dict(r) for r in con.execute("""
        SELECT so_grupo, COUNT(*) total, SUM(parque=1) parque, SUM(categoria='Servidor') srv, SUM(categoria='Estación') est,
               SUM(en_s1=1) con_s1, SUM(en_patch=1) con_patch
        FROM equipos WHERE so_grupo IS NOT NULL GROUP BY so_grupo""")}
    out = []
    for g, f in tabla(con).items():
        est, fin = estado(f, cfg)
        c = cuenta.get(g, {})
        out.append({**f, "estado": est, "fin_fecha": fin, "total": c.get("total", 0), "parque": c.get("parque") or 0,
                    "srv": c.get("srv") or 0, "est": c.get("est") or 0, "con_s1": c.get("con_s1") or 0,
                    "con_patch": c.get("con_patch") or 0})
    orden = {"Sin definir": 0, "Sin soporte": 1, "Por vencer": 2, "Con soporte": 3}
    return sorted(out, key=lambda x: (x["total"] == 0, orden[x["estado"]], -x["parque"], x["grupo"]))
