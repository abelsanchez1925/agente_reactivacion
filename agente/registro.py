"""Registro de decisiones, envíos, respuestas y lista de no contactar (SQLite)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS decisiones (
    ciclo TEXT, fecha TEXT, cliente_id TEXT, contacto TEXT, segmento TEXT,
    asesor TEXT, linea TEXT, estado TEXT, accion TEXT, motivo TEXT,
    dias_sin_compra INTEGER,
    PRIMARY KEY (ciclo, cliente_id, contacto)
);
CREATE TABLE IF NOT EXISTS envios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ciclo TEXT, cliente_id TEXT, contacto TEXT, canal TEXT,
    destinatario_real TEXT, destinatario_usado TEXT,
    asunto TEXT, cuerpo TEXT,
    estado TEXT,  -- pendiente_aprobacion | rechazado | enviado | simulado | error
    detalle TEXT, creado TEXT, enviado TEXT, aprobado_por TEXT
);
CREATE TABLE IF NOT EXISTS respuestas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id TEXT, canal TEXT, tipo TEXT, fecha TEXT, nota TEXT
);
CREATE TABLE IF NOT EXISTS no_contactar (
    identificador TEXT PRIMARY KEY, fecha TEXT, origen TEXT
);
"""

TIPOS_RESPUESTA = ("respuesta", "baja", "optin_whatsapp", "cotizacion", "compra")


def ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Registro:
    def __init__(self, ruta: Path):
        ruta.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(ruta)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(ESQUEMA)

    def cerrar(self) -> None:
        self.db.commit()
        self.db.close()

    # --- no contactar -------------------------------------------------------
    def agregar_no_contactar(self, identificador: str, origen: str) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO no_contactar VALUES (?,?,?)",
            (identificador.strip().lower(), ahora(), origen),
        )
        self.db.commit()

    def esta_en_no_contactar(self, *identificadores: str) -> bool:
        ids = [i.strip().lower() for i in identificadores if i and i.strip()]
        if not ids:
            return False
        q = f"SELECT 1 FROM no_contactar WHERE identificador IN ({','.join('?' * len(ids))})"
        return self.db.execute(q, ids).fetchone() is not None

    # --- decisiones ---------------------------------------------------------
    def guardar_decision(self, ciclo: str, d) -> None:
        c = d.cliente
        self.db.execute(
            "INSERT OR REPLACE INTO decisiones VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (ciclo, ahora(), c.cliente_id, c.correo or c.celular, c.segmento_valor,
             c.asesor, c.linea, d.estado, d.accion, d.motivo, d.dias_sin_compra),
        )

    def ciclo_ya_preparado(self, ciclo: str) -> bool:
        return self.db.execute("SELECT 1 FROM envios WHERE ciclo=?", (ciclo,)).fetchone() is not None

    # --- envíos -------------------------------------------------------------
    def mensajes_ultimos_30_dias(self, cliente_id: str) -> int:
        desde = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
        r = self.db.execute(
            "SELECT COUNT(*) FROM envios WHERE cliente_id=? AND estado IN ('enviado','simulado') AND enviado>=?",
            (cliente_id, desde),
        ).fetchone()
        return r[0]

    def crear_envio(self, ciclo, cliente_id, contacto, canal, destinatario, asunto, cuerpo) -> int:
        cur = self.db.execute(
            "INSERT INTO envios (ciclo, cliente_id, contacto, canal, destinatario_real, asunto, cuerpo, estado, creado)"
            " VALUES (?,?,?,?,?,?,?,'pendiente_aprobacion',?)",
            (ciclo, cliente_id, contacto, canal, destinatario, asunto, cuerpo, ahora()),
        )
        return cur.lastrowid

    def envios_del_ciclo(self, ciclo: str, estado: str | None = None) -> list[sqlite3.Row]:
        if estado:
            return self.db.execute("SELECT * FROM envios WHERE ciclo=? AND estado=? ORDER BY id", (ciclo, estado)).fetchall()
        return self.db.execute("SELECT * FROM envios WHERE ciclo=? ORDER BY id", (ciclo,)).fetchall()

    def actualizar_envio(self, envio_id: int, estado: str, detalle: str = "", destinatario_usado: str = "",
                         aprobado_por: str = "") -> None:
        enviado = ahora() if estado in ("enviado", "simulado") else None
        self.db.execute(
            "UPDATE envios SET estado=?, detalle=?, destinatario_usado=COALESCE(NULLIF(?,''), destinatario_usado),"
            " enviado=COALESCE(?, enviado), aprobado_por=COALESCE(NULLIF(?,''), aprobado_por) WHERE id=?",
            (estado, detalle, destinatario_usado, enviado, aprobado_por, envio_id),
        )
        self.db.commit()

    # --- respuestas ---------------------------------------------------------
    def registrar_respuesta(self, cliente_id: str, canal: str, tipo: str, nota: str = "") -> None:
        if tipo not in TIPOS_RESPUESTA:
            raise ValueError(f"tipo debe ser uno de {TIPOS_RESPUESTA}")
        self.db.execute(
            "INSERT INTO respuestas (cliente_id, canal, tipo, fecha, nota) VALUES (?,?,?,?,?)",
            (cliente_id, canal, tipo, ahora(), nota),
        )
        self.db.commit()
