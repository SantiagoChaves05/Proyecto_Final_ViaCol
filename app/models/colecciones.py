def normalize_row(row: dict) -> dict:
    """Garantiza que toda fila devuelta desde Supabase tenga su identificador 'id' como string."""
    if not row:
        return row
    cleaned = dict(row)
    if "_id" in cleaned and "id" not in cleaned:
        cleaned["id"] = str(cleaned.pop("_id"))
    elif "id" in cleaned:
        cleaned["id"] = str(cleaned["id"])
    return cleaned
