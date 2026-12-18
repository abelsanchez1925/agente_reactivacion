"""Lee las respuestas de los clientes, escritas con sus palabras (no hay botones).

1. Por regla, antes de todo: si el texto pide la BAJA, se cumple al instante.
2. Con la conversación encendida, la IA entiende la intención (conversacion.analizar);
   apagada, se usan las palabras clave de abajo. En ambos casos:

| Intención | Qué hace el bot |
|---|---|
| baja      | Saca al cliente de todos los canales para siempre |
| ahora_no  | Lo pospone N días (por defecto 60) |
| interes   | Crea un interesado para la coordinadora y le avisa |
| humano    | Igual que interés: quiere hablar con una persona |
| whatsapp  | Registra el permiso para WhatsApp (hay que pasarlo a la base) |
| otro      | Texto libre: con la conversación apagada va al asesor; en modo sombra la IA
|           | prepara un borrador para la coordinadora (ver conversacion.py) |

La baja se revisa primero: ante la duda, el bot deja de escribir.
"""
from __future__ import annotations

import re
import unicodedata

from . import conversacion, envio, seguimiento
from .clientes import leer as leer_clientes
from .config import Config
from .registro import Registro

PALABRAS = [
    ("baja", ["NO ME ESCRIBAN", "BAJA", "STOP", "DESUSCRIB", "NO ME CONTACTEN", "NO MOLESTEN", "ELIMINEN MI",
              "NO NOS ESCRIBAN", "NO MANDEN", "NO NOS MANDEN", "NO ENVIEN MAS", "QUITENME", "SAQUENME",
              "NO DESEO RECIBIR", "NO QUIERO RECIBIR"]),
    ("ahora_no", ["AHORA NO", "NO POR AHORA", "MAS ADELANTE", "NO ME INTERESA", "NO GRACIAS"]),
    ("humano", ["HABLAR CON ALGUIEN", "LLAMAR", "LLAMEN", "LLAMENME", "ASIGNENME", "UNA PERSONA", "ASESOR"]),
    ("interes", ["ME INTERESA", "INTERESADO", "INTERESADA", "COTIZ", "PRECIO"]),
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
    if t.split() in (["SI"], ["SI", "GRACIAS"], ["OK", "SI"]):  # "Sí" suelto es el botón de interés
        return "interes"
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
    pista = clasificar(texto)
    c = _identificar(reg, cfg, remitente, canal)
    cid = c.cliente_id if c else f"desconocido:{remitente}"
    nombre = c.razon_social if c else remitente
    analisis = None
    intencion = pista
    if pista != "baja" and cfg.conv_modo != "apagado" and c:
        analisis = conversacion.analizar(cfg, texto, c.razon_social, c.segmento_valor,
                                         reg.respuestas_bot(c.cliente_id), pista)
        intencion = analisis["intencion"]
    tipo = {"whatsapp": "optin_whatsapp"}.get(intencion, intencion)
    reg.registrar_respuesta(cid, canal, tipo, texto[:500])
    res = {"cliente_id": cid, "cliente": nombre, "intencion": intencion, "accion": "",
           "por": analisis["motor"] if analisis else "palabras clave"}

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
    elif intencion == "consulta" and analisis:
        res.update(_texto_libre(cfg, reg, c, remitente, canal, texto, analisis))
    else:  # interés, hablar con alguien, tema sensible u otro: lo atiende una persona
        nota = f"{intencion}: {analisis['motivo']}" if analisis and analisis.get("motivo") else ""
        res.update(_crear_caso(cfg, reg, c, cid, remitente, canal, intencion, texto, nota_ia=nota))
        if analisis and intencion in ("sensible", "otro"):
            reg.guardar_conversacion(cid, canal, remitente, texto, analisis, "derivado", res["lead"])
    return res


def _crear_caso(cfg: Config, reg: Registro, c, cid: str, remitente: str, canal: str, intencion: str,
                texto: str, nota_ia: str = "") -> dict:
    clave = bool(c and c.segmento_valor in cfg.segmentos_cuenta_clave)
    prioridad = "1-alta" if clave else ("3-revisar" if intencion in ("otro", "sensible") else "2-normal")
    lead = reg.crear_lead(cid, canal, intencion, texto[:500], prioridad)
    fila = reg.db.execute("SELECT asesor FROM leads WHERE id=?", (lead,)).fetchone()
    if fila["asesor"]:  # ya había un caso abierto: se avisa al mismo asesor
        asesor, correo_asesor, motivo = fila["asesor"], seguimiento.plantel(cfg).get(fila["asesor"], ""), \
            "ya llevaba este caso"
    else:
        asesor, correo_asesor, motivo = seguimiento.elegir_asesor(cfg, reg, c)
        if asesor:
            reg.actualizar_lead(lead, "asignado", asesor=asesor)
    texto_aviso = texto + (f"\n\n[Asistente: {nota_ia}]" if nota_ia else "")
    aviso = seguimiento.avisar(cfg, lead, c, remitente, canal, intencion, texto_aviso, asesor, correo_asesor,
                               motivo, clave)
    return {"lead": lead, "asesor": asesor, "aviso": aviso,
            "accion": (f"Caso #{lead} para {asesor or 'asignar'} ({motivo}), con copia a la Gerencia"
                       + (" · cuenta clave" if clave else ""))}


# --- conversación con IA (modo sombra / automático) -------------------------------
def _texto_libre(cfg: Config, reg: Registro, c, remitente: str, canal: str, texto: str, r: dict) -> dict:
    if r["derivar"]:
        caso = _crear_caso(cfg, reg, c, c.cliente_id, remitente, canal, "otro", texto,
                           nota_ia=f"derivado porque {r['motivo']}")
        conv = reg.guardar_conversacion(c.cliente_id, canal, remitente, texto, r, "derivado", caso["lead"])
        caso["accion"] = f"IA deriva ({r['motivo']}) → " + caso["accion"]
        return caso | {"conversacion": conv}
    automatica = cfg.conv_modo == "automatico" and r["categoria"] in cfg.conv_categorias_auto
    if automatica:
        detalle = enviar_respuesta(cfg, canal, remitente, c, r["respuesta"])
        conv = reg.guardar_conversacion(c.cliente_id, canal, remitente, texto, r, "enviado_auto")
        return {"conversacion": conv, "accion": f"IA respondió sola ({r['categoria']}): {detalle}"}
    conv = reg.guardar_conversacion(c.cliente_id, canal, remitente, texto, r, "borrador")
    notificar_coordinadora(
        cfg, f"Borrador para aprobar: {c.razon_social} · #{conv}",
        f"{c.razon_social} escribió ({canal}):\n{texto[:500]}\n\n"
        f"Respuesta propuesta ({r['categoria']}):\n{r['respuesta']}\n\n"
        f"Enviar tal cual:  python -m agente aprobar-borrador --id {conv} --por \"Nombre\"\n"
        f"Corregir y enviar: python -m agente aprobar-borrador --id {conv} --por \"Nombre\" --texto \"...\"\n"
        f"No enviar y pasar a un asesor: python -m agente descartar-borrador --id {conv} --por \"Nombre\"\n",
        cfg.carpeta_salida / "avisos")
    return {"conversacion": conv, "accion": f"Borrador #{conv} ({r['categoria']}) para la coordinadora"}


def enviar_respuesta(cfg: Config, canal: str, remitente: str, c, texto: str) -> str:
    """Respuesta dentro de la conversación que abrió el cliente (en WhatsApp, ventana de 24 h)."""
    real = c.correo if canal == "correo" and c and c.correo else (c.celular if c and c.celular else remitente)
    para = envio.destinatario_final(cfg, canal, real)
    carpeta = cfg.carpeta_salida / "respuestas_bot"
    n = 1 + (len(list(carpeta.glob("*"))) if carpeta.exists() else 0)
    try:
        if canal == "whatsapp":
            carga = {"messaging_product": "whatsapp", "to": "".join(ch for ch in para if ch.isdigit()),
                     "type": "text", "text": {"body": texto}}
            return envio.enviar_whatsapp(cfg, carga, carpeta, n)
        m = envio.armar_correo(cfg, para, "Re: novedades de Diario EXTRA", texto, real)
        return envio.enviar_correo(cfg, m, carpeta, n)
    except envio.EnvioError as e:
        return f"error: {e}"


def aprobar_borrador(cfg: Config, reg: Registro, conv_id: int, por: str, texto: str = "") -> str:
    f = reg.conversacion(conv_id)
    if not f or f["estado"] != "borrador":
        raise ValueError(f"El borrador #{conv_id} no existe o ya se resolvió")
    c = _identificar(reg, cfg, f["remitente"], f["canal"])
    final = texto.strip() + conversacion.FIRMA if texto.strip() else f["borrador"]
    if (lim := conversacion.rompe_limite(final)):
        raise ValueError(f"El texto {lim}; eso lo comunica un asesor, no el asistente")
    detalle = enviar_respuesta(cfg, f["canal"], f["remitente"], c, final)
    reg.cerrar_conversacion(conv_id, "aprobado_editado" if texto.strip() else "aprobado_sin_cambios", por, final)
    return detalle


def descartar_borrador(cfg: Config, reg: Registro, conv_id: int, por: str) -> dict:
    f = reg.conversacion(conv_id)
    if not f or f["estado"] != "borrador":
        raise ValueError(f"El borrador #{conv_id} no existe o ya se resolvió")
    c = _identificar(reg, cfg, f["remitente"], f["canal"])
    caso = _crear_caso(cfg, reg, c, f["cliente_id"], f["remitente"], f["canal"], "otro", f["texto_cliente"],
                       nota_ia=f"borrador descartado por {por}")
    reg.cerrar_conversacion(conv_id, "descartado", por, lead=caso["lead"])
    return caso


def metricas_ia(reg: Registro, minimo: int = 20, meta: float = 90.0) -> list[dict]:
    """Por categoría: cuántos borradores salieron sin cambios. Sirve para decidir qué pasa a automático."""
    filas = reg.db.execute(
        "SELECT categoria, estado, COUNT(*) n FROM conversaciones GROUP BY categoria, estado").fetchall()
    tabla: dict[str, dict] = {}
    for f in filas:
        t = tabla.setdefault(f["categoria"], {"categoria": f["categoria"]})
        t[f["estado"]] = f["n"]
    out = []
    for t in tabla.values():
        revisados = sum(t.get(k, 0) for k in ("aprobado_sin_cambios", "aprobado_editado", "descartado"))
        pct = round(100 * t.get("aprobado_sin_cambios", 0) / revisados, 1) if revisados else 0.0
        t.update(revisados=revisados, pct_sin_cambios=pct,
                 lista_para_automatico=revisados >= minimo and pct >= meta)
        out.append(t)
    return sorted(out, key=lambda x: x["categoria"])
