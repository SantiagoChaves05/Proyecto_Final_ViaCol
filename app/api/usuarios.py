from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from app.core.security import (
    create_access_token,
    get_current_user,
    get_password_hash,
    require_roles,
    verify_password,
)
from app.db.database import users_table
from app.schemas.usuario_schema import (
    FavoriteStopsUpdate,
    LoginJSONRequest,
    RoleEnum,
    UserCreate,
)

router = APIRouter(prefix="/usuarios", tags=["1. Usuarios y Roles (Login Pasajero, Conductor, Despachador, Admin)"])


@router.post("/registro", status_code=status.HTTP_201_CREATED)
async def register_user(user: UserCreate):
    existing = await users_table.find_one({"username": user.username})
    if existing:
        raise HTTPException(status_code=400, detail="El nombre de usuario ya está registrado en Supabase")

    doc = {
        "username": user.username,
        "full_name": user.full_name,
        "hashed_password": get_password_hash(user.password),
        "role": user.role.value,
        "favorite_stop_ids": [],
        "push_alerts_enabled": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    created = await users_table.insert(doc)
    return {
        "id": str(created.get("id")),
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role.value,
    }


@router.post("/login")
async def login_form(form_data: OAuth2PasswordRequestForm = Depends()):
    """Login compatible con el botón Authorize de Swagger UI y formularios OAuth2."""
    user = await users_table.find_one({"username": form_data.username})
    if not user or not verify_password(form_data.password, user["hashed_password"]):
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos")

    token = create_access_token({"sub": user["username"], "role": user["role"]})
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": user["role"],
        "username": user["username"],
        "full_name": user["full_name"],
    }


@router.post("/login-json")
async def login_json(credentials: LoginJSONRequest):
    """Login directo mediante JSON para facilitar consumo desde React/Vite."""
    user = await users_table.find_one({"username": credentials.username})
    if not user or not verify_password(credentials.password, user["hashed_password"]):
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos")

    token = create_access_token({"sub": user["username"], "role": user["role"]})
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": user["role"],
        "username": user["username"],
        "full_name": user["full_name"],
    }


@router.get("/perfil")
async def get_my_profile(current_user: dict = Depends(get_current_user)):
    return {
        "id": str(current_user.get("id")),
        "username": current_user.get("username"),
        "full_name": current_user.get("full_name"),
        "role": current_user.get("role"),
        "favorite_stop_ids": current_user.get("favorite_stop_ids", []),
        "push_alerts_enabled": current_user.get("push_alerts_enabled", False),
    }


@router.put(
    "/favoritos",
    dependencies=[Depends(require_roles([RoleEnum.PASAJERO_REGISTRADO]))],
)
async def update_favorites(
    fav_data: FavoriteStopsUpdate, current_user: dict = Depends(get_current_user)
):
    await users_table.update(
        {"username": current_user["username"]},
        {
            "favorite_stop_ids": fav_data.favorite_stop_ids,
            "push_alerts_enabled": fav_data.push_alerts_enabled,
        },
    )

@router.post("/refresh")
async def refresh_access_token(current_user: dict = Depends(get_current_user)):
    """Renueva el token JWT activo sin obligar al usuario a volver a iniciar sesión."""
    new_token = create_access_token({"sub": current_user["username"], "role": current_user["role"]})
    return {
        "access_token": new_token,
        "token_type": "bearer",
        "role": current_user["role"],
        "username": current_user["username"],
        "full_name": current_user["full_name"],
    }


    return {"message": "Paraderos favoritos y alertas push actualizados en Supabase", "data": fav_data}
