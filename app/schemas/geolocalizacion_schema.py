from datetime import datetime
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class Coordinate(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)


class StopModel(BaseModel):
    stop_id: str
    name: str
    municipality: str
    order: int
    location: Coordinate


class RouteCreate(BaseModel):
    code: str = Field(..., example="FACA-BOG-C13")
    name: str = Field(..., example="Facatativá - Bogotá (Calle 13)")
    origin: str = "Facatativá"
    destination: str = "Bogotá"
    base_fare_cop: int = 8500
    polyline: List[Coordinate]
    stops: List[StopModel]


class VehicleCreate(BaseModel):
    plate: str = Field(..., example="WNF-482")
    internal_number: str = Field(..., example="104")
    capacity: int = Field(default=38, gt=0)
    company: str = Field(..., example="Flota Sabana S.A.")
    ticket_price_cop: int = Field(default=8500, gt=0)


class TelemetryPing(BaseModel):
    dispatch_id: str
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    speed_kmh: float = Field(..., ge=0)
    heading: float = Field(default=0.0, ge=0, le=360)
    timestamp: Optional[datetime] = None


class TelemetryBatch(BaseModel):
    dispatch_id: str
    points: List[TelemetryPing] = Field(..., max_length=100)


class FullCapacityToggle(BaseModel):
    is_full: bool


class DriverStartTripRequest(BaseModel):
    vehicle_plate: str
    route_id: str


class DispatchCreate(BaseModel):
    route_id: str
    vehicle_plate: str
    driver_username: str
    scheduled_departure: Optional[datetime] = None


class AlertTypeEnum(str, Enum):
    ACCIDENTE = "accidente"
    OBRA = "obra"
    BLOQUEO = "bloqueo"
    DESVIO = "desvio"
    MECANICA = "mecanica"
    TRAFICO_PESADO = "trafico_pesado"


class AlertCreate(BaseModel):
    route_id: str
    stop_id: Optional[str] = None
    alert_type: AlertTypeEnum
    description: str
    location: Optional[Coordinate] = None
    rating_stars: Optional[int] = Field(default=None, ge=1, le=5)


class VehicleUpdate(BaseModel):
    internal_number: Optional[str] = None
    capacity: Optional[int] = Field(default=None, gt=0)
    company: Optional[str] = None
    ticket_price_cop: Optional[int] = Field(default=None, gt=0)
    active: Optional[bool] = None