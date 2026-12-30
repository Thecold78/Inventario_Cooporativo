"""Inventario Cooporativo - módulo de Monitoreo (Nagios / Checkmk).

Alcance (decisión 30/12/2026): se monitorean SERVIDORES. Las estaciones no se monitorean: si alguna aparece en
Nagios se muestra aparte para revisarla. Los hosts que sólo están en Nagios (access points, switches, impresoras…)
no son equipos del inventario: no se analizan, sólo se informa cuántos son.

Usa las mismas reglas que los hallazgos ("Servidores sin monitoreo", "Hosts caídos en Nagios") para que los
números coincidan en toda la aplicación.
"""
import json

import views

SERVICIOS = [("ok", "Servicios OK"), ("warn", "Warning"), ("unk", "Unknown"), ("crit", "Críticos"), ("pend", "Pendientes")]
ESTADO_NAGIOS = {"OK": "UP", "Caído": "DOWN", "Inalcanzable": "UNREACH"}


def _nagios_por_clave(con):
    """clave -> {sitio, ok, warn, unk, crit, pend, estado} desde los registros de Nagios."""
    out = {}
    for r in con.execute("SELECT clave, grupo, estado, detalle FROM registros WHERE fuente='nagios'"):
        try:
            det = json.loads(r["detalle"] or "{}")
        except ValueError:
            det = {}
        d = {k: int(det.get(nombre) or 0) for k, nombre in SERVICIOS}
        d.update({"sitio": r["grupo"] or "", "estado_host": (r["estado"] or "").upper()})
        out[r["clave"]] = d
    return out


def _filas(con, where, nag):
    filas = []
    for e in con.execute(f"SELECT * FROM equipos WHERE {where} ORDER BY clave"):
        d = dict(e)
        d.update(nag.get(e["clave"], {k: 0 for k, _ in SERVICIOS}))
        d.setdefault("sitio", "")
        d["nagios"] = ESTADO_NAGIOS.get(e["alerta"] or "", e["alerta"] or "")
        filas.append(d)
    return filas


def resumen(con, cfg):
    nag = _nagios_por_clave(con)
    defs = {h[0]: h for h in views.hallazgos_def(cfg)}
    w = lambda hid: views.where_hallazgo(hid, defs[hid][4])  # noqa: E731 - mismas reglas que los hallazgos
    srv = f"categoria='Servidor' AND COALESCE(baja,0)=0 AND COALESCE(obsoleto,0)=0"
    prendido = f"{srv} AND {views.PRENDIDA}"

    caidos = _filas(con, f"categoria='Servidor' AND {w('monitor-caido')}", nag)
    sin_monitoreo = _filas(con, w("srv-sin-alerta"), nag)
    excluidos = _filas(con, f"{prendido} AND alerta='Excluido'", nag)
    up = _filas(con, f"{prendido} AND alerta='OK'", nag)
    criticos = [f for f in up if f["crit"] > 0]
    apagadas = _filas(con, f"{srv} AND NOT ({views.PRENDIDA}) AND en_nagios=1", nag)
    estaciones = _filas(con, "categoria='Estación' AND en_nagios=1 AND COALESCE(baja,0)=0 AND COALESCE(obsoleto,0)=0", nag)

    total = con.execute(f"SELECT COUNT(*) FROM equipos WHERE {prendido}").fetchone()[0]
    a_monitorear = total - len(excluidos)
    monitoreados = len(up) + len(caidos)
    solo_nagios = con.execute("SELECT COUNT(DISTINCT clave) FROM registros WHERE fuente='nagios' "
                              "AND clave NOT IN (SELECT clave FROM equipos)").fetchone()[0]

    sitios = {}
    for f in up + caidos:
        s = sitios.setdefault(f["sitio"] or "(sin sitio)", {"sitio": f["sitio"] or "(sin sitio)", "up": 0, "down": 0, "unreach": 0, "crit": 0})
        if f["alerta"] == "OK":
            s["up"] += 1
        elif f["alerta"] == "Caído":
            s["down"] += 1
        else:
            s["unreach"] += 1
        if f["crit"]:
            s["crit"] += 1
    return {
        "total": total, "a_monitorear": a_monitorear, "monitoreados": monitoreados,
        "pct": round(100 * monitoreados / a_monitorear) if a_monitorear else None,
        "caidos": caidos, "criticos": criticos, "sin_monitoreo": sin_monitoreo, "excluidos": excluidos,
        "apagadas": apagadas, "estaciones": estaciones, "up": up, "solo_nagios": solo_nagios,
        "down": sum(1 for f in caidos if f["alerta"] == "Caído"), "unreach": sum(1 for f in caidos if f["alerta"] != "Caído"),
        "sitios": sorted(sitios.values(), key=lambda s: s["sitio"].lower()),
    }


LISTAS = {"caidos": "Servidores caídos (DOWN / UNREACH)", "criticos": "Servidores UP con servicios críticos",
          "sin_monitoreo": "Servidores sin monitoreo", "excluidos": "Servidores excluidos de monitoreo",
          "estaciones": "Estaciones en monitoreo", "apagadas": "VMs apagadas que siguen en monitoreo",
          "todos": "Servidores monitoreados"}


def lista_csv(con, cfg, lista):
    r = resumen(con, cfg)
    filas = r["up"] + r["caidos"] if lista == "todos" else r.get(lista, [])
    cab = ["equipo", "estado_nagios", "sitio", "servicios_ok", "warning", "unknown", "criticos", "pendientes",
           "sistema", "sucursal", "ip", "vm", "estado_vm"]
    datos = [[f["clave"], f["nagios"], f["sitio"], f["ok"], f["warn"], f["unk"], f["crit"], f["pend"],
              f.get("so"), f.get("sucursal"), f.get("ip"), f.get("vm_nombre"), f.get("vm_estado")] for f in filas]
    return cab, datos
