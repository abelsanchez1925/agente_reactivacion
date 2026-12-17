# Agente de reactivación de clientes dormidos · GRANASA (Diario EXTRA)

Versión 1: reglas y plantillas fijas, **sin IA conversacional**. Escribe por correo (y por WhatsApp a quien dio permiso) a los clientes dormidos pequeños o sin asesor, y deja a los asesores la lista de clientes grandes y medianos que deben llamar. Nada sale sin aprobación humana.

> **Estado:** prototipo con datos 100 % ficticios. **No usar con datos reales** hasta tener el acuerdo de datos, la base legal documentada y la revisión legal (LOPDP Ecuador). El modo producción está bloqueado por código hasta entonces.

## Pruebas realizadas (17 dic 2026)

| Prueba | Resultado |
|---|---|
| 18 pruebas automáticas (reglas, candado de prueba, flujo completo) | Pasan |
| Corrida sin envío con la base ficticia | 8 mensajes en cola, 17 llamadas para asesores, 19 excluidos, 6 en grupo de control |
| Correo real por SMTP (Gmail de pruebas) | 2 aprobados enviados al correo de prueba; 6 sin aprobar no salieron |
| WhatsApp real por la API de Meta (número de prueba, plantilla `hello_world`) | 1 aprobado enviado al celular de prueba |
| Tope mensual | Los 2 clientes que recibieron correo pasaron a revisión en el ciclo siguiente |

**Falta para el piloto real:** ver "Requisitos antes de usar con clientes reales" más abajo. Además: aprobar la plantilla propia de WhatsApp en la cuenta de Meta de GRANASA, cambiar el token temporal (24 h) por uno permanente de usuario del sistema, y definir dónde corre (un equipo de GRANASA).

## Qué hace cada semana

| Paso | Quién | Comando | Resultado |
|---|---|---|---|
| 1. Preparar | Operador | `python -m agente preparar --ciclo 2026-S51` | `salida/2026-S51/`: cola de mensajes, tareas de llamada por asesor, casos para revisión |
| 2. Aprobar | Gerente comercial | Abre `cola_aprobacion.csv` en Excel y escribe `SI` en la columna `aprobado` | Solo lo marcado sale |
| 3. Enviar | Operador | `python -m agente enviar --ciclo 2026-S51 --aprobado-por "Maru"` | Correos y WhatsApp enviados (o simulados) y registrados |
| 4. Registrar respuestas | Asesor u operador | `python -m agente registrar --cliente CLI-007 --tipo respuesta` · `python -m agente baja --contacto correo@cliente.ec` | Respuestas y bajas en el registro |
| 5. Reporte del viernes | Seguimiento | `python -m agente reporte --ciclo 2026-S51` | `reporte_viernes.md`: contactados vs. grupo de control |

## Reglas

| Caso | Qué hace el agente |
|---|---|
| Pidió no ser contactado (o está en la lista de bajas) | Nada, nunca |
| Judicial, agencia, sector público, perdido por calidad o causa externa | Nada (contacto personal o de dirección) |
| Debe más de 60 días | Nada (primero Cobranzas) |
| Compró hace menos de 90 días | Nada (activo) |
| Grupo de control (20 % fijo de los elegibles) | Nada, para medir el efecto real |
| Cliente A o B con asesor | Tarea de llamada en `tareas_asesores.csv` |
| Cliente A sin asesor | Revisión: la Gerencia asigna asesor |
| Cliente B o C sin asesor, o C con asesor | Correo automático (y WhatsApp si dio permiso) |
| Persona natural sin consentimiento | Solo el asesor; nunca automático |
| Correo personal (gmail, hotmail…) sin permiso de WhatsApp | Revisión |
| Más de 2 mensajes en 30 días | Revisión |
| Varios contactos del mismo cliente | Un solo mensaje por ciclo |

El agente **no negocia precios, no promete fechas, no da crédito**. Las respuestas van al asesor.

Todo se configura en `config.toml` (días, mora, % de control, tope, segmentos).

