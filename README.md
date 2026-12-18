# Agente de reactivación de clientes dormidos · GRANASA (Diario EXTRA)

El bot hace solo todo el primer acercamiento a los clientes que dejaron de comprar: les escribe por correo, y por WhatsApp a quien dio permiso, y entiende sus respuestas por botones y palabras clave, **sin IA conversacional**. Cuando un cliente muestra interés, el bot le pasa el caso a su asesor (o, si no tiene, al asesor con menos casos abiertos) con copia a la Gerencia Comercial. Si el asesor no registra ninguna acción en 48 horas, el caso se escala.

> **Estado:** prototipo con datos 100 % ficticios. **No usar con datos reales** hasta tener el acuerdo de datos, la base legal documentada y la revisión legal (LOPDP Ecuador). El modo producción está bloqueado por código hasta entonces.

## Quién hace qué

| | El bot (automático) | Personas |
|---|---|---|
| Una vez | — | La Gerencia Comercial aprueba plantillas y reglas (`aprobar-plantillas`). Si alguien cambia un texto o regla, el bot se detiene hasta una nueva aprobación |
| Cada día hábil | Busca dormidos, aplica reglas y escribe dentro del tope diario y del horario (`correr`) | — |
| Cuando un cliente responde | Clasifica: interesado, ahora no, hablar con alguien, baja. Pospone o da de baja solo. Si hay interés, asigna el caso (su asesor, o el de menos carga) y envía el aviso al asesor con copia a la Gerencia | — |
| Mismo día | — | El asesor contacta al cliente y lo registra (`gestionar`) |
| A las 48 h sin registro | Escala el caso a la Gerencia (`escalar`, cada hora) | La Gerencia reasigna (`asignar`) |
| Al cerrar | — | Se marca venta o no (`cerrar`) |
| Siempre | Se pausa solo si las bajas pasan del umbral | La Gerencia puede pausar y reanudar (`pausar`, `reanudar`), ve el `estado` |
| Viernes | Arma el reporte contra el grupo de control (`reporte`) | Lo revisan |

## Cómo se leen las respuestas (sin botones)

El cliente responde con sus palabras, por correo o WhatsApp. No hay botones.

1. **Baja primero, por regla.** Si el texto pide que no le escriban más (BAJA, "no nos manden", "quítenme", etc.), la empresa entera sale de todos los canales al instante, sin pasar por la IA. Si la IA entiende una baja dicha de otra forma, también se cumple. Ante la duda entre baja y otra cosa, la IA elige baja.
2. **Temas sensibles, por regla.** Precio, descuento, crédito, plazos, facturas, deudas, reclamos o molestia: caso para el asesor sin pasar por la IA.
3. **La IA entiende la intención** del resto (con `[conversacion].modo` en `sombra` o `automatico`). Si está apagada o falla, se usan palabras clave y lo que no se entiende va a una persona.

| Intención | Qué hace el bot (sin esperar a nadie: todas son acciones seguras) |
|---|---|
| Interés | Caso para su asesor (o el de menos carga), aviso con copia a Maru y Nicol |
| Quiere hablar con alguien | Igual |
| Ahora no | No le vuelve a escribir en 60 días |
| Baja | Fuera de todos los canales para siempre (toda la empresa) |
| Prefiere WhatsApp | Registra el permiso; hay que pasarlo a la base |
| Consulta | La IA propone una respuesta: **la coordinadora la envía, corrige o descarta** |
| Otro / no está claro | Caso para el asesor |

Lo único que espera a una persona es lo que el bot le **diría** al cliente. Los clientes A reciben una plantilla propia firmada por la Gerencia y, si responden, el aviso sale marcado `[CUENTA CLAVE]`. Si un cliente detiene el marketing desde WhatsApp, Meta devuelve el error 131050 y el bot lo pasa a no contactar.

### Modos de la conversación

| Modo | Qué pasa |
|---|---|
| `apagado` | Sin IA: intención por palabras clave; lo demás, al asesor |
| `sombra` (recomendado para el piloto) | La IA entiende la intención y propone respuestas a las consultas; la coordinadora decide cada respuesta |
| `automatico` | Las consultas de `categorias_automaticas` se responden solas; el resto sigue en sombra |

