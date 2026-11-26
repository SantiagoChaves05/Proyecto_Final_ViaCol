from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from app.core.security import get_current_user, require_roles
from app.db.database import (
    alerts_table,
    dispatches_table,
    routes_table,
    telemetry_table,
    vehicles_table,
)
from app.models.colecciones import normalize_row
from app.schemas.geolocalizacion_schema import (
    AlertCreate,
    AlertTypeEnum,
    DispatchCreate,
    DriverStartTripRequest,
    FullCapacityToggle,
    RouteCreate,
    TelemetryBatch,
    TelemetryPing,
    VehicleCreate,
)
from app.schemas.usuario_schema import RoleEnum
from app.services.geolocalizacion_service import (
    calculate_dynamic_eta,
    check_route_deviation,
    haversine_meters,
    parse_iso_datetime,
    ws_manager,
)

router = APIRouter(tags=["2. Geolocalización Moovit & Waze (ETA, GPS, Despachos y Tráfico)"])


@router.get("/corredores")
async def get_corridors():
    routes = await routes_table.find_many(limit=50)
    return {
        "default_center": {"lat": 4.7650, "lng": -74.2350, "corridor": "Facatativá - Bogotá"},
        "routes": [normalize_row(r) for r in routes],
    }


@router.get("/corredores/{route_id}/buses-en-vivo")
async def get_live_buses(route_id: str):
    active_dispatches = await dispatches_table.find_many(
        {"route_id": route_id, "status": "en_ruta"}, limit=100
    )

    now = datetime.now(timezone.utc)
    buses = []

    for d in active_dispatches:
        last_ping = parse_iso_datetime(d.get("last_ping_at"))
        is_attenuated = False
        minutes_since_report = 0

        if last_ping:
            seconds_elapsed = (now - last_ping).total_seconds()
            if seconds_elapsed > 45:
                is_attenuated = True
                minutes_since_report = max(1, round(seconds_elapsed / 60))

        occupied_seats = d.get("occupied_seats") or []
        vehicle = await vehicles_table.find_one({"plate": d["vehicle_plate"]})
        capacity = vehicle.get("capacity", 38) if vehicle else 38
        free_seats = 0 if d.get("is_full") else max(0, capacity - len(occupied_seats))

        buses.append(
            {
                "dispatch_id": str(d["id"]),
                "vehicle_plate": d["vehicle_plate"],
                "internal_number": vehicle.get("internal_number", "104") if vehicle else "104",
                "company": vehicle.get("company", "Flota Sabana S.A.") if vehicle else "Flota Sabana S.A.",
                "location": d.get("current_location"),
                "heading": d.get("heading", 0.0),
                "speed_kmh": d.get("speed_kmh", 0.0),
                "is_full": d.get("is_full", False),
                "free_seats": free_seats,
                "occupied_seats": occupied_seats,
                "is_deviated": d.get("is_deviated", False),
                "signal_attenuated": is_attenuated,
                "status_label": (
                    f"Último reporte hace {minutes_since_report} min"
                    if is_attenuated
                    else ("Cupo Lleno" if d.get("is_full") else f"{free_seats} sillas disponibles")
                ),
            }
        )
    return {"route_id": route_id, "active_buses": buses}


@router.get("/paraderos/{route_id}/{stop_id}/eta")
async def get_stop_eta(route_id: str, stop_id: str):
    route = await routes_table.find_one({"id": route_id})
    if not route:
        raise HTTPException(status_code=404, detail="Ruta no encontrada en Supabase")

    target_stop = next((s for s in route.get("stops", []) if s["stop_id"] == stop_id), None)
    if not target_stop:
        raise HTTPException(status_code=404, detail="Paradero no encontrado en la ruta")

    active_dispatches = await dispatches_table.find_many(
        {"route_id": route_id, "status": "en_ruta"}, limit=100
    )

    eta_list = []
    stop_lat = target_stop["location"]["lat"]
    stop_lng = target_stop["location"]["lng"]

    for d in active_dispatches:
        loc = d.get("current_location")
        if not loc or d.get("is_deviated", False):
            continue
        if d.get("last_stop_order", 0) > target_stop["order"]:
            continue

        eta_info = calculate_dynamic_eta(
            bus_lat=loc["lat"],
            bus_lng=loc["lng"],
            speed_kmh=d.get("speed_kmh", 25.0),
            stop_lat=stop_lat,
            stop_lng=stop_lng,
            stopped_since_raw=d.get("stopped_since"),
        )
        occupied_seats = d.get("occupied_seats") or []
        eta_list.append(
            {
                "dispatch_id": str(d["id"]),
                "vehicle_plate": d["vehicle_plate"],
                "is_full": d.get("is_full", False),
                "occupied_seats_count": len(occupied_seats),
                **eta_info,
            }
        )

    eta_list.sort(key=lambda x: x["eta_minutes"])
    active_alerts = await alerts_table.find_many(
        {"route_id": route_id, "active": True}, limit=20
    )

    return {
        "stop": target_stop,
        "upcoming_buses": eta_list[:3],
        "route_alerts": [normalize_row(a) for a in active_alerts],
    }


