"""Inventario Cooporativo - aplicación web local (http://127.0.0.1:8001)."""
import csv
from datetime import datetime
import io
import os
import threading
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode

from typing import List

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import contratos
import cruce
import db
import acciones as acc
import backup as bkp
import monitoreo as mon
import bajas as baj
import soporte as sop
import sucursales as suc
import excepciones as exc
import identidad
import marca
import importar as imp
import views

AQUI = Path(__file__).resolve().parent
app = FastAPI(title="Inventario Cooporativo", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=AQUI / "static"), name="static")
tpl = Jinja2Templates(directory=AQUI / "templates")
tpl.env.globals["clase"] = views.clase_estado
tpl.env.filters["fecha"] = views.fmt
tpl.env.filters["dias"] = views.dias_desde
tpl.env.filters["md"] = views.md
tpl.env.globals["VERSION"] = db.VERSION
ULTIMO_LOG = {"lineas": []}

try:  # Starlette >= 0.29 usa TemplateResponse(request, nombre, ctx); las anteriores (nombre, ctx)
    import starlette
    _NUEVO = tuple(int(x) for x in starlette.__version__.split(".")[:2]) >= (0, 29)
except Exception:
    _NUEVO = True


def render(request, nombre, contexto):
    contexto["request"] = request
    contexto.setdefault("modo_servidor", getattr(request.state, "servidor", False))
    contexto.setdefault("usuario", getattr(request.state, "usuario", None))
    contexto.setdefault("perfil", getattr(request.state, "perfil", "administrador"))
    contexto.setdefault("marca", marca.meta())
    contexto.setdefault("tema", marca.tema())
    contexto.setdefault("temas", marca.TEMAS)
    if _NUEVO:
        return tpl.TemplateResponse(request, nombre, contexto)
    return tpl.TemplateResponse(nombre, contexto)


