import csv
import shutil
import tempfile
import unittest
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from datetime import datetime

from agente import autonomo, entrada, envio, flujo, reglas, respuestas
from agente.clientes import Cliente
from agente.config import ConfigError, cargar
from agente.registro import Registro

RAIZ = Path(__file__).resolve().parent.parent
HOY = date(2026, 12, 17)

CONFIG = """
[general]
modo = "{modo}"
archivo_clientes = "clientes.csv"
autorizacion_lopdp = "{lopdp}"
[reglas]
porcentaje_control = {control}
[remitente]
correo = "comercial@granasa.example"
correo_bajas = "bajas@granasa.example"
[prueba]
correo = "prueba@abel.example"
whatsapp = "593990000000"
"""


def cliente(**kw) -> Cliente:
    base = dict(cliente_id="CLI-1", razon_social="Ferretería Test S.A.", ruc="0990000000001", tipo="empresa",
                contacto_nombre="Ana", cargo="Compras", correo="compras@ferreteria.example", celular="593990000001",
                celular_es_personal=False, optin_whatsapp=None, asesor="", asesor_correo="", segmento_valor="C",
                linea="publicidad", ultima_compra=HOY - timedelta(days=120), dias_mora=0, no_contactar=False,
                exclusion="")
    base.update(kw)
    return Cliente(**base)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        shutil.copy(RAIZ / "datos" / "clientes_ficticios.csv", self.dir / "clientes.csv")
        self.cfg = self.config()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def config(self, modo="prueba", lopdp="", control=0):
        ruta = self.dir / f"config_{modo}_{lopdp}_{control}.toml"
        ruta.write_text(CONFIG.format(modo=modo, lopdp=lopdp, control=control), encoding="utf-8")
        return cargar(ruta)


class TestReglas(Base):
    def accion(self, **kw):
        return reglas.decidir(cliente(**kw), self.cfg, HOY)

    def test_dormido_c_sin_asesor_recibe_correo(self):
        d = self.accion()
        self.assertEqual(d.accion, "automatico")
        self.assertEqual(d.canales, ["correo"])

    def test_activo_no_se_contacta(self):
        self.assertEqual(self.accion(ultima_compra=HOY - timedelta(days=30)).accion, "activo")

    def test_mora_mayor_a_60_excluida(self):
        self.assertEqual(self.accion(dias_mora=61).accion, "excluido")
        self.assertEqual(self.accion(dias_mora=60).accion, "automatico")

    def test_no_contactar_y_exclusiones(self):
        self.assertEqual(self.accion(no_contactar=True).accion, "excluido")
        for e in ("judicial", "agencia", "sector_publico", "calidad", "causa_externa"):
            self.assertEqual(self.accion(exclusion=e).accion, "excluido", e)

    def test_v2_el_bot_escribe_a_todos_y_a_usa_plantilla_clave(self):
        for s in ("A", "B", "C"):
            d = self.accion(segmento_valor=s, asesor="X")
            self.assertEqual(d.accion, "automatico", s)
            self.assertEqual(d.plantilla, "cuenta_clave" if s == "A" else "general")

    def test_v1_sigue_disponible_por_configuracion(self):
        cfg = replace(self.cfg, segmentos_asesor=("A", "B"))
        self.assertEqual(reglas.decidir(cliente(segmento_valor="A", asesor="X"), cfg, HOY).accion, "tarea_asesor")
        self.assertEqual(reglas.decidir(cliente(segmento_valor="A"), cfg, HOY).accion, "revision")
        self.assertEqual(reglas.decidir(cliente(segmento_valor="B"), cfg, HOY).accion, "automatico")

    def test_whatsapp_solo_con_optin(self):
        self.assertNotIn("whatsapp", self.accion().canales)
        self.assertIn("whatsapp", self.accion(optin_whatsapp=HOY).canales)

    def test_correo_personal_no_recibe_automatico(self):
        d = self.accion(correo="ana@gmail.com")
        self.assertEqual(d.accion, "revision")

    def test_persona_natural_sin_consentimiento_no_es_automatico(self):
        self.assertEqual(self.accion(tipo="persona_natural").accion, "revision")
        self.assertEqual(self.accion(tipo="persona_natural", asesor="X").accion, "tarea_asesor")

    def test_grupo_control_estable_y_proporcional(self):
        ids = [f"CLI-{i}" for i in range(5000)]
        dentro = [reglas.en_grupo_control(i, 20) for i in ids]
        self.assertAlmostEqual(sum(dentro) / len(ids), 0.20, delta=0.02)
        self.assertEqual(dentro, [reglas.en_grupo_control(i, 20) for i in ids])

    def test_un_mensaje_por_cliente_aunque_tenga_dos_contactos(self):
        ds = reglas.decidir_todos([cliente(), cliente(correo="otro@ferreteria.example")], self.cfg, HOY)
        self.assertEqual([d.accion for d in ds], ["automatico", "revision"])


