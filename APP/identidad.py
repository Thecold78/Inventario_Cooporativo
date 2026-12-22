"""Inventario Cooporativo - quién usa la aplicación y qué puede hacer (modo servidor).

En la PC (modo local) no hay usuarios: quien abre la app puede todo, como siempre.

En el servidor, la app escucha sólo en 127.0.0.1 detrás de IIS. IIS autentica al usuario con Windows (AD),
deja pasar sólo a los grupos autorizados y le pasa a la app quién es en la cabecera X-Inventario-Usuario
(la regla de IIS la pisa siempre: un navegador no puede inventarla). Con eso la app decide el perfil:

- Gestión: miembro del grupo de gestión (o listado en usuarios_gestion). Ve, exporta, registra y edita.
- Consulta: el resto de los que IIS dejó pasar (o miembro del grupo de consulta, si se configura). Sólo ve y exporta.

La pertenencia a grupos se consulta a AD (incluye grupos anidados) y se guarda unos minutos.
Si AD no responde, el usuario entra como Consulta: nunca se da más permiso por un error.
"""
import os
import re
import subprocess
import threading
import time

import db

DEFECTO = {"activo": False, "cabecera": "X-Inventario-Usuario",
           "grupo_gestion": "GG-Inventario-Gestion", "grupo_consulta": "",
           "usuarios_gestion": [], "minutos_cache": 10}

_cache = {}
_lock = threading.Lock()
# Para pruebas: función (usuario, grupo) -> bool que reemplaza la consulta a AD
RESOLVER = None


def config():
    cfg = dict(DEFECTO)
    cfg.update(db.cargar_config().get("servidor") or {})
    if os.environ.get("INVENTARIO_SERVIDOR") == "1":
        cfg["activo"] = True
    return cfg


def activo():
    return bool(config()["activo"])


def normalizar(usuario):
    """'vital\\\\jperez' / 'jperez@vital.com.ar' -> 'VITAL\\\\jperez' o 'jperez'. Vacío -> None."""
    u = (usuario or "").strip()
    if not u:
        return None
    if "\\" in u:
        dom, nom = u.split("\\", 1)
        return f"{dom.upper()}\\{nom}"
    return u


def _sam(usuario):
    u = usuario.split("\\", 1)[-1]
    return u.split("@", 1)[0]


def _en_grupo_ad(usuario, grupo):
    """¿El usuario es miembro (directo o anidado) del grupo? Consulta AD con la cuenta de la app (sólo lectura)."""
    sam, g = _sam(usuario), grupo.split("\\", 1)[-1]
    if not re.fullmatch(r"[\w.\- $]+", sam) or not re.fullmatch(r"[\w.\- ]+", g):
        return False
    ps = ("$g=([ADSISearcher]'(&(objectCategory=group)(sAMAccountName={g}))').FindOne();"
          "if(-not $g){'NOGRUPO';exit};"
          "$dn=$g.Properties['distinguishedname'][0];"
          "$u=([ADSISearcher]\"(&(sAMAccountName={u})(memberOf:1.2.840.113556.1.4.1941:=$dn))\").FindOne();"
          "if($u){'SI'}else{'NO'}").replace("{g}", g).replace("{u}", sam)
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, text=True, timeout=20)
    salida = (r.stdout or "").strip()
    if salida not in ("SI", "NO"):
        raise RuntimeError(f"AD no respondió para el grupo {g}: {salida or r.stderr.strip()[:200]}")
    return salida == "SI"


def en_grupo(usuario, grupo):
    if not grupo:
        return False
    clave = (usuario.lower(), grupo.lower())
    minutos = config()["minutos_cache"]
    with _lock:
        c = _cache.get(clave)
        if c and time.time() - c[1] < minutos * 60:
            return c[0]
    try:
        r = RESOLVER(usuario, grupo) if RESOLVER else _en_grupo_ad(usuario, grupo)
    except Exception:  # noqa - AD no respondió: no se da permiso de gestión
        return False
    with _lock:
        _cache[clave] = (r, time.time())
    return r


def limpiar_cache():
    with _lock:
        _cache.clear()


def perfil(usuario):
    """'gestion', 'consulta' o None (sin acceso)."""
    cfg = config()
    if not usuario:
        return None
    lista = {u.lower() for u in cfg.get("usuarios_gestion") or []}
    if usuario.lower() in lista or _sam(usuario).lower() in lista:
        return "gestion"
    if en_grupo(usuario, cfg.get("grupo_gestion")):
        return "gestion"
    if cfg.get("grupo_consulta"):
        return "consulta" if en_grupo(usuario, cfg["grupo_consulta"]) else None
    return "consulta"   # IIS ya restringe quién llega
