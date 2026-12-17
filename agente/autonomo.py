"""Modo autónomo: el bot escribe solo, dentro de límites, con plantillas aprobadas una vez.

Candados antes de cada envío diario:
1. El bot no está en pausa (la coordinadora puede pausarlo con un comando).
2. Las plantillas y reglas vigentes son exactamente las que la coordinadora aprobó.
   Si alguien cambia un texto o una regla, el bot se detiene hasta nueva aprobación.
3. Es día hábil y está dentro del horario de envío.
4. Las bajas de los últimos 7 días no superan el umbral (por defecto 2 %). Si lo
   superan, el bot se pausa solo y avisa.
5. No más de `tope_diario` mensajes por día; el resto queda para el día siguiente.
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime

from . import flujo, mensajes
from .config import Config
from .registro import Registro
from .respuestas import notificar_coordinadora

MUESTRA_MINIMA = 50  # con menos envíos, una sola baja dispararía la pausa

CLAVES_REGLAS = ("dias_dormido", "dias_mora_maxima", "porcentaje_control", "max_mensajes_mes", "segmentos_asesor",
                 "segmentos_cuenta_clave", "dias_entre_mensajes", "dias_posponer", "tope_diario",
                 "dominios_personales", "firma_gerencia", "empresa")


def huella(cfg: Config) -> str:
    """Huella de todo lo que la coordinadora aprueba: textos de las plantillas y reglas."""
    h = hashlib.sha256()
    for p in mensajes.archivos_plantillas():
        h.update(p.name.encode())
        h.update(p.read_bytes())
    for k in CLAVES_REGLAS:
        h.update(f"{k}={getattr(cfg, k)!r}".encode())
    return h.hexdigest()[:16]


def aprobar(cfg: Config, por: str) -> str:
    reg = Registro(cfg.base_registro)
    try:
        hu = huella(cfg)
        reg.poner_estado("plantillas_aprobadas", f"{hu}|{por}")
        return hu
    finally:
        reg.cerrar()


def pausar(cfg: Config, motivo: str) -> None:
    reg = Registro(cfg.base_registro)
    reg.poner_estado("pausa", motivo)
    reg.cerrar()


def reanudar(cfg: Config) -> None:
    reg = Registro(cfg.base_registro)
    reg.db.execute("DELETE FROM estado WHERE clave='pausa'")
    reg.cerrar()


def estado(cfg: Config) -> dict:
    reg = Registro(cfg.base_registro)
    try:
        ap = reg.leer_estado("plantillas_aprobadas")
        pausa = reg.leer_estado("pausa")
        bajas, env = reg.tasa_bajas(7)
        leads = {r["estado"]: r["n"] for r in reg.db.execute("SELECT estado, COUNT(*) n FROM leads GROUP BY estado")}
        return {
            "pausa": pausa[0] if pausa else "",
            "aprobado_por": ap[0].split("|")[1] if ap else "",
            "aprobado_el": ap[1] if ap else "",
            "plantillas_vigentes": bool(ap and ap[0].split("|")[0] == huella(cfg)),
            "bajas_7d": bajas, "enviados_7d": env, "interesados": leads,
        }
    finally:
        reg.cerrar()


def verificar(cfg: Config, ahora: datetime) -> str:
    """Devuelve '' si se puede enviar, o el motivo por el que no."""
    reg = Registro(cfg.base_registro)
    try:
        if p := reg.leer_estado("pausa"):
            return f"Bot en pausa desde {p[1]}: {p[0]}"
        ap = reg.leer_estado("plantillas_aprobadas")
        if not ap:
            return "Las plantillas y reglas no han sido aprobadas. Ejecute 'aprobar-plantillas'."
        if ap[0].split("|")[0] != huella(cfg):
            return "Cambiaron las plantillas o las reglas después de la aprobación. Hay que aprobarlas de nuevo."
        bajas, env = reg.tasa_bajas(7)
        if env >= MUESTRA_MINIMA and bajas / env * 100 > cfg.umbral_bajas_pct:
            motivo = f"Pausa automática: {bajas} bajas sobre {env} envíos en 7 días (umbral {cfg.umbral_bajas_pct} %)"
            reg.poner_estado("pausa", motivo)
            notificar_coordinadora(cfg, "El bot de reactivación se pausó solo", motivo + "\n\nRevise el mensaje y "
                                   "reanude con: python -m agente reanudar", cfg.carpeta_salida / "avisos")
            return motivo
    finally:
        reg.cerrar()
    if ahora.weekday() >= 5:
        return "Fin de semana: no se envía"
    if not cfg.hora_inicio <= ahora.hour < cfg.hora_fin:
        return f"Fuera del horario de envío ({cfg.hora_inicio}:00 a {cfg.hora_fin}:00)"
    return ""


def correr(cfg: Config, ahora: datetime | None = None, hoy: date | None = None) -> dict:
    """Ciclo diario: prepara, y si pasan los candados envía hasta el tope del día."""
    ahora = ahora or datetime.now()
    hoy = hoy or ahora.date()
    motivo = verificar(cfg, ahora)
    if motivo:
        return {"enviado": False, "motivo": motivo}
    if cfg.aprobacion != "plantillas":
        return {"enviado": False, "motivo": "autonomia.aprobacion = 'mensaje': use preparar/enviar con la cola"}
    ciclo = f"AUTO-{hoy.isoformat()}"
    prep = flujo.preparar(cfg, ciclo, hoy)
    reg = Registro(cfg.base_registro)
    try:
        pend = reg.envios_del_ciclo(ciclo, "pendiente_aprobacion")
        clientes_cc = {d["cliente_id"] for d in reg.db.execute(
            "SELECT cliente_id FROM decisiones WHERE ciclo=? AND segmento IN (%s)" %
            ",".join("?" * len(cfg.segmentos_cuenta_clave)), (ciclo, *cfg.segmentos_cuenta_clave))} \
            if cfg.segmentos_cuenta_clave else set()
        # Prioridad: cuentas clave primero, luego el resto en el orden de la base.
        orden = sorted(pend, key=lambda e: (e["cliente_id"] not in clientes_cc, e["id"]))
        ids = [e["id"] for e in orden]
    finally:
        reg.cerrar()
    ap = estado(cfg)["aprobado_por"]
    res = flujo.enviar(cfg, ciclo, f"plantillas aprobadas por {ap}", aprobados=set(ids[:cfg.tope_diario]),
                       limite=cfg.tope_diario)
    # Lo que no entró por el tope no es un rechazo: queda para mañana.
    reg = Registro(cfg.base_registro)
    n = reg.db.execute("UPDATE envios SET estado='diferido', detalle='Tope diario: sale otro día' "
                       "WHERE ciclo=? AND estado='rechazado' AND detalle='No aprobado en la cola'", (ciclo,)).rowcount
    reg.cerrar()
    if n:
        res["rechazado"] = res.get("rechazado", 0) - n
        res["diferido"] = res.get("diferido", 0) + n
        if not res["rechazado"]:
            res.pop("rechazado")
    return {"enviado": True, "ciclo": ciclo, "preparado": prep, "resultado": res}