class TestCandadoPrueba(Base):
    def test_prueba_desvia_todo(self):
        self.assertEqual(envio.destinatario_final(self.cfg, "correo", "cliente@real.ec"), "prueba@abel.example")
        self.assertEqual(envio.destinatario_final(self.cfg, "whatsapp", "593987654321"), "593990000000")

    def test_produccion_bloqueada_sin_lopdp(self):
        with self.assertRaises(ConfigError):
            self.config(modo="produccion")
        cfg = self.config(modo="produccion", lopdp="firmada")
        self.assertEqual(envio.destinatario_final(cfg, "correo", "cliente@real.ec"), "cliente@real.ec")

    def test_asunto_marca_prueba(self):
        m = envio.armar_correo(self.cfg, "prueba@abel.example", "Hola", "Cuerpo", "cliente@real.ec")
        self.assertIn("[PRUEBA para cliente@real.ec]", m["Subject"])
        self.assertEqual(m["To"], "prueba@abel.example")


class TestFlujo(Base):
    def aprobar(self, ciclo, todos=True):
        ruta = self.cfg.carpeta_salida / ciclo / "cola_aprobacion.csv"
        with ruta.open(encoding="utf-8-sig") as fh:
            filas = list(csv.DictReader(fh))
        for f in filas:
            f["aprobado"] = "SI" if todos else ""
        with ruta.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(filas[0]))
            w.writeheader()
            w.writerows(filas)
        return filas

    def test_ciclo_completo_en_prueba(self):
        r = flujo.preparar(self.cfg, "T1", HOY)
        self.assertGreater(r["cola"], 0)
        filas = self.aprobar("T1")
        # Un cliente pide la baja entre preparar y enviar: no se le envía.
        baja = filas[0]["destinatario"]
        reg = Registro(self.cfg.base_registro)
        reg.agregar_no_contactar(baja, "test")
        reg.cerrar()
        res = flujo.enviar(self.cfg, "T1", "Maru")
        mismo_cliente = sum(1 for f in filas if f["cliente"] == filas[0]["cliente"])
        self.assertEqual(res.get("rechazado"), mismo_cliente)  # la baja cubre todos sus canales
        self.assertEqual(res.get("simulado"), len(filas) - mismo_cliente)
        for eml in (self.cfg.carpeta_salida / "T1" / "correos").glob("*.eml"):
            texto = eml.read_text()
            self.assertIn("To: prueba@abel.example", texto)
            self.assertIn("BAJA", texto)
        texto = flujo.reporte(self.cfg, "T1")
        self.assertIn("Grupo de control", texto)

    def test_sin_aprobacion_no_sale_nada(self):
        flujo.preparar(self.cfg, "T2", HOY)
        self.aprobar("T2", todos=False)
        res = flujo.enviar(self.cfg, "T2", "Maru")
        self.assertNotIn("simulado", res)
        self.assertNotIn("enviado", res)

    def test_ciclo_no_se_prepara_dos_veces(self):
        flujo.preparar(self.cfg, "T3", HOY)
        with self.assertRaises(RuntimeError):
            flujo.preparar(self.cfg, "T3", HOY)

    def test_tope_mensual(self):
        cfg = replace(self.cfg, max_mensajes_mes=0)
        r = flujo.preparar(cfg, "T4", HOY)
        self.assertEqual(r["cola"], 0)


