import asyncio
from datetime import datetime, timezone
from app.core.security import get_password_hash
from app.db.database import (
    dispatches_table,
    routes_table,
    users_table,
    vehicles_table,
)


async def seed_database():
    now_iso = datetime.now(timezone.utc).isoformat()

    # 1. Crear los 4 usuarios oficiales para Login (Pasajero, Conductor, Despachador, Administrador)
    demo_users = [
        {
            "username": "admin_empresa",
            "full_name": "Ing. Rodrigo Santamaría (Admin Flota)",
            "hashed_password": get_password_hash("Admin123*"),
            "role": "admin",
            "favorite_stop_ids": [],
            "push_alerts_enabled": True,
            "created_at": now_iso,
        },
        {
            "username": "despachador_faca",
            "full_name": "Camilo Ernesto Morales (Despachador)",
            "hashed_password": get_password_hash("Despacho123*"),
            "role": "despachador",
            "favorite_stop_ids": [],
            "push_alerts_enabled": False,
            "created_at": now_iso,
        },
        {
            "username": "conductor_01",
            "full_name": "Javier Gómez Peña (Conductor Móvil #104)",
            "hashed_password": get_password_hash("Conductor123*"),
            "role": "conductor",
            "favorite_stop_ids": [],
            "push_alerts_enabled": False,
            "created_at": now_iso,
        },
        {
            "username": "pasajero_david",
            "full_name": "David Stiven Rodriguez (Pasajero Verificado)",
            "hashed_password": get_password_hash("Pasajero123*"),
            "role": "pasajero_registrado",
            "favorite_stop_ids": ["STOP-FACA-01", "STOP-MADRID-01", "STOP-MOSQ-01"],
            "push_alerts_enabled": True,
            "created_at": now_iso,
        },
    ]

    for u in demo_users:
        existing_u = await users_table.find_one({"username": u["username"]})
        if not existing_u:
            await users_table.insert(u)

    # 2. Crear los vehículos que coinciden con el Frontend y con la base de datos
    vehicles = [
        {
            "plate": "WNF-482",
            "internal_number": "104",
            "capacity": 38,
            "company": "Flota Sabana S.A.",
            "ticket_price_cop": 8500,
            "created_at": now_iso,
        },
        {
            "plate": "SKL-904",
            "internal_number": "88",
            "capacity": 34,
            "company": "Expreso Cundinamarca",
            "ticket_price_cop": 8000,
            "created_at": now_iso,
        },
        {
            "plate": "UZX-319",
            "internal_number": "112",
            "capacity": 32,
            "company": "Flota Sabana S.A.",
            "ticket_price_cop": 9000,
            "created_at": now_iso,
        },
        {
            "plate": "CUN-101",
            "internal_number": "301",
            "capacity": 36,
            "company": "Flota Sabana Occidente",
            "ticket_price_cop": 8500,
            "created_at": now_iso,
        },
    ]
    for v in vehicles:
        existing_v = await vehicles_table.find_one({"plate": v["plate"]})
        if not existing_v:
            await vehicles_table.insert(v)

    # 3. Crear Corredor Piloto Facatativá – Madrid – Mosquera – Funza – Bogotá
    existing_route = await routes_table.find_one({"code": "FACA-BOG-C13"})
    if not existing_route:
        pilot_route = {
            "code": "FACA-BOG-C13",
            "name": "Corredor Piloto: Facatativá - Madrid - Mosquera - Funza - Bogotá (Calle 13)",
            "origin": "Facatativá",
            "destination": "Bogotá (Terminal Salitre / Calle 13)",
            "base_fare_cop": 8500,
            "polyline": [
                {"lat": 4.8145, "lng": -74.3540},
                {"lat": 4.7932, "lng": -74.3220},
                {"lat": 4.7325, "lng": -74.2642},
                {"lat": 4.7078, "lng": -74.2315},
                {"lat": 4.6890, "lng": -74.1960},
                {"lat": 4.6780, "lng": -74.1550},
                {"lat": 4.6535, "lng": -74.1180},
            ],
            "stops": [
                {
                    "stop_id": "STOP-FACA-01",
                    "name": "Paradero Cartagenita - Facatativá",
                    "municipality": "Facatativá",
                    "order": 1,
                    "location": {"lat": 4.7932, "lng": -74.3220},
                },
                {
                    "stop_id": "STOP-MADRID-01",
                    "name": "Paradero Principal Madrid (Glorieta)",
                    "municipality": "Madrid",
                    "order": 2,
                    "location": {"lat": 4.7325, "lng": -74.2642},
                },
                {
                    "stop_id": "STOP-MOSQ-01",
                    "name": "Paradero El Trébol - Mosquera",
                    "municipality": "Mosquera",
                    "order": 3,
                    "location": {"lat": 4.7078, "lng": -74.2315},
                },
                {
                    "stop_id": "STOP-FUNZA-01",
                    "name": "Paradero Funza Río San Carlos",
                    "municipality": "Funza",
                    "order": 4,
                    "location": {"lat": 4.6890, "lng": -74.1960},
                },
                {
                    "stop_id": "STOP-BOG-01",
                    "name": "Paradero Calle 13 - Zona Franca Bogotá",
                    "municipality": "Bogotá",
                    "order": 5,
                    "location": {"lat": 4.6780, "lng": -74.1550},
                },
            ],
            "created_at": now_iso,
        }
        existing_route = await routes_table.insert(pilot_route)

    # 4. Crear un despacho activo inicial para poder probar de inmediato la compra de sillas redBus y el mapa
    active_disp = await dispatches_table.find_one({"vehicle_plate": "WNF-482", "status": "en_ruta"})
    if not active_disp and existing_route:
        await dispatches_table.insert(
            {
                "route_id": str(existing_route["id"]),
                "vehicle_plate": "WNF-482",
                "driver_username": "conductor_01",
                "dispatcher_username": "despachador_faca",
                "scheduled_departure": now_iso,
                "actual_start_time": now_iso,
                "status": "en_ruta",
                "is_full": False,
                "is_deviated": False,
                "current_location": {"lat": 4.7140, "lng": -74.2410},
                "speed_kmh": 44.0,
                "heading": 115.0,
                "stopped_since": None,
                "last_stop_order": 2,
                "occupied_seats": [1, 2, 5, 6, 10, 12],
                "last_ping_at": now_iso,
            }
        )

    print("Base de datos ViaCol (Moovit + Waze + redBus) lista.")


if __name__ == "__main__":
    asyncio.run(seed_database())
