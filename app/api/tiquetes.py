import random
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from app.core.security import get_current_user, require_roles
from app.db.database import dispatches_table, tickets_table, vehicles_table
from app.models.colecciones import normalize_row
from app.schemas.tiquete_schema import (
    PaymentMethodEnum,
    SeatLockRequest,
    TicketCancelRequest,
    TicketPurchaseRequest,
)
from app.schemas.usuario_schema import RoleEnum
from app.services.geolocalizacion_service import parse_iso_datetime, ws_manager

router = APIRouter(
    prefix="/tiquetes",
    tags=["3. Módulo redBus (Selección de Silla, Compra de Tiquetes y Pagos)"],
)

SEAT_LOCK_MINUTES = 5


def _get_active_seat_locks(raw_locks: dict) -> dict:
    """Filtra los bloqueos temporales que siguen vigentes (menores a 5 minutos)."""
    if not isinstance(raw_locks, dict):
        return {}
    now = datetime.now(timezone.utc)
    active = {}
    for seat_str, info in raw_locks.items():
        if not isinstance(info, dict):
            continue
        exp = parse_iso_datetime(info.get("expires_at"))
        if exp and exp > now:
            active[str(seat_str)] = info
    return active


@router.get("/metodos-pago")
async def list_payment_methods():
    """Lista los métodos de pago habilitados en el sistema estilo redBus Colombia."""
    return {
        "payment_methods": [
            {"code": PaymentMethodEnum.NEQUI, "name": "Nequi (Pago inmediato con celular)", "instant": True},
            {"code": PaymentMethodEnum.DAVIPLATA, "name": "DaviPlata (Billetera digital)", "instant": True},
            {"code": PaymentMethodEnum.PSE, "name": "PSE (Débito bancario ACH)", "instant": True},
            {"code": PaymentMethodEnum.TARJETA_CREDITO, "name": "Tarjeta de Crédito / Débito (Visa, Mastercard)", "instant": True},
            {"code": PaymentMethodEnum.EFECTIVO_TAQUILLA, "name": "Efectivo en Taquilla / Abordaje", "instant": False},
        ]
    }


@router.get("/bus/{dispatch_id}/asientos")
async def get_bus_seat_map(dispatch_id: str):
    """
    Devuelve la matriz interactiva de sillas del bus (estilo redBus) indicando
    cuáles están libres, ocupadas o bloqueadas temporalmente.
    """
    dispatch = await dispatches_table.find_one({"id": dispatch_id})
    if not dispatch:
        raise HTTPException(status_code=404, detail="Despacho o bus no encontrado")

    vehicle = await vehicles_table.find_one({"plate": dispatch["vehicle_plate"]})
    capacity = vehicle.get("capacity", 38) if vehicle else 38
    price_cop = vehicle.get("ticket_price_cop", 8500) if vehicle else 8500
    occupied = set(dispatch.get("occupied_seats") or [])
    active_locks = _get_active_seat_locks(dispatch.get("seat_locks") or {})

    seats = []
    for num in range(1, capacity + 1):
        if num in occupied or dispatch.get("is_full"):
            seat_status = "ocupado"
        elif str(num) in active_locks:
            seat_status = "bloqueado"
        else:
            seat_status = "disponible"

        seats.append(
            {
                "seat_number": num,
                "position": "ventana" if num % 2 != 0 else "pasillo",
                "row": (num - 1) // 4 + 1,
                "status": seat_status,
                "locked_until": active_locks.get(str(num), {}).get("expires_at"),
                "price_cop": price_cop,
            }
        )

    return {
        "dispatch_id": dispatch_id,
        "vehicle_plate": dispatch["vehicle_plate"],
        "internal_number": vehicle.get("internal_number", "104") if vehicle else "104",
        "company": vehicle.get("company", "Flota Sabana S.A.") if vehicle else "Flota Sabana S.A.",
        "capacity": capacity,
        "free_seats_count": sum(1 for s in seats if s["status"] == "disponible"),
        "occupied_seats_count": len(occupied),
        "locked_seats_count": len(active_locks),
        "ticket_price_cop": price_cop,
        "seats": seats,
    }