class TestRespuestas(Base):
    def test_clasificar(self):
        casos = {"ME INTERESA": "interes", "Sí": "interes", "Me interesa, llámenme": "humano",
                 "Ahora no, gracias": "ahora_no", "No me interesa": "ahora_no", "BAJA": "baja",
                 "No me escriban más": "baja", "Hablar con alguien": "humano", "WHATSAPP 0991234567": "whatsapp",
                 "¿Cuánto cuesta media página?": "otro",
                 "Ahora no\n\nEl lun, 15 dic escribió:\n> ME INTERESA": "ahora_no"}
        for texto, esperado in casos.items():
            self.assertEqual(respuestas.clasificar(texto), esperado, texto)

    def enviar_uno(self):
        flujo.preparar(self.cfg, "R1", HOY)
        reg = Registro(self.cfg.base_registro)
        e = reg.envios_del_ciclo("R1")[0]
        reg.cerrar()
        flujo.enviar(self.cfg, "R1", "test", aprobados={e["id"]})
        return e

    def test_respuesta_en_prueba_se_identifica_por_el_envio(self):
        e = self.enviar_uno()
        reg = Registro(self.cfg.base_registro)
        r = respuestas.procesar(self.cfg, reg, "prueba@abel.example", "correo", "Me interesa")
        self.assertEqual(r["cliente_id"], e["cliente_id"])
        self.assertEqual(len(reg.leads("asignado")), 1)
        self.assertTrue(r["asesor"])
        reg.cerrar()

    def test_asignacion_por_asesor_o_por_carga_y_copias_en_prueba(self):
        cfg = replace(self.cfg, copias_seguimiento=("maru@granasa.example", "nicole@granasa.example"),
                      asesores={"Ana": "ana@granasa.example", "Beto": "beto@granasa.example"})
        reg = Registro(cfg.base_registro)
        from agente.seguimiento import elegir_asesor
        self.assertEqual(elegir_asesor(cfg, reg, cliente(asesor="Carla"))[0], "Carla")
        primero = elegir_asesor(cfg, reg, cliente())[0]
        lid = reg.crear_lead("X1", "correo", "interes", "t", "2")
        reg.actualizar_lead(lid, "asignado", asesor=primero)
        segundo = elegir_asesor(cfg, reg, cliente())[0]
        self.assertNotEqual(primero, segundo)  # balancea por carga
        reg.cerrar()
        e = self.enviar_uno()
        reg = Registro(cfg.base_registro)
        respuestas.procesar(cfg, reg, e["destinatario_real"], "correo", "Me interesa")
        reg.cerrar()
        avisos = list((cfg.carpeta_salida / "avisos").glob("*.eml"))
        texto = avisos[0].read_text()
        self.assertIn("To: prueba@abel.example", texto)
        self.assertNotIn("\nCc:", texto)  # en prueba ninguna copia sale de verdad
        self.assertIn("Copia a: maru@granasa.example, nicole@granasa.example", texto)

    def test_escalamiento(self):
        from agente import seguimiento
        cfg = replace(self.cfg, horas_escalamiento=0, copias_seguimiento=("maru@granasa.example",))
        reg = Registro(cfg.base_registro)
        a = reg.crear_lead("X1", "correo", "interes", "t", "2")
        reg.actualizar_lead(a, "asignado", asesor="Ana")
        b = reg.crear_lead("X2", "correo", "interes", "t", "2")
        reg.actualizar_lead(b, "en_gestion", asesor="Ana", nota="llamé")
        reg.db.execute("UPDATE leads SET actualizado='2026-01-01T00:00:00'")
        reg.db.commit()
        reg.cerrar()
        self.assertEqual(seguimiento.escalar(cfg), [a])  # el que ya tiene acción no se escala
        self.assertEqual(seguimiento.escalar(cfg), [])   # no se escala dos veces

    def test_baja_y_ahora_no(self):
        e = self.enviar_uno()
        reg = Registro(self.cfg.base_registro)
        respuestas.procesar(self.cfg, reg, e["destinatario_real"], "correo", "Ahora no")
        self.assertTrue(reg.esta_pospuesto(e["cliente_id"], HOY))
        respuestas.procesar(self.cfg, reg, e["destinatario_real"], "correo", "BAJA")
        self.assertTrue(reg.esta_en_no_contactar(e["destinatario_real"]))
        reg.cerrar()

    def test_webhook_botones(self):
        carga = {"entry": [{"changes": [{"value": {"messages": [
            {"from": "593990000001", "type": "button", "button": {"text": "Me interesa", "payload": "x"}},
            {"from": "593990000002", "type": "text", "text": {"body": "BAJA"}}]}}]}]}
        self.assertEqual(entrada.mensajes_de_webhook(carga),
                         [("593990000001", "Me interesa"), ("593990000002", "BAJA")])
        self.assertTrue(entrada.firma_valida(b"{}", "sha256=" + __import__("hmac").new(
            b"s", b"{}", "sha256").hexdigest(), "s"))
        self.assertFalse(entrada.firma_valida(b"{}", "sha256=00", "s"))


