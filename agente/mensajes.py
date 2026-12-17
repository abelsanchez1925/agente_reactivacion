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


ARCHIVOS = {"general": "correo_reactivacion.txt", "cuenta_clave": "correo_cuenta_clave.txt"}


def archivos_plantillas() -> list[Path]:
    """Todo lo que la coordinadora aprueba: si cambia algo, el bot se detiene hasta nueva aprobación."""
    return sorted(p for p in CARPETA.iterdir() if p.is_file())


def correo(c: Cliente, cfg: Config, plantilla: str = "general") -> tuple[str, str]:
    """Devuelve (asunto, cuerpo)."""
    crudo = _leer(ARCHIVOS[plantilla])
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
        "firma_gerencia": cfg.firma_gerencia,
    }
    asunto = Template(cabecera.removeprefix("Asunto:").strip()).substitute(valores)
    return asunto, Template(cuerpo).substitute(valores).strip() + "\n"


def whatsapp_parametros(c: Cliente, cfg: Config, plantilla: str = "general") -> list[str]:
    """Variables {{1}}, {{2}}, {{3}} de la plantilla aprobada por Meta."""
    firma = cfg.firma_gerencia if plantilla == "cuenta_clave" else (c.asesor or "el equipo comercial")
    return [c.contacto_nombre or "cliente", firma, cfg.empresa]


def whatsapp_nombre_plantilla(cfg: Config, plantilla: str) -> str:
    return cfg.whatsapp_plantilla_clave if plantilla == "cuenta_clave" else cfg.whatsapp_plantilla


def whatsapp_vista_previa(c: Cliente, cfg: Config, plantilla: str = "general") -> str:
    p = whatsapp_parametros(c, cfg, plantilla)
    if plantilla == "cuenta_clave":
        return (f"Estimado/a {p[0]}, le escribe {p[1]}, de la Gerencia Comercial de {p[2]}. Su empresa ha sido muy "
                "importante para nosotros y queremos volver a trabajar juntos. ¿Le asigno a una persona de mi equipo "
                "para atenderle directamente? [Sí, asígnenme a alguien] [Ahora no] [No me escriban más]")
    return (f"Hola {p[0]}, le saluda {p[1]} de {p[2]}. Este mes tenemos novedades y combos para su empresa. "
            "¿Le gustaría que le contemos? [Me interesa] [Ahora no] [Hablar con alguien] [No me escriban más]")
