"""Inventario Cooporativo - análisis de cruce entre aplicaciones.

Explica por qué un equipo queda en una sola aplicación y propone coincidencias
probables (misma IP, nombre parecido, host de Nagios cargado por IP).
"""
import json
import re
from collections import Counter, defaultdict

import db

_IP = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
FUENTES_EQ = ["ad", "vcenter", "s1", "patch", "nagios", "veeam"]
IPS_IGNORADAS = {"127.0.0.1", "0.0.0.0", "169.254.0.0"}


def segmento(r):
    """Agrupador para explicar de dónde salen los equipos de cada aplicación."""
    det = json.loads(r["detalle"] or "{}")
    f = r["fuente"]
    if f in ("s1", "patch"):
        return "Dominio " + (det.get("Dominio") or "(vacío)")
    if f == "nagios":
        n = (r["nombre"] or "").strip()
        if _IP.match(n):
            return "Cargado por IP"
        return "DNS " + (n.split(".", 1)[1].lower() if "." in n else "(nombre corto)")
    if f == "ad":
        return "OU " + (r["grupo"] or "(raíz)")
    if f == "vcenter":
        return "Cluster " + (r["grupo"] or "(vacío)")
    return det.get("Ubicación") or "—"


def raiz(clave):
    """Nombre sin sufijos cortos (-U, -NV, _OLD) ni separadores, para detectar nombres parecidos."""
    s = clave.upper()
    s = re.sub(r"[-_][A-Z0-9]{1,3}$", "", s)
    return re.sub(r"[^A-Z0-9]", "", s)


def analizar(con, ejemplos=8):
    nombres = {k: v[0] for k, v in db.FUENTES.items()}
    eqs = {r["clave"]: dict(r) for r in con.execute("SELECT * FROM equipos")}
    total = len(eqs) or 1

    # 1) combinaciones de presencia
    combos = Counter()
    for e in eqs.values():
        combos[tuple(f for f in FUENTES_EQ if e[f"en_{f}"])] += 1
    combinaciones = [{"apps": [nombres[f] for f in c], "n": n, "pct": 100 * n / total}
                     for c, n in combos.most_common()]

    # 2) equipos que están en una sola aplicación, agrupados por dominio / DNS / OU
    solo = []
    regs_por_clave = defaultdict(list)
    for r in con.execute("SELECT * FROM registros"):
        regs_por_clave[r["clave"]].append(r)
    for f in FUENTES_EQ:
        claves = [k for k, e in eqs.items() if e["cant_fuentes"] == 1 and e[f"en_{f}"]]
        if not claves:
            continue
        seg = Counter()
        ej = defaultdict(list)
        for k in claves:
            s = segmento(regs_por_clave[k][0])
            seg[s] += 1
            if len(ej[s]) < ejemplos:
                ej[s].append(k)
        solo.append({"fuente": f, "app": nombres[f], "n": len(claves),
                     "segmentos": [{"seg": s, "n": n, "ejemplos": ej[s]} for s, n in seg.most_common(12)]})
    solo.sort(key=lambda x: -x["n"])

    # 3) misma IP con nombres distintos
    por_ip = defaultdict(set)
    for r in con.execute("SELECT ip, clave FROM registros WHERE ip IS NOT NULL AND ip != ''"):
        if r["ip"] not in IPS_IGNORADAS and _IP.match(r["ip"]):
            por_ip[r["ip"]].add(r["clave"])
    # Nagios cargado por IP: el "nombre" es la IP
    for k, e in eqs.items():
        if _IP.match(k):
            por_ip[k].add(k)
    for r in con.execute("SELECT DISTINCT clave FROM registros WHERE fuente='nagios'"):
        if r["clave"] not in eqs and _IP.match(r["clave"]):   # host de Nagios cargado por IP que no es equipo
            por_ip[r["clave"]].add(r["clave"])
    cand_ip = []
    for ip, claves in por_ip.items():
        claves = sorted(claves)
        if 2 <= len(claves) <= 4 and any(eqs[c]["cant_fuentes"] < 3 for c in claves if c in eqs):
            cand_ip.append({"ip": ip, "equipos": [(c, [nombres[f] for f in FUENTES_EQ if eqs.get(c, {}).get(f"en_{f}")] if c in eqs else ["Nagios"])
                                                  for c in claves]})
    compartidas = sum(1 for c in por_ip.values() if len(c) > 4)

    # 4) nombres parecidos (difieren en un sufijo corto o en separadores)
    por_raiz = defaultdict(list)
    for k in eqs:
        if not _IP.match(k):
            por_raiz[raiz(k)].append(k)
    cand_nombre = [{"raiz": r, "equipos": [(c, [nombres[f] for f in FUENTES_EQ if eqs[c][f"en_{f}"]]) for c in sorted(cs)]}
                   for r, cs in por_raiz.items() if len(cs) > 1 and r]

    solo_nagios = con.execute("SELECT COUNT(DISTINCT clave) FROM registros WHERE fuente='nagios' "
                              "AND clave NOT IN (SELECT clave FROM equipos)").fetchone()[0]
    return {"total": len(eqs), "combinaciones": combinaciones, "solo": solo, "solo_nagios": solo_nagios,
            "cand_ip": sorted(cand_ip, key=lambda x: x["ip"]), "ips_compartidas": compartidas,
            "cand_nombre": sorted(cand_nombre, key=lambda x: x["raiz"])}


def resumen_texto(con):
    """Resumen SIN nombres de equipos, para compartir."""
    a = analizar(con, ejemplos=0)
    out = ["", "=== Cruce entre aplicaciones (sin nombres de equipos) ===", f"Equipos consolidados: {a['total']}", "",
           "Combinaciones más frecuentes (en qué aplicaciones aparece cada equipo):"]
    for c in a["combinaciones"][:15]:
        out.append(f"  {c['n']:>6}  ({c['pct']:4.1f}%)  {' + '.join(c['apps'])}")
    out += ["", "Equipos que están en UNA sola aplicación, por dominio / DNS / OU:"]
    for s in a["solo"]:
        out.append(f"  {s['app']}: {s['n']}")
        for g in s["segmentos"]:
            out.append(f"      {g['n']:>6}  {g['seg']}")
    out += ["", f"Grupos con la misma IP y distinto nombre: {len(a['cand_ip'])}  (IPs usadas por más de 4 equipos, ignoradas: {a['ips_compartidas']})",
            f"Grupos con nombres parecidos (difieren en sufijo o separadores): {len(a['cand_nombre'])}"]
    return out
