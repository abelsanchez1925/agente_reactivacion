"""Arma el texto de cada mensaje a partir de plantillas fijas (sin IA)."""
from __future__ import annotations

from pathlib import Path
from string import Template

from .clientes import Cliente
from .config import Config

CARPETA = Path(__file__).parent / "plantillas"


def _leer(nombre: str) -> str:
    return (CARPETA / nombre).read_text(encoding="utf-8")


def oferta_del_mes() -> str:
    return _leer("oferta_del_mes.txt").strip()


def correo(c: Cliente, cfg: Config) -> tuple[str, str]:
    """Devuelve (asunto, cuerpo)."""
    crudo = _leer("correo_reactivacion.txt")
    cabecera, cuerpo = crudo.split("\n---\n", 1)
    valores = {
        "contacto_nombre": c.contacto_nombre or "cliente",
        "razon_social": c.razon_social,
        "asesor": c.asesor or cfg.remitente_nombre,
        "presentacion": (f"Le escribe {c.asesor}, de {cfg.empresa}." if c.asesor
                         else f"Le escribe el equipo comercial de {cfg.empresa}."),
        "empresa": cfg.empresa,
        "oferta": oferta_del_mes(),
        "correo_bajas": cfg.correo_bajas or "[correo de bajas pendiente]",
    }
    asunto = Template(cabecera.removeprefix("Asunto:").strip()).substitute(valores)
    return asunto, Template(cuerpo).substitute(valores).strip() + "\n"


def whatsapp_parametros(c: Cliente, cfg: Config) -> list[str]:
    """Variables {{1}}, {{2}}, {{3}} de la plantilla aprobada por Meta."""
    return [c.contacto_nombre or "cliente", c.asesor or cfg.remitente_nombre, cfg.empresa]


def whatsapp_vista_previa(c: Cliente, cfg: Config) -> str:
    p = whatsapp_parametros(c, cfg)
    return (f"Hola {p[0]}, le saluda {p[1]} de {p[2]}. Este mes tenemos novedades y combos para su empresa. "
            "¿Le gustaría que le llame para contarle? Responda SÍ y le contacto hoy. "
            "(Responda BAJA si no desea recibir más mensajes.)")
