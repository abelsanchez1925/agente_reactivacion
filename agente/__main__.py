"""Uso (modelo autónomo, por defecto):

  python -m agente aprobar-plantillas --por "Coordinadora"   # una vez, y cada vez que cambie un texto o regla
  python -m agente correr                                     # cada día hábil (tarea programada)
  python -m agente leer-correo                                # cada 15 min: procesa respuestas por correo
  python -m agente webhook --puerto 8080                      # siempre encendido: respuestas de WhatsApp
  python -m agente interesados                                # lo que ve la coordinadora
  python -m agente escalar                                    # cada hora: casos sin acción en 48 h → Gerencia
  python -m agente gestionar --lead 3 --nota "Le llamé, pide cotización"   # el asesor registra su acción
  python -m agente asignar --lead 3 --asesor "Nombre"         # reasignar
  python -m agente cerrar  --lead 3 --resultado ganado
  python -m agente borradores                                 # respuestas de la IA que esperan a la coordinadora
  python -m agente aprobar-borrador --id 4 --por "Coordinadora" [--texto "versión corregida"]
  python -m agente descartar-borrador --id 4 --por "Coordinadora"   # no se envía; pasa a un asesor
  python -m agente metricas-ia                                # % sin cambios por categoría (qué puede pasar a automático)
  python -m agente pausar  --motivo "Revisar texto" / reanudar / estado
  python -m agente responder --de compras@x.ec --canal correo --texto "ME INTERESA"   # simular o cargar a mano

Uso con aprobación de cada mensaje (modelo v1):

  python -m agente preparar  --ciclo 2026-S51
  python -m agente enviar    --ciclo 2026-S51 --aprobado-por "Maru"
  python -m agente registrar --cliente CLI-007 --tipo respuesta --canal correo --nota "Pide llamada"
  python -m agente baja      --contacto compras@empresa.ec
  python -m agente reporte   --ciclo 2026-S51

Todos aceptan --config (por defecto config.toml).
"""
from __future__ import annotations

import argparse
import sys
from datetime import date

from datetime import datetime

