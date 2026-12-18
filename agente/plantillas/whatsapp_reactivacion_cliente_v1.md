# Plantillas de WhatsApp para enviar a aprobación de Meta

Solo para contactos con permiso (opt-in) registrado. Categoría: Marketing. Idioma: Español (`es`).
Sin botones: el cliente responde con sus palabras. Su respuesta abre la ventana de 24 h; el bot
entiende la intención (con IA en modo sombra, o por palabras clave si la conversación está apagada).
Meta no exige botones ni un botón de baja: el cliente también puede detener los mensajes de
marketing desde WhatsApp ("Ofertas y anuncios"); si lo hace, la API responde con el error 131050
y el bot lo pasa a la lista de no contactar.

## 1. `reactivacion_cliente_v1` (clientes B y C)

**Cuerpo:** Hola {{1}}, le saluda {{2}} de {{3}}. Este mes tenemos novedades y combos para su empresa. ¿Le gustaría que le contemos? Respóndanos aquí con lo que necesite.

**Pie:** Si no desea recibir más mensajes, responda BAJA.

## 2. `reactivacion_cuenta_clave_v1` (clientes A)

**Cuerpo:** Estimado/a {{1}}, le escribe {{2}}, de la Gerencia Comercial de {{3}}. Su empresa ha sido muy importante para nosotros y queremos volver a trabajar juntos. ¿Le asigno a una persona de mi equipo para atenderle directamente? Respóndame aquí.

**Pie:** Si no desea recibir más mensajes, responda BAJA.

## Variables

| Variable | General | Cuenta clave |
|---|---|---|
| {{1}} | Nombre del contacto | Nombre del contacto |
| {{2}} | Asesor o "el equipo comercial" | Nombre de la gerente comercial |
| {{3}} | Empresa | Empresa |