@router.post(
    "/bus/{dispatch_id}/bloquear-silla",
    dependencies=[
        Depends(
            require_roles(
                [RoleEnum.PASAJERO_REGISTRADO, RoleEnum.DESPACHADOR, RoleEnum.ADMIN]
            )
        )
    ],
)
async def lock_bus_seat(
    dispatch_id: str,
    req: SeatLockRequest,
    current_user: dict = Depends(get_current_user),
):
    """Bloquea temporalmente una silla por 5 minutos mientras el pasajero completa el pago."""
    dispatch = await dispatches_table.find_one({"id": dispatch_id})
    if not dispatch or dispatch.get("status") == "finalizado":
        raise HTTPException(status_code=404, detail="El despacho seleccionado no está disponible")

    if dispatch.get("is_full"):
        raise HTTPException(status_code=409, detail="El bus ya se encuentra con Cupo Lleno")

    vehicle = await vehicles_table.find_one({"plate": dispatch["vehicle_plate"]})
    capacity = vehicle.get("capacity", 38) if vehicle else 38
    if req.seat_number > capacity:
        raise HTTPException(status_code=400, detail=f"El vehículo solo tiene {capacity} sillas")

    occupied = set(dispatch.get("occupied_seats") or [])
    if req.seat_number in occupied:
        raise HTTPException(status_code=409, detail=f"La silla #{req.seat_number} ya está vendida")

    active_locks = _get_active_seat_locks(dispatch.get("seat_locks") or {})
    existing_lock = active_locks.get(str(req.seat_number))
    if existing_lock and existing_lock.get("username") != current_user["username"]:
        raise HTTPException(
            status_code=409,
            detail=f"La silla #{req.seat_number} está siendo comprada por otro pasajero en este momento.",
        )

    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=SEAT_LOCK_MINUTES)).isoformat()
    active_locks[str(req.seat_number)] = {
        "username": current_user["username"],
        "expires_at": expires_at,
    }

    await dispatches_table.update({"id": dispatch_id}, {"seat_locks": active_locks})
    await ws_manager.broadcast_to_corridor(
        dispatch["route_id"],
        {
            "e": "seat_locked",
            "d_id": dispatch_id,
            "seat": req.seat_number,
            "expires_at": expires_at,
        },
    )

    return {
        "message": f"Silla #{req.seat_number} reservada temporalmente por {SEAT_LOCK_MINUTES} minutos",
        "dispatch_id": dispatch_id,
        "seat_number": req.seat_number,
        "expires_at": expires_at,
    }


@router.post(
    "/comprar",
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(
            require_roles(
                [RoleEnum.PASAJERO_REGISTRADO, RoleEnum.DESPACHADOR, RoleEnum.ADMIN]
            )
        )
    ],
)
async def purchase_bus_ticket(
    req: TicketPurchaseRequest, current_user: dict = Depends(get_current_user)
):
    """
    Reserva el asiento seleccionado, verifica bloqueos temporales, procesa el pago
    y genera el tiquete con código QR.
    """
    dispatch = await dispatches_table.find_one({"id": req.dispatch_id})
    if not dispatch or dispatch.get("status") == "finalizado":
        raise HTTPException(status_code=404, detail="El despacho seleccionado no está disponible")

    if dispatch.get("is_full"):
        raise HTTPException(status_code=409, detail="El bus ya se encuentra con Cupo Lleno")

    vehicle = await vehicles_table.find_one({"plate": dispatch["vehicle_plate"]})
    capacity = vehicle.get("capacity", 38) if vehicle else 38
    price_cop = vehicle.get("ticket_price_cop", 8500) if vehicle else 8500

    if req.seat_number > capacity:
        raise HTTPException(
            status_code=400,
            detail=f"El vehículo {dispatch['vehicle_plate']} solo tiene {capacity} asientos.",
        )

    occupied = list(dispatch.get("occupied_seats") or [])
    if req.seat_number in occupied:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"La silla #{req.seat_number} ya está ocupada. Selecciona otro asiento.",
        )

    active_locks = _get_active_seat_locks(dispatch.get("seat_locks") or {})
    existing_lock = active_locks.get(str(req.seat_number))
    if existing_lock and existing_lock.get("username") != current_user["username"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"La silla #{req.seat_number} está bloqueada temporalmente por otro usuario.",
        )

    active_locks.pop(str(req.seat_number), None)
    occupied.append(req.seat_number)
    occupied.sort()
    is_now_full = len(occupied) >= capacity

    await dispatches_table.update(
        {"id": req.dispatch_id},
        {"occupied_seats": occupied, "is_full": is_now_full, "seat_locks": active_locks},
    )

    ticket_code = f"VC-{random.randint(100000, 999999)}"
    payment_ref = f"PAY-{req.payment_method.value.upper()}-{random.randint(10000, 99999)}"
    now_iso = datetime.now(timezone.utc).isoformat()

    ticket_doc = {
        "ticket_code": ticket_code,
        "dispatch_id": req.dispatch_id,
        "route_id": dispatch["route_id"],
        "vehicle_plate": dispatch["vehicle_plate"],
        "passenger_username": current_user["username"],
        "passenger_name": req.passenger_name,
        "passenger_document": req.passenger_document,
        "seat_number": req.seat_number,
        "origin_stop_id": req.origin_stop_id,
        "destination_stop_id": req.destination_stop_id,
        "price_cop": price_cop,
        "payment_method": req.payment_method.value,
        "payment_status": "aprobado",
        "status": "Pago Aprobado",
        "payment_reference": payment_ref,
        "qr_payload": f"VIACOL|{ticket_code}|{dispatch['vehicle_plate']}|SILLA-{req.seat_number}|{req.passenger_document}",
        "created_at": now_iso,
    }
    created = await tickets_table.insert(ticket_doc)

    await ws_manager.broadcast_to_corridor(
        dispatch["route_id"],
        {
            "e": "seat_booked",
            "d_id": req.dispatch_id,
            "pl": dispatch["vehicle_plate"],
            "seat": req.seat_number,
            "free_seats": max(0, capacity - len(occupied)),
            "full": is_now_full,
        },
    )

    return {
        "message": f"Tiquete {ticket_code} emitido exitosamente. Silla #{req.seat_number} reservada.",
        "ticket": normalize_row(created),
        "remaining_free_seats": max(0, capacity - len(occupied)),
    }


