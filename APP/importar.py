"""Inventario Cooporativo - importador de bajadas.

Lee los archivos de D:\\Inventario_Cooporativo\\raw (recursivo), reconoce cada aplicación por sus
columnas, normaliza los nombres de equipo y reconstruye la tabla de equipos.

Uso:  python importar.py            importa lo que haya en raw
      python importar.py --diagnostico   sólo analiza y escribe diagnostico.txt
"""
import csv
import io
import json
import re
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

import acciones
import backup
import backup as backup_mod
import bajas as bajas_mod
import db
import soporte as soporte_mod
import sucursales as suc_mod
import excepciones as exc_mod

EXTENSIONES = {".csv", ".txt", ".tsv", ".xlsx"}
VACIOS = {"", "n/a", "na", "-", "none", "null", "not defined", "never", "nunca"}


# --------------------------------------------------------------------------
# Utilidades de normalización
# --------------------------------------------------------------------------
def limpio(v):
    """Texto sin espacios o None si es un vacío conocido."""
    if v is None:
        return None
    s = str(v).strip()
    return None if s.lower() in VACIOS else s


_IP = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


def clave_equipo(nombre):
    """Nombre de equipo normalizado: MAYÚSCULAS, sin dominio ni prefijo DOMINIO\\."""
    s = limpio(nombre)
    if not s:
        return None
    s = s.upper()
    if "\\" in s:
        s = s.split("\\")[-1]
    if not _IP.match(s) and "." in s:
        s = s.split(".")[0]
    s = s.replace(" ", "")
    return s or None


def norm_uuid(v):
    """UUID de BIOS en 32 hex minúsculas. Acepta 'VMware-42 01 ce ...' de SentinelOne
    y '42013e9e-e9dc-...' de vCenter."""
    s = limpio(v)
    if not s:
        return None
    s = s.lower().replace("vmware-", "")
    hexa = re.sub(r"[^0-9a-f]", "", s)
    if len(hexa) == 32 and re.fullmatch(r"[0-9a-f\s-]+", s):
        return hexa
    return None


MESES_ES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7,
            "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12}
_FECHA_ES = re.compile(
    r"^([a-zé]{3,5})\.?\s+(\d{1,2}),?\s+(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([ap])?\.?\s*m?\.?)?$",
    re.I)
