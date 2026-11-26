import copy
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from app.core.config import settings

supabase_client = None
if settings.is_supabase_configured:
    try:
        from supabase import create_client
        supabase_client = create_client(settings.SUPABASE_URL, settings.SUPABASE_KEY)
    except Exception as e:
        print(f"Aviso: No se pudo inicializar cliente remoto de Supabase ({e}). Usando caché local.")
        supabase_client = None


def _json_serial(obj):
    if isinstance(obj, datetime):
        return obj.isoformat()
    raise TypeError(f"Type {type(obj)} not serializable")


class SupabaseTableAdapter:
    """
    Adaptador unificado para tablas de Supabase (PostgreSQL).
    Si SUPABASE_KEY está configurada en .env, ejecuta las consultas en Supabase Cloud.
    Si aún no se ha pegado la SUPABASE_KEY, opera sobre supabase_local_cache.json con
    la misma estructura relacional de columnas UUID para que el proyecto nunca falle.
    """

    def __init__(self, table_name: str, local_path: Path):
        self.table_name = table_name
        self.local_path = local_path
        self.local_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.local_path.exists():
            self.local_path.write_text("{}", encoding="utf-8")

    def _read_local(self) -> List[Dict[str, Any]]:
        try:
            raw = json.loads(self.local_path.read_text(encoding="utf-8"))
            return raw.get(self.table_name, [])
        except Exception:
            return []

    def _write_local(self, rows: List[Dict[str, Any]]):
        try:
            raw = json.loads(self.local_path.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
        raw[self.table_name] = rows
        self.local_path.write_text(
            json.dumps(raw, indent=2, default=_json_serial, ensure_ascii=False),
            encoding="utf-8",
        )

    def _matches(self, row: dict, filters: dict) -> bool:
        if not filters:
            return True
        for k, v in filters.items():
            row_val = row.get(k)
            if isinstance(v, dict) and "$in" in v:
                if row_val not in v["$in"]:
                    return False
            else:
                if str(row_val) != str(v):
                    return False
        return True

    async def find_one(
        self, filters: Optional[Dict[str, Any]] = None, order_by: Optional[str] = None, desc: bool = True
    ) -> Optional[Dict[str, Any]]:
        rows = await self.find_many(filters=filters, order_by=order_by, desc=desc, limit=1)
        return rows[0] if rows else None

    async def find_many(
        self,
        filters: Optional[Dict[str, Any]] = None,
        order_by: Optional[str] = None,
        desc: bool = True,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        if supabase_client is not None:
            try:
                query = supabase_client.table(self.table_name).select("*")
                if filters:
                    for k, v in filters.items():
                        if isinstance(v, dict) and "$in" in v:
                            query = query.in_(k, v["$in"])
                        else:
                            query = query.eq(k, v)
                if order_by:
                    query = query.order(order_by, desc=desc)
                if limit:
                    query = query.limit(limit)
                res = query.execute()
                return res.data or []
            except Exception as e:
                print(f"Fallback local en lectura de {self.table_name}: {e}")

        rows = [r for r in self._read_local() if self._matches(r, filters or {})]
        if order_by:
            rows.sort(key=lambda r: str(r.get(order_by) or ""), reverse=desc)
        return copy.deepcopy(rows[:limit])

    async def insert(self, data: Dict[str, Any]) -> Dict[str, Any]:
        payload = copy.deepcopy(data)
        for k, v in list(payload.items()):
            if isinstance(v, datetime):
                payload[k] = v.isoformat()

        if supabase_client is not None:
            try:
                res = supabase_client.table(self.table_name).insert(payload).execute()
                if res.data:
                    return res.data[0]
            except Exception as e:
                print(f"Fallback local en inserción de {self.table_name}: {e}")

        rows = self._read_local()
        if "id" not in payload or not payload["id"]:
            payload["id"] = str(uuid.uuid4())
        if "created_at" not in payload:
            payload["created_at"] = datetime.now(timezone.utc).isoformat()
        rows.append(payload)
        self._write_local(rows)
        return payload

    async def update(
        self, filters: Dict[str, Any], values: Dict[str, Any], upsert: bool = False
    ) -> Optional[Dict[str, Any]]:
        payload = copy.deepcopy(values)
        for k, v in list(payload.items()):
            if isinstance(v, datetime):
                payload[k] = v.isoformat()

        if supabase_client is not None:
            try:
                if upsert:
                    merged = {**{k: v for k, v in filters.items() if not isinstance(v, dict)}, **payload}
                    res = supabase_client.table(self.table_name).upsert(merged).execute()
                    return res.data[0] if res.data else merged
                else:
                    query = supabase_client.table(self.table_name).update(payload)
                    for k, v in filters.items():
                        query = query.eq(k, v)
                    res = query.execute()
                    return res.data[0] if res.data else None
            except Exception as e:
                print(f"Fallback local en actualización de {self.table_name}: {e}")

        rows = self._read_local()
        for row in rows:
            if self._matches(row, filters):
                row.update(payload)
                self._write_local(rows)
                return copy.deepcopy(row)

        if upsert:
            new_row = {k: v for k, v in filters.items() if not isinstance(v, dict)}
            new_row.update(payload)
            if "id" not in new_row:
                new_row["id"] = str(uuid.uuid4())
            rows.append(new_row)
            self._write_local(rows)
            return copy.deepcopy(new_row)
        return None

    async def count(self, filters: Optional[Dict[str, Any]] = None) -> int:
        rows = await self.find_many(filters=filters, limit=10000)
        return len(rows)


users_table = SupabaseTableAdapter("users", settings.LOCAL_CACHE_PATH)
vehicles_table = SupabaseTableAdapter("vehicles", settings.LOCAL_CACHE_PATH)
routes_table = SupabaseTableAdapter("routes", settings.LOCAL_CACHE_PATH)
dispatches_table = SupabaseTableAdapter("dispatches", settings.LOCAL_CACHE_PATH)
telemetry_table = SupabaseTableAdapter("telemetry_logs", settings.LOCAL_CACHE_PATH)
alerts_table = SupabaseTableAdapter("alerts", settings.LOCAL_CACHE_PATH)
tickets_table = SupabaseTableAdapter("tickets", settings.LOCAL_CACHE_PATH)
