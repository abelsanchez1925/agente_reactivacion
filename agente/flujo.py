"""Los tres pasos semanales: preparar la cola, enviar lo aprobado, reportar."""
from __future__ import annotations

import csv
import html
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from . import envio, mensajes, reglas
from .clientes import leer as leer_clientes
from .config import Config
from .registro import Registro

COLUMNAS_COLA = ["envio_id", "cliente", "contacto", "segmento", "asesor", "canal", "destinatario",
                 "asunto_o_plantilla", "vista_previa", "aprobado", "comentario"]


def carpeta_ciclo(cfg: Config, ciclo: str) -> Path:
    p = cfg.carpeta_salida / ciclo
    p.mkdir(parents=True, exist_ok=True)
    return p


def _csv(ruta: Path, columnas: list[str], filas: list[dict]) -> None:
    # utf-8-sig para que Excel abra bien las tildes.
    with ruta.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas, extrasaction="ignore")
        w.writeheader()
        w.writerows(filas)


# --- 1. preparar ----------------------------------------------------------
def preparar(cfg: Config, ciclo: str, hoy: date) -> dict:
    reg = Registro(cfg.base_registro)
    try:
        if reg.ciclo_ya_preparado(ciclo):
            raise RuntimeError(f"El ciclo {ciclo} ya fue preparado. Use otro nombre de ciclo.")
        clientes = leer_clientes(cfg.archivo_clientes)
        decisiones = reglas.decidir_todos(clientes, cfg, hoy)

        cola, tareas, revision = [], [], []
        for d in decisiones:
            c = d.cliente
            if d.accion == "automatico":
                if reg.esta_en_no_contactar(c.correo, c.celular):
                    d.accion, d.canales, d.motivo = "excluido", [], "En la lista de no contactar"
                elif reg.esta_pospuesto(c.cliente_id, hoy):
                    d.accion, d.canales, d.motivo = "pospuesto", [], "Respondió 'ahora no': pospuesto"
                elif reg.mensajes_ultimos_dias(c.cliente_id, cfg.dias_entre_mensajes):
                    d.accion, d.canales, d.motivo = "en_espera", [], f"Ya recibió un mensaje en los últimos {cfg.dias_entre_mensajes} días"
                elif reg.mensajes_ultimos_30_dias(c.cliente_id) + len(d.canales) > cfg.max_mensajes_mes:
                    d.accion, d.canales, d.motivo = "revision", [], f"Superaría el tope de {cfg.max_mensajes_mes} mensajes al mes"
            reg.guardar_decision(ciclo, d)

            if d.accion == "automatico":
                for canal in d.canales:
                    if canal == "correo":
                        asunto, cuerpo = mensajes.correo(c, cfg, d.plantilla)
                        destino, vista = c.correo, cuerpo
                    else:
                        asunto = mensajes.whatsapp_nombre_plantilla(cfg, d.plantilla)
                        vista = mensajes.whatsapp_vista_previa(c, cfg, d.plantilla)
                        cuerpo = json.dumps({"parametros": mensajes.whatsapp_parametros(c, cfg, d.plantilla),
                                             "plantilla": asunto, "vista_previa": vista}, ensure_ascii=False)
                        destino = c.celular
                    eid = reg.crear_envio(ciclo, c.cliente_id, c.contacto_nombre, canal, destino, asunto, cuerpo)
                    cola.append({
                        "envio_id": eid, "cliente": c.razon_social, "contacto": c.contacto_nombre,
                        "segmento": c.segmento_valor, "asesor": c.asesor or "(sin asesor)", "canal": canal,
                        "plantilla": d.plantilla, "dias": d.dias_sin_compra,
                        "destinatario": destino, "asunto_o_plantilla": asunto,
                        "vista_previa": vista, "aprobado": "", "comentario": "",
                    })
            elif d.accion == "tarea_asesor":
                tareas.append({
                    "asesor": c.asesor, "cliente": c.razon_social, "contacto": c.contacto_nombre, "cargo": c.cargo,
                    "correo": c.correo, "celular": c.celular, "segmento": c.segmento_valor, "linea": c.linea,
                    "ultima_compra": c.ultima_compra, "dias_sin_compra": d.dias_sin_compra, "motivo": d.motivo,
                    "resultado_llamada": "",
                })
            elif d.accion == "revision":
                revision.append({"cliente": c.razon_social, "contacto": c.contacto_nombre, "asesor": c.asesor,
                                 "motivo": d.motivo})
        reg.db.commit()

        out = carpeta_ciclo(cfg, ciclo)
        _csv(out / "cola_aprobacion.csv", COLUMNAS_COLA, cola)
        _csv(out / "tareas_asesores.csv", ["asesor", "cliente", "contacto", "cargo", "correo", "celular", "segmento",
                                           "linea", "ultima_compra", "dias_sin_compra", "motivo", "resultado_llamada"],
             sorted(tareas, key=lambda t: (t["asesor"], t["segmento"])))
        _csv(out / "revision_manual.csv", ["cliente", "contacto", "asesor", "motivo"], revision)
        _vista_previa_html(out / "vista_previa.html", ciclo, cola, cfg)

        resumen = Counter(d.accion for d in decisiones)
        resumen_txt = "\n".join(f"{k}: {v}" for k, v in sorted(resumen.items()))
        (out / "resumen.txt").write_text(
            f"Ciclo {ciclo} preparado el {hoy.isoformat()} en modo {cfg.modo}\n"
            f"Mensajes en cola: {len(cola)}\n{resumen_txt}\n", encoding="utf-8")
        return {"carpeta": out, "cola": len(cola), "tareas": len(tareas), "revision": len(revision),
                "por_accion": dict(resumen)}
    finally:
        reg.cerrar()