FORMATOS = ["%b %d, %Y %I:%M:%S %p", "%b %d, %Y %I:%M %p", "%b %d, %Y",
            "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y",
            "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
            "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d",
            "%d.%m.%Y %H:%M:%S", "%d.%m.%Y", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y"]


_FECHA_12H = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(?:([aApP])(\.?\s*[mM]\.?|[mM])?)?\s*$")


def fecha(v):
    """Convierte las fechas de cualquier bajada a datetime (o None)."""
    if isinstance(v, datetime):
        return v
    s = limpio(v)
    if not s:
        return None
    m = _FECHA_ES.match(s.lower())
    if m and m.group(1)[:3] in MESES_ES and not m.group(1)[:3] in ("jan", "apr", "aug", "dec"):
        mes = MESES_ES[m.group(1)[:3]]
        h = int(m.group(4) or 0)
        mi = int(m.group(5) or 0)
        se = int(m.group(6) or 0)
        ap = m.group(7)
        if ap == "p" and h < 12:
            h += 12
        if ap == "a" and h == 12:
            h = 0
        try:
            return datetime(int(m.group(3)), mes, int(m.group(2)), h, mi, se)
        except ValueError:
            return None
    # dd/mm/aaaa h:mm[:ss] con "a. m." / "p. m." (Windows en español) o "AM" / "PM"; también con guiones
    m = _FECHA_12H.match(s)
    if m:
        a, b, anio = int(m.group(1)), int(m.group(2)), int(m.group(3))
        h, mi, se = int(m.group(4)), int(m.group(5)), int(m.group(6) or 0)
        ap = (m.group(7) or "").lower()
        latino = bool(re.search(r"[aApP]\.", s))
        if ap == "p" and h < 12:
            h += 12
        if ap == "a" and h == 12:
            h = 0
        # sin AM/PM o con "a. m./p. m." (español): día primero; con "AM/PM" (inglés): mes primero
        ordenes = [(a, b), (b, a)] if (latino or not ap) else [(b, a), (a, b)]
        for dd, mm in ordenes:
            try:
                d = datetime(anio, mm, dd, h, mi, se)
                return None if d.year < 1980 else d
            except ValueError:
                continue
    s2 = s.split(".")[0] if re.match(r"^\d{4}-\d{2}-\d{2}T", s) else s
    for f in FORMATOS:
        try:
            d = datetime.strptime(s2, f)
            return None if d.year < 1980 else d   # 1969/12/31 = fecha vacía en vCenter
        except ValueError:
            continue
    return None


def iso(d):
    return d.strftime("%Y-%m-%d %H:%M") if d else None


def campo(fila, *nombres):
    """Valor de la primera columna que exista (ignora mayúsculas y espacios)."""
    for n in nombres:
        if n in fila:
            return fila[n]
    bajos = {k.strip().lower(): k for k in fila}
    for n in nombres:
        k = bajos.get(n.strip().lower())
        if k is not None:
            return fila[k]
    return None


# --------------------------------------------------------------------------
# Lectura de archivos
# --------------------------------------------------------------------------
def arreglar(texto):
    """Repara texto UTF-8 leído como ANSI ("Ãºltimo" -> "último")."""
    if "Ã" in texto or "Â" in texto:
        try:
            return texto.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return texto


def leer_texto(path: Path):
    datos = path.read_bytes()
    if datos[:2] in (b"\xff\xfe", b"\xfe\xff"):
        txt = datos.decode("utf-16")
    else:
        try:
            txt = datos.decode("utf-8-sig")
        except UnicodeDecodeError:
            txt = datos.decode("cp1252", errors="replace")
    if "Ã" in txt or "Â" in txt:
        try:
            txt = txt.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    lineas = [l for l in txt.splitlines() if l.strip()][:20]
    candidatos = [",", ";", "\t", "|"]
    sep = max(candidatos, key=lambda c: sum(l.count(c) for l in lineas[:5]) if lineas else 0)
    lector = csv.reader(io.StringIO(txt), delimiter=sep)
    filas = [r for r in lector if any(c.strip() for c in r)]
    if not filas:
        return [], []
    enc = [arreglar(h.strip().lstrip("\ufeff")) for h in filas[0]]
    salida = []
    for r in filas[1:]:
        salida.append({enc[i]: (r[i] if i < len(r) else "") for i in range(len(enc))})
    return enc, salida


def leer_veeam(path: Path):
    """Reporte 'Protected VMs' de Veeam ONE tal cual sale (xlsx con secciones)."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    filas = []
    seccion = estado = motivo = ubicacion = None
    columnas = None
    for ws in wb.worksheets:
        for r in ws.iter_rows(values_only=True):
            celdas = [(i, c) for i, c in enumerate(r) if c is not None and str(c).strip() != ""]
            if not celdas:
                continue
            if len(celdas) == 1 and isinstance(celdas[0][1], str):
                t = celdas[0][1].strip()
                tl = t.lower()
                if tl.startswith(("unprotected vms", "vm no protegidas", "máquinas virtuales no protegidas")):
                    seccion, estado, motivo = "desprotegida", None, None
                elif tl.startswith(("protected vms", "vm protegidas", "máquinas virtuales protegidas")) and "(" in t:
                    seccion, estado, motivo = "protegida", None, None
                elif tl.startswith(("status:", "estado:")):
                    estado = t.split(":", 1)[1].strip()
                elif tl.startswith(("unprotected time:", "tiempo sin protección:", "tiempo sin proteccion:")):
                    motivo = t.split(":", 1)[1].strip()
                elif tl.startswith(("location:", "ubicación:", "ubicacion:")):
                    ubicacion = t.split(":", 1)[1].strip()
                continue
            textos = [str(c).strip() for _, c in celdas]
            if "VM Name" in textos or "Nombre de VM" in textos:
                alias = {"Nombre de VM": "VM Name", "Tipo de protección": "Protection Type", "Nombre del trabajo": "Job Name",
                         "Puntos de restauración disponibles": "Available Restore Points",
                         "Último punto de restauración": "Latest Restore Point"}
                columnas = {alias.get(str(c).strip(), str(c).strip()): i for i, c in celdas}
                continue
            if not columnas or not seccion:
                continue
            fila = {k: (r[i] if i < len(r) else None) for k, i in columnas.items()}
            fila["_seccion"], fila["_estado"], fila["_motivo"], fila["_ubicacion"] = seccion, estado, motivo, ubicacion
            filas.append(fila)
    return filas


# --------------------------------------------------------------------------
# Reconocimiento de cada aplicación por sus columnas
# --------------------------------------------------------------------------
FIRMAS = [
    ("s1",      {"endpoint name", "agent uuid"}),
    ("vcenter", {"vm", "powerstate", "dns name"}),
    ("patch",   {"nombre del equipo", "estado del agente"}),
    ("patch",   {"nombre del equipo", "parches que faltan"}),        # reporte de estado de parches
    ("patch",   {"nombre del equipo", "hora del último contacto"}),
    ("nagios",  {"host", "host_state"}),
    ("ad",      {"name", "operatingsystem", "enabled"}),
]


def nombre_fuente(fuente):
    return db.FUENTES[fuente][0] if fuente in db.FUENTES else backup.NOMBRES.get(fuente, fuente)


def detectar(path: Path):
    if path.suffix.lower() == ".xlsx":
        try:
            hist = backup.tipo_reporte(path)   # reportes de historia de Veeam ONE
            if hist == "ignorar":
                return None, [], ["Job History de Veeam Backup for Microsoft 365: no se usa (es backup de correo, no de equipos)"]
            if hist:
                return hist, backup.leer_historia(path), []
        except Exception as e:  # noqa
            return None, [], [f"no se pudo leer el Excel: {e}"]
        try:
            filas = leer_veeam(path)
            if filas:
                return "veeam", filas, []
        except Exception as e:  # noqa
            return None, [], [f"no se pudo leer el Excel: {e}"]
        return None, [], ["Excel sin el formato del reporte 'Protected VMs' de Veeam"]
    enc, filas = leer_texto(path)
    cols = {h.strip().lower() for h in enc}
    for fuente, firma in FIRMAS:
        if firma <= cols:
            return fuente, filas, []
    return None, [], ["columnas no reconocidas: " + ", ".join(enc[:8])]


# --------------------------------------------------------------------------
# Un parser por aplicación -> registros comunes
# --------------------------------------------------------------------------
def reg(fuente, nombre, clave=None, **kw):
    r = {"fuente": fuente, "nombre": limpio(nombre), "clave_origen": clave or clave_equipo(nombre),
         "uuid": None, "serie": None, "ip": None, "so": None, "tipo": None, "grupo": None,
         "ultimo_contacto": None, "estado": None, "detalle": {}}
    r.update(kw)
    return r


def p_ad(filas, cfg):
    out = []
    for f in filas:
        ou = campo(f, "OU", "DistinguishedName") or ""
        partes = [p[3:] for p in ou.split(",") if p.strip().upper().startswith("OU=")]
        hab = str(campo(f, "Enabled") or "").strip().lower() in ("true", "verdadero", "1", "si", "sí")
        out.append(reg("ad", campo(f, "Name"),
                       so=limpio(campo(f, "OperatingSystem")),
                       grupo=partes[0] if partes else None,
                       ultimo_contacto=iso(fecha(campo(f, "LastLogonDate"))),
                       estado="Habilitado" if hab else "Deshabilitado",
                       detalle={"Descripción": limpio(campo(f, "Description")),
                                "Versión SO": limpio(campo(f, "OperatingSystemVersion")),
                                "OU": " / ".join(reversed(partes)), "DN": ou or None}))
    return out


def p_vcenter(filas, cfg):
    out = []
    for f in filas:
        if cfg.get("excluir_plantillas_vcenter", True) and str(campo(f, "Template")).lower() == "true":
            continue
        if str(campo(f, "SRM Placeholder")).lower() == "true":
            continue
        vm = limpio(campo(f, "VM"))
        dns = limpio(campo(f, "DNS Name"))
        ps = (campo(f, "Powerstate") or "").strip()
        estado = {"poweredOn": "Encendida", "poweredOff": "Apagada", "suspended": "Suspendida"}.get(ps, ps or None)
        out.append(reg("vcenter", vm, clave=clave_equipo(dns) or clave_equipo(vm),
                       uuid=norm_uuid(campo(f, "SMBIOS UUID")),
                       ip=limpio(campo(f, "Primary IP Address")),
                       so=limpio(campo(f, "OS according to the VMware Tools")) or limpio(campo(f, "OS according to the configuration file")),
                       tipo="Virtual", grupo=limpio(campo(f, "Cluster")), estado=estado,
                       detalle={"VM": vm, "DNS": dns, "Host": limpio(campo(f, "Host")),
                                "Datacenter": limpio(campo(f, "Datacenter")),
                                "Carpeta": limpio(campo(f, "Folder")),
                                "Anotación": limpio(campo(f, "Annotation")),
                                "Ambiente": limpio(campo(f, "Ambiente")),
                                "Función": limpio(campo(f, "Función", "Funcion")),
                                "Job BKP (atributo)": limpio(campo(f, "Job BKP")),
                                "Heartbeat": limpio(campo(f, "Heartbeat")),
                                "Creada": limpio(campo(f, "Creation date")),
                                "Último encendido": iso(fecha(campo(f, "PowerOn")))}))
    # Copias de VM (_Old, _replica, _restore, plantillas...) que comparten el nombre de equipo con otra VM:
    # cada VM queda como un equipo propio. La "principal" conserva el nombre de equipo; el resto toma
    # el nombre de su VM y queda marcada como copia.
    grupos = {}
    for r in out:
        grupos.setdefault(r["clave_origen"], []).append(r)
    for clave, rs in grupos.items():
        if len(rs) < 2:
            continue
        def puntaje(r):
            vm = clave_equipo(r["detalle"]["VM"]) or ""
            return (vm == clave, r["estado"] == "Encendida", -len(vm))
        rs.sort(key=puntaje, reverse=True)
        principal = rs[0]
        for r in rs[1:]:
            nueva = clave_equipo(r["detalle"]["VM"]) or clave
            r["clave_origen"] = nueva if nueva != clave else f"{clave}#{r['detalle']['VM']}"
            # Copia / respaldo: mismo UUID que la original o su nombre de VM contiene el de la original.
            # Si no, es otra VM cuyo sistema operativo usa el mismo nombre de equipo.
            es_copia = (r["uuid"] and r["uuid"] == principal["uuid"]) or clave in re.sub(r"[^A-Z0-9]", "", nueva)
            r["detalle"]["Copia de" if es_copia else "Mismo hostname que"] = clave
            r["detalle"]["Nombre de equipo (DNS)"] = r["detalle"].get("DNS")
    out.sort(key=lambda r: "Copia de" in r["detalle"])   # las principales primero (UUID y alias)
    return out


def p_s1(filas, cfg):
    out = []
    for f in filas:
        desinst = str(campo(f, "Is Uninstalled") or "").lower() == "yes" or limpio(campo(f, "Decommissioned at"))
        aislado = str(campo(f, "Network Status") or "").lower() in ("disconnected", "disconnecting")
        estado = "Desinstalado" if desinst else ("Aislado" if aislado else "Activo")
        serie = limpio(campo(f, "Serial Number"))
        out.append(reg("s1", campo(f, "Endpoint Name"),
                       uuid=norm_uuid(serie), serie=serie,
                       ip=limpio(campo(f, "Last Reported IP")),
                       so=limpio(campo(f, "OS Version")) or limpio(campo(f, "OS")),
                       tipo=limpio(campo(f, "Device Type")), grupo=limpio(campo(f, "Group")),
                       ultimo_contacto=iso(fecha(campo(f, "Last Active"))), estado=estado,
                       detalle={"Sitio": limpio(campo(f, "Site")), "Dominio": limpio(campo(f, "Domain")),
                                "Modelo": limpio(campo(f, "Model Name")),
                                "Versión agente": limpio(campo(f, "Agent Version")),
                                "Actualización": limpio(campo(f, "Update Status")),
                                "Conexión consola": limpio(campo(f, "Management Connectivity")),
                                "Último usuario": limpio(campo(f, "Last Logged In User")),
                                "Escaneo": limpio(campo(f, "Scan Status")),
                                "Cifrado de disco": limpio(campo(f, "Disk Encryption")),
                                "Acción requerida": limpio(campo(f, "User Action Required"))}))
    return out


def p_patch(filas, cfg):
    """Acepta el listado de agentes (Estado del agente) y el reporte de estado de parches
    (Parches que faltan / fallidos / instalados). Si el equipo figura en el reporte de parches,
    tiene el agente instalado."""
    out = []
    for f in filas:
        estado = limpio(campo(f, "Estado del agente")) or "Instalado"
        out.append(reg("patch", campo(f, "Nombre del equipo"),
                       ip=limpio(campo(f, "Dirección IP", "Direccion IP")),
                       so=limpio(campo(f, "Sistema operativo")),
                       grupo=limpio(campo(f, "Oficina remota")),
                       ultimo_contacto=iso(fecha(campo(f, "Hora del último contacto", "Hora del ultimo contacto"))),
                       estado=estado,
                       detalle={"Dominio": limpio(campo(f, "Nombre del dominio", "Dominio")),
                                "Versión agente": limpio(campo(f, "Versión del agente", "Version del agente")),
                                "Parches que faltan": limpio(campo(f, "Parches que faltan")),
                                "Parches fallidos": limpio(campo(f, "Parches fallidos")),
                                "Parches instalados": limpio(campo(f, "Parches instalados")),
                                "Paquete de servicio": limpio(campo(f, "Paquete de servicio")),
                                "Comentarios": limpio(campo(f, "Comentarios")),
                                "Usuarios conectados": limpio(campo(f, "Usuarios conectados"))}))
    return out


def p_nagios(filas, cfg):
    """Un registro por host. Si la bajada trae una fila por alerta, se agrupan:
    estado = el peor informado, servicios = el máximo informado."""
    por_host = {}
    peor = {"DOWN": 3, "UNREACHABLE": 2, "UNREACH": 2, "UP": 1}
    for f in filas:
        host = limpio(campo(f, "host"))
        if not host:
            continue
        k = host.lower()
        est = limpio(campo(f, "host_state"))
        d = por_host.setdefault(k, {"host": host, "estado": est, "grupo": limpio(campo(f, "sitealias")), "filas": 0,
                                    "srv": {}})
        d["filas"] += 1
        if peor.get((est or "").upper(), 0) > peor.get((d["estado"] or "").upper(), 0):
            d["estado"] = est
        for col, nom in (("num_services_ok", "Servicios OK"), ("num_services_warn", "Warning"),
                         ("num_services_unknown", "Unknown"), ("num_services_crit", "Críticos"),
                         ("num_services_pending", "Pendientes")):
            try:
                v = int(float(limpio(campo(f, col)) or 0))
            except ValueError:
                v = 0
            d["srv"][nom] = max(d["srv"].get(nom, 0), v)
    out = []
    for d in por_host.values():
        det = {k: str(v) for k, v in d["srv"].items()}
        if d["filas"] > 1:
            det["Filas en la bajada"] = str(d["filas"])
        out.append(reg("nagios", d["host"], estado=d["estado"], grupo=d["grupo"], detalle=det))
    return out


PRIORIDAD_BKP = {"OK": 5, "Advertencia": 4, "Fallido": 3, "Desactualizado": 2, "Sin backup": 1}


def p_veeam(filas, cfg):
    por_vm = {}
    for f in filas:
        vm = limpio(f.get("VM Name"))
        if not vm:
            continue
        if f["_seccion"] == "protegida":
            e = (f["_estado"] or "").lower()
            if e.startswith(("success", "correct", "exito", "éxito", "ok")):
                est = "OK"
            elif e.startswith(("fail", "error", "fall")):
                est = "Fallido"
            else:
                est = "Advertencia"   # Warning / Advertencia / sin estado
        else:
            est = "Sin backup" if "no backup" in (f["_motivo"] or "").lower() else "Desactualizado"
        ult = fecha(f.get("Latest Restore Point"))
        d = por_vm.setdefault(vm, {"estado": est, "jobs": [], "ultimo": None, "puntos": None, "motivo": None, "ubic": f["_ubicacion"]})
        if PRIORIDAD_BKP.get(est, 0) > PRIORIDAD_BKP.get(d["estado"], 0):
            d["estado"] = est
        job = limpio(f.get("Job Name"))
        if job:
            d["jobs"].append(f"{job} ({limpio(f.get('Protection Type')) or ''} · {f['_estado'] or ''})")
        if ult and (not d["ultimo"] or ult > d["ultimo"]):
            d["ultimo"] = ult
        if f.get("Available Restore Points") not in (None, "-"):
            d["puntos"] = f.get("Available Restore Points")
        if f["_motivo"]:
            d["motivo"] = f["_motivo"]
    out = []
    for vm, d in por_vm.items():
        out.append(reg("veeam", vm, estado=d["estado"], ultimo_contacto=iso(d["ultimo"]),
                       detalle={"Jobs": " | ".join(d["jobs"]) or None, "Puntos de restauración": d["puntos"],
                                "Motivo": d["motivo"], "Ubicación": d["ubic"]}))
    return out


PARSERS = {"ad": p_ad, "vcenter": p_vcenter, "s1": p_s1, "patch": p_patch, "nagios": p_nagios, "veeam": p_veeam}


# --------------------------------------------------------------------------
# Escaneo de raw y detección de cambios
# --------------------------------------------------------------------------
def archivos_raw():
    db.RAW.mkdir(parents=True, exist_ok=True)
    return sorted([p for p in db.RAW.rglob("*") if p.is_file() and p.suffix.lower() in EXTENSIONES
                   and not p.name.startswith("~$")
                   and not p.name.lower().startswith(("leeme", "readme", "diagnostico"))], key=lambda p: p.stat().st_mtime)


def cambios_pendientes(con):
    """Archivos de raw distintos (nombre, tamaño o fecha) a lo último importado."""
    previos = {(r["archivo"], r["tamano"], round(r["mtime"] or 0)) for r in con.execute("SELECT * FROM importaciones")}
    nuevos = []
    for p in archivos_raw():
        st = p.stat()
        if (str(p.relative_to(db.RAW)), st.st_size, round(st.st_mtime)) not in previos:
            nuevos.append(p.name)
    return nuevos


# --------------------------------------------------------------------------
# Resolución de claves y reconstrucción de equipos
# --------------------------------------------------------------------------
SERVIDOR = re.compile(r"server|linux|red hat|centos|ubuntu|debian|suse|esxi|oracle|rocky|alma|unix|aix|solaris", re.I)
ESTACION = re.compile(r"windows\s*(xp|7|8|10|11)\b|mac\s?os|os x", re.I)


def resolver_claves(con):
    uuid_a_clave, alias = {}, {}
    for r in con.execute("SELECT clave_origen, uuid, detalle FROM registros WHERE fuente='vcenter' ORDER BY id"):
        if r["uuid"]:
            uuid_a_clave.setdefault(r["uuid"], r["clave_origen"])
        vm = clave_equipo(json.loads(r["detalle"] or "{}").get("VM"))
        if vm:
            alias.setdefault(vm, r["clave_origen"])
    filas = con.execute("SELECT id, fuente, clave_origen, uuid FROM registros").fetchall()
    for r in filas:
        clave = r["clave_origen"]
        if r["uuid"] and r["uuid"] in uuid_a_clave:
            clave = uuid_a_clave[r["uuid"]]
        elif r["fuente"] == "veeam" and clave in alias:
            clave = alias[clave]
        con.execute("UPDATE registros SET clave=? WHERE id=?", (clave, r["id"]))


def so_familia(so):
    """Agrupa el sistema operativo para el conteo de licencias."""
    if not so:
        return "Sin dato"
    s = so.lower()
    m = re.search(r"windows\s*server\s*(\d{4})(\s*r2)?", s)
    if m:
        return f"Windows Server {m.group(1)}{' R2' if m.group(2) else ''}"
    if "windows" in s and "server" in s:
        return "Windows Server (otro)"
    m = re.search(r"windows\s*(xp|vista|7|8\.1|8|10|11)\b", s)
    if m:
        return f"Windows {m.group(1)}"
    if "windows" in s:
        return "Windows (otro)"
    for clave, nombre in (("red hat", "Linux Red Hat"), ("rhel", "Linux Red Hat"), ("centos", "Linux CentOS"),
                          ("ubuntu", "Linux Ubuntu"), ("debian", "Linux Debian"), ("suse", "Linux SUSE"),
                          ("oracle", "Linux Oracle"), ("rocky", "Linux Rocky"), ("alma", "Linux Alma")):
        if clave in s:
            return nombre
    if "deducido" in s and "linux" in s:
        return "Linux (deducido por OU)"
    if "linux" in s:
        return "Linux (otro)"
    if "mac" in s or "os x" in s:
        return "macOS"
    if "esxi" in s or "vmware" in s:
        return "VMware ESXi"
    return "Otro"


def reciente(iso_txt, dias):
    return bool(iso_txt) and not antiguo(iso_txt, dias)


def antiguo(iso_txt, dias):
    if not iso_txt:
        return False
    return datetime.strptime(iso_txt, "%Y-%m-%d %H:%M") < datetime.now() - timedelta(days=dias)


def reconstruir_equipos(con, cfg):
    dias = cfg["dias_sin_contacto"]
    dias_ad = cfg["dias_ad_inactivo"]
    esperados = cfg["controles_esperados"]
    propios = [d.upper() for d in cfg.get("dominios_propios", ["VITAL"])]
    dias_parque = cfg.get("dias_parque_activo", 90)
    excs = exc_mod.activas(con)
    sop = soporte_mod.tabla(con)          # soporte de sistemas operativos (definido por el usuario)
    reglas_suc = suc_mod.reglas(con)      # redes asignadas a sucursales
    grupos_vistos = set()
    con.execute("DELETE FROM equipos")
    por_clave = {}
    for r in con.execute("SELECT * FROM registros ORDER BY fuente"):
        por_clave.setdefault(r["clave"], []).append(dict(r))

    # Equipos físicos reinstalados: el nombre es SERIE-sufijo (5CD0318KLQ-NV / 5CD0318KLQ-U).
    # Misma serie con varios nombres = mismo equipo; el que se conectó último es el vigente.
    reinstalados = {}       # clave obsoleta -> (clave vigente, días sin conexión)
    grupos = {}
    for clave, regs in por_clave.items():
        sf = serie_fisica(clave, regs)
        if sf:
            act = max((r["ultimo_contacto"] for r in regs if r["fuente"] in ("s1", "patch", "ad") and r["ultimo_contacto"]), default="")
            grupos.setdefault(sf, []).append((act, clave))
    for sf, miembros in grupos.items():
        if len(miembros) < 2:
            continue
        miembros.sort(reverse=True)
        vigente = miembros[0][1]
        for act, clave in miembros[1:]:
            dias_sc = (datetime.now() - datetime.strptime(act, "%Y-%m-%d %H:%M")).days if act else None
            reinstalados[clave] = (vigente, dias_sc)
    anteriores = {}
    for obs, (vig, _) in reinstalados.items():
        anteriores.setdefault(vig, []).append(obs)

    orden = ["ad", "vcenter", "s1", "patch", "nagios", "veeam"]
    solo_nagios_equipo = bool(cfg.get("nagios_solo_como_equipo", False))
    for clave, regs in por_clave.items():
        f = {}
        for r in regs:
            f.setdefault(r["fuente"], []).append(r)
        if not solo_nagios_equipo and set(f) == {"nagios"}:
            continue   # sólo en Nagios: AP, switches, impresoras… no son equipos del inventario (se ven como dato en Monitoreo)
        prim = lambda campo_, fuentes=orden: next((r[campo_] for fu in fuentes for r in f.get(fu, []) if r[campo_]), None)  # noqa
        nombre = prim("nombre")
        so = prim("so", ["ad", "s1", "patch", "vcenter"])
        so_por_ou = False
        if not so:   # ninguna fuente informa el sistema: se deduce de la OU de AD (ej. .../Linux/AB)
            dn = " ".join((json.loads(r["detalle"]).get("DN") or "") for r in f.get("ad", [])).lower()
            for patron, sistema in cfg.get("ou_sistema", {"linux": "Linux"}).items():
                if re.search(r"ou=[^,]*" + re.escape(patron.lower()), dn):
                    so, so_por_ou = f"{sistema} (deducido por la OU de AD)", True
                    break
        ip = prim("ip", ["s1", "patch", "vcenter"])
        s1 = f.get("s1", [None])[0]
        modelo = (json.loads(s1["detalle"]).get("Modelo") or "") if s1 else ""
        virtual = 1 if ("vcenter" in f or "vmware" in modelo.lower() or any(r["uuid"] for r in regs)) else 0
        ou = " ".join(json.loads(r["detalle"]).get("OU") or "" for r in f.get("ad", []))
        tipo_s1 = (s1["tipo"] or "").lower() if s1 else ""
        if so and ESTACION.search(so) and not SERVIDOR.search(so):
            cat = "Estación"
        elif (so and SERVIDOR.search(so)) or "vcenter" in f or tipo_s1 == "server" or re.search(r"server|servidor", ou, re.I):
            cat = "Servidor"
        elif tipo_s1 in ("laptop", "desktop") or re.search(r"\bpc|notebook|desktop", ou, re.I):
            cat = "Estación"
        else:
            cat = "Sin clasificar"

        # Estado de cada control
        def ult(fu):
            return max((r["ultimo_contacto"] for r in f.get(fu, []) if r["ultimo_contacto"]), default=None)
        if "s1" not in f:
            edr = "Falta"
        elif all(r["estado"] == "Desinstalado" for r in f["s1"]):
            edr = "Desinstalado"
        elif any(r["estado"] == "Aislado" for r in f["s1"]):
            edr = "Aislado"
        elif antiguo(ult("s1"), dias):
            edr = "Sin contacto"
        else:
            edr = "OK"
        if "patch" not in f:
            parches = "Falta"
        elif not any(re.search(r"instalado satisf|installed succ|^instalado$", r["estado"] or "", re.I) for r in f["patch"]):
            parches = "Agente con error"
        elif antiguo(ult("patch"), dias):
            parches = "Sin contacto"
        else:
            parches = "OK"
        if "nagios" not in f:
            alerta = "Falta"
        else:
            est = {(r["estado"] or "").upper() for r in f["nagios"]}
            alerta = "OK" if "UP" in est else ("Caído" if "DOWN" in est else ("Inalcanzable" if "UNREACH" in est else (next(iter(est)) or "Sin estado").title()))
        if "veeam" in f:
            backup = max((r["estado"] for r in f["veeam"]), key=lambda e: PRIORIDAD_BKP.get(e, 0))
            backup = "Falta" if backup == "Sin backup" else backup
        elif virtual and "vcenter" in f:
            backup = "Falta"
        else:
            backup = "Falta" if not cfg.get("backup_solo_virtuales", True) else "No evaluado"
        # Proxies de backup (MGCHBACKUPxx): se respaldan con Veeam Agent sólo una unidad; vale la última sesión del agente
        if backup_mod.es_proxy(clave, cfg):
            est_ag, _ = backup_mod.estado_agente(con, clave)
            if est_ag:
                backup = est_ag
            elif backup == "Falta":
                backup = "Por agente (sin datos)"

        # Alcance de EDR y parches: Windows = obligatorio; Linux = no contemplado hoy (a cubrir);
        # appliances / otros sistemas = no aplica. Una VM sin sistema informado se toma como appliance.
        fam = so_familia(so)
        if fam.startswith("Linux"):
            alcance = "linux"
        elif fam in ("Otro", "VMware ESXi") or (fam == "Sin dato" and (virtual or cat == "Sin clasificar")):
            alcance = "otro"
        else:
            alcance = "windows"
        if alcance != "windows":
            if edr == "Falta":
                edr = "No contemplado" if alcance == "linux" else "No aplica"
            if parches == "Falta":
                parches = "No contemplado" if alcance == "linux" else "No aplica"
        # OU de AD y equipos en una OU de "sin asignar" (en stock: no requieren licencias ni controles)
        ou = next((json.loads(r["detalle"]).get("OU") for r in f.get("ad", []) if json.loads(r["detalle"]).get("OU")), None)
        norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())  # noqa
        sin_uso = int(bool(ou) and any(norm(x) and norm(x) in norm(parte)
                                       for x in cfg.get("ou_sin_uso", ["sin asignar"]) for parte in ou.split("/")))
        if sin_uso:
            if edr == "Falta":
                edr = "Sin asignar"
            if parches == "Falta":
                parches = "Sin asignar"

        # Soporte del sistema operativo (pantalla "Soporte de sistemas")
        version_so = next((json.loads(r["detalle"]).get("Versión SO") for r in f.get("ad", []) if json.loads(r["detalle"]).get("Versión SO")), None)
        so_grupo = None if so_por_ou else soporte_mod.grupo(so, fam, version_so)
        grupos_vistos.add(so_grupo)
        fila_sop = sop.get(so_grupo) or ({"fin": soporte_mod.PRECARGA[so_grupo][0], "s1_no": int(soporte_mod.PRECARGA[so_grupo][1])}
                                          if so_grupo in soporte_mod.PRECARGA else None)
        soporte_est, soporte_fin = soporte_mod.estado(fila_sop, cfg) if so_grupo else (None, None)
        s1_no_compat = int(bool(fila_sop and fila_sop.get("s1_no")))
        patch_no = bool(fila_sop and fila_sop.get("patch_no"))
        sin_parcheo = int(soporte_est == "Sin soporte" or patch_no)   # Patch no aplica: sin soporte de Microsoft o no soportado por Patch
        if fila_sop and fila_sop.get("s1_no") and edr == "Falta":
            edr = "No compatible"            # SentinelOne no soporta este sistema: no es brecha ni licencia
        if patch_no and parches == "Falta":
            parches = "No compatible"        # Patch Manager no soporta este sistema
        elif soporte_est == "Sin soporte" and parches == "Falta":
            parches = "Sin actualizaciones"  # Microsoft ya no publica actualizaciones: Patch Manager no aplica

        # Estados declarados por infraestructura: el control queda "Excluido" y no es brecha
        exc = excs.get(clave, {})
        baja = int("Baja" in exc)
        if "EDR" in exc:
            edr = "Excluido"
        if "Parches" in exc:
            parches = "Excluido"
        if "Alerta" in exc:
            alerta = "Excluido"
        if "Backup" in exc:
            backup = "Excluido"
        excluidos = ", ".join(c for c in ("Baja", "EDR", "Parches", "Alerta", "Backup") if c in exc) or None
        a_cubrir = [c for c, e in (("EDR", edr), ("Parches", parches)) if e == "No contemplado"]
        estados = {"EDR": edr, "Parches": parches, "Alerta": alerta, "Backup": backup}
        faltan, problemas = [], []
        estados_vm = [r["estado"] for r in f.get("vcenter", []) if r["estado"]]
        vm_estado = ("Encendida" if "Encendida" in estados_vm else (estados_vm[0] if estados_vm else None))
        vm_encendido = max((json.loads(r["detalle"]).get("Último encendido") for r in f.get("vcenter", [])
                            if json.loads(r["detalle"]).get("Último encendido")), default=None)
        apagada = vm_estado in ("Apagada", "Suspendida")
        exigidos = [c for c in esperados.get(cat, []) if not apagada or c in cfg.get("controles_vm_apagada", [])]
        if clave in reinstalados or baja or sin_uso:   # registro viejo, baja o sin asignar: no se le exige nada
            exigidos = []
        if exigidos and soporte_est == "Sin soporte":
            faltan.append("SO sin soporte")   # brecha por obsolescencia del sistema operativo
        for c in exigidos:
            e = estados[c]
            if e == "Falta":
                faltan.append(c)
            elif e not in ("OK", "No evaluado", "No contemplado", "No aplica", "Excluido", "Sin asignar", "Por agente (sin datos)",
                           "No compatible", "Sin actualizaciones"):
                problemas.append(f"{c}: {e}")

        if "ad" not in f:
            ad_estado = "No está"
        elif all(r["estado"] == "Deshabilitado" for r in f["ad"]):
            ad_estado = "Deshabilitado"
        elif not ult("ad"):
            ad_estado = "Sin fecha de inicio"      # AD no informa LastLogonDate: no se puede decir que esté inactivo
        elif antiguo(ult("ad"), dias_ad):
            ad_estado = "Inactivo"
        else:
            ad_estado = "Activo"

        dups = [f"{db.FUENTES[fu][0]} ×{len(rs)}" for fu, rs in f.items() if len(rs) > 1]
        for r in f.get("vcenter", []):
            d_ = json.loads(r["detalle"])
            if d_.get("Copia de"):
                dups.append(f"vCenter: copia de la VM {d_['Copia de']} (comparte el nombre de equipo)")
            elif d_.get("Mismo hostname que"):
                dups.append(f"vCenter: otra VM con el mismo hostname que {d_['Mismo hostname que']} "
                            f"(el sistema operativo usa ese nombre de equipo; conviene renombrarla)")
        obsoleto = clave in reinstalados
        vigente, dias_sc = reinstalados.get(clave, (None, None))
        if obsoleto:
            donde = ", ".join(db.FUENTES[fu][0] for fu in f)
            dups.append(f"Reinstalado: el equipo vigente es {vigente}. Este no conecta hace "
                        f"{dias_sc if dias_sc is not None else '?'} días. Quitar de: {donde}")
        ultimo = max((r["ultimo_contacto"] for r in regs if r["ultimo_contacto"]), default=None)

        # Último usuario que inició sesión: el del registro más reciente de SentinelOne; si no, Patch Manager
        ultimo_usuario = None
        for fu, col in (("s1", "Último usuario"), ("patch", "Usuarios conectados")):
            cand = sorted(((r["ultimo_contacto"] or "", json.loads(r["detalle"]).get(col)) for r in f.get(fu, [])), reverse=True)
            ultimo_usuario = next((u for _, u in cand if u and str(u).strip().lower() not in ("n/a", "-", "--", "ninguno", "none")), None)
            if ultimo_usuario:
                break

        # Hostname (nombre en el sistema operativo) y nombre de la VM en vCenter
        vm_nombre, hostname = None, None
        for r in f.get("vcenter", []):
            d_ = json.loads(r["detalle"])
            vm_nombre = vm_nombre or d_.get("VM")
            hostname = hostname or clave_equipo(d_.get("DNS"))
        if not hostname:
            hostname = next((clave_equipo(r["nombre"]) for fu in ("ad", "s1", "patch") for r in f.get(fu, []) if r["nombre"]), None)
        hostname = hostname or (clave if not clave.count("#") else None)

        # Dominio: AD (DC= de la OU) y si no, lo que informan SentinelOne o Patch Manager
        dominio = None
        for r in f.get("ad", []):
            dn = (json.loads(r["detalle"]).get("DN") or "")
            m = re.search(r"DC=([^,]+)", dn, re.I)
            if m:
                dominio = m.group(1).upper()
                break
        if not dominio and "ad" in f:
            dominio = propios[0] if propios else "AD"
        if not dominio:
            dominio = next((json.loads(r["detalle"]).get("Dominio") for fu in ("s1", "patch") for r in f.get(fu, [])
                            if json.loads(r["detalle"]).get("Dominio")), None)
            dominio = dominio.upper() if dominio else None
        en_dominio = int(bool(dominio) and dominio in propios)
        activo = int(vm_estado == "Encendida" or any(reciente(ult(fu), dias_parque) for fu in ("ad", "s1", "patch")))
        solo_red = set(f) == {"nagios"}
        parque = int(activo and not solo_red and not obsoleto and not baja and not sin_uso)
        familia = "Red / sin sistema" if solo_red and not so else so_familia(so)
        con.execute("""INSERT INTO equipos (clave, nombre, categoria, virtual, so, ip, en_ad, en_vcenter, en_s1, en_patch, en_nagios, en_veeam,
                       edr, parches, alerta, backup, ad_estado, ultimo_contacto, duplicado, dup_detalle, faltantes, problemas,
                       fuera_inventario, cant_fuentes, vm_estado, dominio, en_dominio, activo, parque, so_familia,
                       obsoleto, vigente, dias_sin_conexion, anteriores, vm_encendido, a_cubrir, excluidos, baja,
                       hostname, vm_nombre, ou, sin_uso, ultimo_usuario, so_grupo, soporte, soporte_fin, s1_no_compat, sin_parcheo, sucursal)
                       VALUES (?,?,?,?,?,?, ?,?,?,?,?,?, ?,?,?,?, ?,?, ?,?, ?,?, ?,?,?, ?,?,?,?,?, ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            clave, nombre, cat, virtual, so, ip,
            int("ad" in f), int("vcenter" in f), int("s1" in f), int("patch" in f), int("nagios" in f), int("veeam" in f),
            edr, parches, alerta, backup, ad_estado, ultimo,
            int(bool(dups)), "; ".join(dict.fromkeys(dups)) or None,
            ", ".join(faltan) or None, "; ".join(problemas) or None,
            int("ad" not in f and "vcenter" not in f and not (dominio and not en_dominio)), len(f), vm_estado,
            dominio, en_dominio, activo, parque, familia,
            int(obsoleto), vigente, dias_sc, ", ".join(sorted(anteriores.get(clave, []))) or None, vm_encendido,
            ", ".join(a_cubrir) if a_cubrir and clave not in reinstalados and not baja and not sin_uso and not apagada else None, excluidos, baja,
            hostname, vm_nombre, ou, sin_uso, ultimo_usuario, so_grupo, soporte_est, soporte_fin, s1_no_compat, sin_parcheo,
            suc_mod.sucursal(ip, reglas_suc)))
    soporte_mod.asegurar_grupos(con, grupos_vistos)   # sistemas nuevos aparecen en la pantalla para definirlos
    acciones.verificar(con)   # acciones pendientes que la bajada ya confirma
    bajas_mod.seguir(con)     # registro de bajas: de qué aplicaciones ya salió cada equipo dado de baja
    imp_veeam = con.execute("SELECT mtime FROM importaciones WHERE fuente='veeam'").fetchone()
    if imp_veeam:   # foto del estado de backup con la fecha de la bajada Protected VMs
        backup_mod.guardar_foto(con, datetime.fromtimestamp(imp_veeam[0]).strftime("%Y-%m-%d"))


