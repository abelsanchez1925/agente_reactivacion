import csv
import shutil
import tempfile
import unittest
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from agente import envio, flujo, reglas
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

    def test_a_y_b_con_asesor_son_llamada(self):
        for s in ("A", "B"):
            self.assertEqual(self.accion(segmento_valor=s, asesor="X").accion, "tarea_asesor")

    def test_a_sin_asesor_va_a_revision_y_b_sin_asesor_a_correo(self):
        self.assertEqual(self.accion(segmento_valor="A").accion, "revision")
        self.assertEqual(self.accion(segmento_valor="B").accion, "automatico")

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
        self.assertEqual(res.get("rechazado"), 1)
        self.assertEqual(res.get("simulado"), len(filas) - 1)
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


if __name__ == "__main__":
    unittest.main()
