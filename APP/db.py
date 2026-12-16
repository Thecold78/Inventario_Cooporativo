"""Inventario Cooporativo - acceso a la base SQLite y configuración."""
import json
import os
import sqlite3
from pathlib import Path

VERSION = "0.3.0"

BASE = Path(__file__).resolve().parent.parent          # D:\Inventario_cooporativo
RAW = Path(os.environ.get("INVENTARIO_RAW", BASE / "raw"))
DB_PATH = Path(os.environ.get("INVENTARIO_DB", BASE / "DATABASE" / "inventario.db"))
DB_DIR = DB_PATH.parent
BAK_PATH = DB_PATH.with_suffix(".bak")
CONFIG_PATH = BASE / "config.json"

CONFIG_DEFECTO = {
    "puerto": 8001,
    "dias_sin_contacto": 30,
    "dias_ad_inactivo": 90,
    "controles_esperados": {
        "Servidor": ["EDR", "Parches", "Alerta", "Backup"],
        "Estación": ["EDR", "Parches"],
        "Sin clasificar": [],
    },
    "backup_solo_virtuales": True,
    "controles_vm_apagada": ["Backup"],
    "excluir_plantillas_vcenter": True,
}

# Fuentes conocidas: clave interna -> (nombre visible, función)
FUENTES = {
    "ad":      ("Active Directory", "Inventario de dominio"),
    "vcenter": ("vCenter",          "Virtualización"),
    "s1":      ("SentinelOne",      "EDR / antivirus"),
    "patch":   ("Patch Manager",    "Parches"),
    "nagios":  ("Nagios",           "Monitoreo y alertas"),
    "veeam":   ("Veeam",            "Backup"),
}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS registros (
    id INTEGER PRIMARY KEY,
    fuente TEXT NOT NULL,
    clave TEXT NOT NULL,          -- clave final del equipo (ya resuelta)
    clave_origen TEXT,            -- clave calculada sólo con el nombre de esta fuente
    nombre TEXT,                  -- nombre tal cual viene en la bajada
    uuid TEXT,
    serie TEXT,
    ip TEXT,
    so TEXT,
    tipo TEXT,
    grupo TEXT,
    ultimo_contacto TEXT,         -- ISO yyyy-mm-dd HH:MM
    estado TEXT,
    detalle TEXT                  -- JSON con campos propios de la fuente
);
CREATE INDEX IF NOT EXISTS ix_reg_clave ON registros(clave);
CREATE INDEX IF NOT EXISTS ix_reg_fuente ON registros(fuente);

CREATE TABLE IF NOT EXISTS equipos (
    clave TEXT PRIMARY KEY,
    nombre TEXT,
    categoria TEXT,
    virtual INTEGER,
    so TEXT,
    ip TEXT,
    en_ad INTEGER, en_vcenter INTEGER, en_s1 INTEGER,
    en_patch INTEGER, en_nagios INTEGER, en_veeam INTEGER,
    edr TEXT, parches TEXT, alerta TEXT, backup TEXT,
    ad_estado TEXT,
    ultimo_contacto TEXT,
    duplicado INTEGER,
    dup_detalle TEXT,
    faltantes TEXT,               -- controles esperados que no están
    problemas TEXT,               -- controles presentes pero con problema
    fuera_inventario INTEGER,
    cant_fuentes INTEGER,
    vm_estado TEXT                -- Encendida / Apagada / Suspendida (vCenter)
);

CREATE TABLE IF NOT EXISTS importaciones (
    fuente TEXT PRIMARY KEY,
    archivo TEXT,
    tamano INTEGER,
    mtime REAL,
    filas INTEGER,
    importado_en TEXT,
    avisos TEXT
);
"""


def cargar_config() -> dict:
    cfg = dict(CONFIG_DEFECTO)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def conectar() -> sqlite3.Connection:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(ESQUEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(equipos)")}
    if "vm_estado" not in cols:   # base creada con una versión anterior
        con.execute("ALTER TABLE equipos ADD COLUMN vm_estado TEXT")
    return con
