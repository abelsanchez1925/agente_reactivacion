"""Lee las respuestas de los clientes y actúa sin IA.

Botones de WhatsApp y palabras clave del correo se traducen a una intención:

| Intención | Qué hace el bot |
|---|---|
| baja      | Saca al cliente de todos los canales para siempre |
| ahora_no  | Lo pospone N días (por defecto 60) |
| interes   | Crea un interesado para la coordinadora y le avisa |
| humano    | Igual que interés: quiere hablar con una persona |
| whatsapp  | Registra el permiso para WhatsApp (hay que pasarlo a la base) |
| otro      | Texto libre que el bot no entiende: va a la coordinadora para revisar |

La baja se revisa primero: ante la duda, el bot deja de escribir.
"""
from __future__ import annotations

import re
import unicodedata

from . import envio, seguimiento
from .clientes import leer as leer_clientes
from .config import Config
from .registro import Registro

PALABRAS = [
    ("baja", ["NO ME ESCRIBAN", "BAJA", "STOP", "DESUSCRIB", "NO ME CONTACTEN", "NO MOLESTEN", "ELIMINEN MI"]),
    ("ahora_no", ["AHORA NO", "NO POR AHORA", "MAS ADELANTE", "NO ME INTERESA", "NO GRACIAS"]),
    ("humano", ["HABLAR CON ALGUIEN", "LLAMAR", "LLAMEN", "LLAMENME", "ASIGNENME", "UNA PERSONA"]),
    ("interes", ["ME INTERESA", "INTERESADO", "INTERESADA", "COTIZ", "PRECIO", "SI"]),
    ("whatsapp", ["WHATSAPP"]),
]


def _normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9 ]+", " ", t)


def clasificar(texto: str) -> str:
    """Primera línea útil de la respuesta (lo citado del correo original no cuenta)."""
    lineas = [l for l in texto.splitlines() if l.strip() and not l.lstrip().startswith(">")]
    corte = []
    for l in lineas:
        if re.match(r"^(El |On ).*(escribi|wrote)", l.strip()):
            break
        corte.append(l)
    t = " " + _normalizar(" ".join(corte[:5])) + " "
    for intencion, claves in PALABRAS:
        for k in claves:
            if (" " + k + " ") in t or (len(k) > 4 and k in t):
                return intencion
    return "otro"


def _identificar(reg: Registro, cfg: Config, remitente: str, canal: str):
    """Busca a qué cliente le escribimos a esa dirección o número (sirve también en modo prueba)."""
    rem = remitente.strip().lower()
    if canal == "whatsapp":
        rem = "".join(ch for ch in rem if ch.isdigit())
    fila = reg.db.execute(
        "SELECT cliente_id, destinatario_real FROM envios WHERE canal=? AND (lower(destinatario_usado)=? OR"
        " lower(destinatario_real)=?) AND estado IN ('enviado','simulado') ORDER BY id DESC LIMIT 1",
        (canal, rem, rem)).fetchone()
    contactos = leer_clientes(cfg.archivo_clientes)
    if fila:
        rem = fila["destinatario_real"].lower()
    for c in contactos:
        if rem and rem in (c.correo, c.celular):
            return c
    if fila:
        return next((c for c in contactos if c.cliente_id == fila["cliente_id"]), None)
    return None


def _contactos_del_cliente(cfg: Config, cliente_id: str) -> list[str]:
    return [x for c in leer_clientes(cfg.archivo_clientes) if c.cliente_id == cliente_id
            for x in (c.correo, c.celular) if x]


def notificar_coordinadora(cfg: Config, asunto: str, cuerpo: str, carpeta) -> str:
    destino = cfg.coordinadora_correo or (cfg.copias_seguimiento[0] if cfg.copias_seguimiento else "") \
        or cfg.destinatario_prueba_correo
    if not destino:
        return "sin destinatario"
    para = envio.destinatario_final(cfg, "correo", destino)
    m = envio.armar_correo(cfg, para, asunto, cuerpo, destino,
                           copias=tuple(x for x in cfg.copias_seguimiento if x != destino))
    try:
        return envio.enviar_correo(cfg, m, carpeta, 90000 + len(list(carpeta.glob("*"))) if carpeta.exists() else 90000)
    except envio.EnvioError as e:
        return f"error: {e}"


def procesar(cfg: Config, reg: Registro, remitente: str, canal: str, texto: str) -> dict:
    intencion = clasificar(texto)
    c = _identificar(reg, cfg, remitente, canal)
    cid = c.cliente_id if c else f"desconocido:{remitente}"
    nombre = c.razon_social if c else remitente
    tipo = {"whatsapp": "optin_whatsapp"}.get(intencion, intencion)
    reg.registrar_respuesta(cid, canal, tipo, texto[:500])
    res = {"cliente_id": cid, "cliente": nombre, "intencion": intencion, "accion": ""}

    if intencion == "baja":
        # Toda la empresa sale de la campaña, no solo el contacto que respondió.
        for ident in (_contactos_del_cliente(cfg, c.cliente_id) if c else [remitente]):
            if ident:
                reg.agregar_no_contactar(ident, f"pidió la baja por {canal}")
        res["accion"] = "Fuera de todos los canales"
    elif intencion == "ahora_no":
        if c:
            reg.posponer(c.cliente_id, cfg.dias_posponer)
        res["accion"] = f"Pospuesto {cfg.dias_posponer} días"
    elif intencion == "whatsapp":
        res["accion"] = "Permiso de WhatsApp registrado: actualizar la base"
    else:
        clave = bool(c and c.segmento_valor in cfg.segmentos_cuenta_clave)
        prioridad = "1-alta" if clave else ("3-revisar" if intencion == "otro" else "2-normal")
        lead = reg.crear_lead(cid, canal, intencion, texto[:500], prioridad)
        res["lead"] = lead
        fila = reg.db.execute("SELECT asesor FROM leads WHERE id=?", (lead,)).fetchone()
        if fila["asesor"]:  # ya había un caso abierto: se avisa al mismo asesor
            asesor, correo_asesor, motivo = fila["asesor"], seguimiento.plantel(cfg).get(fila["asesor"], ""), \
                "ya llevaba este caso"
        else:
            asesor, correo_asesor, motivo = seguimiento.elegir_asesor(cfg, reg, c)
            if asesor:
                reg.actualizar_lead(lead, "asignado", asesor=asesor)
        res["asesor"] = asesor
        res["aviso"] = seguimiento.avisar(cfg, lead, c, remitente, canal, intencion, texto, asesor, correo_asesor,
                                          motivo, clave)
        res["accion"] = (f"Caso #{lead} para {asesor or 'asignar'} ({motivo}), con copia a la Gerencia"
                         + (" · cuenta clave" if clave else ""))
    return res
