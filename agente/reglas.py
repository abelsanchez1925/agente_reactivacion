"""Reglas de negocio: quién se contacta, por qué canal y quién no.

Modelo v2 (17 dic): el bot hace todo el primer acercamiento, también a clientes
grandes; los segmentos de cuenta clave (A) reciben una plantilla propia firmada por
la Gerencia. `segmentos_asesor` queda vacío por defecto; si se llena, esos segmentos
vuelven a ser llamada del asesor (modelo v1).

Reglas (borrador, pendiente de aprobación de la Presidencia):
- No se contacta a quien pidió no ser contactado (LOPDP art. 16).
- No se contacta a excluidos: judiciales, agencias, sector público, perdidos por
  calidad o por causa externa.
- No se contacta a quien debe más de N días (por defecto 60).
- Clientes grandes y medianos (A, B) con asesor: tarea de llamada al asesor, sin
  mensaje automático.
- Clientes pequeños (C) o sin asesor: mensaje automático. Excepción: un cliente A
  sin asesor va a revisión para que la Gerencia lo asigne (configurable).
- Personas naturales: nunca automático sin consentimiento (LOPDP art. 2).
- WhatsApp solo con permiso (opt-in) registrado. Correo solo a direcciones
  corporativas (no gmail, hotmail, etc.).
- Un porcentaje fijo de los elegibles queda como grupo de control y no recibe nada.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date

from .clientes import Cliente
from .config import Config

SEMILLA_CONTROL = "granasa-reactivacion-piloto-1"

EXCLUSIONES_VALIDAS = {
    "judicial": "Judicial (compra única por obligación legal)",
    "agencia": "Agencia de medios (contacto personal del asesor)",
    "sector_publico": "Sector público",
    "calidad": "Perdido por calidad (requiere contacto de la Gerencia)",
    "causa_externa": "Perdido por causa externa (tema de dirección)",
}


@dataclass
class Decision:
    cliente: Cliente
    estado: str  # activo | dormido | sin_historial
    accion: str  # excluido | control | tarea_asesor | automatico | revision | activo
    motivo: str = ""
    canales: list[str] = field(default_factory=list)
    dias_sin_compra: int | None = None
    plantilla: str = "general"  # general | cuenta_clave


def en_grupo_control(cliente_id: str, porcentaje: int) -> bool:
    """Asignación estable: el mismo cliente cae siempre en el mismo grupo."""
    h = hashlib.sha256(f"{SEMILLA_CONTROL}:{cliente_id}".encode()).hexdigest()
    return int(h[:8], 16) % 100 < porcentaje


def correo_corporativo(correo: str, dominios_personales: tuple[str, ...]) -> bool:
    if "@" not in correo:
        return False
    return correo.rsplit("@", 1)[1] not in dominios_personales


def decidir(c: Cliente, cfg: Config, hoy: date) -> Decision:
    dias = (hoy - c.ultima_compra).days if c.ultima_compra else None
    estado = "sin_historial" if dias is None else ("dormido" if dias >= cfg.dias_dormido else "activo")
    d = Decision(cliente=c, estado=estado, accion="", dias_sin_compra=dias)

    if c.no_contactar:
        d.accion, d.motivo = "excluido", "Pidió no ser contactado"
        return d
    if c.exclusion:
        d.accion = "excluido"
        d.motivo = EXCLUSIONES_VALIDAS.get(c.exclusion, f"Exclusión: {c.exclusion}")
        return d
    if c.dias_mora > cfg.dias_mora_maxima:
        d.accion, d.motivo = "excluido", f"Mora de {c.dias_mora} días (pasa primero por Cobranzas)"
        return d
    if estado == "activo":
        d.accion = "activo"
        return d
    if estado == "sin_historial":
        d.accion, d.motivo = "revision", "Sin fecha de última compra"
        return d

    if en_grupo_control(c.cliente_id, cfg.porcentaje_control):
        d.accion, d.motivo = "control", "Grupo de control: no se contacta"
        return d

    if c.segmento_valor in cfg.segmentos_asesor:
        if c.asesor:
            d.accion, d.motivo = "tarea_asesor", f"Cliente {c.segmento_valor}: llamada del asesor"
            return d
        if c.segmento_valor not in cfg.segmentos_sin_asesor_automatico:
            d.accion, d.motivo = "revision", f"Cliente {c.segmento_valor} sin asesor: la Gerencia debe asignarlo"
            return d

    if c.tipo == "persona_natural" and not c.optin_whatsapp:
        if c.asesor:
            d.accion, d.motivo = "tarea_asesor", "Persona natural sin consentimiento: solo contacto del asesor"
        else:
            d.accion, d.motivo = "revision", "Persona natural sin consentimiento y sin asesor"
        return d

    canales = []
    if c.correo and correo_corporativo(c.correo, cfg.dominios_personales):
        canales.append("correo")
    if c.optin_whatsapp and c.celular:
        canales.append("whatsapp")
    if not canales:
        d.accion, d.motivo = "revision", "Sin correo corporativo ni permiso de WhatsApp"
        return d

    d.accion, d.canales = "automatico", canales
    if c.segmento_valor in cfg.segmentos_cuenta_clave:
        d.plantilla = "cuenta_clave"
        d.motivo = f"Cliente {c.segmento_valor}: mensaje automático de cuenta clave (firma la Gerencia)"
    else:
        d.motivo = f"Cliente {c.segmento_valor}: mensaje automático"
    return d


def decidir_todos(clientes: list[Cliente], cfg: Config, hoy: date) -> list[Decision]:
    vistos: set[str] = set()
    out = []
    for c in clientes:
        d = decidir(c, cfg, hoy)
        # Un solo mensaje automático por cliente por ciclo, aunque tenga varios contactos.
        if d.accion == "automatico":
            if c.cliente_id in vistos:
                d.accion, d.canales, d.motivo = "revision", [], "Otro contacto del mismo cliente ya recibe el mensaje"
            vistos.add(c.cliente_id)
        out.append(d)
    return out
