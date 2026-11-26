from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class PaymentMethodEnum(str, Enum):
    NEQUI = "nequi"
    DAVIPLATA = "daviplata"
    PSE = "pse"
    TARJETA_CREDITO = "tarjeta_credito"
    EFECTIVO_TAQUILLA = "efectivo_taquilla"


class TicketPurchaseRequest(BaseModel):
    dispatch_id: str = Field(..., description="ID del despacho o recorrido del bus")
    seat_number: int = Field(..., ge=1, le=50, example=14, description="Número de silla seleccionada en el bus")
    passenger_name: str = Field(..., example="David Stiven Rodriguez")
    passenger_document: str = Field(..., example="1070987654")
    origin_stop_id: str = Field(..., example="STOP-FACA-01")
    destination_stop_id: str = Field(..., example="STOP-BOG-01")
    payment_method: PaymentMethodEnum = Field(..., example=PaymentMethodEnum.NEQUI)
    payment_phone_or_card: Optional[str] = Field(default="3100000000", example="3143098812")


class SeatLockRequest(BaseModel):
    seat_number: int = Field(..., ge=1, le=50, example=14, description="Número de silla a bloquear temporalmente")


class TicketCancelRequest(BaseModel):
    reason: Optional[str] = Field(default="Cancelación solicitada por el usuario", example="Cambio de horario")