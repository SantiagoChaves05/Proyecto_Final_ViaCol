import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


class Settings:
    PROJECT_NAME: str = "ViaCol API — Moovit + Waze + redBus (Supabase Edition)"
    VERSION: str = "2.0.0"
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "https://qirbrlrdwrgfeujhflqj.supabase.co")
    SUPABASE_KEY: str = os.getenv("SUPABASE_KEY", "")
    LOCAL_CACHE_PATH: Path = Path(__file__).resolve().parent.parent / "db" / "supabase_local_cache.json"
    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "viacol_clave_secreta_cundinamarca_2026")
    JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "720"))

    @property
    def is_supabase_configured(self) -> bool:
        return bool(
            self.SUPABASE_URL
            and self.SUPABASE_KEY
            and self.SUPABASE_KEY != "PEGA_AQUI_TU_ANON_PUBLIC_KEY_DE_SUPABASE"
        )


settings = Settings()