_SERIE_NOMBRE = re.compile(r"^([A-Z0-9]{6,})-([A-Z]{1,3})$")


def serie_fisica(clave, regs):
    """Serie del equipo físico: la que informa SentinelOne o, si no, el nombre SERIE-sufijo."""
    if any(r["fuente"] == "vcenter" or r["uuid"] for r in regs):
        return None
    for r in regs:
        if r["serie"] and not r["uuid"] and re.search(r"\d", r["serie"]):
            return r["serie"].upper().replace(" ", "")
    m = _SERIE_NOMBRE.match(clave or "")
    if m and re.search(r"\d", m.group(1)):
        return m.group(1)
    return None


def guardar_firma(con, cfg):
    con.execute("CREATE TABLE IF NOT EXISTS app_meta (k TEXT PRIMARY KEY, v TEXT)")
    con.execute("INSERT OR REPLACE INTO app_meta VALUES ('firma', ?)",
                (db.VERSION + "|" + json.dumps(cfg, sort_keys=True, ensure_ascii=False, default=str),))


def recalcular(con, cfg=None):
    """Recalcula los equipos con los registros ya importados (sin releer raw)."""
    cfg = cfg or db.cargar_config()
    resolver_claves(con)
    reconstruir_equipos(con, cfg)
    guardar_firma(con, cfg)
    con.commit()


