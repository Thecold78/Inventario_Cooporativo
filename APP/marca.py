"""Inventario Cooporativo - personalización: logo de la organización.

El logo se guarda junto a la base (DATABASE\\marca\\): sobrevive a las actualizaciones, entra en el backup de la
base y no viaja a GitHub. Se acepta PNG, JPG, WEBP o SVG de hasta 1 MB, reconocidos por su contenido (no por la
extensión). Se reemplaza subiendo otro o se quita para volver al ícono original.
"""
import json
import re
from datetime import datetime

import db

MAX_BYTES = 1024 * 1024
TIPOS = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "svg": "image/svg+xml"}


class LogoInvalido(ValueError):
    pass


def carpeta():
    return db.DB_DIR / "marca"


def _tipo(datos: bytes):
    if datos.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if datos.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "webp"
    cabeza = datos[:4096].lstrip(b"\xef\xbb\xbf").lstrip().lower()
    if (cabeza.startswith(b"<svg") or cabeza.startswith(b"<?xml")) and b"<svg" in datos[:8192].lower():
        texto = datos.decode("utf-8", errors="replace").lower()
        # un logo no necesita código: se rechaza un SVG con scripts o eventos
        if re.search(r"<script|\bon[a-z]+\s*=|javascript:|<foreignobject", texto):
            raise LogoInvalido("El SVG contiene código (scripts o eventos). Exportalo como imagen simple o usá PNG.")
        return "svg"
    return None


def guardar(datos: bytes, responsable=None, fondo_claro=False):
    if not datos:
        raise LogoInvalido("No se recibió ningún archivo.")
    if len(datos) > MAX_BYTES:
        raise LogoInvalido(f"El archivo pesa {len(datos) // 1024} KB: el máximo es 1024 KB.")
    tipo = _tipo(datos)
    if not tipo:
        raise LogoInvalido("Formato no admitido: usá PNG, JPG, WEBP o SVG.")
    d = carpeta()
    d.mkdir(parents=True, exist_ok=True)
    for viejo in d.glob("logo.*"):
        viejo.unlink()
    (d / f"logo.{tipo}").write_bytes(datos)
    meta = {"tipo": tipo, "bytes": len(datos), "fondo_claro": bool(fondo_claro),
            "actualizado": datetime.now().strftime("%Y-%m-%d %H:%M"), "responsable": (responsable or "").strip() or None}
    (d / "marca.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


def guardar_fondo(fondo_claro, responsable=None):
    m = meta()
    if not m:
        return None
    m["fondo_claro"] = bool(fondo_claro)
    m["actualizado"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    m["responsable"] = (responsable or "").strip() or m.get("responsable")
    (carpeta() / "marca.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    return m


def quitar():
    d = carpeta()
    for f in list(d.glob("logo.*")) + [d / "marca.json"]:
        if f.exists():
            f.unlink()


def archivo():
    """(ruta, tipo MIME) del logo actual, o (None, None)."""
    d = carpeta()
    for t, mime in TIPOS.items():
        f = d / f"logo.{t}"
        if f.exists():
            return f, mime
    return None, None


def meta():
    f, _ = archivo()
    if not f:
        return None
    try:
        m = json.loads((carpeta() / "marca.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        m = {"tipo": f.suffix[1:], "fondo_claro": False}
    m["version"] = int(f.stat().st_mtime)
    return m


# Tema de colores (0.32.5): "auto" sigue al sistema de cada PC; "oscuro" o "claro" lo fija para todos.
TEMAS = {"auto": "Automático (según Windows o el navegador de cada persona)", "oscuro": "Oscuro", "claro": "Claro"}


def tema():
    f = carpeta() / "tema.json"
    try:
        v = json.loads(f.read_text(encoding="utf-8")).get("tema")
    except (OSError, ValueError):
        v = None
    return v if v in TEMAS else "auto"


def guardar_tema(valor, responsable=None):
    if valor not in TEMAS:
        valor = "auto"
    d = carpeta()
    d.mkdir(parents=True, exist_ok=True)
    (d / "tema.json").write_text(json.dumps({"tema": valor, "actualizado": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                             "responsable": (responsable or "").strip() or None}, ensure_ascii=False), encoding="utf-8")
    return valor