@router.websocket("/ws/corredor/{route_id}")
async def corridor_websocket(websocket: WebSocket, route_id: str):
    await ws_manager.connect(websocket, route_id)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket, route_id)


@router.post(
    "/conductor/recorrido/iniciar",
    dependencies=[Depends(require_roles([RoleEnum.CONDUCTOR]))],
)
async def start_driver_trip(
    req: DriverStartTripRequest, current_user: dict = Depends(get_current_user)
):
    existing = await dispatches_table.find_one(
        {"vehicle_plate": req.vehicle_plate, "status": {"$in": ["programado", "en_ruta"]}}
    )
    now_iso = datetime.now(timezone.utc).isoformat()
    if existing:
        if existing["status"] == "en_ruta":
            return {"message": "Recorrido ya activo", "dispatch_id": str(existing["id"])}
        await dispatches_table.update(
            {"id": existing["id"]},
            {"status": "en_ruta", "actual_start_time": now_iso, "last_ping_at": now_iso},
        )
        return {"message": "Recorrido iniciado", "dispatch_id": str(existing["id"])}

    new_dispatch = {
        "route_id": req.route_id,
        "vehicle_plate": req.vehicle_plate,
        "driver_username": current_user["username"],
        "dispatcher_username": "despachador_faca",
        "scheduled_departure": now_iso,
        "actual_start_time": now_iso,
        "status": "en_ruta",
        "is_full": False,
        "is_deviated": False,
        "current_location": {"lat": 4.8090, "lng": -74.3540},
        "speed_kmh": 35.0,
        "heading": 115.0,
        "stopped_since": None,
        "last_stop_order": 1,
        "occupied_seats": [1, 2, 5, 8],
        "last_ping_at": now_iso,
    }
    created = await dispatches_table.insert(new_dispatch)
    return {"message": "Recorrido iniciado exitosamente en Supabase", "dispatch_id": str(created["id"])}


async def _process_telemetry_point(ping: TelemetryPing) -> dict:
    dispatch = await dispatches_table.find_one({"id": ping.dispatch_id})
    if not dispatch or dispatch["status"] != "en_ruta":
        raise HTTPException(status_code=404, detail="Recorrido activo no encontrado")

    now = ping.timestamp or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_iso = now.isoformat()

    stopped_since = dispatch.get("stopped_since")
    if ping.speed_kmh < 3.0:
        if not stopped_since:
            stopped_since = now_iso
    else:
        stopped_since = None

    route = await routes_table.find_one({"id": dispatch["route_id"]})
    is_deviated = False
    deviation_dist = 0.0
    last_stop_order = dispatch.get("last_stop_order", 0)

    if route:
        is_deviated, deviation_dist = check_route_deviation(
            ping.lat, ping.lng, route.get("polyline", [])
        )
        for stop in route.get("stops", []):
            d_stop = haversine_meters(
                ping.lat, ping.lng, stop["location"]["lat"], stop["location"]["lng"]
            )
            if d_stop <= 120.0 and stop["order"] > last_stop_order:
                last_stop_order = stop["order"]

        if is_deviated and not dispatch.get("is_deviated", False):
            await alerts_table.insert(
                {
                    "route_id": dispatch["route_id"],
                    "stop_id": None,
                    "alert_type": AlertTypeEnum.DESVIO.value,
                    "description": (
                        f"Alerta Waze/Geocerca: El bus {dispatch['vehicle_plate']} se desvió "
                        f"{deviation_dist}m de la polilínea oficial."
                    ),
                    "location": {"lat": ping.lat, "lng": ping.lng},
                    "reported_by": dispatch["driver_username"],
                    "reporter_role": "conductor",
                    "active": True,
                    "created_at": now_iso,
                }
            )

    await dispatches_table.update(
        {"id": dispatch["id"]},
        {
            "current_location": {"lat": ping.lat, "lng": ping.lng},
            "speed_kmh": ping.speed_kmh,
            "heading": ping.heading,
            "stopped_since": stopped_since,
            "is_deviated": is_deviated,
            "last_stop_order": last_stop_order,
            "last_ping_at": now_iso,
        },
    )

    await telemetry_table.insert(
        {
            "dispatch_id": ping.dispatch_id,
            "lat": ping.lat,
            "lng": ping.lng,
            "speed_kmh": ping.speed_kmh,
            "heading": ping.heading,
            "is_deviated": is_deviated,
            "timestamp": now_iso,
        }
    )

    await ws_manager.broadcast_to_corridor(
        dispatch["route_id"],
        {
            "e": "gps_update",
            "d_id": ping.dispatch_id,
            "pl": dispatch["vehicle_plate"],
            "lat": round(ping.lat, 6),
            "lng": round(ping.lng, 6),
            "spd": round(ping.speed_kmh, 1),
            "hdg": round(ping.heading, 1),
            "full": dispatch.get("is_full", False),
            "dev": is_deviated,
        },
    )
    return {"is_deviated": is_deviated, "deviation_meters": deviation_dist}


