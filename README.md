# ViaCol Backend — Edición Supabase (Moovit + Waze + redBus)

## Credenciales de Prueba Pre-cargadas (4 Roles RBAC)
* **Pasajero Registrado:** `pasajero_david` / `Pasajero123*`
* **Conductor de Bus:** `conductor_01` / `Conductor123*`
* **Despachador de Terminal:** `despachador_faca` / `Despacho123*`
* **Administrador de Empresa:** `admin_empresa` / `Admin123*`

## Cómo ejecutar en Visual Studio Code
1. Activa tu entorno virtual e instala las dependencias:
   ```powershell
   venv\Scripts\activate
   pip install -r requirements.txt
   ```
2. Pega tu `SUPABASE_KEY` en el archivo `.env` (y ejecuta `app/db/supabase_schema.sql` en el SQL Editor de Supabase si deseas crear la tabla `tickets`).
3. Inicia el servidor:
   ```powershell
   python -m uvicorn app.main:app --reload
   ```
4. Abre `http://127.0.0.1:8000/docs` para probar todos los módulos.