class TestAutonomo(Base):
    JUEVES = datetime(2026, 12, 17, 10, 0)

    def test_sin_aprobacion_no_envia(self):
        r = autonomo.correr(self.cfg, self.JUEVES)
        self.assertFalse(r["enviado"])
        self.assertIn("aprobadas", r["motivo"])

    def test_aprobado_envia_hasta_el_tope_y_difiere_el_resto(self):
        cfg = replace(self.cfg, tope_diario=5)
        autonomo.aprobar(cfg, "Maru")
        r = autonomo.correr(cfg, self.JUEVES)
        self.assertEqual(r["resultado"].get("simulado"), 5)
        self.assertGreater(r["resultado"].get("diferido", 0), 0)
        self.assertNotIn("rechazado", r["resultado"])

    def test_no_repite_cliente_dentro_de_14_dias(self):
        autonomo.aprobar(self.cfg, "Maru")
        autonomo.correr(self.cfg, self.JUEVES)
        r = autonomo.correr(self.cfg, datetime(2026, 12, 18, 10, 0))
        self.assertEqual(r["resultado"], {})

    def test_candados(self):
        autonomo.aprobar(self.cfg, "Maru")
        self.assertIn("Fin de semana", autonomo.correr(self.cfg, datetime(2026, 12, 19, 10, 0))["motivo"])
        self.assertIn("horario", autonomo.correr(self.cfg, datetime(2026, 12, 17, 20, 0))["motivo"])
        autonomo.pausar(self.cfg, "prueba")
        self.assertIn("pausa", autonomo.correr(self.cfg, self.JUEVES)["motivo"])
        autonomo.reanudar(self.cfg)
        cambiado = replace(self.cfg, tope_diario=999)
        self.assertIn("Cambiaron", autonomo.correr(cambiado, self.JUEVES)["motivo"])

    def test_pausa_automatica_por_bajas(self):
        cfg = replace(self.cfg, umbral_bajas_pct=2.0)
        autonomo.aprobar(cfg, "Maru")
        reg = Registro(cfg.base_registro)
        for i in range(60):
            eid = reg.crear_envio("X", f"C{i}", "c", "correo", f"c{i}@x.example", "a", "b")
            reg.actualizar_envio(eid, "simulado")
        for i in range(3):
            reg.registrar_respuesta(f"C{i}", "correo", "baja")
        reg.cerrar()
        r = autonomo.correr(cfg, self.JUEVES)
        self.assertIn("Pausa automática", r["motivo"])
        self.assertTrue(autonomo.estado(cfg)["pausa"])


if __name__ == "__main__":
    unittest.main()


from agente import conversacion  # noqa: E402
from agente.clientes import leer as leer_clientes  # noqa: E402


