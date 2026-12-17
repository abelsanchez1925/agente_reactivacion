"""Conversación con IA, acotada y supervisada.

Interviene solo cuando el cliente escribe texto libre que los botones no cubren.
Modos (config [conversacion].modo):
- apagado:    el texto libre va al asesor como siempre (sin IA).
- sombra:     la IA prepara un borrador; la coordinadora lo envía, lo corrige o lo descarta.
- automatico: la IA responde sola, pero SOLO en las categorías listadas en
              categorias_automaticas (las que ya probaron en sombra); el resto sigue en sombra.

Límites duros, en código (no dependen de que el modelo obedezca):
1. Antes de llamar a la IA: si el cliente habla de precio, crédito, plazos, deudas o
   reclamos, o el bot ya respondió `max_respuestas_bot` veces, se deriva a un asesor.
2. Al modelo solo le llega el texto del cliente sin correos, teléfonos ni cédulas/RUC.
3. Después: si la respuesta menciona montos, porcentajes, plazos, crédito o descuentos,
   se descarta y se deriva.
4. Cualquier error o negativa del modelo = derivar. El bot nunca queda sin salida humana.
"""
from __future__ import annotations

import json
import re
import unicodedata

from .config import Config

CATEGORIAS = ("informacion", "proceso", "saludo", "fuera_de_alcance")
FIRMA = "\n\n— Asistente automático de Diario EXTRA. Escriba ASESOR para hablar con una persona."

_TEMAS_ASESOR = [
    (r"\b(precio|precios|cuanto (cuesta|vale|sale)|tarifa|valor)\b", "pregunta precio"),
    (r"\b(descuento|rebaja|promocion especial)\b", "pide descuento"),
    (r"\b(credito|plazo de pago|a \d+ dias|financiamiento|forma de pago)\b", "pregunta crédito o pago"),
    (r"\b(cuando (me )?entregan|fecha de entrega|plazo de entrega|para cuando|urgente)\b", "pregunta plazo de entrega"),
    (r"\b(factura|deuda|debo|cobro|cobranza|pago pendiente)\b", "tema de facturación o deuda"),
    (r"\b(reclamo|queja|mal servicio|molest|pesimo|abogado|demanda|denuncia)\b", "reclamo o molestia"),
]
_LIMITES_RESPUESTA = [
    (r"(\$|usd|dolares?)\s*\d|\d\s*(\$|usd|dolares?)", "menciona un monto"),
    (r"\d+\s*%", "menciona un porcentaje"),
    (r"\b(descuento|credito|financ|cuotas)\b", "habla de descuento o crédito"),
    (r"\b\d+\s*(dias|horas|semanas)\b", "promete un plazo"),
    (r"\b(garantiza|te prometo|le prometo|seguro que)\b", "hace una promesa"),
]


def _plano(t: str) -> str:
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def anonimizar(texto: str) -> str:
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[correo]", texto)
    t = re.sub(r"\+?\d[\d\s-]{8,}\d", "[número]", t)
    return t


def tema_para_asesor(texto: str) -> str:
    t = _plano(texto)
    return next((motivo for patron, motivo in _TEMAS_ASESOR if re.search(patron, t)), "")


def rompe_limite(respuesta: str) -> str:
    t = _plano(respuesta)
    return next((motivo for patron, motivo in _LIMITES_RESPUESTA if re.search(patron, t)), "")


def _base(cfg: Config) -> str:
    try:
        return cfg.conv_conocimiento.read_text(encoding="utf-8")
    except OSError:
        return ""


def _seccion(base: str, titulo: str) -> str:
    m = re.search(rf"## {titulo}\n(.*?)(\n## |\Z)", base, re.S)
    texto = re.sub(r"\[PENDIENTE[^\]]*\]", "", m.group(1)).strip() if m else ""
    return re.sub(r"\s+", " ", texto)


# --- motores ----------------------------------------------------------------
def _simulado(cfg: Config, texto: str, empresa: str) -> dict:
    """Sin IA: sirve para probar el flujo completo sin enviar datos a nadie."""
    t, base = _plano(texto), _base(cfg)
    if re.search(r"\b(que (ofrecen|tienen|hacen)|productos|servicios|catalogo|combo|novedad|informacion)\b", t):
        return {"categoria": "informacion", "derivar": False, "motivo": "",
                "respuesta": f"Gracias por escribirnos. {_seccion(base, 'Qué ofrecemos')} "
                             "Si le interesa algo en particular, responda ME INTERESA y un asesor le contacta."}
    if re.search(r"\b(como (cotizo|pido|hago)|cotizacion|pedido)\b", t):
        return {"categoria": "proceso", "derivar": False, "motivo": "",
                "respuesta": _seccion(base, "Cómo se pide una cotización")}
    if re.search(r"\b(gracias|buenas|hola|ok|listo|perfecto)\b", t) and len(t) < 60:
        return {"categoria": "saludo", "derivar": False, "motivo": "",
                "respuesta": "Gracias a usted. Si necesita algo, aquí estamos."}
    return {"categoria": "fuera_de_alcance", "derivar": True, "motivo": "el asistente no tiene la respuesta",
            "respuesta": ""}


