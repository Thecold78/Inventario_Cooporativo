"""Inventario Cooporativo - quién usa la aplicación y qué puede hacer (modo servidor).

En la PC (modo local) no hay usuarios: quien abre la app puede todo, como siempre.

En el servidor, la app escucha sólo en 127.0.0.1 detrás de IIS. IIS autentica al usuario con Windows (AD) y le pasa
a la app quién es en la cabecera X-Inventario-Usuario (la regla de IIS la pisa siempre: un navegador no puede
inventarla). La app decide el perfil:

  Consulta       ve todas las pantallas y exporta.
  Gestión        además registra acciones, bajas y estados, edita sucursales, soporte y licencias, e importa.
  Administrador  además maneja la Configuración: quién accede (Accesos) y el logo.

Quién tiene cada perfil:
  1. Administradores de respaldo: config.json -> servidor -> administradores_respaldo (grupos y usuarios). Sólo los
     cambia quien administra el servidor. Siempre son Administrador, aunque se borre todo desde la pantalla.
  2. Pantalla Accesos (tabla `accesos` en la base): grupos de AD o usuarios con un perfil.
  3. Compatibilidad: grupo_gestion / grupo_consulta / usuarios_gestion de config.json, si se completaron.
  Si una persona entra por varias vías, vale el perfil más alto. Si no entra por ninguna: sin acceso.

Los grupos de la persona se piden a AD en una sola consulta (grupos de seguridad, incluidos los anidados) y se
recuerdan unos minutos. Si AD no responde, sólo cuentan los usuarios cargados por nombre: nunca se da más permiso
por un error.
"""
import os
import re
import subprocess
import threading
import time
from datetime import datetime

import db

PERFILES = ["consulta", "gestion", "administrador"]
NOMBRE_PERFIL = {"consulta": "Consulta", "gestion": "Gestión", "administrador": "Administrador"}
RANGO = {p: i for i, p in enumerate(PERFILES)}