@router.post(
    "/conductor/telemetria",
    dependencies=[Depends(require_roles([RoleEnum.CONDUCTOR]))],
)
async def send_telemetry_ping(ping: TelemetryPing):
    result = await _process_telemetry_point(ping)
    return {"status": "ok", **result}


@router.post(
    "/conductor/telemetria/batch",
    dependencies=[Depends(require_roles([RoleEnum.CONDUCTOR]))],
)
async def sync_offline_telemetry_batch(batch: TelemetryBatch):
    sorted_points = sorted(
        batch.points, key=lambda p: p.timestamp or datetime.now(timezone.utc)
    )
    last_result = {}
    for point in sorted_points:
        point.dispatch_id = batch.dispatch_id
        last_result = await _process_telemetry_point(point)
    return {
        "status": "batch_synced",
        "processed_points": len(sorted_points),
        "latest_state": last_result,
    }


@router.patch(
    "/conductor/recorrido/{dispatch_id}/cupo",
    dependencies=[Depends(require_roles([RoleEnum.CONDUCTOR]))],
)
async def toggle_full_capacity(dispatch_id: str, body: FullCapacityToggle):
    dispatch = await dispatches_table.find_one({"id": dispatch_id})
    if not dispatch:
        raise HTTPException(status_code=404, detail="Recorrido no encontrado")

    await dispatches_table.update({"id": dispatch_id}, {"is_full": body.is_full})
    await ws_manager.broadcast_to_corridor(
        dispatch["route_id"],
        {"e": "capacity_update", "d_id": dispatch_id, "pl": dispatch["vehicle_plate"], "full": body.is_full},
    )
    return {"dispatch_id": dispatch_id, "is_full": body.is_full}


@router.post(
    "/conductor/recorrido/{dispatch_id}/finalizar",
    dependencies=[Depends(require_roles([RoleEnum.CONDUCTOR]))],
)
async def finish_driver_trip(dispatch_id: str):
    dispatch = await dispatches_table.find_one({"id": dispatch_id})
    if not dispatch:
        raise HTTPException(status_code=404, detail="Recorrido no encontrado")

    now = datetime.now(timezone.utc)
    start_time = parse_iso_datetime(dispatch.get("actual_start_time")) or now
    duration_minutes = round((now - start_time).total_seconds() / 60.0, 1)
    total_pings = await telemetry_table.count({"dispatch_id": dispatch_id})

    await dispatches_table.update(
        {"id": dispatch_id}, {"status": "finalizado", "ended_at": now.isoformat()}
    )
    await ws_manager.broadcast_to_corridor(
        dispatch["route_id"],
        {"e": "trip_ended", "d_id": dispatch_id, "pl": dispatch["vehicle_plate"]},
    )
    return {
        "message": "Recorrido finalizado exitosamente",
        "trip_balance": {
            "dispatch_id": dispatch_id,
            "vehicle_plate": dispatch["vehicle_plate"],
            "duration_minutes": duration_minutes,
            "telemetry_points_recorded": total_pings,
            "started_at": start_time.isoformat(),
            "ended_at": now.isoformat(),
        },
    }


