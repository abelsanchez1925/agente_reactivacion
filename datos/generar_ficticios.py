"""Genera una base de clientes 100 % ficticia para probar el agente.

Nombres, RUC, correos (dominio .example, que no existe) y celulares son inventados.
Cubre a propósito todos los casos de las reglas: activos, dormidos A/B/C, sin asesor,
mora, no contactar, exclusiones, personas naturales, correos personales y opt-in de WhatsApp.

    python datos/generar_ficticios.py
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(17)
HOY = date(2026, 12, 17)
ASESORES = [("Asesor Uno", "asesor.uno@granasa.example"), ("Asesora Dos", "asesora.dos@granasa.example"),
            ("Asesor Tres", "asesor.tres@granasa.example")]
GIROS = ["Ferretería", "Farmacia", "Imprenta", "Colegio", "Constructora", "Panadería", "Clínica", "Importadora",
         "Agencia de Viajes", "Distribuidora", "Restaurante", "Concesionario", "Inmobiliaria", "Óptica", "Librería"]
LUGARES = ["Andina", "del Pacífico", "Guayas", "Los Ríos", "Costa Azul", "El Oro", "Sierra Norte", "Manabí",
           "La Bahía", "Santa Elena", "Cerro Verde", "Río Daule"]
NOMBRES = ["María", "José", "Ana", "Luis", "Carmen", "Jorge", "Lucía", "Pedro", "Rosa", "Diego", "Elena", "Andrés"]
APELLIDOS = ["Mora", "Vera", "Castro", "Zambrano", "Paredes", "León", "Cedeño", "Bravo", "Ortiz", "Salazar"]


def slug(t):
    t = t.lower()
    for a, b in zip("áéíóúñ ", "aeioun-"):
        t = t.replace(a, b)
    return t.lower()


filas = []
for i in range(1, 61):
    giro, lugar = random.choice(GIROS), random.choice(LUGARES)
    razon = f"{giro} {lugar} S.A." if i % 9 else f"{random.choice(NOMBRES)} {random.choice(APELLIDOS)}"
    tipo = "empresa" if i % 9 else "persona_natural"
    dominio = f"{slug(giro)}-{slug(lugar)}.example"
    nombre = f"{random.choice(NOMBRES)} {random.choice(APELLIDOS)}"
    correo = f"compras@{dominio}" if tipo == "empresa" else f"{slug(nombre).replace('-', '.')}@gmail.com"
    if i % 13 == 0:
        correo = f"{slug(nombre).replace('-', '.')}@hotmail.com"  # correo personal en una empresa
    dias = random.choice([20, 45, 70, 95, 120, 150, 200, 260, 330, 400])
    asesor = random.choice(ASESORES) if i % 5 else ("", "")
    filas.append({
        "cliente_id": f"CLI-{i:03d}",
        "razon_social": razon,
        "ruc": f"09{random.randint(10**10, 10**11 - 1)}"[:13],
        "tipo": tipo,
        "contacto_nombre": nombre,
        "cargo": random.choice(["Jefe de compras", "Gerente", "Marketing", "Administración"]),
        "correo": correo,
        "celular": f"5939900{i:05d}",
        "celular_es_personal": "SI" if tipo == "persona_natural" else random.choice(["NO", "NO", "SI"]),
        "optin_whatsapp": (HOY - timedelta(days=random.randint(5, 60))).isoformat() if i % 4 == 0 else "",
        "asesor": asesor[0],
        "asesor_correo": asesor[1],
        "segmento_valor": random.choices(["A", "B", "C"], weights=[2, 3, 5])[0],
        "linea": random.choice(["publicidad", "prensa_plana"]),
        "ultima_compra": (HOY - timedelta(days=dias)).isoformat() if i != 33 else "",
        "dias_mora": random.choice([0, 0, 0, 0, 15, 45, 75, 120]),
        "no_contactar": "SI" if i in (7, 41) else "NO",
        "exclusion": {11: "judicial", 22: "agencia", 29: "sector_publico", 38: "calidad", 50: "causa_externa"}.get(i, ""),
    })

# Un cliente con dos contactos, para probar que recibe un solo mensaje por ciclo.
extra = dict(filas[1], contacto_nombre="Segundo Contacto", correo="gerencia@" + filas[1]["correo"].split("@")[1],
             celular="593990099999")
filas.append(extra)

ruta = Path(__file__).parent / "clientes_ficticios.csv"
with ruta.open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(filas[0]))
    w.writeheader()
    w.writerows(filas)
print(f"{len(filas)} contactos ficticios en {ruta}")