# Subir este número cuando cambie cómo se LEEN los archivos (no solo las reglas):
# al iniciar, la app vuelve a importar raw sola para no quedarse con datos mal leídos.
LECTURA = "3"   # 2: fechas con "a. m." / "p. m." (AD en español) · 3: hosts sólo en Nagios dejan de ser equipos


def hace_falta_releer(con):
    con.execute("CREATE TABLE IF NOT EXISTS app_meta (k TEXT PRIMARY KEY, v TEXT)")
    previa = con.execute("SELECT v FROM app_meta WHERE k='lectura'").fetchone()
    hay = con.execute("SELECT COUNT(*) FROM registros").fetchone()[0]
    return bool(hay) and (not previa or previa[0] != LECTURA) and bool(archivos_raw())


def recalcular_si_hace_falta(con, cfg=None):
    """Si la base viene de una versión anterior (columnas nuevas vacías), recalcula
    los equipos con los registros ya importados, sin volver a leer raw."""
    cfg = cfg or db.cargar_config()
    n = con.execute("SELECT COUNT(*) FROM equipos WHERE parque IS NULL OR so_familia IS NULL OR obsoleto IS NULL").fetchone()[0]
    hay = con.execute("SELECT COUNT(*) FROM equipos").fetchone()[0]
    if db.COLUMNAS_AGREGADAS and hay:
        n += 1
    # versión nueva de la aplicación o config.json modificado: las reglas pueden haber cambiado
    con.execute("CREATE TABLE IF NOT EXISTS app_meta (k TEXT PRIMARY KEY, v TEXT)")
    firma = db.VERSION + "|" + json.dumps(cfg, sort_keys=True, ensure_ascii=False, default=str)
    previa = con.execute("SELECT v FROM app_meta WHERE k='firma'").fetchone()
    if hay and (not previa or previa[0] != firma):
        n += 1
    if not n:
        if not previa:
            con.execute("INSERT OR REPLACE INTO app_meta VALUES ('firma', ?)", (firma,))
            con.commit()
        return False
    resolver_claves(con)
    reconstruir_equipos(con, cfg)
    con.execute("INSERT OR REPLACE INTO app_meta VALUES ('firma', ?)", (firma,))
    con.commit()
    db.COLUMNAS_AGREGADAS.clear()
    return True


