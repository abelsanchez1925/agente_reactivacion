"""Respuestas entrantes: buzón de correo (IMAP) y webhook de WhatsApp (Meta).

- `leer_correo`: revisa los correos no leídos del buzón que envía y procesa solo los
  de clientes a los que el bot les escribió (o los que piden la baja).
- `servidor_webhook`: servidor HTTP mínimo que Meta llama cuando un cliente toca un
  botón o escribe. En producción debe estar detrás de HTTPS (un proxy o un servicio
  en la nube de GRANASA) y siempre encendido.
"""
from __future__ import annotations

import email
import hashlib
import hmac
import imaplib
import json
import os
from email.header import decode_header, make_header
from email.utils import parseaddr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import respuestas
from .config import Config
from .registro import Registro


def _texto(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for parte in msg.walk():
            if parte.get_content_type() == "text/plain" and not parte.get_filename():
                return parte.get_payload(decode=True).decode(parte.get_content_charset() or "utf-8", "replace")
        return ""
    return msg.get_payload(decode=True).decode(msg.get_content_charset() or "utf-8", "replace")


def procesar_correo_crudo(cfg: Config, reg: Registro, crudo: bytes) -> dict | None:
    msg = email.message_from_bytes(crudo)
    remitente = parseaddr(msg.get("From", ""))[1].lower()
    asunto = str(make_header(decode_header(msg.get("Subject", ""))))
    texto = _texto(msg)
    conocido = respuestas._identificar(reg, cfg, remitente, "correo") is not None
    if not conocido and respuestas.clasificar(texto) != "baja" and "BAJA" not in asunto.upper():
        return None  # correo que no es respuesta a la campaña: se deja para las personas
    return respuestas.procesar(cfg, reg, remitente, "correo", f"{texto}\n{asunto}" if not texto.strip() else texto)


def leer_correo(cfg: Config) -> list[dict]:
    if not cfg.imap_host:
        raise RuntimeError("Falta [entrada].imap_host en la configuración")
    reg = Registro(cfg.base_registro)
    resultados = []
    try:
        with imaplib.IMAP4_SSL(cfg.imap_host) as m:
            m.login(cfg.imap_usuario or cfg.smtp_usuario, cfg.imap_clave())
            m.select("INBOX")
            _, datos = m.search(None, "UNSEEN")
            for num in datos[0].split():
                _, partes = m.fetch(num, "(BODY.PEEK[])")
                r = procesar_correo_crudo(cfg, reg, partes[0][1])
                if r:
                    m.store(num, "+FLAGS", "\\Seen")
                    resultados.append(r)
    finally:
        reg.cerrar()
    return resultados


def mensajes_de_webhook(carga: dict) -> list[tuple[str, str]]:
    """Extrae (número, texto) de la notificación de Meta: botones, listas o texto."""
    out = []
    for entrada in carga.get("entry", []):
        for cambio in entrada.get("changes", []):
            for m in cambio.get("value", {}).get("messages", []):
                tipo = m.get("type")
                if tipo == "text":
                    texto = m.get("text", {}).get("body", "")
                elif tipo == "button":
                    texto = m.get("button", {}).get("text", "") or m.get("button", {}).get("payload", "")
                elif tipo == "interactive":
                    i = m.get("interactive", {})
                    texto = (i.get("button_reply") or i.get("list_reply") or {}).get("title", "")
                else:
                    texto = f"[{tipo}]"
                out.append((m.get("from", ""), texto))
    return out


def detenidos_de_webhook(carga: dict) -> list[str]:
    """Números que detuvieron el marketing desde WhatsApp ("Ofertas y anuncios"): error 131050."""
    out = []
    for entrada in carga.get("entry", []):
        for cambio in entrada.get("changes", []):
            for st in cambio.get("value", {}).get("statuses", []):
                if any(str(e.get("code")) == "131050" for e in st.get("errors", [])):
                    out.append(st.get("recipient_id", ""))
    return [n for n in out if n]


def firma_valida(cuerpo: bytes, firma: str, secreto: str) -> bool:
    esperado = "sha256=" + hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, firma or "")


def servidor_webhook(cfg: Config, puerto: int = 8080) -> None:
    token = cfg.webhook_token()
    secreto = os.environ.get("AGENTE_WHATSAPP_APP_SECRET", "")

    class Manejador(BaseHTTPRequestHandler):
        def do_GET(self):  # verificación de Meta al registrar el webhook
            q = parse_qs(urlparse(self.path).query)
            if q.get("hub.mode") == ["subscribe"] and q.get("hub.verify_token") == [token]:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(q.get("hub.challenge", [""])[0].encode())
            else:
                self.send_response(403)
                self.end_headers()

        def do_POST(self):
            cuerpo = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if secreto and not firma_valida(cuerpo, self.headers.get("X-Hub-Signature-256", ""), secreto):
                self.send_response(401)
                self.end_headers()
                return
            self.send_response(200)  # Meta reintenta si no recibe 200 rápido
            self.end_headers()
            try:
                carga = json.loads(cuerpo)
            except ValueError:
                return
            reg = Registro(cfg.base_registro)
            try:
                for numero, texto in mensajes_de_webhook(carga):
                    r = respuestas.procesar(cfg, reg, numero, "whatsapp", texto)
                    print(f"WhatsApp de {numero}: {r['intencion']} → {r['accion']}", flush=True)
                for numero in detenidos_de_webhook(carga):
                    reg.agregar_no_contactar(numero, "detuvo el marketing desde WhatsApp (131050)")
                    print(f"WhatsApp {numero}: detuvo los mensajes de marketing → no contactar", flush=True)
            finally:
                reg.cerrar()

        def log_message(self, *a):
            pass

    if not secreto:
        print("AVISO: sin AGENTE_WHATSAPP_APP_SECRET no se verifica la firma de Meta. Solo para pruebas.")
    print(f"Webhook escuchando en el puerto {puerto}. Ctrl+C para detener.")
    ThreadingHTTPServer(("0.0.0.0", puerto), Manejador).serve_forever()
