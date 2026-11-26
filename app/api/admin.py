from fastapi import APIRouter, Depends, HTTPException
from app.core.security import require_roles
from app.db.database import (
    alerts_table,
    dispatches_table,
    tickets_table,
    users_table,
    vehicles_table,
)
from app.models.colecciones import normalize_row
from app.schemas.geolocalizacion_schema import VehicleUpdate
from app.schemas.usuario_schema import RoleEnum, UserRoleUpdate

router = APIRouter(
    prefix="/admin",
    tags=["4. Panel Empresa / Administrador (CRUD Flota, Usuarios y Métricas KPI)"],
)


@router.get(
    "/vehiculos",
    dependencies=[Depends(require_roles([RoleEnum.DESPACHADOR, RoleEnum.ADMIN]))],
)
async def list_vehicles(only_active: bool = False):
    """Lista todos los buses registrados en la empresa transportadora."""
    filters = {"active": True} if only_active else None
    vehicles = await vehicles_table.find_many(filters=filters, order_by="created_at", desc=True, limit=200)
    return {"total": len(vehicles), "vehicles": [normalize_row(v) for v in vehicles]}


@router.put(
    "/vehiculos/{plate}",
    dependencies=[Depends(require_roles([RoleEnum.ADMIN]))],
)
async def update_vehicle(plate: str, data: VehicleUpdate):
    """Actualiza tarifa, capacidad, empresa o estado operativo de un bus."""
    vehicle = await vehicles_table.find_one({"plate": plate})
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehículo no encontrado")

    updates = {k: v for k, v in data.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No se enviaron campos para actualizar")

    updated = await vehicles_table.update({"plate": plate}, updates)
    return {"message": f"Vehículo {plate} actualizado", "vehicle": normalize_row(updated or {**vehicle, **updates})}


@router.delete(
    "/vehiculos/{plate}",
    dependencies=[Depends(require_roles([RoleEnum.ADMIN]))],
)
async def deactivate_vehicle(plate: str):
    """Borrado lógico: envía el vehículo a mantenimiento/inactivo sin perder historial de tiquetes."""
    vehicle = await vehicles_table.find_one({"plate": plate})
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehículo no encontrado")

    await vehicles_table.update({"plate": plate}, {"active": False})
    return {"message": f"Vehículo {plate} marcado como inactivo / mantenimiento", "plate": plate, "active": False}


@router.get(
    "/usuarios",
    dependencies=[Depends(require_roles([RoleEnum.ADMIN]))],
)
async def list_users():
    """Lista la nómina de usuarios y roles registrados (ocultando contraseñas)."""
    users = await users_table.find_many(order_by="created_at", desc=True, limit=500)
    safe_users = []
    for u in users:
        row = normalize_row(u)
        row.pop("hashed_password", None)
        safe_users.append(row)
    return {"total": len(safe_users), "users": safe_users}


@router.patch(
    "/usuarios/{username}/rol",
    dependencies=[Depends(require_roles([RoleEnum.ADMIN]))],
)
async def update_user_role(username: str, body: UserRoleUpdate):
    """Permite al administrador promover o cambiar el rol RBAC de un usuario."""
    user = await users_table.find_one({"username": username})
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    await users_table.update({"username": username}, {"role": body.role.value})
    return {
        "message": f"Rol de {username} actualizado a {body.role.value}",
        "username": username,
        "new_role": body.role.value,
    }


@router.get(
    "/metricas",
    dependencies=[Depends(require_roles([RoleEnum.DESPACHADOR, RoleEnum.ADMIN]))],
)
async def get_company_kpis():
    """Calcula KPIs gerenciales en tiempo real directamente desde Supabase."""
    tickets = await tickets_table.find_many(limit=5000)
    dispatches = await dispatches_table.find_many(limit=2000)
    alerts = await alerts_table.find_many(limit=2000)
    vehicles = await vehicles_table.find_many(limit=500)

    valid_tickets = [t for t in tickets if t.get("status") != "Cancelado" and t.get("payment_status") != "reembolsado"]
    boarded_tickets = [t for t in valid_tickets if t.get("status") == "Abordado"]
    cancelled_tickets = [t for t in tickets if t.get("status") == "Cancelado"]

    total_revenue_cop = sum(int(t.get("price_cop") or 0) for t in valid_tickets)

    revenue_by_method = {}
    for t in valid_tickets:
        method = t.get("payment_method", "otro")
        revenue_by_method[method] = revenue_by_method.get(method, 0) + int(t.get("price_cop") or 0)

    active_dispatches = [d for d in dispatches if d.get("status") == "en_ruta"]
    finished_dispatches = [d for d in dispatches if d.get("status") == "finalizado"]

    capacity_map = {v.get("plate"): int(v.get("capacity") or 38) for v in vehicles}
    occupancy_rates = []
    for d in active_dispatches:
        cap = capacity_map.get(d.get("vehicle_plate"), 38)
        occ = cap if d.get("is_full") else len(d.get("occupied_seats") or [])
        occupancy_rates.append((occ / cap) * 100.0)

    avg_occupancy_pct = round(sum(occupancy_rates) / len(occupancy_rates), 1) if occupancy_rates else 0.0

    ratings = [int(a["rating_stars"]) for a in alerts if a.get("rating_stars") is not None]
    avg_rating = round(sum(ratings) / len(ratings), 2) if ratings else None
    active_alerts_count = sum(1 for a in alerts if a.get("active", True))

    return {
        "finanzas": {
            "ingresos_totales_cop": total_revenue_cop,
            "ingresos_por_metodo_pago": revenue_by_method,
            "tiquetes_vendidos": len(valid_tickets),
            "tiquetes_abordados": len(boarded_tickets),
            "tiquetes_cancelados": len(cancelled_tickets),
        },
        "operacion": {
            "flota_total": len(vehicles),
            "flota_activa": sum(1 for v in vehicles if v.get("active", True)),
            "despachos_en_ruta": len(active_dispatches),
            "despachos_finalizados": len(finished_dispatches),
            "ocupacion_promedio_pct": avg_occupancy_pct,
        },
        "calidad_y_vias": {
            "alertas_viales_activas": active_alerts_count,
            "calificacion_promedio_estrellas": avg_rating,
            "total_calificaciones": len(ratings),
        },
    }