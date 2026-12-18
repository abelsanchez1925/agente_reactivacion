"""Seguimiento de interesados: a qué asesor le toca, aviso con copia y escalamiento.

Reglas (Abel, 17 dic):
- Si el cliente ya tiene asesor, el caso es de ese asesor.
- Si no tiene, se asigna al asesor con menos casos abiertos (y, a igualdad, con menos
  clientes en su cartera). Se balancea por carga, no al azar, para que sea explicable.
- Cada caso dispara un correo al asesor con copia a la Gerencia Comercial
  (`[seguimiento].copias`), con lo que dijo el cliente y qué hacer.
- Si el asesor no registra ninguna acción en N horas (por defecto 48), se escala a
  `[seguimiento].escalar_a`.
"""
from __future__ import annotations

from collections import Counter

from . import envio
from .clientes import Cliente, leer as leer_clientes
from .config import Config
from .registro import Registro


def plantel(cfg: Config) -> dict[str, str]:
    """Asesores disponibles {nombre: correo}: los de la configuración o, si no hay, los de la base."""
    if cfg.asesores:
        return dict(cfg.asesores)
    return {c.asesor: c.asesor_correo for c in leer_clientes(cfg.archivo_clientes) if c.asesor}


def elegir_asesor(cfg: Config, reg: Registro, c: Cliente | None) -> tuple[str, str, str]:
    """Devuelve (nombre, correo, motivo)."""
    equipo = plantel(cfg)
    if c and c.asesor:
        return c.asesor, c.asesor_correo or equipo.get(c.asesor, ""), "es su asesor"
    if not equipo:
        return "", "", "no hay asesores configurados"
    carga = reg.carga_por_asesor()
    cartera = Counter(x.asesor for x in leer_clientes(cfg.archivo_clientes) if x.asesor)
    nombre = min(equipo, key=lambda a: (carga.get(a, 0), cartera.get(a, 0), a))
    return nombre, equipo[nombre], f"cliente sin asesor: asignado a quien tenía menos casos ({carga.get(nombre, 0)})"


QUE_HACER = {
    "interes": "Llamarle hoy. Confirmar qué le interesa y preparar la cotización.",
    "humano": "Llamarle hoy. Pidió hablar con una persona.",
    "sensible": "Llamarle hoy. Preguntó por precio, crédito, plazos o tiene un reclamo: eso lo responde una persona.",
    "otro": "Leer lo que escribió y responderle hoy. El bot no lo entendió.",
}


def avisar(cfg: Config, lead_id: int, c: Cliente | None, remitente: str, canal: str, intencion: str, texto: str,
           asesor: str, correo_asesor: str, motivo: str, clave: bool) -> str:
    nombre = c.razon_social if c else remitente
    asunto = f"{'[CUENTA CLAVE] ' if clave else ''}Cliente respondió: {nombre} · caso #{lead_id} para {asesor or 'asignar'}"
    cuerpo = (
        f"{asesor or 'Equipo'}:\n\n{nombre} respondió al mensaje de reactivación.\n\n"
        f"Lo que dijo ({canal}): {texto[:500]}\n\n"
        f"Qué hacer: {QUE_HACER.get(intencion, QUE_HACER['otro'])}\n"
        f"Contacto: {c.contacto_nombre if c else remitente}{(' · ' + c.cargo) if c else ''}\n"
        f"Correo: {c.correo if c else '-'} · Celular: {c.celular if c else '-'}\n"
        f"Segmento: {c.segmento_valor if c else '-'} · Línea: {c.linea if c else '-'}\n"
        f"Asignado a {asesor or '(nadie)'} porque {motivo}.\n\n"
        f"Cuando lo contacte, regístrelo: python -m agente gestionar --lead {lead_id} --nota \"...\"\n"
        f"Si en {cfg.horas_escalamiento} horas no hay registro, el caso se escala a la Gerencia Comercial.\n")
    destino = correo_asesor or (cfg.copias_seguimiento[0] if cfg.copias_seguimiento else cfg.coordinadora_correo)
    if not destino:
        return "sin destinatario"
    copias = tuple(x for x in cfg.copias_seguimiento if x != destino)
    para = envio.destinatario_final(cfg, "correo", destino)
    m = envio.armar_correo(cfg, para, asunto, cuerpo, destino, copias=copias)
    try:
        return envio.enviar_correo(cfg, m, cfg.carpeta_salida / "avisos", lead_id)
    except envio.EnvioError as e:
        return f"error: {e}"


def escalar(cfg: Config) -> list[int]:
    """Escala los casos asignados sin acción registrada en N horas. Correr cada hora."""
    reg = Registro(cfg.base_registro)
    escalados = []
    try:
        destinos = cfg.escalar_a or cfg.copias_seguimiento
        for l in reg.leads_sin_accion(cfg.horas_escalamiento):
            asunto = f"Caso #{l['id']} sin atender {cfg.horas_escalamiento} h: {l['cliente_id']} ({l['asesor']})"
            cuerpo = (f"El caso #{l['id']} se asignó a {l['asesor']} el {l['actualizado']} y no tiene ninguna acción "
                      f"registrada.\n\nLo que dijo el cliente: {l['texto']}\n\n"
                      f"Reasignar: python -m agente asignar --lead {l['id']} --asesor \"Nombre\"\n")
            if destinos:
                para = envio.destinatario_final(cfg, "correo", destinos[0])
                m = envio.armar_correo(cfg, para, asunto, cuerpo, destinos[0], copias=tuple(destinos[1:]))
                try:
                    envio.enviar_correo(cfg, m, cfg.carpeta_salida / "avisos", 50000 + l["id"])
                except envio.EnvioError:
                    continue
            reg.marcar_escalado(l["id"])
            escalados.append(l["id"])
    finally:
        reg.cerrar()
    return escalados
