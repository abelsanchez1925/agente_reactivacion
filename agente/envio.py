"""Envío de correos y WhatsApp, con el candado de modo prueba.

En modo prueba TODO mensaje se desvía al destinatario de prueba, sin importar lo
que diga la base de clientes. Esta es la única función que decide a quién se
envía (`destinatario_final`), para que el candado no se pueda saltar por error.
"""
from __future__ import annotations

import json
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

from .config import Config


class EnvioError(Exception):
    pass


def destinatario_final(cfg: Config, canal: str, destinatario_real: str) -> str:
    if not cfg.en_prueba:
        return destinatario_real
    prueba = cfg.destinatario_prueba_correo if canal == "correo" else cfg.destinatario_prueba_whatsapp
    return prueba or f"[PRUEBA sin destinatario; original: {destinatario_real}]"


# --- correo ---------------------------------------------------------------
def armar_correo(cfg: Config, para: str, asunto: str, cuerpo: str, destinatario_real: str,
                 responder_a: str = "", copias: tuple[str, ...] = ()) -> EmailMessage:
    m = EmailMessage()
    if copias:
        if cfg.en_prueba:
            # En prueba no sale ninguna copia real: se anota a quién iría.
            cuerpo = f"[PRUEBA] Copia a: {', '.join(copias)}\n\n{cuerpo}"
        else:
            m["Cc"] = ", ".join(copias)
    remitente = cfg.remitente_correo or cfg.smtp_usuario or "agente@ejemplo.invalid"
    m["From"] = formataddr((cfg.remitente_nombre, remitente))
    m["To"] = para
    if cfg.en_prueba:
        m["Subject"] = f"[PRUEBA para {destinatario_real}] {asunto}"
    else:
        m["Subject"] = asunto
        if responder_a:
            m["Reply-To"] = responder_a
    if cfg.correo_bajas:
        m["List-Unsubscribe"] = f"<mailto:{cfg.correo_bajas}?subject=BAJA>"
    m["Message-ID"] = make_msgid(domain=remitente.rsplit("@", 1)[-1])
    m.set_content(cuerpo)
    return m


def enviar_correo(cfg: Config, mensaje: EmailMessage, carpeta: Path, envio_id: int) -> str:
    if cfg.envio_correo == "archivo":
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = carpeta / f"{envio_id:05d}.eml"
        ruta.write_bytes(bytes(mensaje))
        return f"simulado:{ruta.name}"
    contexto = ssl.create_default_context()
    try:
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_puerto, timeout=30) as s:
            s.starttls(context=contexto)
            s.login(cfg.smtp_usuario, cfg.smtp_clave())
            s.send_message(mensaje)
    except (smtplib.SMTPException, OSError) as e:
        raise EnvioError(f"SMTP: {e}") from e
    return "enviado"


# --- WhatsApp -------------------------------------------------------------
def carga_whatsapp(cfg: Config, para: str, parametros: list[str], nombre: str = "") -> dict:
    nombre = nombre or cfg.whatsapp_plantilla
    plantilla: dict = {"name": nombre, "language": {"code": cfg.whatsapp_idioma}}
    # hello_world es la plantilla de ejemplo que Meta da con el número de prueba; no lleva variables.
    if nombre != "hello_world":
        plantilla["components"] = [{
            "type": "body",
            "parameters": [{"type": "text", "text": p} for p in parametros],
        }]
    return {
        "messaging_product": "whatsapp",
        "to": "".join(ch for ch in para if ch.isdigit()),
        "type": "template",
        "template": plantilla,
    }


def enviar_whatsapp(cfg: Config, carga: dict, carpeta: Path, envio_id: int) -> str:
    if cfg.envio_whatsapp == "archivo":
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = carpeta / f"{envio_id:05d}.json"
        ruta.write_text(json.dumps(carga, ensure_ascii=False, indent=2), encoding="utf-8")
        return f"simulado:{ruta.name}"
    url = f"https://graph.facebook.com/{cfg.whatsapp_version_api}/{cfg.whatsapp_phone_number_id}/messages"
    req = urllib.request.Request(
        url,
        data=json.dumps(carga).encode(),
        headers={"Authorization": f"Bearer {cfg.whatsapp_token()}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            resp = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise EnvioError(f"WhatsApp API {e.code}: {e.read().decode(errors='replace')[:300]}") from e
    except (urllib.error.URLError, OSError) as e:
        raise EnvioError(f"WhatsApp API: {e}") from e
    ids = [m.get("id", "") for m in resp.get("messages", [])]
    return "enviado:" + ",".join(ids)