from . import autonomo, entrada, flujo, respuestas, seguimiento
from .config import ConfigError, cargar
from .registro import TIPOS_RESPUESTA, Registro


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agente", description="Agente de reactivación de clientes dormidos")
    ap.add_argument("--config", default="config.toml")
    sub = ap.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("preparar", help="Aplica las reglas y arma la cola para aprobación")
    p.add_argument("--ciclo", required=True)
    p.add_argument("--hoy", help="Fecha de corte AAAA-MM-DD (por defecto hoy)")

    p = sub.add_parser("enviar", help="Envía solo lo aprobado en cola_aprobacion.csv")
    p.add_argument("--ciclo", required=True)
    p.add_argument("--aprobado-por", required=True)

    p = sub.add_parser("registrar", help="Registra una respuesta de un cliente")
    p.add_argument("--cliente", required=True)
    p.add_argument("--tipo", required=True, choices=TIPOS_RESPUESTA)
    p.add_argument("--canal", default="correo", choices=("correo", "whatsapp", "llamada"))
    p.add_argument("--nota", default="")

    p = sub.add_parser("baja", help="Agrega un correo o celular a la lista de no contactar")
    p.add_argument("--contacto", required=True)
    p.add_argument("--origen", default="pedido del cliente")

    p = sub.add_parser("reporte", help="Reporte semanal para el seguimiento")
    p.add_argument("--ciclo", required=True)

    p = sub.add_parser("aprobar-plantillas", help="La coordinadora aprueba textos y reglas vigentes")
    p.add_argument("--por", required=True)
    p = sub.add_parser("correr", help="Ciclo diario autónomo (respeta pausa, horario y topes)")
    p.add_argument("--ahora", help="Fecha y hora simuladas AAAA-MM-DDTHH:MM (pruebas)")
    p = sub.add_parser("pausar", help="Detiene todos los envíos")
    p.add_argument("--motivo", default="Pausa manual")
    sub.add_parser("reanudar", help="Quita la pausa")
    sub.add_parser("estado", help="Estado del bot")
    p = sub.add_parser("responder", help="Procesa una respuesta (simulada o cargada a mano)")
    p.add_argument("--de", required=True, help="Correo o celular de quien responde")
    p.add_argument("--canal", default="correo", choices=("correo", "whatsapp"))
    p.add_argument("--texto", required=True)
    sub.add_parser("leer-correo", help="Procesa respuestas no leídas del buzón (IMAP)")
    p = sub.add_parser("webhook", help="Servidor que recibe respuestas de WhatsApp")
    p.add_argument("--puerto", type=int, default=8080)
    p = sub.add_parser("interesados", help="Clientes interesados para la coordinadora")
    p.add_argument("--estado", choices=("nuevo", "asignado", "en_gestion", "ganado", "perdido"))
    p = sub.add_parser("asignar", help="La coordinadora asigna un asesor a un interesado")
    p.add_argument("--lead", type=int, required=True)
    p.add_argument("--asesor", required=True)
    p = sub.add_parser("gestionar", help="El asesor registra que contactó al cliente")
    p.add_argument("--lead", type=int, required=True)
    p.add_argument("--nota", required=True)
    sub.add_parser("escalar", help="Escala casos sin acción (correr cada hora)")
    sub.add_parser("borradores", help="Respuestas de la IA pendientes de la coordinadora")
    p = sub.add_parser("aprobar-borrador", help="Envía un borrador de la IA, tal cual o corregido")
    p.add_argument("--id", type=int, required=True)
    p.add_argument("--por", required=True)
    p.add_argument("--texto", default="")
    p = sub.add_parser("descartar-borrador", help="No envía el borrador y pasa el caso a un asesor")
    p.add_argument("--id", type=int, required=True)
    p.add_argument("--por", required=True)
    sub.add_parser("metricas-ia", help="Qué tan seguido la coordinadora aprueba sin cambios, por categoría")
    p = sub.add_parser("cerrar", help="Registra si hubo venta")
    p.add_argument("--lead", type=int, required=True)
    p.add_argument("--resultado", required=True, choices=("ganado", "perdido"))
    p.add_argument("--nota", default="")

    a = ap.parse_args(argv)
    try:
        cfg = cargar(a.config)
    except ConfigError as e:
        print(f"Error de configuración: {e}", file=sys.stderr)
        return 2

    if cfg.en_prueba:
        print(f"[MODO PRUEBA] Todo envío se desvía a: correo={cfg.destinatario_prueba_correo or '-'} "
              f"whatsapp={cfg.destinatario_prueba_whatsapp or '-'} "
              f"(correo por {cfg.envio_correo}, WhatsApp por {cfg.envio_whatsapp})")

    try:
        if a.comando == "preparar":
            hoy = date.fromisoformat(a.hoy) if a.hoy else date.today()
            r = flujo.preparar(cfg, a.ciclo, hoy)
            print(f"Ciclo {a.ciclo}: {r['cola']} mensajes en cola, {r['tareas']} tareas para asesores, "
                  f"{r['revision']} para revisión manual.")
            print("Por acción:", ", ".join(f"{k}={v}" for k, v in sorted(r["por_accion"].items())))
            print(f"Revise y apruebe: {r['carpeta'] / 'cola_aprobacion.csv'} (vista: vista_previa.html)")
        elif a.comando == "enviar":
            r = flujo.enviar(cfg, a.ciclo, a.aprobado_por)
            print("Resultado:", ", ".join(f"{k}={v}" for k, v in sorted(r.items())) or "nada pendiente")
        elif a.comando == "registrar":
            reg = Registro(cfg.base_registro)
            reg.registrar_respuesta(a.cliente, a.canal, a.tipo, a.nota)
            reg.cerrar()
            print(f"Registrado: {a.cliente} {a.tipo} por {a.canal}")
        elif a.comando == "baja":
            reg = Registro(cfg.base_registro)
            reg.agregar_no_contactar(a.contacto, a.origen)
            reg.cerrar()
            print(f"{a.contacto} quedó en la lista de no contactar")
        elif a.comando == "reporte":
            print(flujo.reporte(cfg, a.ciclo))
        elif a.comando == "aprobar-plantillas":
            print(f"Aprobado por {a.por}. Huella {autonomo.aprobar(cfg, a.por)}. "
                  "Si cambia un texto o una regla, el bot se detiene hasta una nueva aprobación.")
        elif a.comando == "correr":
            ahora = datetime.fromisoformat(a.ahora) if a.ahora else None
            r = autonomo.correr(cfg, ahora)
            if not r["enviado"]:
                print(f"No se envió nada: {r['motivo']}")
            else:
                print(f"{r['ciclo']}: " + (", ".join(f"{k}={v}" for k, v in sorted(r["resultado"].items())) or "nadie nuevo para contactar hoy"))
        elif a.comando == "pausar":
            autonomo.pausar(cfg, a.motivo)
            print("Bot en pausa. No sale nada hasta 'reanudar'.")
        elif a.comando == "reanudar":
            autonomo.reanudar(cfg)
            print("Pausa retirada.")
        elif a.comando == "estado":
            e = autonomo.estado(cfg)
            print(f"Pausa: {e['pausa'] or 'no'}")
            print(f"Plantillas aprobadas por: {e['aprobado_por'] or '(nadie)'} {e['aprobado_el']} · "
                  f"{'vigentes' if e['plantillas_vigentes'] else 'CAMBIARON, hay que aprobar de nuevo'}")
            print(f"Últimos 7 días: {e['enviados_7d']} enviados, {e['bajas_7d']} bajas")
            print("Interesados:", ", ".join(f"{k}={v}" for k, v in e["interesados"].items()) or "ninguno")
        elif a.comando == "responder":
            reg = Registro(cfg.base_registro)
            r = respuestas.procesar(cfg, reg, a.de, a.canal, a.texto)
            reg.cerrar()
            print(f"{r['cliente']}: {r['intencion']} → {r['accion']}")
        elif a.comando == "borradores":
            reg = Registro(cfg.base_registro)
            filas = reg.db.execute("SELECT * FROM conversaciones WHERE estado='borrador' ORDER BY id").fetchall()
            for f in filas:
                print(f"#{f['id']} {f['cliente_id']} ({f['canal']}, {f['categoria']})\n  Cliente: {f['texto_cliente']}"
                      f"\n  Propuesta: {f['borrador']}\n")
            print(f"{len(filas)} borradores pendientes.")
            reg.cerrar()
        elif a.comando == "aprobar-borrador":
            reg = Registro(cfg.base_registro)
            print(f"Borrador #{a.id}: {respuestas.aprobar_borrador(cfg, reg, a.id, a.por, a.texto)}")
            reg.cerrar()
        elif a.comando == "descartar-borrador":
            reg = Registro(cfg.base_registro)
            print(f"Borrador #{a.id} descartado → {respuestas.descartar_borrador(cfg, reg, a.id, a.por)['accion']}")
            reg.cerrar()
        elif a.comando == "metricas-ia":
            reg = Registro(cfg.base_registro)
            for t in respuestas.metricas_ia(reg):
                print(f"{t['categoria']:18} revisados={t['revisados']:3} sin cambios={t['pct_sin_cambios']:5}%"
                      f" auto={t.get('enviado_auto', 0)} derivados={t.get('derivado', 0)}"
                      + ("  ← lista para automático" if t["lista_para_automatico"] else ""))
            reg.cerrar()
        elif a.comando == "leer-correo":
            for r in entrada.leer_correo(cfg):
                print(f"{r['cliente']}: {r['intencion']} → {r['accion']}")
        elif a.comando == "webhook":
            entrada.servidor_webhook(cfg, a.puerto)
        elif a.comando == "interesados":
            reg = Registro(cfg.base_registro)
            filas = reg.leads(a.estado)
            reg.cerrar()
            for l in filas:
                print(f"#{l['id']} [{l['prioridad'][2:]}] {l['cliente_id']} · {l['intencion']} por {l['canal']} · "
                      f"{l['estado']}{(' → ' + l['asesor']) if l['asesor'] else ''} · {l['texto'][:60]!r}")
            if not filas:
                print("No hay interesados.")
        elif a.comando == "gestionar":
            reg = Registro(cfg.base_registro)
            reg.actualizar_lead(a.lead, "en_gestion", nota=a.nota)
            reg.cerrar()
            print(f"Caso #{a.lead} en gestión")
        elif a.comando == "escalar":
            ids = seguimiento.escalar(cfg)
            print(f"Escalados: {', '.join('#' + str(i) for i in ids) or 'ninguno'}")
        elif a.comando in ("asignar", "cerrar"):
            reg = Registro(cfg.base_registro)
            if a.comando == "asignar":
                reg.actualizar_lead(a.lead, "asignado", asesor=a.asesor)
            else:
                reg.actualizar_lead(a.lead, a.resultado, nota=a.nota)
            reg.cerrar()
            print(f"Interesado #{a.lead} actualizado")
    except (RuntimeError, ValueError, ConfigError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