# --------------------------------------------------------------------------
# Proceso principal
# --------------------------------------------------------------------------
def _copia_segura(origen, destino):
    """Copia consistente de la base aunque otros la estén usando (API de backup de SQLite, incluye el WAL)."""
    import sqlite3
    o = sqlite3.connect(origen, timeout=30)
    d = sqlite3.connect(destino)
    try:
        o.backup(d)
    finally:
        d.close()
        o.close()


def aviso_fechas_ad(filas, regs):
    """Líneas para el registro: cuántos equipos de AD traen fecha de último inicio y, si faltan, por qué."""
    if not filas:
        return []
    cols = list(filas[0].keys())
    col = next((c for c in cols if c.strip().lower() == "lastlogondate"), None)
    con_fecha = sum(1 for r in regs if r["ultimo_contacto"])
    lineas = [f"   Active Directory: {con_fecha} de {len(regs)} equipos con fecha de último inicio (columna LastLogonDate)"]
    if col is None:
        lineas.append("!! Active Directory: el archivo no tiene la columna LastLogonDate; columnas que trae: " + ", ".join(cols))
        return lineas
    vacias = sum(1 for f in filas if not limpio(f.get(col)))
    ilegibles = [limpio(f.get(col)) for f in filas if limpio(f.get(col)) and not fecha(f.get(col))]
    if vacias:
        lineas.append(f"   Active Directory: {vacias} equipos con LastLogonDate vacía en el archivo (AD no la informa)")
    if ilegibles:
        lineas.append(f"!! Active Directory: {len(ilegibles)} fechas con un formato que la app no entiende; ejemplo: \"{ilegibles[0]}\"")
    return lineas