La IA solo usa `agente/conocimiento/base_conocimiento.md` (la valida la Gerencia). Límites en código, no en el modelo:
- Después de 3 respuestas del bot en 30 días → **asesor**.
- Al modelo no le llegan correos, teléfonos ni cédulas/RUC del texto.
- Si la respuesta menciona montos, %, plazos o crédito, se bloquea y va al asesor; lo mismo si la coordinadora intenta enviar una corrección con esos datos.
- Si la IA falla o se niega, el caso va al asesor.
- Cada respuesta del bot se firma como "Asistente automático" y ofrece hablar con una persona.

`python -m agente metricas-ia` muestra, por categoría, qué % de borradores salió sin cambios. Una categoría pasa a automático cuando tiene al menos 20 revisados y 90 % sin cambios. Con `motor = "simulado"` todo funciona sin IA y sin enviar datos a nadie; `motor = "claude"` usa la API de Anthropic (`pip install anthropic`, credencial en `ANTHROPIC_API_KEY`) y en producción exige `politica_ia = "aprobada"`.

Los clientes A (cuentas clave) reciben una plantilla propia firmada por la Gerencia y, si responden, el aviso sale marcado `[CUENTA CLAVE]`.

## Reglas

| Caso | Qué hace el bot |
|---|---|
| Pidió no ser contactado (o está en la lista de bajas) | Nada, nunca |
| Judicial, agencia, sector público, perdido por calidad o causa externa | Nada (contacto personal o de dirección) |
| Debe más de 60 días | Nada (primero Cobranzas) |
| Compró hace menos de 90 días | Nada (activo) |
| Grupo de control (20 % fijo de los elegibles) | Nada, para medir el efecto real |
| Respondió "ahora no" | Nada durante 60 días |
| Recibió un mensaje en los últimos 14 días | Espera |
| Persona natural sin consentimiento | Nunca automático |
| Correo personal (gmail, hotmail…) sin permiso de WhatsApp | Revisión |
| Varios contactos del mismo cliente | Un solo mensaje por ciclo |
| Cliente A | Plantilla de cuenta clave |
| Cliente B o C | Plantilla general |

El bot **no negocia precios, no promete fechas, no da crédito**. Todo se configura en `config.toml`. Para volver al modelo v1 (cada mensaje aprobado en una cola semanal y clientes A/B llamados por el asesor), use `autonomia.aprobacion = "mensaje"` y `segmentos_asesor = ["A", "B"]`.

## Candados de seguridad

- **Modo prueba** (por defecto): todo mensaje y aviso se desvía al destinatario de prueba, aunque la base diga otra cosa.
- **Modo producción** solo arranca con `autorizacion_lopdp = "firmada"`.
- Sin plantillas aprobadas, o si cambiaron desde la aprobación, no sale nada.
- Tope diario (40), solo lunes a viernes de 8:00 a 18:00, 14 días entre mensajes al mismo cliente, máximo 2 al mes.
- Pausa manual inmediata y **pausa automática** si las bajas de 7 días superan el 2 % (con al menos 50 envíos).
- La lista de no contactar se revisa al preparar **y** justo antes de enviar.
- El webhook verifica la firma de Meta si se define `AGENTE_WHATSAPP_APP_SECRET`.
- La conversación con IA en producción solo arranca con `politica_ia = "aprobada"` (manual G-06 y contrato de encargado de tratamiento con el proveedor de IA).
- `.gitignore` impide subir bases reales, la configuración y los resultados.

## Qué tiene que estar encendido

Para que el bot sea autónomo hacen falta tres procesos en un equipo o servicio de GRANASA:

| Proceso | Cuándo | Comando |
|---|---|---|
| Envío diario | Tarea programada, días hábiles 9:00 | `python -m agente correr` |
| Lectura del buzón | Cada 15 minutos | `python -m agente leer-correo` |
| Escalamiento | Cada hora | `python -m agente escalar` |
| Webhook de WhatsApp | Siempre encendido, con HTTPS público | `python -m agente webhook --puerto 8080` |

El webhook es lo que más infraestructura pide: Meta necesita una dirección HTTPS fija. La alternativa es contratar un proveedor de WhatsApp que ya reciba las respuestas y las reenvíe.

## WhatsApp

- Solo con **permiso registrado** (columna `optin_whatsapp` con la fecha). El correo ofrece pedirlo: el cliente responde WHATSAPP con su número.
- Solo se envían **plantillas aprobadas por Meta** (ver `agente/plantillas/whatsapp_reactivacion_cliente_v1.md`), con botones de respuesta rápida.
- En producción: número y cuenta de Meta verificada **de GRANASA**, vía la API oficial (directa o con un proveedor con bandeja compartida).


