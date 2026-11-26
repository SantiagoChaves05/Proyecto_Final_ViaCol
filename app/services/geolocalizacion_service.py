import math
from datetime import datetime, timezone
from typing import List, Optional, Tuple
from fastapi import WebSocket


class CorridorConnectionManager:
    def __init__(self):
        self.active_connections: dict[str, List[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, route_id: str):
        await websocket.accept()
        if route_id not in self.active_connections:
            self.active_connections[route_id] = []
        self.active_connections[route_id].append(websocket)

    def disconnect(self, websocket: WebSocket, route_id: str):
        if route_id in self.active_connections:
            if websocket in self.active_connections[route_id]:
                self.active_connections[route_id].remove(websocket)

    async def broadcast_to_corridor(self, route_id: str, payload: dict):
        if route_id not in self.active_connections:
            return
        dead_connections = []
        for connection in self.active_connections[route_id]:
            try:
                await connection.send_json(payload)
            except Exception:
                dead_connections.append(connection)
        for dead in dead_connections:
            self.disconnect(dead, route_id)


ws_manager = CorridorConnectionManager()


def parse_iso_datetime(val) -> Optional[datetime]:
    if not val:
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def point_to_segment_distance_meters(
    px: float, py: float, x1: float, y1: float, x2: float, y2: float
) -> float:
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return haversine_meters(px, py, x1, y1)
    t = ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    proj_lat = x1 + t * dx
    proj_lng = y1 + t * dy
    return haversine_meters(px, py, proj_lat, proj_lng)


def check_route_deviation(lat: float, lng: float, polyline: List[dict]) -> Tuple[bool, float]:
    """Verifica si el bus se desvió más de 200 metros de la polilínea oficial (CA-5.1)."""
    if not polyline:
        return False, 0.0
    if len(polyline) == 1:
        dist = haversine_meters(lat, lng, polyline[0]["lat"], polyline[0]["lng"])
        return dist > 200.0, round(dist, 1)

    min_dist = float("inf")
    for i in range(len(polyline) - 1):
        p1, p2 = polyline[i], polyline[i + 1]
        d = point_to_segment_distance_meters(lat, lng, p1["lat"], p1["lng"], p2["lat"], p2["lng"])
        if d < min_dist:
            min_dist = d

    return min_dist > 200.0, round(min_dist, 1)


def calculate_dynamic_eta(
    bus_lat: float,
    bus_lng: float,
    speed_kmh: float,
    stop_lat: float,
    stop_lng: float,
    stopped_since_raw,
) -> dict:
    """Calcula el ETA dinámico estilo Moovit/Waze por paradero (CA-2.1, CA-2.2, CA-2.3)."""
    distance_m = haversine_meters(bus_lat, bus_lng, stop_lat, stop_lng)
    now = datetime.now(timezone.utc)
    stopped_since = parse_iso_datetime(stopped_since_raw)

    is_delayed = False
    if stopped_since:
        stopped_minutes = (now - stopped_since).total_seconds() / 60.0
        if stopped_minutes >= 3.0:
            is_delayed = True

    effective_speed_kmh = max(speed_kmh, 12.0) if not is_delayed else 8.0
    speed_m_per_min = (effective_speed_kmh * 1000.0) / 60.0
    eta_minutes = max(1, round(distance_m / speed_m_per_min))

    if is_delayed:
        eta_minutes += 4

    display_text = "Aproximándose" if distance_m < 500 else f"Llega en {eta_minutes} min"

    return {
        "distance_meters": round(distance_m, 1),
        "eta_minutes": eta_minutes,
        "display_text": display_text,
        "delay_warning": is_delayed,
        "delay_message": "Retraso detectado: detenido > 3 min en vía" if is_delayed else None,
    }