@router.post(
    "/despachos",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles([RoleEnum.DESPACHADOR, RoleEnum.ADMIN]))],
)
async def create_dispatch(
    dispatch_in: DispatchCreate, current_user: dict = Depends(get_current_user)
):
    active_bus = await dispatches_table.find_one(
        {"vehicle_plate": dispatch_in.vehicle_plate, "status": {"$in": ["programado", "en_ruta"]}}
    )
    if active_bus:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Advertencia CA-4.2: El vehículo {dispatch_in.vehicle_plate} aún figura "
                f"con un recorrido activo ({active_bus['status']}) en el sistema."
            ),
        )

    last_dispatch = await dispatches_table.find_one(
        {"route_id": dispatch_in.route_id}, order_by="scheduled_departure", desc=True
    )

    now = datetime.now(timezone.utc)
    sched_dt = dispatch_in.scheduled_departure or now
    if sched_dt.tzinfo is None:
        sched_dt = sched_dt.replace(tzinfo=timezone.utc)

    interval_minutes: Optional[float] = None
    headway_warning = None

    if last_dispatch and last_dispatch.get("scheduled_departure"):
        prev_time = parse_iso_datetime(last_dispatch["scheduled_departure"])
        if prev_time:
            interval_minutes = round(abs((sched_dt - prev_time).total_seconds()) / 60.0, 1)
            if interval_minutes < 5.0:
                headway_warning = (
                    f"Alerta de frecuencia: Solo han transcurrido {interval_minutes} min "
                    "desde el último despacho. Riesgo de persecución entre buses."
                )

    doc = {
        "route_id": dispatch_in.route_id,
        "vehicle_plate": dispatch_in.vehicle_plate,
        "driver_username": dispatch_in.driver_username,
        "dispatcher_username": current_user["username"],
        "scheduled_departure": sched_dt.isoformat(),
        "actual_start_time": now.isoformat(),
        "status": "en_ruta",
        "is_full": False,
        "is_deviated": False,
        "current_location": {"lat": 4.8145, "lng": -74.3540},
        "speed_kmh": 0.0,
        "heading": 115.0,
        "stopped_since": None,
        "last_stop_order": 1,
        "occupied_seats": [],
        "last_ping_at": now.isoformat(),
    }
    created = await dispatches_table.insert(doc)
    return {
        "dispatch_id": str(created["id"]),
        "vehicle_plate": dispatch_in.vehicle_plate,
        "driver_username": dispatch_in.driver_username,
        "interval_since_last_dispatch_min": interval_minutes,
        "headway_warning": headway_warning,
    }


@router.get(
    "/despachos/frecuencias/{route_id}",
    dependencies=[Depends(require_roles([RoleEnum.DESPACHADOR, RoleEnum.ADMIN]))],
)
async def get_route_dispatch_frequencies(route_id: str):
    dispatches = await dispatches_table.find_many(
        {"route_id": route_id}, order_by="scheduled_departure", desc=True, limit=20
    )
    minutes_since_last = None
    if dispatches:
        last_time = parse_iso_datetime(dispatches[0].get("scheduled_departure"))
        if last_time:
            minutes_since_last = round(
                (datetime.now(timezone.utc) - last_time).total_seconds() / 60.0, 1
            )
    return {
        "route_id": route_id,
        "minutes_since_last_dispatch": minutes_since_last,
        "recent_dispatches": [normalize_row(d) for d in dispatches],
    }


