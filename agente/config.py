"""Carga y valida la configuración del agente.

La configuración vive en un archivo TOML (ver config.example.toml). Los secretos
(clave SMTP, token de WhatsApp) se leen de variables de entorno, nunca del archivo.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

MODOS = ("prueba", "produccion")


class ConfigError(Exception):
    pass


@dataclass
class Config:
    modo: str
    archivo_clientes: Path
    carpeta_salida: Path
    base_registro: Path
    dias_dormido: int
    dias_mora_maxima: int
    porcentaje_control: int
    max_mensajes_mes: int
    segmentos_asesor: tuple[str, ...]
    segmentos_sin_asesor_automatico: tuple[str, ...]
    dominios_personales: tuple[str, ...]
    remitente_nombre: str
    remitente_correo: str
    empresa: str
    correo_bajas: str
    destinatario_prueba_correo: str
    destinatario_prueba_whatsapp: str
    envio_correo: str  # "archivo" | "smtp"
    smtp_host: str
    smtp_puerto: int
    smtp_usuario: str
    envio_whatsapp: str  # "archivo" | "api"
    whatsapp_version_api: str
    whatsapp_phone_number_id: str
    whatsapp_plantilla: str
    whatsapp_idioma: str
    autorizacion_lopdp: str
    raiz: Path = field(default=Path("."))

    @property
    def en_prueba(self) -> bool:
        return self.modo != "produccion"

    def smtp_clave(self) -> str:
        clave = os.environ.get("AGENTE_SMTP_CLAVE", "")
        if not clave:
            raise ConfigError("Falta la variable de entorno AGENTE_SMTP_CLAVE")
        return clave

    def whatsapp_token(self) -> str:
        token = os.environ.get("AGENTE_WHATSAPP_TOKEN", "")
        if not token:
            raise ConfigError("Falta la variable de entorno AGENTE_WHATSAPP_TOKEN")
        return token


def cargar(ruta: str | Path) -> Config:
    ruta = Path(ruta)
    if not ruta.exists():
        raise ConfigError(f"No existe el archivo de configuración: {ruta}")
    with ruta.open("rb") as f:
        d = tomllib.load(f)
    raiz = ruta.resolve().parent

    def p(valor: str) -> Path:
        q = Path(valor)
        return q if q.is_absolute() else raiz / q

    g, r, rem, pr, c, w = (d.get(k, {}) for k in ("general", "reglas", "remitente", "prueba", "correo", "whatsapp"))
    cfg = Config(
        modo=g.get("modo", "prueba"),
        archivo_clientes=p(g.get("archivo_clientes", "datos/clientes_ficticios.csv")),
        carpeta_salida=p(g.get("carpeta_salida", "salida")),
        base_registro=p(g.get("base_registro", "salida/registro.sqlite")),
        dias_dormido=int(r.get("dias_dormido", 90)),
        dias_mora_maxima=int(r.get("dias_mora_maxima", 60)),
        porcentaje_control=int(r.get("porcentaje_control", 20)),
        max_mensajes_mes=int(r.get("max_mensajes_mes", 2)),
        segmentos_asesor=tuple(r.get("segmentos_asesor", ["A", "B"])),
        segmentos_sin_asesor_automatico=tuple(r.get("segmentos_sin_asesor_automatico", ["B", "C"])),
        dominios_personales=tuple(r.get("dominios_personales", ["gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "live.com", "icloud.com"])),
        remitente_nombre=rem.get("nombre", "Equipo Comercial"),
        remitente_correo=rem.get("correo", ""),
        empresa=rem.get("empresa", "GRANASA - Diario EXTRA"),
        correo_bajas=rem.get("correo_bajas", ""),
        destinatario_prueba_correo=pr.get("correo", ""),
        destinatario_prueba_whatsapp=pr.get("whatsapp", ""),
        envio_correo=c.get("envio", "archivo"),
        smtp_host=c.get("smtp_host", ""),
        smtp_puerto=int(c.get("smtp_puerto", 587)),
        smtp_usuario=c.get("smtp_usuario", ""),
        envio_whatsapp=w.get("envio", "archivo"),
        whatsapp_version_api=w.get("version_api", "v23.0"),
        whatsapp_phone_number_id=w.get("phone_number_id", ""),
        whatsapp_plantilla=w.get("plantilla", "reactivacion_cliente_v1"),
        whatsapp_idioma=w.get("idioma", "es"),
        autorizacion_lopdp=g.get("autorizacion_lopdp", ""),
        raiz=raiz,
    )
    validar(cfg)
    return cfg


def validar(cfg: Config) -> None:
    if cfg.modo not in MODOS:
        raise ConfigError(f"modo debe ser uno de {MODOS}, no '{cfg.modo}'")
    if cfg.envio_correo not in ("archivo", "smtp"):
        raise ConfigError("correo.envio debe ser 'archivo' o 'smtp'")
    if cfg.envio_whatsapp not in ("archivo", "api"):
        raise ConfigError("whatsapp.envio debe ser 'archivo' o 'api'")
    if not 0 <= cfg.porcentaje_control <= 50:
        raise ConfigError("porcentaje_control debe estar entre 0 y 50")
    if cfg.en_prueba:
        if cfg.envio_correo == "smtp" and not cfg.destinatario_prueba_correo:
            raise ConfigError("En modo prueba con SMTP hay que definir [prueba].correo")
        if cfg.envio_whatsapp == "api" and not cfg.destinatario_prueba_whatsapp:
            raise ConfigError("En modo prueba con la API de WhatsApp hay que definir [prueba].whatsapp")
    else:
        # Candado de producción: no se envía a clientes reales sin la base legal documentada.
        if cfg.autorizacion_lopdp.strip().lower() != "firmada":
            raise ConfigError(
                "Modo producción bloqueado: falta general.autorizacion_lopdp = \"firmada\". "
                "Requiere acuerdo de datos, base legal documentada y revisión legal (LOPDP)."
            )
        if not cfg.remitente_correo or not cfg.correo_bajas:
            raise ConfigError("En producción hay que definir remitente.correo y remitente.correo_bajas")