class TestConversacion(Base):
    def cfg_conv(self, modo="sombra", auto=()):
        return replace(self.cfg, conv_modo=modo, conv_motor="simulado", conv_categorias_auto=tuple(auto),
                       conv_conocimiento=RAIZ / "agente" / "conocimiento" / "base_conocimiento.md")

    def contacto(self):
        return next(c for c in leer_clientes(self.cfg.archivo_clientes) if c.correo)

    def test_limites_antes_de_la_ia(self):
        for texto in ("¿Cuánto cuesta media página?", "Me pueden dar crédito a 60 días?",
                      "Tengo un reclamo por la última factura", "¿Para cuándo me entregan?"):
            r = conversacion.responder(self.cfg_conv(), texto, "X", "C", 0)
            self.assertTrue(r["derivar"], texto)
            self.assertEqual(r["motor"], "regla")

    def test_limite_despues_de_la_ia(self):
        self.assertTrue(conversacion.rompe_limite("Le damos un 15 % de descuento"))
        self.assertTrue(conversacion.rompe_limite("Cuesta $120"))
        self.assertTrue(conversacion.rompe_limite("Se lo entregamos en 3 días"))
        self.assertFalse(conversacion.rompe_limite("Un asesor le contacta para cotizar."))

    def test_anonimiza_antes_de_enviar(self):
        t = conversacion.anonimizar("Escríbame a ana@empresa.ec o al 0991234567")
        self.assertNotIn("ana@empresa.ec", t)
        self.assertNotIn("0991234567", t)

    def test_tope_de_respuestas_del_bot(self):
        r = conversacion.responder(self.cfg_conv(), "¿Qué ofrecen?", "X", "C", 3)
        self.assertTrue(r["derivar"])

    def test_modo_sombra_deja_borrador_y_aprobar_lo_envia(self):
        cfg, c = self.cfg_conv(), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Buenas, ¿qué productos tienen ahora?")
        self.assertIn("Borrador", r["accion"])
        conv = reg.conversacion(r["conversacion"])
        self.assertEqual(conv["estado"], "borrador")
        self.assertIn("Asistente automático", conv["borrador"])
        respuestas.aprobar_borrador(cfg, reg, conv["id"], "Coordinadora")
        self.assertEqual(reg.conversacion(conv["id"])["estado"], "aprobado_sin_cambios")
        self.assertEqual(reg.respuestas_bot(c.cliente_id), 1)
        with self.assertRaises(ValueError):  # no se aprueba dos veces
            respuestas.aprobar_borrador(cfg, reg, conv["id"], "Coordinadora")
        reg.cerrar()

    def test_correccion_con_precio_se_bloquea(self):
        cfg, c = self.cfg_conv(), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Hola, ¿qué servicios ofrecen?")
        with self.assertRaises(ValueError):
            respuestas.aprobar_borrador(cfg, reg, r["conversacion"], "Coordinadora", texto="Le dejo en $200")
        reg.cerrar()

    def test_descartar_pasa_a_asesor(self):
        cfg, c = self.cfg_conv(), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Hola, ¿qué servicios ofrecen?")
        caso = respuestas.descartar_borrador(cfg, reg, r["conversacion"], "Coordinadora")
        self.assertTrue(caso["lead"])
        self.assertEqual(reg.conversacion(r["conversacion"])["estado"], "descartado")
        reg.cerrar()

    def test_precio_va_directo_al_asesor(self):
        cfg, c = self.cfg_conv(), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Necesito saber cuánto cuesta un aviso a color")
        self.assertIn("lead", r)
        reg.cerrar()

    def test_automatico_solo_en_categorias_habilitadas(self):
        c = self.contacto()
        cfg = self.cfg_conv("automatico", auto=("saludo",))
        reg = Registro(cfg.base_registro)
        r1 = respuestas.procesar(cfg, reg, c.correo, "correo", "Muchas gracias")
        self.assertEqual(reg.conversacion(r1["conversacion"])["estado"], "enviado_auto")
        r2 = respuestas.procesar(cfg, reg, c.correo, "correo", "¿Qué productos tienen?")
        self.assertEqual(reg.conversacion(r2["conversacion"])["estado"], "borrador")
        reg.cerrar()

    def test_apagado_no_usa_ia(self):
        cfg, c = self.cfg_conv("apagado"), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "¿Qué productos tienen?")
        self.assertNotIn("conversacion", r)
        self.assertIn("lead", r)
        reg.cerrar()

    def test_metricas(self):
        cfg, c = self.cfg_conv(), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Hola, ¿qué servicios ofrecen?")
        respuestas.aprobar_borrador(cfg, reg, r["conversacion"], "Coordinadora")
        m = {x["categoria"]: x for x in respuestas.metricas_ia(reg)}
        self.assertEqual(m["informacion"]["pct_sin_cambios"], 100.0)
        reg.cerrar()

    def test_produccion_con_claude_exige_politica_ia(self):
        cfg = replace(self.cfg, modo="produccion", autorizacion_lopdp="firmada", conv_modo="sombra",
                      conv_motor="claude")
        from agente.config import validar
        with self.assertRaises(ConfigError):
            validar(cfg)