## Probar en su computadora

Requiere Python 3.11 o superior. No usa librerías externas.

```bash
cp config.example.toml config.toml        # y complete [prueba] con su correo y celular
python datos/generar_ficticios.py          # regenera la base ficticia
# Ciclo con cola de aprobación (modelo v1; requiere autonomia.aprobacion = "mensaje" solo para 'correr')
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


### Probar el modo autónomo sin enviar nada

```bash
python -m agente aprobar-plantillas --por "Prueba"
python -m agente correr --ahora 2026-12-17T10:00
python -m agente responder --de compras@inmobiliaria-el-oro.example --texto "ME INTERESA"
python -m agente interesados
python -m agente gestionar --lead 1 --nota "Le llamé"
python -m agente responder --de compras@inmobiliaria-el-oro.example --texto "Hola, ¿qué servicios ofrecen?"
python -m agente borradores
python -m agente aprobar-borrador --id 1 --por "Prueba"
python -m agente metricas-ia
python -m agente estado
```

## Pruebas realizadas (17 dic 2026)

Los envíos reales se probaron con el ciclo de cola (v1); el modo autónomo (v2) está probado con envíos simulados y pruebas automáticas.

| Prueba | Resultado |
|---|---|
| Pruebas automáticas (reglas, candados, respuestas, modo autónomo, asignación y escalamiento): 29 | Pasan |
| Corrida sin envío con la base ficticia | 8 mensajes en cola, 17 llamadas para asesores, 19 excluidos, 6 en grupo de control |
| Correo real por SMTP (Gmail de pruebas) | 2 aprobados enviados al correo de prueba; 6 sin aprobar no salieron |
| WhatsApp real por la API de Meta (número de prueba, plantilla `hello_world`) | 1 aprobado enviado al celular de prueba |
| Tope mensual | Los 2 clientes que recibieron correo pasaron a revisión en el ciclo siguiente |

**Falta para el piloto real:** ver "Requisitos antes de usar con clientes reales" más abajo. Además: aprobar la plantilla propia de WhatsApp en la cuenta de Meta de GRANASA, cambiar el token temporal (24 h) por uno permanente de usuario del sistema, y definir dónde corre (un equipo de GRANASA).


## Requisitos antes de usar con clientes reales

1. Acuerdo de datos entre GRANASA y el consultor; la base vive en el entorno de GRANASA.
2. Base legal documentada (interés legítimo para contactos de empresas) y revisión de un abogado en Ecuador.
3. Buzón corporativo de GRANASA con SPF, DKIM y DMARC; buzón de bajas.
4. Cuenta de Meta de GRANASA verificada, número propio y plantilla aprobada.
5. Combo u oferta del mes definida por la Gerencia (`agente/plantillas/oferta_del_mes.txt`).
6. Aprobación de las reglas por la Presidencia.
7. Un equipo o servicio de GRANASA siempre encendido para el webhook y las tareas programadas, con un responsable en Sistemas.
8. Base de conocimiento completada por la Gerencia; para usar Claude: política de IA (G-06) y contrato con Anthropic como encargado de tratamiento.
9. Correos de los asesores y de la Gerencia en `[seguimiento]`, y el compromiso de los asesores de atender los casos el mismo día.


## Estructura

```
agente/
  config.py      configuración y candado de producción
  clientes.py    lectura de la base (CSV)
  reglas.py      quién se contacta, con qué plantilla y por qué canal
  mensajes.py    textos a partir de plantillas
  envio.py       correo (SMTP o archivo) y WhatsApp (API o archivo)
  registro.py    SQLite: decisiones, envíos, respuestas, bajas, interesados, pausa
  flujo.py       preparar, enviar, reporte
  autonomo.py    ciclo diario autónomo y sus candados
  respuestas.py  clasificación de respuestas sin IA y acciones
  entrada.py     lectura del buzón (IMAP) y webhook de WhatsApp
  conversacion.py conversación con IA (sombra/automático) y sus límites duros
  conocimiento/  base de conocimiento del asistente
  seguimiento.py asignación del asesor, aviso con copia y escalamiento
  plantillas/    correos general y de cuenta clave, oferta del mes, plantillas de WhatsApp para Meta
datos/           base ficticia y su generador
tests/           pruebas automáticas
```
