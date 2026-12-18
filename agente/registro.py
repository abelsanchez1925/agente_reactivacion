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
CREATE TABLE IF NOT EXISTS pospuestos (
    cliente_id TEXT PRIMARY KEY, hasta TEXT, fecha TEXT
);
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id TEXT, canal TEXT, intencion TEXT, texto TEXT, prioridad TEXT,
    estado TEXT,  -- nuevo | asignado | ganado | perdido
    asesor TEXT, nota TEXT, creado TEXT, actualizado TEXT, escalado TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS conversaciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id TEXT, canal TEXT, remitente TEXT, texto_cliente TEXT,
    categoria TEXT, borrador TEXT, respuesta_final TEXT, derivar INTEGER, motivo TEXT, motor TEXT,
    estado TEXT,  -- borrador | enviado_auto | aprobado_sin_cambios | aprobado_editado | descartado | derivado
    revisado_por TEXT, creado TEXT, actualizado TEXT, lead INTEGER
);
CREATE TABLE IF NOT EXISTS estado (
    clave TEXT PRIMARY KEY, valor TEXT, fecha TEXT
);
"""

TIPOS_RESPUESTA = ("respuesta", "baja", "optin_whatsapp", "cotizacion", "compra",
                   "interes", "ahora_no", "humano", "otro", "sensible", "consulta")


def ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Registro:
    def __init__(self, ruta: Path):
        ruta.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(ruta)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(ESQUEMA)
        try:  # bases creadas antes de la columna 'escalado'
            self.db.execute("ALTER TABLE leads ADD COLUMN escalado TEXT DEFAULT ''")
        except sqlite3.OperationalError:
            pass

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

    # --- estado del bot (pausa, plantillas aprobadas) -------------------------
    def poner_estado(self, clave: str, valor: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO estado VALUES (?,?,?)", (clave, valor, ahora()))
        self.db.commit()

    def leer_estado(self, clave: str) -> tuple[str, str] | None:
        r = self.db.execute("SELECT valor, fecha FROM estado WHERE clave=?", (clave,)).fetchone()
        return (r["valor"], r["fecha"]) if r else None

    # --- secuencia --------------------------------------------------------
    def mensajes_ultimos_dias(self, cliente_id: str, dias: int) -> int:
        desde = (datetime.now() - timedelta(days=dias)).isoformat(timespec="seconds")
        return self.db.execute(
            "SELECT COUNT(*) FROM envios WHERE cliente_id=? AND estado IN ('enviado','simulado') AND enviado>=?",
            (cliente_id, desde)).fetchone()[0]

    def posponer(self, cliente_id: str, dias: int) -> None:
        hasta = (datetime.now() + timedelta(days=dias)).date().isoformat()
        self.db.execute("INSERT OR REPLACE INTO pospuestos VALUES (?,?,?)", (cliente_id, hasta, ahora()))
        self.db.commit()

    def esta_pospuesto(self, cliente_id: str, hoy) -> bool:
        r = self.db.execute("SELECT hasta FROM pospuestos WHERE cliente_id=?", (cliente_id,)).fetchone()
        return bool(r and r["hasta"] > hoy.isoformat())

    def tasa_bajas(self, dias: int = 7) -> tuple[int, int]:
        """(bajas, enviados) en los últimos N días."""
        desde = (datetime.now() - timedelta(days=dias)).isoformat(timespec="seconds")
        env = self.db.execute("SELECT COUNT(*) FROM envios WHERE estado IN ('enviado','simulado') AND enviado>=?",
                              (desde,)).fetchone()[0]
        bajas = self.db.execute("SELECT COUNT(DISTINCT cliente_id) FROM respuestas WHERE tipo='baja' AND fecha>=?",
                                (desde,)).fetchone()[0]
        return bajas, env

    # --- interesados para la coordinadora -----------------------------------
    def crear_lead(self, cliente_id, canal, intencion, texto, prioridad) -> int:
        abierto = self.db.execute(
            "SELECT id FROM leads WHERE cliente_id=? AND estado IN ('nuevo','asignado','en_gestion')",
            (cliente_id,)).fetchone()
        if abierto:  # no duplicar: se anota en el lead abierto
            self.db.execute("UPDATE leads SET texto=texto||' | '||?, actualizado=? WHERE id=?",
                            (texto, ahora(), abierto["id"]))
            self.db.commit()
            return abierto["id"]
        cur = self.db.execute(
            "INSERT INTO leads (cliente_id, canal, intencion, texto, prioridad, estado, asesor, nota, creado, actualizado)"
            " VALUES (?,?,?,?,?,'nuevo','','',?,?)", (cliente_id, canal, intencion, texto, prioridad, ahora(), ahora()))
        self.db.commit()
        return cur.lastrowid

    def leads(self, estado: str | None = None) -> list[sqlite3.Row]:
        if estado:
            return self.db.execute("SELECT * FROM leads WHERE estado=? ORDER BY prioridad, id", (estado,)).fetchall()
        return self.db.execute("SELECT * FROM leads ORDER BY id").fetchall()

    def actualizar_lead(self, lead_id: int, estado: str, asesor: str = "", nota: str = "") -> None:
        if estado not in ("nuevo", "asignado", "en_gestion", "ganado", "perdido"):
            raise ValueError("estado debe ser nuevo, asignado, en_gestion, ganado o perdido")
        if not self.db.execute("SELECT 1 FROM leads WHERE id=?", (lead_id,)).fetchone():
            raise ValueError(f"No existe el interesado #{lead_id}")
        self.db.execute(
            "UPDATE leads SET estado=?, asesor=COALESCE(NULLIF(?,''), asesor), nota=COALESCE(NULLIF(?,''), nota),"
            " actualizado=? WHERE id=?", (estado, asesor, nota, ahora(), lead_id))
        self.db.commit()

    def carga_por_asesor(self) -> dict[str, int]:
        return {r["asesor"]: r["n"] for r in self.db.execute(
            "SELECT asesor, COUNT(*) n FROM leads WHERE estado IN ('asignado','en_gestion') AND asesor<>''"
            " GROUP BY asesor")}

    def leads_sin_accion(self, horas: int) -> list[sqlite3.Row]:
        limite = (datetime.now() - timedelta(hours=horas)).isoformat(timespec="seconds")
        return self.db.execute("SELECT * FROM leads WHERE estado='asignado' AND escalado='' AND actualizado<?",
                               (limite,)).fetchall()

    def marcar_escalado(self, lead_id: int) -> None:
        self.db.execute("UPDATE leads SET escalado=? WHERE id=?", (ahora(), lead_id))
        self.db.commit()

    # --- conversación con IA ---------------------------------------------
    def guardar_conversacion(self, cliente_id: str, canal: str, remitente: str, texto: str, r: dict,
                             estado: str, lead: int | None = None) -> int:
        cur = self.db.execute(
            "INSERT INTO conversaciones (cliente_id, canal, remitente, texto_cliente, categoria, borrador,"
            " respuesta_final, derivar, motivo, motor, estado, creado, actualizado, lead)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cliente_id, canal, remitente, texto[:1000], r.get("categoria", ""), r.get("respuesta", ""),
             r.get("respuesta", "") if estado == "enviado_auto" else "", int(bool(r.get("derivar"))),
             r.get("motivo", ""), r.get("motor", ""), estado, ahora(), ahora(), lead))
        self.db.commit()
        return cur.lastrowid

    def respuestas_bot(self, cliente_id: str, dias: int = 30) -> int:
        desde = (datetime.now() - timedelta(days=dias)).isoformat(timespec="seconds")
        return self.db.execute(
            "SELECT COUNT(*) FROM conversaciones WHERE cliente_id=? AND creado>=? AND estado IN"
            " ('enviado_auto','aprobado_sin_cambios','aprobado_editado')", (cliente_id, desde)).fetchone()[0]

    def conversacion(self, conv_id: int):
        return self.db.execute("SELECT * FROM conversaciones WHERE id=?", (conv_id,)).fetchone()

    def cerrar_conversacion(self, conv_id: int, estado: str, por: str = "", final: str = "",
                            lead: int | None = None) -> None:
        self.db.execute("UPDATE conversaciones SET estado=?, revisado_por=?, respuesta_final=?, actualizado=?,"
                        " lead=COALESCE(?, lead) WHERE id=?", (estado, por, final, ahora(), lead, conv_id))
        self.db.commit()
