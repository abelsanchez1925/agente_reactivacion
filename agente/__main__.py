"""Uso:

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

from . import flujo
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
    except (RuntimeError, ValueError, ConfigError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