## WhatsApp

- Solo con **permiso registrado** (columna `optin_whatsapp` con la fecha). El primer correo pide ese permiso: el cliente responde con la palabra WHATSAPP.
- Solo se envían **plantillas aprobadas por Meta** (ver `agente/plantillas/whatsapp_reactivacion_cliente_v1.md`). El texto libre solo se permite en las 24 h siguientes a una respuesta del cliente, y ahí contesta el asesor.
- En producción: número y cuenta de Meta verificada **de GRANASA**, vía la API oficial (directa o con un proveedor con bandeja compartida).

## Probar en su computadora

Requiere Python 3.11 o superior. No usa librerías externas.

```bash
cp config.example.toml config.toml        # y complete [prueba] con su correo y celular
python datos/generar_ficticios.py          # regenera la base ficticia
python -m agente preparar --ciclo PRUEBA-1 --hoy 2026-12-17
# abra salida/PRUEBA-1/vista_previa.html y apruebe en cola_aprobacion.csv
python -m agente enviar --ciclo PRUEBA-1 --aprobado-por "Prueba"
python -m agente reporte --ciclo PRUEBA-1
python -m unittest discover -s tests -t .
```

Por defecto los mensajes **no se envían**: los correos quedan como `.eml` y los WhatsApp como `.json` en `salida/`.

### Enviar de verdad, solo a usted

**Correo (Gmail de pruebas):** en `config.toml` ponga `[correo] envio = "smtp"`, `smtp_usuario = "su correo"`, y exporte una [contraseña de aplicación](https://support.google.com/accounts/answer/185833) en `AGENTE_SMTP_CLAVE`. En modo prueba todos los correos llegan a `[prueba].correo`, con el asunto marcado `[PRUEBA para …]`.

**WhatsApp (número de prueba de Meta):** cree una app en [developers.facebook.com](https://developers.facebook.com/) con el producto WhatsApp; Meta da un número de prueba y deja enviar a teléfonos verificados. Copie el `phone_number_id` y el token temporal en `config.toml` / `AGENTE_WHATSAPP_TOKEN`, ponga `[whatsapp] envio = "api"` y deje `plantilla = "hello_world"` (la de ejemplo de Meta) hasta aprobar la propia.

## Candados de seguridad

- **Modo prueba** (por defecto): todo mensaje se desvía al destinatario de prueba, aunque la base diga otra cosa (`agente/envio.py`, `destinatario_final`).
- **Modo producción** solo arranca con `autorizacion_lopdp = "firmada"` en la configuración.
- Nada se envía sin `SI` en la cola de aprobación.
- La lista de no contactar se revisa al preparar **y** justo antes de enviar.
- `.gitignore` impide subir bases reales (`datos/*.csv` salvo la ficticia), la configuración y los resultados.

## Requisitos antes de usar con clientes reales

1. Acuerdo de datos entre GRANASA y el consultor; la base vive en el entorno de GRANASA.
2. Base legal documentada (interés legítimo para contactos de empresas) y revisión de un abogado en Ecuador.
3. Buzón corporativo de GRANASA con SPF, DKIM y DMARC; buzón de bajas.
4. Cuenta de Meta de GRANASA verificada, número propio y plantilla aprobada.
5. Combo u oferta del mes definida por la Gerencia (`agente/plantillas/oferta_del_mes.txt`).
6. Aprobación de las reglas por la Presidencia.

## Estructura

```
agente/
  config.py      configuración y candado de producción
  clientes.py    lectura de la base (CSV)
  reglas.py      quién se contacta y por qué canal
  mensajes.py    textos a partir de plantillas
  envio.py       correo (SMTP o archivo) y WhatsApp (API o archivo)
  registro.py    SQLite: decisiones, envíos, respuestas, no contactar
  flujo.py       preparar, enviar, reporte
  plantillas/    correo, oferta del mes, plantilla de WhatsApp para Meta
datos/           base ficticia y su generador
tests/           pruebas automáticas
```