_PAGINA_ACCESO = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><title>Inventario Cooporativo</title>
<link rel="stylesheet" href="/static/estilo.css"></head><body style="display:grid;place-items:center;min-height:100vh">
<div class="tarjeta" style="max-width:520px"><h2>{titulo}</h2><p>{texto}</p></div></body></html>"""


# Escrituras que corresponden a Configuración: sólo Administrador (0.33.3)
RUTAS_CONFIGURACION = ("/configuracion/", "/licencias/", "/sucursales/", "/soporte/")
PAGINAS_CONFIGURACION = ("configuracion", "apariencia", "soporte", "licencias", "redes")


@app.middleware("http")
async def control_de_acceso(request: Request, call_next):
    """Modo servidor: identifica al usuario (cabecera que pone IIS) y aplica su perfil a TODAS las rutas.
    Modo local (PC): sin cambios, quien abre la app puede todo."""
    request.state.servidor = identidad.activo()
    request.state.usuario = None
    request.state.perfil = "administrador"   # modo local (PC): sin usuarios, puede todo
    if not request.state.servidor:
        return await call_next(request)
    if request.url.path.startswith("/static/") or request.url.path == "/ping":   # /ping: sólo dice que está viva y su versión
        return await call_next(request)
    cfg = identidad.config()
    usuario = identidad.normalizar(request.headers.get(cfg["cabecera"]))
    if not usuario:
        return HTMLResponse(_PAGINA_ACCESO.format(titulo="Acceso sólo por la dirección oficial",
                            texto="Entrá a Inventario Cooporativo por su dirección https (con tu usuario de Windows)."), status_code=401)
    pf = identidad.perfil(usuario)
    if pf is None:
        return HTMLResponse(_PAGINA_ACCESO.format(titulo="Sin acceso",
                            texto=f"El usuario {usuario} no está habilitado. Pedí el acceso al equipo de Sistemas."), status_code=403)
    request.state.usuario, request.state.perfil = usuario, pf
    if request.url.path == "/apagar":
        return PlainTextResponse("En el servidor la aplicación no se puede cerrar desde el navegador.", status_code=403)
    if request.method not in ("GET", "HEAD"):
        if request.url.path.startswith(RUTAS_CONFIGURACION) and pf != "administrador":
            return HTMLResponse(_PAGINA_ACCESO.format(titulo="Sólo administradores",
                                texto="Todo lo que está en Configuración (accesos, apariencia, soporte de SO, licencias contratadas, "
                                      "redes y sucursales) lo modifica el perfil Administrador."), status_code=403)
        if pf == "consulta":
            return HTMLResponse(_PAGINA_ACCESO.format(titulo="Perfil de consulta",
                                texto="Tu perfil permite ver y exportar. Para registrar o modificar datos hace falta el perfil de Gestión."), status_code=403)
    return await call_next(request)


@app.on_event("startup")
def al_iniciar():
    con = db.conectar()
    try:
        releer = imp.hace_falta_releer(con)
        if not releer:
            imp.recalcular_si_hace_falta(con)
    finally:
        con.close()
    if releer:   # la versión nueva lee los archivos distinto: se vuelve a importar raw
        ULTIMO_LOG["lineas"] = ["Versión nueva: se volvieron a leer los archivos de raw al iniciar.", ""] + imp.importar()


def ctx(request, con, **kw):
    imp.recalcular_si_hace_falta(con)
    base = {"request": request, "pendientes": imp.cambios_pendientes(con),
            "hay_datos": con.execute("SELECT COUNT(*) FROM equipos").fetchone()[0] > 0,
            "acc_pend": acc.contar_pendientes(con)}
    base.update(kw)
    return base


@app.get("/", response_class=HTMLResponse)
def resumen(request: Request):
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        kk = views.kpis(con)
        kk["nec"] = views.parque(con, cfg)[0]["nec"]
        _, kk["alertas"], kk["agentes"] = views.licencias_contratadas(con, cfg)
        return render(request, "resumen.html", ctx(
            request, con, pagina="resumen", k=kk, cob=views.cobertura(con, cfg),
            apps=views.por_aplicacion(con), bajadas=views.bajadas(con), desg=views.desglose_total(con, cfg),
            hall=[h for h in views.hallazgos(con, cfg) if h["n"]][:6]))
    finally:
        con.close()


@app.get("/equipos", response_class=HTMLResponse)
def equipos(request: Request, q: str = "", cat: List[str] = Query(default=[]), h: List[str] = Query(default=[]),
            falta: List[str] = Query(default=[]), dom: List[str] = Query(default=[]), parq: List[str] = Query(default=[]),
            sof: List[str] = Query(default=[]), lic: str = "", que: str = "", sog: str = "", suc: List[str] = Query(default=[])):
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        total, filas, titulo_h = views.listar_equipos(con, cfg, q, cat, h, falta, dom=dom, parq=parq, sof=sof, lic=lic, que=que, sog=sog, suc=suc)
        return render(request, "equipos.html", ctx(
            request, con, pagina="equipos", total=total, filas=filas, titulo_h=titulo_h,
            f={"q": q, "cat": cat, "h": h, "falta": falta, "dom": dom, "parq": parq, "sof": sof, "lic": lic, "que": que, "sog": sog, "suc": suc}, fuentes=db.FUENTES, esp=cfg["controles_esperados"], esp_ap=cfg.get("controles_vm_apagada", []),
            busq=views.modo_busqueda(con, q), no_equipos=views.fuera_del_inventario(con, q),
            hall=views.hallazgos_def(cfg), qs=request.url.query, tipos_acc=acc.TIPOS, estados_decl=exc.CONTROLES, sistemas=views.sistemas(con),
            grupos_so=views.GRUPOS_SO,
            filtros=views.opciones_filtros(con, cfg, {"cat": cat, "h": h, "falta": falta, "parq": parq, "dom": dom, "sof": sof, "suc": suc}),
            qs_sin_h=urlencode([(k, v) for k, v in request.query_params.multi_items() if k != "h"])))
    finally:
        con.close()


@app.get("/equipos.csv")
def equipos_csv(q: str = "", cat: List[str] = Query(default=[]), h: List[str] = Query(default=[]),
                falta: List[str] = Query(default=[]), dom: List[str] = Query(default=[]), parq: List[str] = Query(default=[]),
                sof: List[str] = Query(default=[]), lic: str = "", que: str = "", sog: str = "", suc: List[str] = Query(default=[])):
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        _, filas, _ = views.listar_equipos(con, cfg, q, cat, h, falta, limite=1_000_000, dom=dom, parq=parq, sof=sof, lic=lic, que=que, sog=sog, suc=suc)
    finally:
        con.close()
    buf = io.StringIO()
    cols = ["clave", "nombre", "categoria", "virtual", "so", "ip", "en_ad", "en_vcenter", "en_s1", "en_patch",
            "en_nagios", "en_veeam", "edr", "parches", "alerta", "backup", "ad_estado", "ultimo_contacto",
            "duplicado", "dup_detalle", "faltantes", "problemas", "fuera_inventario",
            "vm_estado", "dominio", "en_dominio", "activo", "parque", "so_familia",
            "obsoleto", "vigente", "dias_sin_conexion", "anteriores", "vm_encendido", "a_cubrir", "excluidos", "baja", "hostname", "vm_nombre", "ou", "sin_uso", "ultimo_usuario", "so_grupo", "soporte", "soporte_fin", "s1_no_compat", "sin_parcheo", "sucursal", "dias_s1", "dias_patch", "dias_ad"]
    w = csv.writer(buf, delimiter=";")
    w.writerow(cols)
    for r in filas:
        w.writerow([r.get(c) for c in cols])
    data = "﻿" + buf.getvalue()
    return StreamingResponse(iter([data]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=equipos.csv"})


@app.get("/equipo/{clave}", response_class=HTMLResponse)
def equipo(request: Request, clave: str):
    con = db.conectar()
    try:
        eq, regs = views.detalle_equipo(con, clave)
        if not eq:   # ya no figura en ninguna bajada: si se dio de baja, mostrar su registro
            if con.execute("SELECT 1 FROM bajas_registro WHERE clave=?", (clave,)).fetchone():
                return RedirectResponse("/bajas?q=" + quote(clave))
            return RedirectResponse("/equipos")
        return render(request, "equipo.html", ctx(
            request, con, pagina="equipos", eq=eq, regs=regs, controles=views.CONTROLES,
            excs=exc.listar(con, clave), opciones=exc.CONTROLES, hist=exc.historial(con, clave),
            accs=acc.listar(con, clave, estado="todas"), tipos_acc=acc.TIPOS, auto_acc=acc.AUTO,
            hist_acc=acc.historial(con, clave), bajas_eq=baj.listar(con, clave=clave)))
    finally:
        con.close()


@app.get("/novedades", response_class=HTMLResponse)
def novedades(request: Request):
    con = db.conectar()
    try:
        return render(request, "novedades.html", ctx(request, con, pagina="novedades", items=views.novedades()))
    finally:
        con.close()


@app.get("/hallazgos", response_class=HTMLResponse)
def hallazgos(request: Request):
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        return render(request, "hallazgos.html", ctx(
            request, con, pagina="hallazgos", temas=views.hallazgos_por_tema(views.hallazgos(con, cfg))))
    finally:
        con.close()


async def leer_form(request):
    """Lee un formulario sin depender de python-multipart."""
    cuerpo = (await request.body()).decode("utf-8", errors="replace")
    return _con_usuario(request, {k: v[0] for k, v in parse_qs(cuerpo, keep_blank_values=True).items()})


def _con_usuario(request, f):
    """En el servidor, el responsable es siempre el usuario que entró (no se puede escribir otro nombre)."""
    u = getattr(request.state, "usuario", None)
    if u:
        f["responsable"] = u
    return f


@app.post("/equipo/{clave}/excepcion")
async def declarar(request: Request, clave: str):
    f = await leer_form(request)
    con = db.conectar()
    try:
        exc.agregar(con, clave, f.get("control", ""), f.get("motivo", ""), f.get("responsable", ""), f.get("vence") or None)
        imp.recalcular(con)
    finally:
        con.close()
    return RedirectResponse(f"/equipo/{quote(clave)}", status_code=303)


@app.post("/excepcion/{exc_id}/quitar")
async def quitar_excepcion(request: Request, exc_id: int):
    f = await leer_form(request)
    con = db.conectar()
    try:
        exc.quitar(con, exc_id, f.get("motivo", ""), f.get("responsable", ""))
        imp.recalcular(con)
    finally:
        con.close()
    volver = f.get("volver") or "/excepciones"
    return RedirectResponse(volver if volver.startswith("/") else "/excepciones", status_code=303)


def _volver(f, defecto="/acciones"):
    v = f.get("volver") or defecto
    return v if v.startswith("/") and not v.startswith("//") else defecto


@app.post("/acciones/registrar")
async def registrar_accion(request: Request):
    cuerpo = (await request.body()).decode("utf-8", errors="replace")
    datos = parse_qs(cuerpo, keep_blank_values=True)
    f = _con_usuario(request, {k: v[0] for k, v in datos.items()})
    con = db.conectar()
    try:
        tipo = f.get("tipo", "")
        if tipo.startswith("est:"):   # estado declarado para varios equipos: cambia el cálculo
            for clave in dict.fromkeys(c for c in datos.get("clave", []) if c):
                exc.agregar(con, clave, tipo[4:], f.get("detalle", ""), f.get("responsable", ""), f.get("limite") or None)
            imp.recalcular(con)
        else:
            acc.registrar(con, datos.get("clave", []), tipo, f.get("detalle", ""), f.get("responsable", ""),
                          f.get("ticket", ""), f.get("limite") or None)
    finally:
        con.close()
    return RedirectResponse(_volver(f), status_code=303)


@app.post("/accion/{acc_id}/estado")
async def estado_accion(request: Request, acc_id: int):
    f = await leer_form(request)
    con = db.conectar()
    try:
        acc.cambiar(con, acc_id, f.get("estado", ""), f.get("nota", ""), f.get("responsable", ""))
    finally:
        con.close()
    return RedirectResponse(_volver(f), status_code=303)


@app.get("/acciones", response_class=HTMLResponse)
def ver_acciones(request: Request, estado: str = "pendientes", tipo: str = "", q: str = ""):
    con = db.conectar()
    try:
        return render(request, "acciones.html", ctx(
            request, con, pagina="acciones", filas=acc.listar(con, estado=estado, tipo=tipo, q=q),
            tipos=acc.TIPOS, auto=acc.AUTO, f={"estado": estado, "tipo": tipo, "q": q}, qs=request.url.query,
            dias_hist=db.cargar_config().get("dias_historial", 90)))
    finally:
        con.close()


@app.get("/acciones.csv")
def acciones_csv(estado: str = "pendientes", tipo: str = "", q: str = ""):
    con = db.conectar()
    try:
        filas = acc.listar(con, estado=estado, tipo=tipo, q=q)
    finally:
        con.close()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    cols = ["clave", "descripcion", "detalle", "responsable", "ticket", "limite", "estado", "creada", "cerrada",
            "nota_cierre", "ou", "ultimo_usuario"]
    w.writerow(["equipo", "accion", "detalle", "responsable", "ticket", "fecha_limite", "estado", "registrada", "cerrada",
                "nota_cierre", "ou", "ultimo_usuario"])
    for r in filas:
        w.writerow([r.get(c) for c in cols])
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=acciones.csv"})


@app.get("/bajas", response_class=HTMLResponse)
def ver_bajas(request: Request, q: str = "", estado: str = ""):
    con = db.conectar()
    try:
        return render(request, "bajas.html", ctx(
            request, con, pagina="bajas", filas=baj.listar(con, q=q, estado_f=estado), estados=baj.ESTADOS,
            cuentas=baj.contar(con), f={"q": q, "estado": estado}, qs=request.url.query))
    finally:
        con.close()


@app.get("/bajas.csv")
def bajas_csv(q: str = "", estado: str = ""):
    con = db.conectar()
    try:
        filas = baj.listar(con, q=q, estado_f=estado)
    finally:
        con.close()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["declarada", "responsable", "motivo", "evidencia_al_declarar"] + baj.CAMPOS_CSV
               + ["figuraba_en", "salidas", "sigue_en", "estado", "confirmada", "reaparecio", "quitada", "nota_quitada"])
    for b in filas:
        w.writerow([b["declarada"], b["responsable"], b["motivo"], b["evidencia_txt"]] + [b["ficha"].get(c) for c in baj.CAMPOS_CSV]
                   + [", ".join(b["figuraba"]), ", ".join(f"{a} {d}" for a, d in b["salidas"]), ", ".join(b["sigue_en"]),
                      b["estado"], b["confirmada"], b["reaparecio"], b["quitada"], b["nota_quitada"]])
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=registro_bajas.csv"})


@app.get("/excepciones", response_class=HTMLResponse)
def ver_excepciones(request: Request, q: str = ""):
    con = db.conectar()
    try:
        return render(request, "excepciones.html", ctx(request, con, pagina="excepciones",
                                                       filas=[x for x in exc.listar(con) if x["control"] != "Baja"],
                                                       hist=exc.historial(con, q=q, sin_bajas=True), q=q,
                                                       bajas_cuentas=baj.contar(con),
                                                       dias_hist=db.cargar_config().get("dias_historial", 90)))
    finally:
        con.close()


@app.get("/historial.csv")
def historial_csv(q: str = ""):
    con = db.conectar()
    try:
        filas = exc.historial(con, q=q, sin_bajas=True)
    finally:
        con.close()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    cols = ["fecha", "clave", "control", "descripcion", "accion", "motivo", "responsable", "detalle"]
    w.writerow(cols)
    for r in filas:
        w.writerow([r.get(c) for c in cols])
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=historial_estados.csv"})


@app.get("/configuracion/apariencia", response_class=HTMLResponse)
def configuracion_apariencia(request: Request, ok: str = "", error: str = ""):
    return configuracion(request, ok=ok, error=error, pagina="apariencia")


@app.get("/configuracion/licencias", response_class=HTMLResponse)
def configuracion_licencias(request: Request, ok: str = ""):
    """Licencias contratadas (las editan Gestión y Administrador: las rutas /licencias/* no son de /configuracion/)."""
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        contr, _, _ = views.licencias_contratadas(con, cfg)
        return render(request, "licencias_config.html", ctx(request, con, pagina="licencias", contr=contr, ok=ok,
                                                             herramientas=contratos.HERRAMIENTAS, alcances=contratos.ALCANCES))
    finally:
        con.close()


@app.get("/configuracion/redes", response_class=HTMLResponse)
def configuracion_redes(request: Request, ok: List[str] = Query(default=[]), error: str = "", existe: str = ""):
    return ver_sucursales(request, ok=ok, error=error, existe=existe, vista="redes")


@app.get("/configuracion", response_class=HTMLResponse)
def configuracion(request: Request, ok: str = "", error: str = "", aviso: str = "", probar: str = "", pagina: str = "configuracion"):
    con = db.conectar()
    try:
        prueba = None
        if probar.strip() and getattr(request.state, "perfil", "administrador") == "administrador":
            identidad.limpiar_cache()
            pf, motivo = identidad.evaluar(con, probar.strip())
            prueba = {"usuario": probar.strip(), "perfil": pf, "motivo": motivo,
                      "grupos": sorted(identidad.grupos_de(probar.strip()))}
        return render(request, "configuracion.html", ctx(
            request, con, pagina=pagina if pagina in ("configuracion", "apariencia") else "configuracion", ok=ok, error=error, aviso=aviso, max_kb=marca.MAX_BYTES // 1024,
            accesos=identidad.listar(con), respaldo=identidad.respaldo(), hist_accesos=identidad.historial(con, 100),
            nombre_perfil=identidad.NOMBRE_PERFIL, prueba=prueba, probar=probar))
    finally:
        con.close()


@app.post("/configuracion/accesos/guardar")
async def acceso_guardar(request: Request):
    f = await leer_form(request)
    con = db.conectar()
    try:
        mov, aviso = identidad.guardar(con, f.get("tipo"), f.get("nombre"), f.get("perfil"),
                                       getattr(request.state, "usuario", None), f.get("nota"))
    except identidad.AccesoInvalido as e:
        return RedirectResponse("/configuracion?" + urlencode({"error": str(e)}) + "#accesos", status_code=303)
    finally:
        con.close()
    q = {"ok": "acceso-" + mov.lower().replace(" ", "")}
    if aviso:
        q["aviso"] = aviso
    return RedirectResponse("/configuracion?" + urlencode(q) + "#accesos", status_code=303)


@app.post("/configuracion/accesos/quitar")
async def acceso_quitar(request: Request):
    f = await leer_form(request)
    con = db.conectar()
    try:
        identidad.quitar(con, int(f.get("id") or 0), getattr(request.state, "usuario", None))
    except identidad.AccesoInvalido as e:
        return RedirectResponse("/configuracion?" + urlencode({"error": str(e)}) + "#accesos", status_code=303)
    except ValueError:
        pass
    finally:
        con.close()
    return RedirectResponse("/configuracion?ok=acceso-quitado#accesos", status_code=303)


@app.post("/configuracion/logo")
async def subir_logo(request: Request):
    """Recibe el logo como JSON {datos: base64, fondo_claro} (la app no usa formularios multipart)."""
    import base64
    try:
        cuerpo = await request.json()
        datos = base64.b64decode(cuerpo.get("datos") or "", validate=True)
        marca.guardar(datos, getattr(request.state, "usuario", None), cuerpo.get("fondo_claro"))
    except marca.LogoInvalido as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except ValueError:
        return JSONResponse({"ok": False, "error": "No se pudo leer el archivo enviado."}, status_code=400)
    return {"ok": True}


@app.post("/configuracion/logo/fondo")
async def fondo_logo(request: Request):
    f = await leer_form(request)
    marca.guardar_fondo(f.get("fondo_claro") == "1", f.get("responsable"))
    return RedirectResponse("/configuracion/apariencia?ok=fondo", status_code=303)


@app.post("/configuracion/tema")
async def guardar_tema(request: Request):
    f = await leer_form(request)
    marca.guardar_tema(f.get("tema", "auto"), f.get("responsable"))
    return RedirectResponse("/configuracion/apariencia?ok=tema", status_code=303)


@app.post("/configuracion/logo/quitar")
async def quitar_logo(request: Request):
    await leer_form(request)
    marca.quitar()
    return RedirectResponse("/configuracion/apariencia?ok=quitado", status_code=303)


@app.get("/marca/logo")
def ver_logo():
    f, mime = marca.archivo()
    if not f:
        return Response(status_code=404)
    # Un SVG se sirve sin permiso para ejecutar nada (aunque se abra suelto en el navegador)
    return FileResponse(f, media_type=mime, headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                                                     "X-Content-Type-Options": "nosniff", "Cache-Control": "max-age=86400"})


@app.get("/favicon.ico")
def favicon():
    f, mime = marca.archivo()
    if not f:
        return Response(status_code=204)
    return FileResponse(f, media_type=mime, headers={"Cache-Control": "max-age=3600"})


@app.get("/ping")
def ping():
    return {"ok": True, "version": db.VERSION}


@app.post("/apagar")
def apagar():
    """Cierra la aplicación: deja una marca para que el .bat no quede esperando y termina el proceso."""
    try:
        (db.BASE / ".apagado").write_text("1", encoding="utf-8")
    except OSError:
        pass
    threading.Timer(0.8, lambda: os._exit(0)).start()
    return {"ok": True}


@app.post("/licencias/agregar")
async def licencia_agregar(request: Request):
    f = await leer_form(request)
    con = db.conectar()
    try:
        contratos.agregar(con, f.get("herramienta"), f.get("producto"), f.get("alcance"), f.get("contratadas"), f.get("consola"))
    finally:
        con.close()
    return RedirectResponse("/configuracion/licencias?ok=agregada", status_code=303)


@app.post("/licencias/{lic_id}/guardar")
async def licencia_guardar(request: Request, lic_id: int):
    f = await leer_form(request)
    con = db.conectar()
    try:
        contratos.actualizar(con, lic_id, f.get("herramienta"), f.get("producto"), f.get("alcance"),
                             f.get("contratadas"), f.get("consola"))
    finally:
        con.close()
    return RedirectResponse("/configuracion/licencias?ok=guardada", status_code=303)


@app.post("/licencias/{lic_id}/borrar")
async def licencia_borrar(request: Request, lic_id: int):
    con = db.conectar()
    try:
        contratos.borrar(con, lic_id)
    finally:
        con.close()
    return RedirectResponse("/configuracion/licencias?ok=borrada", status_code=303)


@app.get("/parque", response_class=HTMLResponse)
def ver_parque(request: Request):
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        k, fuera_por, por_so, lic = views.parque(con, cfg)
        contr, alertas, k["agentes"] = views.licencias_contratadas(con, cfg)
        k["alertas"] = alertas
        return render(request, "parque.html", ctx(request, con, pagina="parque", k=k, fuera_por=fuera_por, por_so=por_so,
                                                  lic=lic, conc=views.conciliacion(con, cfg), contr=contr,
                                                  herramientas=contratos.HERRAMIENTAS, alcances=contratos.ALCANCES))
    finally:
        con.close()


@app.get("/backup", response_class=HTMLResponse)
def ver_backup(request: Request):
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        return render(request, "backup.html", ctx(request, con, pagina="backup", b=bkp.resumen(con, cfg),
                                                  cfg_proxies=", ".join(cfg.get("backup_proxies", [])),
                                                  cfg_dias=cfg.get("dias_historial_backup", 120)))
    finally:
        con.close()


@app.get("/backup.csv")
def backup_csv(lista: str = "revisar"):
    """Listas de la pantalla Backup: revisar (servidores encendidos), apagadas, noexigidas o todas."""
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        b = bkp.resumen(con, cfg)
    finally:
        con.close()
    filas = {"revisar": b["problemas"], "apagadas": b["apagadas"], "noexigidas": b["no_exigidas"],
             "todas": b["filas"] + b["apagadas"] + b["no_exigidas"]}.get(lista, b["problemas"])
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["equipo", "vm", "sistema_operativo", "categoria", "estado_vcenter", "estado_backup", "ultimo_punto",
                "horas_desde_ultimo_punto", "rango", "fallas_seguidas", "ultimo_ok", "puntos_restauracion", "jobs", "motivo", "ou", "proxy"])
    for d in filas:
        w.writerow([d["clave"], d.get("vm_nombre"), d.get("so"), d.get("categoria"), d.get("vm_estado"),
                    "Sin backup" if d["backup"] == "Falta" else d["backup"], d.get("ult"), d.get("horas"),
                    {"ok": "dentro del objetivo", "atrasado": "atrasada", "critico": "crítica", "sin": "sin punto",
                     "agente": "por agente", "excluido": "excluida"}.get(d.get("rango"), d.get("rango")),
                    d.get("racha"), d.get("ult_ok"), d.get("puntos"), ", ".join(d.get("jobs") or []), d.get("motivo_veeam"),
                    d.get("ou"), "sí" if d.get("proxy") else ""])
    nombre = {"revisar": "backup_servidores_a_revisar", "apagadas": "backup_servidores_apagados",
              "noexigidas": "backup_vms_no_servidores", "todas": "backup_todas"}.get(lista, "backup")
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={nombre}_{datetime.now():%Y%m%d}.csv"})


@app.get("/monitoreo", response_class=HTMLResponse)
def ver_monitoreo(request: Request):
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        return render(request, "monitoreo.html", ctx(request, con, pagina="monitoreo", m=mon.resumen(con, cfg)))
    finally:
        con.close()


@app.get("/monitoreo.csv")
def monitoreo_csv(lista: str = "caidos"):
    if lista not in mon.LISTAS:
        lista = "caidos"
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        cab, datos = mon.lista_csv(con, cfg, lista)
    finally:
        con.close()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(cab)
    w.writerows(datos)
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename=monitoreo_{lista}_{datetime.now():%Y%m%d}.csv"})


@app.get("/sucursales", response_class=HTMLResponse)
def ver_sucursales(request: Request, ok: List[str] = Query(default=[]), error: str = "", existe: str = "", vista: str = "reporte"):
    con = db.conectar()
    try:
        filas, total = views.resumen_sucursales(con, db.cargar_config())
        vista = "redes" if vista == "redes" else "reporte"
        return render(request, "sucursales.html", ctx(request, con, pagina="redes" if vista == "redes" else "sucursales", vista=vista,
                                                      resumen=filas, total=total,
                                                      columnas=views.COLUMNAS_SUCURSAL, redes=suc.redes(con),
                                                      nombres=suc.nombres(con), guardados=ok, error=error, existe=existe))
    finally:
        con.close()


@app.post("/sucursales/guardar")
async def guardar_sucursal(request: Request):
    f = await leer_form(request)
    con = db.conectar()
    try:
        try:
            if f.get("modo") == "agregar":   # alta: no pisa una red existente
                red = suc.agregar(con, f.get("red", ""), f.get("sucursal", ""), f.get("nota", ""), f.get("responsable", ""))
            else:                            # edición de una red existente (sucursal o descripción)
                red = suc.guardar(con, f.get("red", ""), f.get("sucursal", ""), f.get("nota", ""), f.get("responsable", ""))
        except suc.YaExiste as e:
            return RedirectResponse("/configuracion/redes?error=" + quote(e.red) + "&existe=" + quote(e.sucursal) + "#redes", status_code=303)
        except ValueError:
            return RedirectResponse("/configuracion/redes?error=" + quote(f.get("red", "")) + "#redes", status_code=303)
        if f.get("recalcular", "1") == "1":
            imp.recalcular(con)
    finally:
        con.close()
    return RedirectResponse("/configuracion/redes?ok=" + quote(red) + "#redes", status_code=303)


@app.post("/sucursales/quitar")
async def quitar_red_sucursal(request: Request):
    f = await leer_form(request)
    con = db.conectar()
    try:
        try:
            red = suc.quitar(con, f.get("red", ""))
        except ValueError:
            return RedirectResponse("/configuracion/redes?error=" + quote(f.get("red", "")), status_code=303)
        imp.recalcular(con)
    finally:
        con.close()
    return RedirectResponse("/configuracion/redes?ok=" + quote(f"{red} quitada") + "#redes", status_code=303)


@app.post("/sucursales/renombrar")
async def renombrar_sucursal(request: Request):
    f = await leer_form(request)
    con = db.conectar()
    try:
        n = suc.renombrar(con, f.get("viejo", ""), f.get("nuevo", ""), f.get("responsable", ""))
        if n:
            imp.recalcular(con)
    finally:
        con.close()
    return RedirectResponse("/configuracion/redes?ok=" + quote(f"{f.get('viejo', '')} → {f.get('nuevo', '')} ({n} red(es))"), status_code=303)


@app.get("/soporte", response_class=HTMLResponse)
def ver_soporte(request: Request, ok: List[str] = Query(default=[])):
    cfg = db.cargar_config()
    con = db.conectar()
    try:
        return render(request, "soporte.html", ctx(request, con, pagina="soporte", filas=sop.listar(con, cfg),
                                                   dias_aviso=cfg.get("dias_soporte_por_vencer", 180),
                                                   fuente=sop.FUENTE_FECHAS, verificado=sop.VERIFICADO, guardados=ok))
    finally:
        con.close()


@app.post("/soporte/guardar")
async def guardar_soporte(request: Request):
    f = await leer_form(request)
    con = db.conectar()
    try:
        modo = f.get("modo", "fecha")
        fin = "indefinido" if modo == "indefinido" else (None if modo == "sin" else f.get("fin"))
        sop.guardar(con, f.get("grupo", ""), fin, f.get("s1_no") == "1", f.get("nota", ""), f.get("responsable", ""),
                    patch_no=f.get("patch_no") == "1")
        if f.get("recalcular", "1") == "1":   # "Guardar todos" recalcula una sola vez, en el último
            imp.recalcular(con)
    finally:
        con.close()
    return RedirectResponse("/soporte?ok=" + quote(f.get("grupo", "")) + "#" + quote(f.get("grupo", "")), status_code=303)


@app.get("/cruce", response_class=HTMLResponse)
def ver_cruce(request: Request):
    con = db.conectar()
    try:
        return render(request, "cruce.html", ctx(request, con, pagina="cruce", a=cruce.analizar(con)))
    finally:
        con.close()


@app.get("/importar", response_class=HTMLResponse)
def importar_ver(request: Request):
    con = db.conectar()
    try:
        archivos = []
        for p in imp.archivos_raw():
            fuente, filas, avisos = imp.detectar(p)
            if fuente in bkp.NOMBRES:   # reporte de historia de Veeam: (sesiones, info)
                ses, info = filas
                n, aviso = len(ses), ("el reporte no trae sesiones" if not ses else "")
            else:
                n, aviso = len(filas), "; ".join(avisos)
            archivos.append({"nombre": str(p.relative_to(db.RAW)), "fuente": imp.nombre_fuente(fuente) if fuente else None,
                             "aviso": aviso, "filas": n})
        return render(request, "importar.html", ctx(
            request, con, pagina="importar", archivos=archivos, log=ULTIMO_LOG["lineas"], raw=str(db.RAW)))
    finally:
        con.close()


_IMPORTANDO = threading.Lock()


@app.post("/importar")
def importar_ahora():
    if not _IMPORTANDO.acquire(blocking=False):   # dos personas a la vez: la segunda espera el resultado de la primera
        with _IMPORTANDO:
            pass
        return RedirectResponse("/importar", status_code=303)
    try:
        ULTIMO_LOG["lineas"] = imp.importar()
    finally:
        _IMPORTANDO.release()
    return RedirectResponse("/importar", status_code=303)
