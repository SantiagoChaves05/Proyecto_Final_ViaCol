ALTER TABLE vehicles ADD COLUMN IF NOT EXISTS ticket_price_cop INT DEFAULT 8500;
ALTER TABLE dispatches ADD COLUMN IF NOT EXISTS occupied_seats JSONB DEFAULT '[]'::jsonb;
ALTER TABLE dispatches ADD COLUMN IF NOT EXISTS ended_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS rating_stars INT;

CREATE TABLE IF NOT EXISTS tickets (
    id UUID DEFAULT uuid_generate_v4() PRIMARY KEY,
    ticket_code TEXT UNIQUE NOT NULL,
    dispatch_id UUID REFERENCES dispatches(id) ON DELETE CASCADE,
    route_id UUID REFERENCES routes(id) ON DELETE CASCADE,
    vehicle_plate TEXT NOT NULL REFERENCES vehicles(plate) ON UPDATE CASCADE,
    passenger_username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE,
    passenger_name TEXT NOT NULL,
    passenger_document TEXT NOT NULL,
    seat_number INT NOT NULL,
    origin_stop_id TEXT NOT NULL,
    destination_stop_id TEXT NOT NULL,
    price_cop INT NOT NULL,
    payment_method TEXT NOT NULL,
    payment_status TEXT DEFAULT 'aprobado',
    payment_reference TEXT NOT NULL,
    qr_payload TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(dispatch_id, seat_number)
);
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- 1. Tabla de Usuarios (Roles: pasajero_registrado, conductor, despachador, admin)
CREATE TABLE IF NOT EXISTS users (
    id UUID DEFAULT uuid_generate_v4() PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    full_name TEXT NOT NULL,
    hashed_password TEXT NOT NULL,
    role TEXT NOT NULL,
    favorite_stop_ids JSONB DEFAULT '[]'::jsonb,
    push_alerts_enabled BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 2. Tabla de Vehículos (Buses de la empresa transportadora)
CREATE TABLE IF NOT EXISTS vehicles (
    id UUID DEFAULT uuid_generate_v4() PRIMARY KEY,
    plate TEXT UNIQUE NOT NULL,
    internal_number TEXT NOT NULL,
    capacity INT DEFAULT 36,
    company TEXT NOT NULL,
    ticket_price_cop INT DEFAULT 8500,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 3. Tabla de Rutas Maestras (Estilo Moovit: polilíneas y paraderos georreferenciados)
CREATE TABLE IF NOT EXISTS routes (
    id UUID DEFAULT uuid_generate_v4() PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    origin TEXT,
    destination TEXT,
    base_fare_cop INT DEFAULT 8500,
    polyline JSONB NOT NULL,
    stops JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 4. Tabla de Despachos y Recorridos Activos
CREATE TABLE IF NOT EXISTS dispatches (
    id UUID DEFAULT uuid_generate_v4() PRIMARY KEY,
    route_id UUID REFERENCES routes(id) ON DELETE CASCADE,
    vehicle_plate TEXT NOT NULL REFERENCES vehicles(plate) ON UPDATE CASCADE,
    driver_username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE,
    dispatcher_username TEXT REFERENCES users(username) ON UPDATE CASCADE,
    scheduled_departure TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    actual_start_time TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    ended_at TIMESTAMP WITH TIME ZONE,
    status TEXT DEFAULT 'en_ruta',
    is_full BOOLEAN DEFAULT FALSE,
    is_deviated BOOLEAN DEFAULT FALSE,
    current_location JSONB,
    speed_kmh FLOAT DEFAULT 0,
    heading FLOAT DEFAULT 0,
    stopped_since TIMESTAMP WITH TIME ZONE,
    last_stop_order INT DEFAULT 0,
    occupied_seats JSONB DEFAULT '[]'::jsonb,
    last_ping_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 5. Tabla de Telemetría Satelital GPS (Cada 10s y Buffer Offline)
CREATE TABLE IF NOT EXISTS telemetry_logs (
    id UUID DEFAULT uuid_generate_v4() PRIMARY KEY,
    dispatch_id UUID REFERENCES dispatches(id) ON DELETE CASCADE,
    lat FLOAT NOT NULL,
    lng FLOAT NOT NULL,
    speed_kmh FLOAT NOT NULL,
    heading FLOAT NOT NULL,
    is_deviated BOOLEAN DEFAULT FALSE,
    timestamp TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 6. Tabla de Alertas Viales y Tráfico Comunitario (Estilo Waze)
CREATE TABLE IF NOT EXISTS alerts (
    id UUID DEFAULT uuid_generate_v4() PRIMARY KEY,
    route_id UUID REFERENCES routes(id) ON DELETE CASCADE,
    stop_id TEXT,
    alert_type TEXT NOT NULL,
    description TEXT NOT NULL,
    location JSONB,
    reported_by TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE,
    reporter_role TEXT NOT NULL,
    rating_stars INT,
    active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 7. NUEVA TABLA: Tiquetes, Selección de Asiento y Pagos (Estilo redBus)
CREATE TABLE IF NOT EXISTS tickets (
    id UUID DEFAULT uuid_generate_v4() PRIMARY KEY,
    ticket_code TEXT UNIQUE NOT NULL,
    dispatch_id UUID REFERENCES dispatches(id) ON DELETE CASCADE,
    route_id UUID REFERENCES routes(id) ON DELETE CASCADE,
    vehicle_plate TEXT NOT NULL REFERENCES vehicles(plate) ON UPDATE CASCADE,
    passenger_username TEXT NOT NULL REFERENCES users(username) ON UPDATE CASCADE,
    passenger_name TEXT NOT NULL,
    passenger_document TEXT NOT NULL,
    seat_number INT NOT NULL,
    origin_stop_id TEXT NOT NULL,
    destination_stop_id TEXT NOT NULL,
    price_cop INT NOT NULL,
    payment_method TEXT NOT NULL, -- nequi, daviplata, pse, tarjeta_credito, efectivo_taquilla
    payment_status TEXT DEFAULT 'aprobado',
    payment_reference TEXT NOT NULL,
    qr_payload TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(dispatch_id, seat_number)
);