def importar(solo_diagnostico=False):
    cfg = db.cargar_config()
    log = [f"Inventario Cooporativo - importación {datetime.now():%d/%m/%Y %H:%M}", f"Carpeta: {db.RAW}", ""]
    archivos = archivos_raw()
    if not archivos:
        log.append("!! No hay archivos en raw.")
    elegidos, ignorados = {}, []
    for p in archivos:
        fuente, filas, avisos = detectar(p)
        rel = str(p.relative_to(db.RAW))
        if not fuente:
            log.append(f"!! {rel}: se ignora ({'; '.join(avisos)})")
            ignorados.append(p)
            continue
        if fuente in elegidos:
            log.append(f"   {nombre_fuente(fuente)}: hay más de un archivo; se usa el más reciente ({p.name}), se descarta {elegidos[fuente][0].name}")
        elegidos[fuente] = (p, filas)

    if solo_diagnostico:
        for fuente, (p, filas) in elegidos.items():
            if fuente in backup.NOMBRES:
                ses, info = filas
                log.append(f"OK {nombre_fuente(fuente)}: {p.name}: {len(ses)} sesiones"
                           + (f" · período {info['periodo']}" if info.get("periodo") else "")
                           + (" · el reporte dice 'No data available'" if info.get("sin_datos") else ""))
                if info.get("aviso"):
                    log.append(f"   Aviso de Veeam ONE: {info['aviso']}")
                continue
            regs = PARSERS[fuente](filas, cfg)
            sin_nombre = sum(1 for r in regs if not r["clave_origen"])
            log.append(f"OK {db.FUENTES[fuente][0]:<17} {p.name}: {len(filas)} filas leídas, {len(regs)} registros, {sin_nombre} sin nombre")
            if fuente == "ad":
                log.extend(aviso_fechas_ad(filas, regs))
        faltan = [v[0] for k, v in db.FUENTES.items() if k not in elegidos]
        faltan += [v for k, v in backup.NOMBRES.items() if k not in elegidos]
        if faltan:
            log.append("   Sin archivo: " + ", ".join(faltan))
        if "veeam" in elegidos:
            from collections import Counter
            cnt = Counter((f["_seccion"], f["_estado"] or f["_motivo"] or "-") for f in elegidos["veeam"][1])
            log.append("")
            log.append("Veeam - estados tal como vienen en el reporte (filas):")
            for (sec, est), n in cnt.most_common():
                log.append(f"  {n:>6}  {sec}: {est}")
        if db.DB_PATH.exists():
            import cruce
            con = db.conectar()
            try:
                if con.execute("SELECT COUNT(*) FROM equipos").fetchone()[0]:
                    log += cruce.resumen_texto(con)
            finally:
                con.close()
        return log

    if db.DB_PATH.exists():
        _copia_segura(db.DB_PATH, db.BAK_PATH)
    con = db.conectar()
    try:
        for fuente, (p, filas) in elegidos.items():
            if fuente in backup.NOMBRES:   # historia de Veeam ONE: se acumula en su propia tabla
                ses, info = filas
                nuevas = backup.guardar_sesiones(con, fuente, ses, info)
                st = p.stat()
                con.execute("INSERT OR REPLACE INTO importaciones VALUES (?,?,?,?,?,?,?)",
                            (fuente, str(p.relative_to(db.RAW)), st.st_size, st.st_mtime, len(ses),
                             datetime.now().strftime("%Y-%m-%d %H:%M"), info.get("aviso")))
                if ses:
                    log.append(f"OK {nombre_fuente(fuente)}: {p.name}: {len(ses)} sesiones ({nuevas} nuevas)")
                else:
                    log.append(f"!! {nombre_fuente(fuente)}: {p.name} no trae sesiones"
                               + (" (el reporte dice 'No data available')" if info.get("sin_datos") else "")
                               + "; se conserva la historia anterior")
                if info.get("aviso"):
                    log.append(f"   Aviso de Veeam ONE: {info['aviso']} Revisar la recolección de datos en Veeam ONE.")
                continue
            regs = [r for r in PARSERS[fuente](filas, cfg) if r["clave_origen"]]
            nombre = db.FUENTES[fuente][0]
            if not regs:
                log.append(f"!! {nombre}: {p.name} no produjo filas válidas; se conservan los datos anteriores")
                continue
            con.execute("DELETE FROM registros WHERE fuente=?", (fuente,))
            con.executemany("""INSERT INTO registros (fuente, clave, clave_origen, nombre, uuid, serie, ip, so, tipo, grupo,
                               ultimo_contacto, estado, detalle) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            [(r["fuente"], r["clave_origen"], r["clave_origen"], r["nombre"], r["uuid"], r["serie"], r["ip"],
                              r["so"], r["tipo"], r["grupo"], r["ultimo_contacto"], r["estado"],
                              json.dumps({k: v for k, v in r["detalle"].items() if v not in (None, "")}, ensure_ascii=False, default=str))
                             for r in regs])
            st = p.stat()
            con.execute("INSERT OR REPLACE INTO importaciones VALUES (?,?,?,?,?,?,?)",
                        (fuente, str(p.relative_to(db.RAW)), st.st_size, st.st_mtime, len(regs),
                         datetime.now().strftime("%Y-%m-%d %H:%M"), None))
            log.append(f"OK {nombre:<17} {p.name}: {len(regs)} registros")
            if fuente == "ad":
                log.extend(aviso_fechas_ad(filas, regs))
        for p in ignorados:   # se anotan para que no figuren como bajada nueva hasta que cambien
            st = p.stat()
            rel = str(p.relative_to(db.RAW))
            con.execute("INSERT OR REPLACE INTO importaciones VALUES (?,?,?,?,?,?,?)",
                        ("ignorado:" + rel, rel, st.st_size, st.st_mtime, 0, datetime.now().strftime("%Y-%m-%d %H:%M"), "ignorado"))
        resolver_claves(con)
        reconstruir_equipos(con, cfg)
        guardar_firma(con, cfg)
        con.execute("CREATE TABLE IF NOT EXISTS app_meta (k TEXT PRIMARY KEY, v TEXT)")
        con.execute("INSERT OR REPLACE INTO app_meta VALUES ('lectura', ?)", (LECTURA,))
        con.commit()
        n = con.execute("SELECT COUNT(*) FROM equipos").fetchone()[0]
        log.append("")
        log.append(f"Equipos consolidados: {n}")
    finally:
        con.close()
    return log


if __name__ == "__main__":
    diag = "--diagnostico" in sys.argv
    lineas = importar(solo_diagnostico=diag)
    texto = "\n".join(lineas)
    print(texto)
    if diag:
        (db.BASE / "diagnostico.txt").write_text(texto, encoding="utf-8")
        print(f"\nGuardado en {db.BASE / 'diagnostico.txt'}")
