from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from app.api import admin, geolocalizacion, tiquetes, usuarios
from app.core.config import settings
from app.db.seed import seed_database


@asynccontextmanager
async def lifespan(app: FastAPI):
    await seed_database()
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description=(
        "Backend B2B para empresas de transporte intermunicipal en Cundinamarca. "
        "Integra seguimiento GPS y ETA en vivo (Moovit), alertas de tráfico y desvíos (Waze), "
        "y venta de tiquetes con mapa de asientos y métodos de pago (redBus) sobre Supabase."
    ),
    lifespan=lifespan,
)

app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["Estado del Sistema"])
async def root():
    return {
        "sistema": "ViaCol API — Moovit + Waze + redBus",
        "estado": "en_linea",
        "motor_bd": "Supabase Cloud (PostgreSQL)" if settings.is_supabase_configured else "Respaldo Local Supabase (Configura SUPABASE_KEY en .env)",
        "documentacion_interactiva": "http://127.0.0.1:8000/docs",
    }


app.include_router(usuarios.router)
app.include_router(geolocalizacion.router)
app.include_router(tiquetes.router)
app.include_router(admin.router)