class TestTextoLibreSinBotones(Base):
    """El cliente responde con sus palabras; la IA entiende la intención."""
    cfg_conv = TestConversacion.cfg_conv
    contacto = TestConversacion.contacto

    def con_ia_falsa(self, intencion, respuesta="", categoria="fuera_de_alcance", falla=False):
        import json
        import types
        from agente import conversacion as cv
        original = cv._claude

        def falso(cfg, texto, segmento):
            if falla:
                raise ConnectionError("sin red")
            return {"intencion": intencion, "categoria": categoria, "respuesta": respuesta,
                    "derivar": False, "motivo": ""}
        cv._claude = falso
        self.addCleanup(setattr, cv, "_claude", original)
        return replace(self.cfg_conv(), conv_motor="claude")

    def test_ia_entiende_baja_dicha_con_otras_palabras(self):
        cfg, c = self.con_ia_falsa("baja"), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Ya está bien, dejen de molestarnos con esto")
        self.assertEqual(r["intencion"], "baja")
        self.assertTrue(reg.esta_en_no_contactar(c.correo))
        reg.cerrar()

    def test_baja_por_palabra_clave_no_espera_a_la_ia(self):
        cfg, c = self.con_ia_falsa("interes"), self.contacto()  # aunque la IA se equivoque
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Por favor no nos manden más correos")
        self.assertEqual(r["intencion"], "baja")
        self.assertEqual(r["por"], "palabras clave")
        reg.cerrar()

    def test_ia_entiende_interes_y_pasa_al_asesor(self):
        cfg, c = self.con_ia_falsa("interes"), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Para enero quizás hagamos algo, avísenme qué hay")
        self.assertEqual(r["intencion"], "interes")
        self.assertIn("lead", r)
        reg.cerrar()

    def test_ia_entiende_ahora_no(self):
        cfg, c = self.con_ia_falsa("ahora_no"), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Este año ya cerramos presupuesto")
        self.assertIn("Pospuesto", r["accion"])
        reg.cerrar()

    def test_consulta_queda_en_borrador(self):
        cfg = self.con_ia_falsa("consulta", "Tenemos publicidad e impresión comercial.", "informacion")
        c = self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "¿Siguen haciendo volantes?")
        self.assertEqual(reg.conversacion(r["conversacion"])["estado"], "borrador")
        reg.cerrar()

    def test_tema_sensible_no_llega_a_la_ia(self):
        cfg, c = self.con_ia_falsa("consulta", "x", "informacion", falla=True), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Tengo un reclamo por la última factura")
        self.assertEqual(r["intencion"], "sensible")
        self.assertIn("lead", r)
        reg.cerrar()

    def test_si_la_ia_falla_usa_palabras_clave_y_una_persona(self):
        cfg, c = self.con_ia_falsa("", falla=True), self.contacto()
        reg = Registro(cfg.base_registro)
        r = respuestas.procesar(cfg, reg, c.correo, "correo", "Me interesa, llámenme")
        self.assertIn(r["intencion"], ("interes", "humano"))
        self.assertIn("lead", r)
        r2 = respuestas.procesar(cfg, reg, c.correo, "correo", "¿Siguen haciendo volantes?")
        self.assertIn("lead", r2)  # sin IA y sin palabra clave: lo atiende una persona
        reg.cerrar()

    def test_webhook_131050_es_baja(self):
        carga = {"entry": [{"changes": [{"value": {"statuses": [
            {"recipient_id": "593990000001", "status": "failed", "errors": [{"code": 131050}]}]}}]}]}
        self.assertEqual(entrada.detenidos_de_webhook(carga), ["593990000001"])