def _vista_previa_html(ruta: Path, ciclo: str, cola: list[dict], cfg: Config) -> None:
    aviso = ("<p class='aviso'>MODO PRUEBA: todos los mensajes se desviarán a "
             f"{html.escape(cfg.destinatario_prueba_correo or '(sin correo de prueba)')} / "
             f"{html.escape(cfg.destinatario_prueba_whatsapp or '(sin WhatsApp de prueba)')}</p>") if cfg.en_prueba else ""
    tarjetas = "".join(
        f"<div class='m'><div class='cab'>#{f['envio_id']} · {html.escape(f['canal'])} · "
        f"{html.escape(f['cliente'])} ({html.escape(f['segmento'])}) → {html.escape(f['destinatario'])}</div>"
        f"<div class='as'>{html.escape(f['asunto_o_plantilla'])}</div><pre>{html.escape(f['vista_previa'])}</pre></div>"
        for f in cola)
    ruta.write_text(f"""<!DOCTYPE html><html lang="es"><meta charset="utf-8">
<title>Cola de aprobación {html.escape(ciclo)}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:900px;margin:2rem auto;color:#222}}
.aviso{{background:#fff3cd;padding:.6rem 1rem;border-radius:6px}}.m{{border:1px solid #ddd;border-radius:8px;margin:1rem 0;padding:.8rem}}
.cab{{font-size:.85rem;color:#555}}.as{{font-weight:600;margin:.4rem 0}}pre{{white-space:pre-wrap;font-family:inherit;margin:0}}</style>
<h1>Cola de aprobación · {html.escape(ciclo)}</h1>{aviso}
<p>{len(cola)} mensajes. Para aprobar, escriba SI en la columna <b>aprobado</b> de cola_aprobacion.csv.</p>{tarjetas}</html>""",
                    encoding="utf-8")


# --- 2. enviar ------------------------------------------------------------
def enviar(cfg: Config, ciclo: str, aprobado_por: str, aprobados: set[int] | None = None,
           limite: int | None = None) -> dict:
    """Envía lo aprobado. Sin `aprobados`, lee la columna 'aprobado' de la cola (modo por mensaje).
    Con `limite`, lo que excede queda como 'diferido' y vuelve a la cola del día siguiente."""
    out = carpeta_ciclo(cfg, ciclo)
    if aprobados is None:
        ruta_cola = out / "cola_aprobacion.csv"
        if not ruta_cola.exists():
            raise RuntimeError(f"No existe {ruta_cola}. Primero ejecute 'preparar'.")
        with ruta_cola.open(encoding="utf-8-sig", newline="") as f:
            aprobados = {int(r["envio_id"]) for r in csv.DictReader(f)
                         if r.get("aprobado", "").strip().lower() in ("si", "sí", "s", "x")}

    base = {c.cliente_id: c for c in leer_clientes(cfg.archivo_clientes)}
    responder_a = {k: c.asesor_correo for k, c in base.items()}
    reg = Registro(cfg.base_registro)
    conteo = Counter()
    try:
        enviados = 0
        for e in reg.envios_del_ciclo(ciclo, "pendiente_aprobacion"):
            if limite is not None and enviados >= limite and e["id"] in aprobados:
                reg.actualizar_envio(e["id"], "diferido", f"Tope diario de {limite} alcanzado")
                conteo["diferido"] += 1
                continue
            if e["id"] not in aprobados:
                reg.actualizar_envio(e["id"], "rechazado", "No aprobado en la cola")
                conteo["rechazado"] += 1
                continue
            # Última verificación: alguien pudo pedir la baja entre preparar y enviar.
            cli = base.get(e["cliente_id"])
            if reg.esta_en_no_contactar(e["destinatario_real"], *( [cli.correo, cli.celular] if cli else [])):
                reg.actualizar_envio(e["id"], "rechazado", "Pidió la baja antes del envío")
                conteo["rechazado"] += 1
                continue
            para = envio.destinatario_final(cfg, e["canal"], e["destinatario_real"])
            try:
                if e["canal"] == "correo":
                    m = envio.armar_correo(cfg, para, e["asunto"], e["cuerpo"], e["destinatario_real"],
                                           responder_a.get(e["cliente_id"], ""))
                    res = envio.enviar_correo(cfg, m, out / "correos", e["id"])
                else:
                    datos = json.loads(e["cuerpo"])
                    carga = envio.carga_whatsapp(cfg, para, datos["parametros"], datos.get("plantilla", ""))
                    res = envio.enviar_whatsapp(cfg, carga, out / "whatsapp", e["id"])
                estado = "simulado" if res.startswith("simulado") else "enviado"
                enviados += 1
                reg.actualizar_envio(e["id"], estado, res, para, aprobado_por)
                conteo[estado] += 1
            except envio.EnvioError as err:
                reg.actualizar_envio(e["id"], "error", str(err), para, aprobado_por)
                if "131050" in str(err):  # el cliente detuvo el marketing desde WhatsApp
                    reg.agregar_no_contactar(e["destinatario_real"], "detuvo el marketing desde WhatsApp (131050)")
                conteo["error"] += 1
    finally:
        reg.cerrar()
    return dict(conteo)


