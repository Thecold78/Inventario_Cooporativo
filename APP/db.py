"""Inventario Cooporativo - acceso a la base SQLite y configuración."""
import json
import os
import sqlite3
from pathlib import Path

VERSION = "0.32.5"

BASE = Path(__file__).resolve().parent.parent          # D:\Inventario_cooporativo
RAW = Path(os.environ.get("INVENTARIO_RAW", BASE / "raw"))
DB_PATH = Path(os.environ.get("INVENTARIO_DB", BASE / "DATABASE" / "inventario.db"))
DB_DIR = DB_PATH.parent
BAK_PATH = DB_PATH.with_suffix(".bak")
CONFIG_PATH = Path(os.environ.get("INVENTARIO_CONFIG", BASE / "config.json"))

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
    "controles_vm_apagada": [],
    "dominios_propios": ["VITAL"],
    "dias_parque_activo": 90,
    "dias_historial": 90,
    "ou_sistema": {"linux": "Linux"},
    "ou_sin_uso": ["sin asignar"],
    "dias_uso_reciente": 7,
    "backup_rpo_horas": 24,
    "backup_rpo_critico_horas": 48,
    "backup_fallas_seguidas": 3,
    "backup_proxies": ["^MGCHBACKUP(0?[1-8])?$"],
    "dias_historial_backup": 120,
    "dias_soporte_por_vencer": 180,
    "nagios_solo_como_equipo": False,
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
    vm_estado TEXT,               -- Encendida / Apagada / Suspendida (vCenter)
    dominio TEXT,                 -- dominio informado (AD / SentinelOne / Patch Manager)
    en_dominio INTEGER,           -- 1 si el dominio está en dominios_propios
    activo INTEGER,               -- actividad dentro de dias_parque_activo o VM encendida
    parque INTEGER,               -- cuenta para el parque (activo y no es sólo un equipo de red)
    so_familia TEXT,
    obsoleto INTEGER,             -- 1 = registro viejo de un equipo físico reinstalado (misma serie)
    vigente TEXT,                 -- nombre vigente de ese equipo
    dias_sin_conexion INTEGER,    -- días desde la última conexión del registro viejo
    anteriores TEXT,              -- en el vigente: nombres viejos que siguen cargados
    vm_encendido TEXT,            -- último encendido de la VM (columna PowerOn de vCenter)
    a_cubrir TEXT,                -- Linux: controles no contemplados hoy (EDR, Parches)
    excluidos TEXT,               -- controles con estado declarado por infraestructura
    baja INTEGER,                 -- 1 = declarado dado de baja
    hostname TEXT,                -- nombre de equipo en el sistema operativo
    vm_nombre TEXT,               -- nombre de la VM en vCenter
    ou TEXT,                      -- OU de Active Directory (ruta legible)
    sin_uso INTEGER,              -- 1 = está en una OU de equipos sin asignar / en stock
    ultimo_usuario TEXT,          -- último usuario que inició sesión (SentinelOne; si no, Patch Manager)
    so_grupo TEXT,                -- sistema operativo agrupado para el soporte (ej. Windows Server 2016)
    soporte TEXT,                 -- Con soporte, Por vencer, Sin soporte, Sin definir
    soporte_fin TEXT,             -- fecha de fin de soporte (aaaa-mm-dd) si se definió
    s1_no_compat INTEGER,         -- 1 = SentinelOne no soporta su sistema (no pide licencia; si tiene agente, es recuperable)
    sin_parcheo INTEGER,          -- 1 = sistema sin soporte de Microsoft (Patch no pide licencia; si tiene agente, es recuperable)
    sucursal TEXT                 -- sucursal según la IP (pantalla Mapa de sucursales); Sin asignar / Sin IP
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


NUEVAS_COLUMNAS = [("vm_estado", "TEXT"), ("dominio", "TEXT"), ("en_dominio", "INTEGER"),
                   ("activo", "INTEGER"), ("parque", "INTEGER"), ("so_familia", "TEXT"),
                   ("obsoleto", "INTEGER"), ("vigente", "TEXT"), ("dias_sin_conexion", "INTEGER"), ("anteriores", "TEXT"),
                   ("vm_encendido", "TEXT"), ("a_cubrir", "TEXT"),
                   ("excluidos", "TEXT"), ("baja", "INTEGER"), ("hostname", "TEXT"), ("vm_nombre", "TEXT"),
                   ("ou", "TEXT"), ("sin_uso", "INTEGER"), ("ultimo_usuario", "TEXT"),
                   ("so_grupo", "TEXT"), ("soporte", "TEXT"), ("soporte_fin", "TEXT"),
                   ("s1_no_compat", "INTEGER"), ("sin_parcheo", "INTEGER"), ("sucursal", "TEXT")]
COLUMNAS_AGREGADAS = set()   # columnas creadas al abrir una base vieja: obliga a recalcular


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
    con = sqlite3.connect(DB_PATH, timeout=30)   # varios usuarios: espera hasta 30 s si otro está escribiendo
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")    # lecturas simultáneas mientras se importa
    except sqlite3.OperationalError:
        pass
    con.executescript(ESQUEMA)
    import acciones   # tablas de acciones pendientes (import local: acciones usa db)
    import backup
    import soporte
    import sucursales
    sucursales.preparar(con)
    acciones.preparar(con)
    backup.preparar(con)
    soporte.preparar(con)
    cols = {r[1] for r in con.execute("PRAGMA table_info(equipos)")}
    for col, tipo in NUEVAS_COLUMNAS:   # base creada con una versión anterior
        if col not in cols:
            con.execute(f"ALTER TABLE equipos ADD COLUMN {col} {tipo}")
            COLUMNAS_AGREGADAS.add(col)
    import identidad   # accesos al servidor (perfiles) e historial de cambios
    identidad.preparar(con)
    import bajas   # registro permanente de bajas (después de las columnas: usa la tabla equipos)
    bajas.preparar(con)
    return con