@router.post(
    "/alertas",
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(
            require_roles(
                [
                    RoleEnum.PASAJERO_REGISTRADO,
                    RoleEnum.CONDUCTOR,
                    RoleEnum.DESPACHADOR,
                    RoleEnum.ADMIN,
                ]
            )
        )
    ],
)
async def create_alert(
    alert_in: AlertCreate, current_user: dict = Depends(get_current_user)
):
    doc = {
        "route_id": alert_in.route_id,
        "stop_id": alert_in.stop_id,
        "alert_type": alert_in.alert_type.value,
        "description": alert_in.description,
        "location": alert_in.location.model_dump() if alert_in.location else None,
        "reported_by": current_user["username"],
        "reporter_role": current_user["role"],
        "rating_stars": alert_in.rating_stars,
        "active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    created = await alerts_table.insert(doc)
    await ws_manager.broadcast_to_corridor(
        alert_in.route_id,
        {
            "e": "road_alert",
            "alert_id": str(created["id"]),
            "type": alert_in.alert_type.value,
            "stop_id": alert_in.stop_id,
            "desc": alert_in.description,
        },
    )
    return {"alert_id": str(created["id"]), "message": "Alerta vial estilo Waze difundida en el corredor"}


@router.get("/alertas/ruta/{route_id}")
async def list_active_alerts(route_id: str):
    alerts = await alerts_table.find_many({"route_id": route_id, "active": True}, limit=50)
    return [normalize_row(a) for a in alerts]


@router.post(
    "/admin/vehiculos",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles([RoleEnum.ADMIN]))],
)
async def create_vehicle(vehicle: VehicleCreate):
    existing = await vehicles_table.find_one({"plate": vehicle.plate})
    if existing:
        raise HTTPException(status_code=400, detail="La placa ya se encuentra registrada")
    doc = vehicle.model_dump()
    doc["created_at"] = datetime.now(timezone.utc).isoformat()
    created = await vehicles_table.insert(doc)
    return normalize_row(created)


@router.post(
    "/admin/rutas",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles([RoleEnum.ADMIN]))],
)
async def create_master_route(route: RouteCreate):
    doc = route.model_dump()
    doc["created_at"] = datetime.now(timezone.utc).isoformat()
    created = await routes_table.insert(doc)
    return {"id": str(created["id"]), "code": route.code, "name": route.name}


@router.get(
    "/despachos/activos",
    dependencies=[Depends(require_roles([RoleEnum.DESPACHADOR, RoleEnum.ADMIN]))],
)
async def list_all_active_dispatches():
    """Lista globalmente todos los buses actualmente en ruta o programados en toda la empresa."""
    active = await dispatches_table.find_many(
        {"status": {"$in": ["programado", "en_ruta"]}},
        order_by="scheduled_departure",
        desc=True,
        limit=100,
    )
    routes = await routes_table.find_many(limit=100)
    routes_map = {str(r["id"]): r for r in routes}

    enriched = []
    for d in active:
        row = normalize_row(d)
        r = routes_map.get(str(d.get("route_id")))
        row["route_code"] = r.get("code") if r else None
        row["route_name"] = r.get("name") if r else None
        row["occupied_seats_count"] = len(d.get("occupied_seats") or [])
        enriched.append(row)

    return {"total_active": len(enriched), "dispatches": enriched}


@router.patch(
    "/alertas/{alert_id}/confirmar",
    dependencies=[
        Depends(
            require_roles(
                [
                    RoleEnum.PASAJERO_REGISTRADO,
                    RoleEnum.CONDUCTOR,
                    RoleEnum.DESPACHADOR,
                    RoleEnum.ADMIN,
                ]
            )
        )
    ],
)
async def confirm_road_alert(alert_id: str):
    """Suma una confirmación comunitaria (+1) estilo Waze a una alerta vial activa."""
    alert = await alerts_table.find_one({"id": alert_id})
    if not alert or not alert.get("active", True):
        raise HTTPException(status_code=404, detail="Alerta activa no encontrada")

    new_count = int(alert.get("confirmations") or 1) + 1
    await alerts_table.update({"id": alert_id}, {"confirmations": new_count})

    await ws_manager.broadcast_to_corridor(
        str(alert["route_id"]),
        {"e": "alert_confirmed", "alert_id": alert_id, "confirmations": new_count},
    )
    return {"alert_id": alert_id, "confirmations": new_count}


@router.patch(
    "/alertas/{alert_id}/resolver",
    dependencies=[
        Depends(require_roles([RoleEnum.CONDUCTOR, RoleEnum.DESPACHADOR, RoleEnum.ADMIN]))
    ],
)
async def resolve_road_alert(
    alert_id: str, current_user: dict = Depends(get_current_user)
):
    """Marca una alerta vial como resuelta (active=False) cuando se despeja la carretera."""
    alert = await alerts_table.find_one({"id": alert_id})
    if not alert:
        raise HTTPException(status_code=404, detail="Alerta no encontrada")

    await alerts_table.update({"id": alert_id}, {"active": False})
    await ws_manager.broadcast_to_corridor(
        str(alert["route_id"]),
        {"e": "alert_resolved", "alert_id": alert_id},
    )
    return {
        "alert_id": alert_id,
        "active": False,
        "resolved_by": current_user["username"],
        "message": "Alerta vial cerrada y removida del mapa en vivo",
    }