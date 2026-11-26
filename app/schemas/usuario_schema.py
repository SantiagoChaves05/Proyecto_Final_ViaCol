from enum import Enum
from typing import List
from pydantic import BaseModel, Field


class RoleEnum(str, Enum):
    PASAJERO_REGISTRADO = "pasajero_registrado"
    CONDUCTOR = "conductor"
    DESPACHADOR = "despachador"
    ADMIN = "admin"


class UserCreate(BaseModel):
    username: str = Field(..., example="pasajero_faca")
    full_name: str = Field(..., example="David Stiven Rodriguez")
    password: str = Field(..., min_length=6, example="Pasajero123*")
    role: RoleEnum


class LoginJSONRequest(BaseModel):
    username: str = Field(..., example="conductor_01")
    password: str = Field(..., example="Conductor123*")


class FavoriteStopsUpdate(BaseModel):
    favorite_stop_ids: List[str] = Field(..., example=["STOP-FACA-01", "STOP-MADRID-01"])
    push_alerts_enabled: bool = True


class UserRoleUpdate(BaseModel):
    role: RoleEnum    