# --- 3. reporte -----------------------------------------------------------
def reporte(cfg: Config, ciclo: str) -> str:
    reg = Registro(cfg.base_registro)
    try:
        decs = reg.db.execute("SELECT * FROM decisiones WHERE ciclo=?", (ciclo,)).fetchall()
        if not decs:
            raise RuntimeError(f"No hay decisiones registradas para el ciclo {ciclo}")
        envs = reg.envios_del_ciclo(ciclo)
        fecha_ciclo = min(d["fecha"] for d in decs)
        resp = reg.db.execute("SELECT * FROM respuestas WHERE fecha>=?", (fecha_ciclo,)).fetchall()
        bajas = reg.db.execute("SELECT COUNT(*) FROM no_contactar WHERE fecha>=?", (fecha_ciclo,)).fetchone()[0]
    finally:
        reg.cerrar()

    clientes = {c.cliente_id: c for c in leer_clientes(cfg.archivo_clientes)}
    inicio = datetime.fromisoformat(fecha_ciclo).date()

    def recuperado(cid: str) -> bool:
        c = clientes.get(cid)
        return bool(c and c.ultima_compra and c.ultima_compra > inicio)

    grupos = {"automatico": "Mensaje automático", "tarea_asesor": "Llamada del asesor", "control": "Grupo de control"}
    por_grupo = {}
    for clave in grupos:
        ids = {d["cliente_id"] for d in decs if d["accion"] == clave}
        rec = sum(recuperado(i) for i in ids)
        resp_ids = {r["cliente_id"] for r in resp if r["cliente_id"] in ids}
        por_grupo[clave] = (len(ids), len(resp_ids), rec)

    est = Counter(e["estado"] for e in envs)
    canal = Counter((e["canal"], e["estado"]) for e in envs)
    tipos = Counter(r["tipo"] for r in resp)
    acciones = Counter(d["accion"] for d in decs)

    lineas = [f"# Reporte de reactivación · ciclo {ciclo}", "",
              f"Generado: {date.today().isoformat()} · modo {cfg.modo}"
              + (" · **los envíos fueron de prueba, no a clientes**" if cfg.en_prueba else ""), "",
              "## Resultado contra el grupo de control", "",
              "| Grupo | Clientes | Respondieron | Volvieron a comprar | Tasa de recompra |",
              "|---|---|---|---|---|"]
    for clave, nombre in grupos.items():
        n, r, rec = por_grupo[clave]
        tasa = f"{rec / n:.0%}" if n else "—"
        lineas.append(f"| {nombre} | {n} | {r} | {rec} | {tasa} |")
    n_a, _, r_a = por_grupo["automatico"]
    n_c, _, r_c = por_grupo["control"]
    if n_a and n_c:
        lineas += ["", f"Diferencia automático vs. control: {(r_a / n_a - r_c / n_c) * 100:+.1f} puntos. "
                       + ("Con menos de ~200 clientes por grupo, la diferencia es indicativa, no concluyente."
                          if min(n_a, n_c) < 200 else "")]
    lineas += ["", "## Envíos", "",
               "| Estado | Cantidad |", "|---|---|", *[f"| {k} | {v} |" for k, v in sorted(est.items())], "",
               "| Canal | Estado | Cantidad |", "|---|---|---|",
               *[f"| {c} | {s} | {v} |" for (c, s), v in sorted(canal.items())], "",
               "## Respuestas registradas", "",
               "| Tipo | Cantidad |", "|---|---|", *[f"| {k} | {v} |" for k, v in sorted(tipos.items())],
               f"| bajas (lista de no contactar) | {bajas} |", "",
               "## Decisiones del ciclo", "", "| Acción | Clientes/contactos |", "|---|---|",
               *[f"| {k} | {v} |" for k, v in sorted(acciones.items())], "",
               "Recompra = la fecha de última compra en la base es posterior al inicio del ciclo. "
               "Actualice la base antes de generar el reporte."]
    texto = "\n".join(lineas) + "\n"
    (carpeta_ciclo(cfg, ciclo) / "reporte_viernes.md").write_text(texto, encoding="utf-8")
    return texto