DEFECTO = {"activo": False, "cabecera": "X-Inventario-Usuario",
           "administradores_respaldo": {"grupos": [], "usuarios": []},
           "grupo_gestion": "", "grupo_consulta": "", "usuarios_gestion": [], "minutos_cache": 10}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS accesos (
    id INTEGER PRIMARY KEY,
    tipo TEXT NOT NULL,             -- 'grupo' o 'usuario'
    nombre TEXT NOT NULL,           -- nombre del grupo o usuario de AD (sin dominio)
    perfil TEXT NOT NULL,           -- consulta, gestion, administrador
    agregado TEXT NOT NULL,
    responsable TEXT,
    nota TEXT,
    UNIQUE(tipo, nombre)
);
CREATE TABLE IF NOT EXISTS accesos_historial (
    id INTEGER PRIMARY KEY,
    fecha TEXT NOT NULL,
    movimiento TEXT NOT NULL,       -- Agregado, Cambiado, Quitado
    tipo TEXT, nombre TEXT, perfil TEXT, perfil_anterior TEXT,
    responsable TEXT, detalle TEXT
);
"""

_cache = {}
_lock = threading.Lock()
# Para pruebas: RESOLVER(usuario) -> conjunto de nombres de grupos; EXISTE(tipo, nombre) -> True/False/None
RESOLVER = None
EXISTE = None


class AccesoInvalido(ValueError):
    pass


def config():
    cfg = dict(DEFECTO)
    cfg.update(db.cargar_config().get("servidor") or {})
    if os.environ.get("INVENTARIO_SERVIDOR") == "1":
        cfg["activo"] = True
    return cfg


def activo():
    return bool(config()["activo"])


def preparar(con):
    con.executescript(ESQUEMA)


def ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def normalizar(usuario):
    """'vital\\\\jperez' -> 'VITAL\\\\jperez'. Vacío -> None."""
    u = (usuario or "").strip()
    if not u:
        return None
    if "\\" in u:
        dom, nom = u.split("\\", 1)
        return f"{dom.upper()}\\{nom}"
    return u


def corto(nombre):
    """Nombre sin dominio ni @dominio, en minúsculas, para comparar."""
    n = (nombre or "").strip().split("\\", 1)[-1]
    return n.split("@", 1)[0].strip().lower()


_NOMBRE_OK = re.compile(r"^[\w.\- $&()]{1,120}$")


def _ps(script):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, text=True, timeout=25)
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def _grupos_ad(usuario):
    """Todos los grupos de seguridad del usuario (directos y anidados) en una sola consulta a AD."""
    sam = corto(usuario)
    if not _NOMBRE_OK.match(sam):
        return set()
    script = ("$r=([ADSISearcher]'(&(objectCategory=person)(objectClass=user)(sAMAccountName=" + sam + "))').FindOne();"
              "if(-not $r){'#SINUSUARIO';exit};$e=$r.GetDirectoryEntry();$e.RefreshCache(@('tokenGroups'));"
              "foreach($b in $e.Properties['tokenGroups']){try{(New-Object System.Security.Principal.SecurityIdentifier($b,0))"
              ".Translate([System.Security.Principal.NTAccount]).Value}catch{}};'#FIN'")
    cod, out, err = _ps(script)
    lineas = [l.strip() for l in out.splitlines() if l.strip()]
    if "#SINUSUARIO" in lineas:
        return set()
    if "#FIN" not in lineas:
        raise RuntimeError(f"AD no respondió: {err[:200]}")
    return {corto(l) for l in lineas if not l.startswith("#")}


def grupos_de(usuario):
    clave = corto(usuario)
    minutos = config()["minutos_cache"]
    with _lock:
        c = _cache.get(clave)
        if c and time.time() - c[1] < minutos * 60:
            return c[0]
    try:
        g = {corto(x) for x in (RESOLVER(usuario) if RESOLVER else _grupos_ad(usuario))}
    except Exception:  # noqa - AD no respondió: sin grupos (sólo cuentan los usuarios por nombre)
        return set()
    with _lock:
        _cache[clave] = (g, time.time())
    return g


def limpiar_cache():
    with _lock:
        _cache.clear()


def existe_en_ad(tipo, nombre):
    """True / False si AD respondió; None si no se pudo verificar (por ejemplo, en la PC fuera del dominio)."""
    if EXISTE:
        return EXISTE(tipo, nombre)
    n = corto(nombre)
    if not _NOMBRE_OK.match(n):
        return False
    filtro = ("(&(objectCategory=group)(sAMAccountName=%s))" if tipo == "grupo"
              else "(&(objectCategory=person)(objectClass=user)(sAMAccountName=%s))")
    try:
        cod, out, err = _ps("$r=([ADSISearcher]'" + (filtro % n) + "').FindOne();if($r){'SI'}else{'NO'}")
    except Exception:  # noqa - sin PowerShell o sin dominio
        return None
    ultima = out.splitlines()[-1].strip() if out else ""
    return {"SI": True, "NO": False}.get(ultima)


# ---------- reglas de acceso ----------

def _respaldo(cfg):
    r = cfg.get("administradores_respaldo") or {}
    return [corto(g) for g in r.get("grupos") or []], [corto(u) for u in r.get("usuarios") or []]


def respaldo(cfg=None):
    """Para mostrar en pantalla: [(tipo, nombre)] de los administradores de respaldo."""
    cfg = cfg or config()
    r = cfg.get("administradores_respaldo") or {}
    return [("grupo", g) for g in r.get("grupos") or []] + [("usuario", u) for u in r.get("usuarios") or []]


def listar(con):
    preparar(con)
    return [dict(r) for r in con.execute("SELECT * FROM accesos ORDER BY CASE perfil WHEN 'administrador' THEN 0 "
                                         "WHEN 'gestion' THEN 1 ELSE 2 END, tipo, nombre COLLATE NOCASE")]


def reglas(con, cfg=None):
    """Lista de (tipo, nombre_corto, perfil, origen) de todas las vías de acceso."""
    cfg = cfg or config()
    rs = []
    gr, us = _respaldo(cfg)
    rs += [("grupo", g, "administrador", "respaldo, config.json") for g in gr]
    rs += [("usuario", u, "administrador", "respaldo, config.json") for u in us]
    rs += [(a["tipo"], corto(a["nombre"]), a["perfil"], "Accesos") for a in listar(con)]
    if cfg.get("grupo_gestion"):
        rs.append(("grupo", corto(cfg["grupo_gestion"]), "gestion", "config.json"))
    if cfg.get("grupo_consulta"):
        rs.append(("grupo", corto(cfg["grupo_consulta"]), "consulta", "config.json"))
    rs += [("usuario", corto(u), "gestion", "config.json") for u in cfg.get("usuarios_gestion") or []]
    return rs


def evaluar(con, usuario, rs=None):
    """(perfil o None, motivo) para un usuario."""
    if not usuario:
        return None, "sin usuario"
    rs = reglas(con) if rs is None else rs
    u = corto(usuario)
    mejor, motivo = None, "no está en ningún grupo ni usuario con acceso"
    grupos = None
    for tipo, nombre, pf, origen in rs:
        if tipo == "usuario":
            coincide = nombre == u
        else:
            if grupos is None:
                grupos = grupos_de(usuario)
            coincide = nombre in grupos
        if coincide and (mejor is None or RANGO[pf] > RANGO[mejor]):
            mejor = pf
            motivo = f"{'usuario' if tipo == 'usuario' else 'grupo'} {nombre} → {NOMBRE_PERFIL[pf]} ({origen})"
    return mejor, motivo


def perfil(usuario, con=None):
    propio = con is None
    con = con or db.conectar()
    try:
        return evaluar(con, usuario)[0]
    finally:
        if propio:
            con.close()


def _historial(con, movimiento, tipo, nombre, perfil_, anterior, responsable, detalle=None):
    con.execute("INSERT INTO accesos_historial (fecha, movimiento, tipo, nombre, perfil, perfil_anterior, responsable, detalle) "
                "VALUES (?,?,?,?,?,?,?,?)", (ahora(), movimiento, tipo, nombre, perfil_, anterior, responsable, detalle))


def _sigue_admin(con, quien, rs):
    """En el servidor nadie puede quitarse a sí mismo el perfil de Administrador."""
    if not quien:
        return True   # modo local (sin usuarios)
    return evaluar(con, quien, rs)[0] == "administrador"


def guardar(con, tipo, nombre, perfil_, quien=None, nota=None):
    """Agrega o cambia el perfil de un grupo o usuario. Devuelve (movimiento, aviso)."""
    preparar(con)
    tipo = "grupo" if tipo == "grupo" else "usuario"
    nombre = (nombre or "").strip().split("\\", 1)[-1].split("@", 1)[0].strip()
    if not nombre or not _NOMBRE_OK.match(nombre):
        raise AccesoInvalido("Escribí el nombre del grupo o usuario tal como está en AD.")
    if perfil_ not in PERFILES:
        raise AccesoInvalido("Perfil desconocido.")
    nota = (nota or "").strip() or None
    previo = con.execute("SELECT * FROM accesos WHERE tipo=? AND lower(nombre)=lower(?)", (tipo, nombre)).fetchone()
    aviso = None
    if not previo:
        ok = existe_en_ad(tipo, nombre)
        if ok is False:
            raise AccesoInvalido(f"No existe en AD {'el grupo' if tipo == 'grupo' else 'el usuario'} «{nombre}». Revisá cómo está escrito.")
        if ok is None:
            aviso = "No se pudo verificar en AD (se guardó igual): revisá que el nombre sea exacto."
    # simular el cambio para no dejar a quien lo hace sin Administrador
    rs = [r for r in reglas(con) if not (r[0] == tipo and r[1] == corto(nombre) and r[3] == "Accesos")]
    rs.append((tipo, corto(nombre), perfil_, "Accesos"))
    if not _sigue_admin(con, quien, rs):
        raise AccesoInvalido("Con ese cambio perderías el perfil de Administrador. Pedíselo a otro administrador.")
    if previo:
        if previo["perfil"] == perfil_ and nota == previo["nota"]:
            return "Sin cambios", aviso
        con.execute("UPDATE accesos SET perfil=?, nota=?, responsable=? WHERE id=?", (perfil_, nota, quien, previo["id"]))
        _historial(con, "Cambiado", tipo, previo["nombre"], perfil_, previo["perfil"], quien, nota)
        mov = "Cambiado"
    else:
        con.execute("INSERT INTO accesos (tipo, nombre, perfil, agregado, responsable, nota) VALUES (?,?,?,?,?,?)",
                    (tipo, nombre, perfil_, ahora(), quien, nota))
        _historial(con, "Agregado", tipo, nombre, perfil_, None, quien, nota)
        mov = "Agregado"
    con.commit()
    return mov, aviso


def quitar(con, id_, quien=None):
    preparar(con)
    a = con.execute("SELECT * FROM accesos WHERE id=?", (id_,)).fetchone()
    if not a:
        return None
    rs = [r for r in reglas(con) if not (r[0] == a["tipo"] and r[1] == corto(a["nombre"]) and r[3] == "Accesos")]
    if not _sigue_admin(con, quien, rs):
        raise AccesoInvalido("Si quitás ese acceso perderías el perfil de Administrador. Pedíselo a otro administrador.")
    con.execute("DELETE FROM accesos WHERE id=?", (id_,))
    _historial(con, "Quitado", a["tipo"], a["nombre"], None, a["perfil"], quien)
    con.commit()
    return a["nombre"]


def historial(con, limite=200):
    preparar(con)
    return [dict(r) for r in con.execute("SELECT * FROM accesos_historial ORDER BY id DESC LIMIT ?", (limite,))]
