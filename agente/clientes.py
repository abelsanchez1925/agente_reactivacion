"""Lectura de la base de clientes (CSV, una fila por contacto)."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

COLUMNAS = [
    "cliente_id", "razon_social", "ruc", "tipo", "contacto_nombre", "cargo",
    "correo", "celular", "celular_es_personal", "optin_whatsapp",
    "asesor", "asesor_correo", "segmento_valor", "linea", "ultima_compra",
    "dias_mora", "no_contactar", "exclusion",
]


@dataclass
class Cliente:
    cliente_id: str
    razon_social: str
    ruc: str
    tipo: str  # empresa | persona_natural
    contacto_nombre: str
    cargo: str
    correo: str
    celular: str
    celular_es_personal: bool
    optin_whatsapp: date | None  # fecha en que dio permiso para WhatsApp
    asesor: str
    asesor_correo: str
    segmento_valor: str  # A | B | C
    linea: str  # publicidad | prensa_plana
    ultima_compra: date | None
    dias_mora: int
    no_contactar: bool
    exclusion: str  # judicial | agencia | sector_publico | calidad | causa_externa | ""


def _si(v: str) -> bool:
    return v.strip().lower() in ("si", "sí", "s", "true", "1", "x")


def _fecha(v: str) -> date | None:
    v = v.strip()
    return date.fromisoformat(v) if v else None


def leer(ruta: Path) -> list[Cliente]:
    with ruta.open(encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        faltan = [c for c in COLUMNAS if c not in (lector.fieldnames or [])]
        if faltan:
            raise ValueError(f"Faltan columnas en {ruta.name}: {', '.join(faltan)}")
        out = []
        for i, fila in enumerate(lector, start=2):
            try:
                out.append(Cliente(
                    cliente_id=fila["cliente_id"].strip(),
                    razon_social=fila["razon_social"].strip(),
                    ruc=fila["ruc"].strip(),
                    tipo=fila["tipo"].strip().lower(),
                    contacto_nombre=fila["contacto_nombre"].strip(),
                    cargo=fila["cargo"].strip(),
                    correo=fila["correo"].strip().lower(),
                    celular=fila["celular"].strip(),
                    celular_es_personal=_si(fila["celular_es_personal"]),
                    optin_whatsapp=_fecha(fila["optin_whatsapp"]),
                    asesor=fila["asesor"].strip(),
                    asesor_correo=fila["asesor_correo"].strip().lower(),
                    segmento_valor=fila["segmento_valor"].strip().upper(),
                    linea=fila["linea"].strip().lower(),
                    ultima_compra=_fecha(fila["ultima_compra"]),
                    dias_mora=int(fila["dias_mora"] or 0),
                    no_contactar=_si(fila["no_contactar"]),
                    exclusion=fila["exclusion"].strip().lower(),
                ))
            except ValueError as e:
                raise ValueError(f"{ruta.name}, fila {i}: {e}") from e
    return out