@router.patch(
    "/{ticket_code}/abordar",
    dependencies=[
        Depends(require_roles([RoleEnum.CONDUCTOR, RoleEnum.DESPACHADOR, RoleEnum.ADMIN]))
    ],
)
async def validate_qr_boarding(
    ticket_code: str, current_user: dict = Depends(get_current_user)
):
    """Valida el código QR al subir al bus y bloquea reutilización fraudulenta del tiquete."""
    ticket = await tickets_table.find_one({"ticket_code": ticket_code})
    if not ticket:
        raise HTTPException(status_code=404, detail="Tiquete no encontrado")

    if ticket.get("status") == "Cancelado" or ticket.get("payment_status") == "reembolsado":
        raise HTTPException(status_code=409, detail="Este tiquete fue cancelado y no es válido para abordar")

    if ticket.get("status") == "Abordado":
        raise HTTPException(
            status_code=409,
            detail=f"Alerta antifraude: El tiquete {ticket_code} ya fue escaneado y abordado previamente.",
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    updated = await tickets_table.update(
        {"ticket_code": ticket_code},
        {"status": "Abordado", "boarded_at": now_iso},
    )
    return {
        "message": f"Abordaje confirmado: {ticket['passenger_name']} — Silla #{ticket['seat_number']}",
        "validated_by": current_user["username"],
        "ticket": normalize_row(updated or {**ticket, "status": "Abordado", "boarded_at": now_iso}),
    }


@router.post(
    "/{ticket_code}/cancelar",
    dependencies=[
        Depends(
            require_roles(
                [RoleEnum.PASAJERO_REGISTRADO, RoleEnum.DESPACHADOR, RoleEnum.ADMIN]
            )
        )
    ],
)
async def cancel_bus_ticket(
    ticket_code: str,
    body: TicketCancelRequest = TicketCancelRequest(),
    current_user: dict = Depends(get_current_user),
):
    """Cancela un tiquete no abordado, libera la silla en el bus y notifica en vivo por WebSocket."""
    ticket = await tickets_table.find_one({"ticket_code": ticket_code})
    if not ticket:
        raise HTTPException(status_code=404, detail="Tiquete no encontrado")

    if (
        current_user["role"] == RoleEnum.PASAJERO_REGISTRADO.value
        and ticket.get("passenger_username") != current_user["username"]
    ):
        raise HTTPException(status_code=403, detail="Solo puedes cancelar tus propios tiquetes")

    if ticket.get("status") == "Abordado":
        raise HTTPException(status_code=409, detail="No se puede cancelar un tiquete ya abordado")

    if ticket.get("status") == "Cancelado":
        raise HTTPException(status_code=409, detail="Este tiquete ya se encontraba cancelado")

    now_iso = datetime.now(timezone.utc).isoformat()
    await tickets_table.update(
        {"ticket_code": ticket_code},
        {"status": "Cancelado", "payment_status": "reembolsado", "cancelled_at": now_iso},
    )

    dispatch = await dispatches_table.find_one({"id": ticket["dispatch_id"]})
    if dispatch:
        occupied = [s for s in (dispatch.get("occupied_seats") or []) if s != ticket["seat_number"]]
        vehicle = await vehicles_table.find_one({"plate": dispatch["vehicle_plate"]})
        capacity = vehicle.get("capacity", 38) if vehicle else 38
        await dispatches_table.update(
            {"id": dispatch["id"]},
            {"occupied_seats": occupied, "is_full": False},
        )
        await ws_manager.broadcast_to_corridor(
            dispatch["route_id"],
            {
                "e": "seat_released",
                "d_id": str(dispatch["id"]),
                "pl": dispatch["vehicle_plate"],
                "seat": ticket["seat_number"],
                "free_seats": max(0, capacity - len(occupied)),
                "full": False,
            },
        )

    return {
        "message": f"Tiquete {ticket_code} cancelado. Silla #{ticket['seat_number']} liberada nuevamente.",
        "reason": body.reason,
        "refund_status": "reembolsado",
    }


@router.get("/mis-tiquetes")
async def get_my_tickets(current_user: dict = Depends(get_current_user)):
    tickets = await tickets_table.find_many(
        {"passenger_username": current_user["username"]},
        order_by="created_at",
        desc=True,
        limit=50,
    )
    return {"tickets": [normalize_row(t) for t in tickets]}