SISTEMA = """Eres el asistente de mensajes del equipo comercial de Diario EXTRA (Ecuador).
Respondes a empresas que fueron clientes y contestaron un mensaje de reactivación.
Escribe en español de Ecuador, con usted, en 1 a 3 frases, sin emojis.

Solo puedes usar lo que dice la BASE DE CONOCIMIENTO. Si la respuesta no está ahí, o si el
cliente pide precios, descuentos, crédito, formas de pago, plazos de entrega, habla de
facturas, deudas o reclamos, o está molesto, no respondas: marca derivar=true y explica el
motivo en pocas palabras. Nunca inventes productos, cifras ni fechas. Nunca pidas datos personales.

Categorías: informacion (qué ofrecemos, combos), proceso (cómo cotizar o pedir),
saludo (agradecimientos o saludos sin pregunta), fuera_de_alcance (todo lo demás: derivar).

BASE DE CONOCIMIENTO:
"""

ESQUEMA = {
    "type": "object",
    "properties": {
        "categoria": {"type": "string", "enum": list(CATEGORIAS)},
        "respuesta": {"type": "string"},
        "derivar": {"type": "boolean"},
        "motivo": {"type": "string"},
    },
    "required": ["categoria", "respuesta", "derivar", "motivo"],
    "additionalProperties": False,
}


def _claude(cfg: Config, texto: str, segmento: str) -> dict:
    import anthropic  # solo se necesita con motor = "claude"

    client = anthropic.Anthropic()  # credencial: ANTHROPIC_API_KEY o `ant auth login`
    resp = client.beta.messages.create(
        model=cfg.conv_modelo,
        max_tokens=2000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": cfg.conv_esfuerzo, "format": {"type": "json_schema", "schema": ESQUEMA}},
        system=[{"type": "text", "text": SISTEMA + _base(cfg), "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": f"Segmento del cliente: {segmento or '-'}\n"
                                              f"Mensaje del cliente:\n{texto}"}],
    )
    if resp.stop_reason == "refusal":
        return {"categoria": "fuera_de_alcance", "derivar": True, "motivo": "el modelo no respondió", "respuesta": ""}
    bloque = next((b for b in resp.content if b.type == "text"), None)
    datos = json.loads(bloque.text) if bloque else {}
    if datos.get("categoria") not in CATEGORIAS:
        raise ValueError("respuesta del modelo sin categoría válida")
    return datos


def responder(cfg: Config, texto: str, empresa: str, segmento: str, respuestas_previas: int) -> dict:
    """Devuelve {categoria, respuesta, derivar, motivo, motor}. Nunca lanza: ante error, deriva."""
    motivo = tema_para_asesor(texto)
    if motivo:
        return {"categoria": "fuera_de_alcance", "respuesta": "", "derivar": True, "motivo": motivo, "motor": "regla"}
    if respuestas_previas >= cfg.conv_max_respuestas:
        return {"categoria": "fuera_de_alcance", "respuesta": "", "derivar": True, "motor": "regla",
                "motivo": f"el bot ya respondió {respuestas_previas} veces: le toca a una persona"}
    limpio = anonimizar(texto)
    try:
        r = _claude(cfg, limpio, segmento) if cfg.conv_motor == "claude" else _simulado(cfg, limpio, empresa)
    except Exception as e:  # red, credencial, formato: el cliente igual recibe atención humana
        return {"categoria": "fuera_de_alcance", "respuesta": "", "derivar": True, "motor": cfg.conv_motor,
                "motivo": f"falló la IA ({type(e).__name__})"}
    r["motor"] = cfg.conv_motor
    if not r.get("derivar"):
        if not r.get("respuesta", "").strip():
            r.update(derivar=True, motivo="respuesta vacía")
        elif (lim := rompe_limite(r["respuesta"])):
            r.update(derivar=True, motivo=f"la respuesta {lim}: bloqueada")
    if not r.get("derivar"):
        r["respuesta"] = r["respuesta"].strip() + FIRMA
    return r
