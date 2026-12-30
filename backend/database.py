import psycopg2
from psycopg2.extras import RealDictCursor
import asyncio
from contextlib import asynccontextmanager
import os
import json
import time
from datetime import datetime, timedelta, timezone
import pytz
from time_utils import iso, iso_lista
from price_catalog import (
    ALIASES,
    FREE_OPTION_IDS,
    LEGACY_COST_DEFAULTS,
    PRICE_CATALOG,
    SYSTEM_OPTION_IDS,
    catalog_defaults,
    canonical_option_id,
)

# Cifrado de los secretos que viven en la tabla (Telegram, etc.). Import
# perezoso desde un módulo que no importa `database`, así que no hay ciclo.
from security import secrets as security_secrets

# Configuración de zona horaria
LIMA_TZ = pytz.timezone('America/Lima')

# Topes de saldo: un admin no puede fijar un saldo arbitrariamente grande por
# error (o por un token robado) y el saldo no desborda la columna INTEGER.
MAX_CREDIT_BALANCE = 1_000_000
MAX_CREDIT_GRANT = 100_000

# Una consulta de pago hace check_credits_for_option → bot → deduct_credits.
# Entre medias el saldo no cambia, así que N peticiones simultáneas del mismo
# usuario pasaban todas la comprobación con el saldo de UNA sola consulta y se
# ejecutaban todas (se cobraba una o ninguna). Estas reservas en vuelo
# descuentan del saldo disponible mientras la consulta está en curso; caducan
# solas para que un fallo a mitad no deje al usuario bloqueado.
RESERVA_TTL_SEGUNDOS = 240

def get_now_lima():
    return datetime.now(LIMA_TZ)

class Database:
    def __init__(self):
        # Preferir DATABASE_URL (Supabase/Heroku/Railway)
        self.url = os.getenv("DATABASE_URL")
        # Fallback a componentes individuales si no hay URL
        self.host = os.getenv("MYSQL_HOST", "localhost")
        self.user = os.getenv("MYSQL_USER", "postgres")
        self.password = os.getenv("MYSQL_PASSWORD", "")
        self.database = os.getenv("MYSQL_DB", "postgres")
        self.conn = None
        # Serializa las transiciones de estado de compras para que dos revisiones
        # simultáneas no acrediten dos veces.
        self._purchase_lock = asyncio.Lock()
        # Serializa las transacciones administrativas críticas (saldo, estado,
        # membresía, configuración). El cambio y su fila de auditoría se
        # confirman o revierten juntos.
        self._admin_tx_lock = asyncio.Lock()
        # Consultas de pago en curso: user_id -> [[coste, monotonic], ...].
        # Evita que N peticiones simultáneas pasen la comprobación de saldo con
        # los créditos de una sola consulta y se ejecuten todas.
        self._reservas: dict[int, list[list[float]]] = {}
        self._reservas_lock = asyncio.Lock()

    async def connect(self):
        try:
            if self.url:
                print(f"Conectando a PostgreSQL via URL...")
                self.conn = psycopg2.connect(self.url)
            else:
                print(f"Conectando a PostgreSQL via componentes...")
                self.conn = psycopg2.connect(
                    host=self.host,
                    user=self.user,
                    password=self.password,
                    database=self.database,
                    port=os.getenv("MYSQL_PORT", "5432")
                )
            self.conn.autocommit = True
            
            # --- Set Timezone to Peru/Lima ---
            with self.conn.cursor() as cursor:
                cursor.execute("SET TIME ZONE 'America/Lima'")
            
            cursor = self.conn.cursor()
            
            # --- Initialize Tables ---
            
            # 1. Personas (Cache)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS personas (
                dni VARCHAR(20) PRIMARY KEY,
                data JSON,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)

            # 2. Users
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                email VARCHAR(255) NOT NULL UNIQUE,
                password_hash VARCHAR(255),
                full_name VARCHAR(100),
                google_id VARCHAR(255) UNIQUE,
                avatar_url TEXT,
                role VARCHAR(20) DEFAULT 'user',
                status VARCHAR(20) DEFAULT 'active',
                is_premium BOOLEAN DEFAULT FALSE,
                verification_code VARCHAR(10),
                verification_expires TIMESTAMP NULL,
                is_verified BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_login TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_ip VARCHAR(45),
                referral_code VARCHAR(20) UNIQUE,
                referred_by INT NULL
            )
            """)
            
            # Check for OTP columns (Migration)
            try:
                cursor.execute("SELECT verification_code FROM users LIMIT 1")
                cursor.fetchall() # Consume result
            except Exception:
                print("⚠️  Adding OTP columns to users table...")
                try:
                    cursor.execute("ALTER TABLE users ADD COLUMN verification_code VARCHAR(10)")
                    cursor.execute("ALTER TABLE users ADD COLUMN verification_expires TIMESTAMP NULL")
                    cursor.execute("ALTER TABLE users ADD COLUMN is_verified BOOLEAN DEFAULT FALSE")
                except Exception as e:
                    print(f"Error checking/adding columns (might already exist): {e}")

            # Check for last_premium_search (Premium Search Migration)
            try:
                cursor.execute("SELECT last_premium_search FROM users LIMIT 1")
                cursor.fetchall()
            except Exception:
                print("⚠️  Adding last_premium_search column to users table...")
                try:
                    cursor.execute("ALTER TABLE users ADD COLUMN last_premium_search TIMESTAMP NULL")
                except Exception as e:
                    print(f"Error adding last_premium_search: {e}")

            # Check for credits column
            try:
                cursor.execute("SELECT credits FROM users LIMIT 1")
                cursor.fetchall()
            except Exception:
                print("⚠️  Adding credits column to users table...")
                try:
                    cursor.execute("ALTER TABLE users ADD COLUMN credits INT DEFAULT 0")
                except Exception as e:
                    print(f"Error adding credits: {e}")

            # Check for last_daily_credit column
            try:
                cursor.execute("SELECT last_daily_credit FROM users LIMIT 1")
                cursor.fetchall()
            except Exception:
                print("⚠️  Adding last_daily_credit column to users table...")
                try:
                    cursor.execute("ALTER TABLE users ADD COLUMN last_daily_credit TIMESTAMP NULL")
                except Exception as e:
                    print(f"Error adding last_daily_credit: {e}")

            # Migration: unlimited_until + unlimited_started_at
            try:
                cursor.execute("SELECT unlimited_until FROM users LIMIT 1")
                cursor.fetchall()
            except Exception:
                print("⚠️  Adding unlimited_until/unlimited_started_at columns to users...")
                try:
                    cursor.execute("ALTER TABLE users ADD COLUMN unlimited_until TIMESTAMP NULL")
                    cursor.execute("ALTER TABLE users ADD COLUMN unlimited_started_at TIMESTAMP NULL")
                except Exception as e:
                    print(f"Error adding unlimited columns: {e}")

            # Migration: referral_code + referred_by
            try:
                cursor.execute("SELECT referral_code FROM users LIMIT 1")
                cursor.fetchall()
            except Exception:
                print("⚠️  Adding referral_code and referred_by columns to users...")
                try:
                    cursor.execute("ALTER TABLE users ADD COLUMN referral_code VARCHAR(20) UNIQUE")
                    cursor.execute("ALTER TABLE users ADD COLUMN referred_by INT NULL REFERENCES users(id) ON DELETE SET NULL")
                except Exception as e:
                    print(f"Error adding referral columns: {e}")

            # Migration: promo package tracking
            try:
                cursor.execute("SELECT has_bought_promo FROM users LIMIT 1")
                cursor.fetchall()
            except Exception:
                print("⚠️  Adding has_bought_promo column to users...")
                try:
                    cursor.execute("ALTER TABLE users ADD COLUMN has_bought_promo BOOLEAN DEFAULT FALSE")
                except Exception as e:
                    print(f"Error adding has_bought_promo column: {e}")

            # 3. Search History
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS search_history (
                id SERIAL PRIMARY KEY,
                user_id INT NULL,
                search_term VARCHAR(500) NOT NULL,
                search_type VARCHAR(20) NOT NULL,
                ip_address VARCHAR(45),
                device VARCHAR(100),
                browser VARCHAR(100),
                os VARCHAR(100),
                user_agent TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """)
            
            # Migration for search_history
            try:
                cursor.execute("SELECT device FROM search_history LIMIT 1")
                cursor.fetchall()
            except Exception:
                print("⚠️  Adding new columns to search_history and making user_id nullable...")
                try:
                    cursor.execute("ALTER TABLE search_history ALTER COLUMN user_id DROP NOT NULL")
                    cursor.execute("ALTER TABLE search_history ADD COLUMN device VARCHAR(100)")
                    cursor.execute("ALTER TABLE search_history ADD COLUMN browser VARCHAR(100)")
                    cursor.execute("ALTER TABLE search_history ADD COLUMN os VARCHAR(100)")
                    cursor.execute("ALTER TABLE search_history ADD COLUMN user_agent TEXT")
                except Exception as e:
                    print(f"Error updating search_history table: {e}")

            # ── Historial de consultas: integridad y trazabilidad ──────────
            # `search_type` era VARCHAR(20). Tipos reales como
            # `reniec_dni_electronico` (22), `familiares_arbol_visual` (23) o
            # `delitos_requisitorias` (21) hacían fallar el INSERT; el error se
            # tragaba en `log_search`, por eso faltaban consultas en el
            # historial. Se amplía la columna y se añaden estado, proveedor,
            # identificador de operación y error para registrar también fallos.
            try:
                cursor.execute("""
                    SELECT character_maximum_length
                      FROM information_schema.columns
                     WHERE table_name = 'search_history'
                       AND column_name = 'search_type'
                """)
                col = cursor.fetchone()
                if col and (col[0] is None or int(col[0]) < 64):
                    cursor.execute(
                        "ALTER TABLE search_history ALTER COLUMN search_type TYPE VARCHAR(64)"
                    )
            except Exception as e:
                print(f"Error ampliando search_history.search_type: {e}")
            try:
                cursor.execute("""
                    SELECT character_maximum_length
                      FROM information_schema.columns
                     WHERE table_name = 'search_history'
                       AND column_name = 'search_term'
                """)
                col = cursor.fetchone()
                if col and col[0] is not None and int(col[0]) < 500:
                    cursor.execute(
                        "ALTER TABLE search_history ALTER COLUMN search_term TYPE VARCHAR(500)"
                    )
            except Exception as e:
                print(f"Error ampliando search_history.search_term: {e}")

            cursor.execute("""
                ALTER TABLE search_history
                    ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'completed',
                    ADD COLUMN IF NOT EXISTS provider VARCHAR(80),
                    ADD COLUMN IF NOT EXISTS operation_id UUID,
                    ADD COLUMN IF NOT EXISTS error_code VARCHAR(64),
                    ADD COLUMN IF NOT EXISTS error_message VARCHAR(500),
                    ADD COLUMN IF NOT EXISTS duration_ms INTEGER,
                    ADD COLUMN IF NOT EXISTS attempted BOOLEAN NOT NULL DEFAULT TRUE
            """)
            cursor.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_search_history_operation_id
                    ON search_history (operation_id)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_search_history_user_time
                    ON search_history (user_id, created_at DESC)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_search_history_status
                    ON search_history (status, created_at DESC)
            """)

            # 4. Banned IPs
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS banned_ips (
                id SERIAL PRIMARY KEY,
                ip_address VARCHAR(45) NOT NULL UNIQUE,
                reason TEXT,
                banned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)

            # 5. Bots
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS bots (
                id SERIAL PRIMARY KEY,
                username VARCHAR(50) NOT NULL UNIQUE,
                status VARCHAR(20) DEFAULT 'active',
                bot_type VARCHAR(50) DEFAULT 'dni',
                is_available BOOLEAN DEFAULT TRUE,
                last_checked TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)

            # Migration: add bot_type column if missing
            try:
                cursor.execute("SELECT bot_type FROM bots LIMIT 1")
                cursor.fetchall()
            except Exception:
                try:
                    cursor.execute("ALTER TABLE bots ADD COLUMN bot_type VARCHAR(50) DEFAULT 'dni'")
                except Exception as e:
                    print(f"Error adding bot_type column: {e}")

            # 5.1 Estado de los bots: cooldown individual persistente.
            # El cooldown se guarda como instante absoluto para que un reinicio
            # del backend no lo reinicie (ver bot_pool.py).
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS bot_state (
                username VARCHAR(50) PRIMARY KEY,
                cooldown_until TIMESTAMPTZ NULL,
                status VARCHAR(20) DEFAULT 'available',
                last_error TEXT NULL,
                last_ok_at TIMESTAMPTZ NULL,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
            """)

            # 6. Announcements
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS announcements (
                id SERIAL PRIMARY KEY,
                title VARCHAR(100) NOT NULL,
                message TEXT NOT NULL,
                start_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                end_date TIMESTAMP NULL,
                is_active BOOLEAN DEFAULT TRUE,
                frequency_minutes INT DEFAULT 60,
                created_by INT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
            )
            """)

            # 6.5 Promo Requests (TikTok)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS promo_requests (
                id SERIAL PRIMARY KEY,
                user_id INT NOT NULL,
                tiktok_username VARCHAR(100) NOT NULL,
                video_url TEXT NOT NULL,
                status VARCHAR(20) DEFAULT 'pending',
                reviewed_by INT NULL,
                reviewed_at TIMESTAMP NULL,
                user_notified BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (reviewed_by) REFERENCES users(id) ON DELETE SET NULL
            )
            """)

            # Migration: add user_notified to promo_requests
            try:
                cursor.execute("SELECT user_notified FROM promo_requests LIMIT 1")
                cursor.fetchall()
            except Exception:
                print("⚠️ Adding user_notified column to promo_requests...")
                try:
                    cursor.execute("ALTER TABLE promo_requests ADD COLUMN user_notified BOOLEAN DEFAULT FALSE")
                except Exception as e:
                    print(f"Error adding user_notified column: {e}")

            # Check for frequency_minutes column (Migration)
            try:
                cursor.execute("SELECT frequency_minutes FROM announcements LIMIT 1")
                cursor.fetchall()
            except Exception:
                print("⚠️ Adding frequency_minutes column to announcements...")
                try:
                    cursor.execute("ALTER TABLE announcements ADD COLUMN frequency_minutes INT DEFAULT 60")
                except Exception as e:
                    print(f"Error adding frequency_minutes: {e}")

            # 7. Credit Costs (admin-configurable per option)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS credit_costs (
                option_id VARCHAR(50) PRIMARY KEY,
                cost INT NOT NULL DEFAULT 1,
                label VARCHAR(100) NOT NULL
            )
            """)

            # 7.5 System Settings
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS system_settings (
                setting_key VARCHAR(50) PRIMARY KEY,
                setting_value BOOLEAN DEFAULT TRUE,
                label VARCHAR(100) NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)

            # Seed settings
            setting_seeds = [
                ('feature_familiares', True, 'Búsqueda de Familiares'),
                ('feature_generador', True, 'Generador C4 / DNI'),
                ('feature_telefono', True, 'Búsqueda por Teléfono'),
                ('feature_policiales', True, 'Antecedentes Policiales'),
                ('feature_delitos', True, 'Búsqueda de Delitos'),
                ('feature_facial', True, 'Búsqueda Facial'),
                ('feature_pagos_reales', True, 'Pagos Reales'),
                ('feature_venezolanos', True, 'Consultas Venezuela'),
                ('feature_estudios', True, 'Consultas de Estudios'),
                ('feature_gastos', True, 'Consultas de Gastos'),
                ('feature_descansos', True, 'Descansos médicos'),
                ('promo_pack_active', True, 'Paquete Promo 1 Sol Activo'),
            ]
            cursor.executemany(
                "INSERT INTO system_settings (setting_key, setting_value, label) VALUES (%s, %s, %s) ON CONFLICT (setting_key) DO NOTHING",
                setting_seeds
            )


            # Unificación de tarifas (una sola vez por base).
            #
            # Se ejecuta ANTES de sembrar las opciones que falten para poder
            # distinguir una fila existente (que puede tener un precio puesto
            # por el admin) de una que aún no existe. Reglas:
            #   · `daily_reward` no es una consulta: se deja intacto (default 5).
            #   · Las gratuitas quedan siempre en 0.
            #   · Una consulta de pago solo pasa a 1 crédito si conserva su
            #     tarifa heredada; si el admin ya la había cambiado, se respeta.
            #   · Los alias históricos se fusionan con su ID canónico.
            # Después de aplicada, la migración no vuelve a correr y los
            # cambios posteriores del admin sobreviven a los reinicios.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS app_migrations (
                    name VARCHAR(80) PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute(
                "SELECT 1 FROM app_migrations WHERE name = 'precios_unificados_v1'"
            )
            if cursor.fetchone() is None:
                # 1) Alias históricos: si el ID canónico no existe, se renombra
                #    la fila (conservando el precio configurado); si ya existe,
                #    manda el canónico y se descarta el alias.
                for alias, canonico in ALIASES.items():
                    cursor.execute(
                        "SELECT 1 FROM credit_costs WHERE option_id = %s", (alias,)
                    )
                    if cursor.fetchone() is None:
                        continue
                    cursor.execute(
                        "SELECT 1 FROM credit_costs WHERE option_id = %s", (canonico,)
                    )
                    if cursor.fetchone() is None:
                        cursor.execute(
                            "UPDATE credit_costs SET option_id = %s WHERE option_id = %s",
                            (canonico, alias),
                        )
                    else:
                        cursor.execute(
                            "DELETE FROM credit_costs WHERE option_id = %s", (alias,)
                        )

                # 2) Normalizar solo tarifas heredadas; nunca precios ya
                #    configurados ni el bono diario.
                for option_id, item in PRICE_CATALOG.items():
                    if option_id in SYSTEM_OPTION_IDS:
                        continue
                    cursor.execute(
                        "SELECT cost FROM credit_costs WHERE option_id = %s",
                        (option_id,),
                    )
                    fila = cursor.fetchone()
                    if fila is None:
                        continue  # se sembrará abajo con el valor por defecto
                    actual = int(fila[0])
                    nuevo = int(item["cost"])
                    if item["free"]:
                        cursor.execute(
                            "UPDATE credit_costs SET cost = 0, label = %s "
                            "WHERE option_id = %s",
                            (item["label"], option_id),
                        )
                        continue
                    heredado = LEGACY_COST_DEFAULTS.get(option_id)
                    if heredado is not None and actual == int(heredado) and actual != nuevo:
                        cursor.execute(
                            "UPDATE credit_costs SET cost = %s, label = %s "
                            "WHERE option_id = %s",
                            (nuevo, item["label"], option_id),
                        )
                cursor.execute(
                    "INSERT INTO app_migrations (name) VALUES ('precios_unificados_v1') "
                    "ON CONFLICT (name) DO NOTHING"
                )

            # 3) Altas nuevas: un único catálogo (price_catalog.py). Nunca pisa
            #    un precio ya configurado.
            defaults = catalog_defaults()
            cursor.executemany(
                "INSERT INTO credit_costs (option_id, cost, label) VALUES (%s, %s, %s) ON CONFLICT (option_id) DO NOTHING",
                defaults
            )
            # Regla fija: toda consulta de pago cuesta exactamente 1 crédito.
            # Las gratuitas siguen en 0 y `daily_reward` conserva su valor.
            paid_ids = [k for k, v in PRICE_CATALOG.items()
                        if not v.get("free") and k not in SYSTEM_OPTION_IDS]
            if paid_ids:
                cursor.execute(
                    "UPDATE credit_costs SET cost = 1 "
                    "WHERE option_id = ANY(%s) AND cost <> 1",
                    (paid_ids,),
                )

            # 8. Credit Log
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS credit_log (
                id SERIAL PRIMARY KEY,
                user_id INT NOT NULL,
                amount INT NOT NULL,
                reason VARCHAR(255) DEFAULT '',
                admin_email VARCHAR(255),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """)

            # 9. Notifications (User-specific)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id SERIAL PRIMARY KEY,
                user_id INT NOT NULL,
                title VARCHAR(255) NOT NULL,
                message TEXT NOT NULL,
                is_read BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """)

            # 9. Credit Purchases
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS credit_purchases (
                id SERIAL PRIMARY KEY,
                user_id INT NOT NULL,
                plan_key VARCHAR(30) NOT NULL,
                plan_label VARCHAR(100) NOT NULL,
                amount_soles DECIMAL(10,2) NOT NULL,
                credits_to_assign INT NOT NULL DEFAULT 0,
                is_premium_plan BOOLEAN DEFAULT FALSE,
                unlimited_days INT NULL,
                unlimited_expires_at TIMESTAMP NULL,
                payment_method VARCHAR(20),
                receipt_image_url VARCHAR(500),
                status VARCHAR(20) DEFAULT 'pending',
                rejection_reason TEXT,
                reviewed_by INT,
                reviewed_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT NOW(),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """)

            # Migration: add unlimited_days/unlimited_expires_at if missing
            try:
                cursor.execute("SELECT unlimited_days FROM credit_purchases LIMIT 1")
                cursor.fetchall()
            except Exception:
                try:
                    cursor.execute("ALTER TABLE credit_purchases ADD COLUMN unlimited_days INT NULL")
                    cursor.execute("ALTER TABLE credit_purchases ADD COLUMN unlimited_expires_at TIMESTAMP NULL")
                except Exception as e:
                    print(f"Error adding unlimited cols to credit_purchases: {e}")

            # 9b. Private receipt images for credit purchases
            # Se guardan en Postgres (no en disco) para que sobrevivan a reinicios y
            # despliegues de Render. El BYTEA solo se lee desde el endpoint admin.
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS credit_purchase_receipts (
                purchase_id INT PRIMARY KEY,
                image_data BYTEA NOT NULL,
                mime_type VARCHAR(80) NOT NULL DEFAULT 'image/jpeg',
                created_at TIMESTAMP DEFAULT NOW(),
                FOREIGN KEY (purchase_id) REFERENCES credit_purchases(id) ON DELETE CASCADE
            )
            """)

            # 9c. Outbox de correos transaccionales.
            # La clave única evita duplicar el aviso de una misma compra al administrador.
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS email_outbox (
            id SERIAL PRIMARY KEY,
            event_key TEXT NOT NULL UNIQUE,
            event_type VARCHAR(50) NOT NULL,
            purchase_id INTEGER NULL REFERENCES credit_purchases(id) ON DELETE CASCADE,
            recipient VARCHAR(320) NOT NULL,
            payload JSONB NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NULL,
            next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            sent_at TIMESTAMPTZ NULL,
            claimed_at TIMESTAMPTZ NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """)
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_email_outbox_pending
            ON email_outbox (status, next_attempt_at)
            """)
            cursor.execute("ALTER TABLE email_outbox ADD COLUMN IF NOT EXISTS claimed_at TIMESTAMPTZ NULL")

            # 9d. Operaciones de consulta recuperables.
            # El UUID lo genera el navegador; el resultado se guarda solo unas horas.
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS query_operations (
            id UUID PRIMARY KEY,
            user_id INTEGER NULL REFERENCES users(id) ON DELETE SET NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'processing',
            method VARCHAR(10) NOT NULL,
            path TEXT NOT NULL,
            response_status INTEGER NULL,
            response_body BYTEA NULL,
            content_type VARCHAR(200) NULL,
            response_headers JSONB NULL,
            error_message TEXT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """)
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_query_operations_created
            ON query_operations (created_at)
            """)

            # 9e. Incidentes de consultas (registro centralizado de errores).
            # El payload guarda el registro estructurado completo; las columnas
            # desnormalizadas permiten filtrar y exportar con rapidez.
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS error_incidents (
            incident_id UUID PRIMARY KEY,
            dedupe_key TEXT NOT NULL UNIQUE,
            created_at TIMESTAMPTZ NOT NULL,
            correlation_id TEXT NULL,
            module VARCHAR(64) NULL,
            query_type VARCHAR(64) NULL,
            bot VARCHAR(120) NULL,
            source VARCHAR(40) NULL,
            outcome VARCHAR(40) NULL,
            status_code INTEGER NULL,
            payload JSONB NOT NULL,
            created_row TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """)
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_error_incidents_created
            ON error_incidents (created_at DESC)
            """)
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_error_incidents_module
            ON error_incidents (module, query_type)
            """)
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_error_incidents_source
            ON error_incidents (source, outcome)
            """)
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_error_incidents_correlation
            ON error_incidents (correlation_id)
            """)

 # 10. Credit Packages (purchase plans shown in shop)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS credit_packages (
                id SERIAL PRIMARY KEY,
                plan_key VARCHAR(40) NOT NULL UNIQUE,
                name VARCHAR(100) NOT NULL,
                price_soles DECIMAL(10,2) NOT NULL,
                credits INT NOT NULL DEFAULT 0,
                unlimited_days INT NULL,
                is_premium BOOLEAN DEFAULT FALSE,
                is_active BOOLEAN DEFAULT TRUE
            )
            """)

            # Migration: add unlimited_days to credit_packages if missing
            try:
                cursor.execute("SELECT unlimited_days FROM credit_packages LIMIT 1")
                cursor.fetchall()
            except Exception:
                try:
                    cursor.execute("ALTER TABLE credit_packages ADD COLUMN unlimited_days INT NULL")
                except Exception as e:
                    print(f"Error adding unlimited_days to credit_packages: {e}")

            # Seed 11 plans: 7 credit packs + 4 unlimited
            plan_seeds = [
                # plan_key, name, price, credits, unlimited_days, is_premium
                ('cr_promo_1sol', 'Promo 1 Sol', 1.00,  15,  None, False),
                ('cr_starter', 'Starter',    2.00,  5,   None, False),
                ('cr_basic',   'Básico',      5.00,  15,  None, False),
                ('cr_popular', 'Popular',    10.00,  35,  None, False),
                ('cr_medium',  'Medio',      15.00,  55,  None, False),
                ('cr_plus',    'Plus',       20.00,  80,  None, False),
                ('cr_pro',     'Pro',        30.00, 130,  None, False),
                ('unl_1d',  'Ilimitado 1 Día',      3.00,  0,  1,  True),
                ('unl_7d',  'Ilimitado 7 Días',    10.00,  0,  7,  True),
                ('unl_20d', 'Ilimitado 20 Días',   15.00,  0, 20,  True),
                ('unl_30d', 'Ilimitado 30 Días',   20.00,  0, 30,  True),
            ]
            for seed in plan_seeds:
                cursor.execute("""
                    INSERT INTO credit_packages (plan_key, name, price_soles, credits, unlimited_days, is_premium, is_active)
                    VALUES (%s, %s, %s, %s, %s, %s, TRUE)
                    ON CONFLICT (plan_key) DO UPDATE
                        SET name = EXCLUDED.name,
                            price_soles = EXCLUDED.price_soles,
                            credits = EXCLUDED.credits,
                            unlimited_days = EXCLUDED.unlimited_days,
                            is_premium = EXCLUDED.is_premium
                """, seed)

            # 11. Banners
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS banners (
                id SERIAL PRIMARY KEY,
                title VARCHAR(255),
                image_url_desktop VARCHAR(1024) NOT NULL,
                image_url_mobile VARCHAR(1024) NOT NULL,
                target_url VARCHAR(1024),
                is_active BOOLEAN DEFAULT TRUE,
                display_order INT DEFAULT 0,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
            )
            """)

            # 12. Cuentas de Telegram (sesiones)
            # Cada cuenta declara su rol: 'free' (solo consultas gratis),
            # 'premium' (solo @Bitxdatabot) o 'both'. Antes eran dos variables
            # del .env y los bots gratis elegían al azar entre ellas, así que
            # una cuenta caída rompía la mitad de las consultas.
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS telegram_accounts (
                id SERIAL PRIMARY KEY,
                label VARCHAR(160) NOT NULL,
                api_id BIGINT NOT NULL,
                api_hash TEXT NOT NULL,
                session_string TEXT NOT NULL,
                role VARCHAR(20) NOT NULL DEFAULT 'free',
                enabled BOOLEAN NOT NULL DEFAULT TRUE,
                priority INT NOT NULL DEFAULT 100,
                last_checked TIMESTAMP NULL,
                last_status VARCHAR(200),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)
            # `api_hash` se guarda cifrado (AES-256-GCM) desde el endurecimiento
            # de seguridad: 32 caracteres en claro pasan a 83 con el prefijo v1:.
            # El esquema original era VARCHAR(80), así que TODA alta nueva fallaba
            # con "value too long for type character varying(80)" al hacer
            # INSERT, aunque Telegram ya hubiera verificado el código.
            # Se migra aquí, en cada arranque, para que Render y cualquier
            # instalación existente queden al día sin pasos manuales.
            cursor.execute(
                "ALTER TABLE telegram_accounts ALTER COLUMN api_hash TYPE TEXT"
            )
            cursor.execute(
                "ALTER TABLE telegram_accounts ALTER COLUMN label TYPE VARCHAR(160)"
            )

            # ── Seguridad administrativa ──────────────────────────────────
            # Bitácora inmutable: sólo INSERT. No hay UPDATE ni DELETE en el
            # código, así que ni el propietario puede reescribirla desde la app.
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS admin_audit_log (
                id BIGSERIAL PRIMARY KEY,
                actor_user_id INT NULL,
                actor_email VARCHAR(255),
                accion VARCHAR(64) NOT NULL,
                resultado VARCHAR(32) NOT NULL,
                objetivo_user_id INT NULL,
                objetivo_email VARCHAR(255),
                detalle JSONB,
                ip VARCHAR(64),
                user_agent TEXT,
                request_id VARCHAR(64),
                creado_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """)
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_admin_audit_accion
                ON admin_audit_log (accion, creado_at DESC)
            """)
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_admin_audit_actor
                ON admin_audit_log (actor_email, creado_at DESC)
            """)

            # Sesiones revocables: una fila por token emitido (jti).
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS admin_sessions (
                id BIGSERIAL PRIMARY KEY,
                jti VARCHAR(64) NOT NULL UNIQUE,
                user_id INT NOT NULL,
                email VARCHAR(255) NOT NULL,
                creada_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                expira_at TIMESTAMPTZ NOT NULL,
                ip VARCHAR(64),
                user_agent TEXT,
                es_admin BOOLEAN NOT NULL DEFAULT FALSE,
                ultima_vez TIMESTAMPTZ,
                revocada_at TIMESTAMPTZ NULL,
                revocada_por VARCHAR(255) NULL,
                motivo VARCHAR(120) NULL
            )
            """)
            cursor.execute(
                "ALTER TABLE admin_sessions "
                "ADD COLUMN IF NOT EXISTS es_admin BOOLEAN NOT NULL DEFAULT FALSE"
            )
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_admin_sessions_user
                ON admin_sessions (user_id, revocada_at)
            """)

            # Corte de tokens por correo: invalida lo emitido antes de un
            # instante, incluso tokens que nunca llegaron a anotarse. `corte`
            # es epoch en segundos (doble precisión), tal como lo leen y
            # escriben las consultas.
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS token_cutoffs (
                email VARCHAR(255) PRIMARY KEY,
                corte DOUBLE PRECISION NOT NULL,
                actualizado_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """)

            # Secreto TOTP cifrado por administrador.
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS admin_totp (
                user_id INT PRIMARY KEY,
                secret_cifrado TEXT NOT NULL,
                activo BOOLEAN NOT NULL DEFAULT FALSE,
                ultimo_paso BIGINT NULL,
                activado_at TIMESTAMPTZ NULL,
                actualizado_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """)

            # Códigos de recuperación: sólo se guarda su huella SHA-256.
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS admin_recovery_codes (
                id BIGSERIAL PRIMARY KEY,
                user_id INT NOT NULL,
                huella VARCHAR(128) NOT NULL,
                usado_at TIMESTAMPTZ NULL,
                creado_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """)
            cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_admin_recovery_user
                ON admin_recovery_codes (user_id, usado_at)
            """)

            # ── Seguridad: endurecimiento adicional ───────────────────────
            # La bitácora admite INSERT. El trigger existente bloquea UPDATE y
            # DELETE por fila; se añade un trigger para impedir TRUNCATE.
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_admin_audit_request
                    ON admin_audit_log (request_id)
            """)
            try:
                # La base ya tenía este trigger creado manualmente; se asegura
                # también en instalaciones nuevas para que UPDATE/DELETE queden
                # bloqueados por PostgreSQL, no sólo por la interfaz.
                cursor.execute("""
                    CREATE OR REPLACE FUNCTION audit_log_inmutable()
                    RETURNS trigger LANGUAGE plpgsql AS $$
                    BEGIN
                        RAISE EXCEPTION
                            'admin_audit_log es de solo insercion (operacion % bloqueada)', TG_OP;
                    END;
                    $$
                """)
                cursor.execute("DROP TRIGGER IF EXISTS trg_audit_inmutable ON admin_audit_log")
                cursor.execute("""
                    CREATE TRIGGER trg_audit_inmutable
                    BEFORE DELETE OR UPDATE ON admin_audit_log
                    FOR EACH ROW EXECUTE FUNCTION audit_log_inmutable()
                """)
            except Exception as e:
                print(f"Aviso: no se pudo instalar guardia UPDATE/DELETE de auditoría: {e}")
            try:
                cursor.execute("""
                    CREATE OR REPLACE FUNCTION admin_audit_truncate_guard()
                    RETURNS trigger LANGUAGE plpgsql AS $$
                    BEGIN
                        RAISE EXCEPTION 'admin_audit_log es append-only (TRUNCATE bloqueado)';
                    END;
                    $$
                """)
                cursor.execute("""
                    DROP TRIGGER IF EXISTS trg_audit_no_truncate ON admin_audit_log
                """)
                cursor.execute("""
                    CREATE TRIGGER trg_audit_no_truncate
                    BEFORE TRUNCATE ON admin_audit_log
                    FOR EACH STATEMENT EXECUTE FUNCTION admin_audit_truncate_guard()
                """)
            except Exception as e:
                print(f"Aviso: no se pudo instalar guardia de TRUNCATE: {e}")

            # Lista blanca de administradores. El rol `admin` sólo se acepta
            # para un correo presente aquí y nunca puede haber dos filas admin.
            # La autorización del backend sigue exigiendo además ADMIN_EMAILS.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS security_admin_allowlist (
                    email VARCHAR(255) PRIMARY KEY,
                    activo BOOLEAN NOT NULL DEFAULT TRUE,
                    motivo TEXT,
                    creado_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            owner_email = (os.getenv("ADMIN_OWNER_EMAIL") or "isaacvillegas922@gmail.com").strip().lower()
            cursor.execute("""
                INSERT INTO security_admin_allowlist (email, activo, motivo)
                VALUES (%s, TRUE, 'Administrador propietario')
                ON CONFLICT (email) DO NOTHING
            """, (owner_email,))
            try:
                # `connect()` trabaja con autocommit=True. Un SAVEPOINT fuera de
                # una transacción falla y dejaba abortado el resto del setup;
                # aquí abrimos una transacción explícita para los triggers.
                self.conn.autocommit = False
                cursor.execute("""
                    CREATE OR REPLACE FUNCTION enforce_admin_allowlist()
                    RETURNS trigger LANGUAGE plpgsql AS $$
                    BEGIN
                        IF NEW.role = 'admin' THEN
                            IF NOT EXISTS (
                                SELECT 1 FROM security_admin_allowlist
                                 WHERE lower(email) = lower(NEW.email) AND activo
                            ) THEN
                                RAISE EXCEPTION
                                    'Cuenta no autorizada para rol administrador: %', NEW.email
                                    USING ERRCODE = '42501';
                            END IF;
                        END IF;
                        RETURN NEW;
                    END;
                    $$
                """)
                cursor.execute("DROP TRIGGER IF EXISTS trg_users_admin_allowlist ON users")
                cursor.execute("""
                    CREATE TRIGGER trg_users_admin_allowlist
                    BEFORE INSERT OR UPDATE OF role, email ON users
                    FOR EACH ROW EXECUTE FUNCTION enforce_admin_allowlist()
                """)
                cursor.execute("""
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_users_single_admin
                        ON users ((role)) WHERE role = 'admin'
                """)
                self.conn.commit()
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Aviso: guardia de administrador único no instalada: {e}")
            finally:
                try:
                    self.conn.autocommit = True
                except Exception:
                    pass

            # Estado TOTP persistente (fuerza bruta resistente a reinicios).
            cursor.execute("""
                ALTER TABLE admin_totp
                    ADD COLUMN IF NOT EXISTS intentos_fallidos INT NOT NULL DEFAULT 0,
                    ADD COLUMN IF NOT EXISTS bloqueado_hasta TIMESTAMPTZ,
                    ADD COLUMN IF NOT EXISTS ultimo_fallo_at TIMESTAMPTZ
            """)

            # Configuración de seguridad editable desde el panel. Los umbrales
            # viven en JSONB para no mezclar booleanos de features con enteros.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS security_config (
                    key VARCHAR(80) PRIMARY KEY,
                    value JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_by VARCHAR(255)
                )
            """)
            security_defaults = [
                ('test_dni_protection_enabled', False),
                ('banned_query_ban_enabled', True),
                ('abuse_enabled', True),
                ('auto_ban_enabled', True),
                ('abuse_repeat_threshold', 3),
                ('abuse_repeat_window_minutes', 10),
                ('abuse_pattern_window_minutes', 10),
                ('abuse_pattern_min_distinct', 3),
                ('abuse_alert_cooldown_minutes', 30),
                ('admin_fail_autoban_enabled', True),
                ('admin_fail_ban_threshold', 2),
                ('admin_fail_window_minutes', 15),
                ('admin_fail_daily_max', 5),
                ('multi_account_ban_enabled', True),
                ('multi_account_max_per_ip', 3),
                ('multi_account_window_hours', 24),
            ]
            for key, value in security_defaults:
                cursor.execute("""
                    INSERT INTO security_config (key, value)
                    VALUES (%s, %s::jsonb)
                    ON CONFLICT (key) DO NOTHING
                """, (key, json.dumps(value)))

            # Registro persistente de intentos no autorizados a /api/admin/*.
            # Permite contar intentos en el mismo día (hora Perú) y rango de
            # minutos aunque el servidor se reinicie.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS admin_access_attempts (
                    id BIGSERIAL PRIMARY KEY,
                    ip_address VARCHAR(45) NOT NULL,
                    path VARCHAR(400),
                    method VARCHAR(16),
                    status_code INTEGER,
                    user_id INTEGER NULL,
                    user_email VARCHAR(255) NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_admin_access_attempts_ip_time
                    ON admin_access_attempts (ip_address, created_at DESC)
            """)

            # Lista persistente de DNI de prueba.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS test_dni_list (
                    dni VARCHAR(8) PRIMARY KEY,
                    descripcion VARCHAR(255),
                    activo BOOLEAN NOT NULL DEFAULT TRUE,
                    creado_por VARCHAR(255),
                    creado_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                INSERT INTO test_dni_list (dni, descripcion, activo, creado_por)
                VALUES ('44445555', 'DNI de prueba indicado por el propietario', TRUE, 'sistema')
                ON CONFLICT (dni) DO NOTHING
            """)

            # Cuentas explícitamente autorizadas para pruebas con DNI de prueba.
            # No se usa la IP como excepción: varias personas comparten IP.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS security_test_accounts (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    email VARCHAR(255) NOT NULL,
                    activo BOOLEAN NOT NULL DEFAULT TRUE,
                    motivo VARCHAR(255),
                    autorizado_por VARCHAR(255),
                    creado_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)

            # Evidencias de abuso. Nunca se guarda el DNI completo: sólo una
            # versión enmascarada y métricas de la ventana.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS abuse_events (
                    id BIGSERIAL PRIMARY KEY,
                    detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    user_id INTEGER NULL REFERENCES users(id) ON DELETE SET NULL,
                    user_email VARCHAR(255),
                    kind VARCHAR(40) NOT NULL,
                    severity VARCHAR(16) NOT NULL DEFAULT 'media',
                    incident_key VARCHAR(255) NOT NULL UNIQUE,
                    operation_id UUID NULL,
                    query_count INTEGER NOT NULL DEFAULT 0,
                    window_start TIMESTAMPTZ,
                    window_end TIMESTAMPTZ,
                    dni_masked VARCHAR(32),
                    details JSONB,
                    alert_event_id VARCHAR(120),
                    alerted_at TIMESTAMPTZ,
                    status VARCHAR(24) NOT NULL DEFAULT 'alertado',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_abuse_events_user
                    ON abuse_events (user_id, detected_at DESC)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_abuse_events_time
                    ON abuse_events (detected_at DESC)
            """)

            # Outbox de alertas WhatsApp. Se escribe después de confirmar la
            # operación; el worker reintenta y el microservicio deduplica por
            # event_id. Nunca guarda tokens ni código OTP.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS alert_outbox (
                    id BIGSERIAL PRIMARY KEY,
                    event_id VARCHAR(120) NOT NULL UNIQUE,
                    event_type VARCHAR(64) NOT NULL,
                    payload JSONB NOT NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    claimed_at TIMESTAMPTZ,
                    sent_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_alert_outbox_pending
                    ON alert_outbox (status, next_attempt_at)
            """)
            cursor.execute(
                "ALTER TABLE alert_outbox ADD COLUMN IF NOT EXISTS occurred_at TIMESTAMPTZ"
            )

            # ── Historial detallado (3.5) ─────────────────────────────────
            # Se conserva la respuesta real del proveedor y los metadatos de
            # ejecución. Los campos se añaden de forma aditiva.
            cursor.execute("""
                ALTER TABLE search_history
                    ADD COLUMN IF NOT EXISTS result JSONB,
                    ADD COLUMN IF NOT EXISTS response_raw TEXT,
                    ADD COLUMN IF NOT EXISTS query_payload JSONB,
                    ADD COLUMN IF NOT EXISTS bot_username VARCHAR(80),
                    ADD COLUMN IF NOT EXISTS account_label VARCHAR(120),
                    ADD COLUMN IF NOT EXISTS account_id INTEGER,
                    ADD COLUMN IF NOT EXISTS free_search_consumed BOOLEAN NOT NULL DEFAULT FALSE,
                    ADD COLUMN IF NOT EXISTS free_search_kind VARCHAR(24),
                    ADD COLUMN IF NOT EXISTS free_search_remaining INTEGER,
                    ADD COLUMN IF NOT EXISTS free_search_limit INTEGER,
                    ADD COLUMN IF NOT EXISTS geo_country VARCHAR(2),
                    ADD COLUMN IF NOT EXISTS geo_proxy BOOLEAN,
                    ADD COLUMN IF NOT EXISTS geo_hosting BOOLEAN,
                    ADD COLUMN IF NOT EXISTS geo_provider VARCHAR(40),
                    ADD COLUMN IF NOT EXISTS geo_note VARCHAR(200)
            """)
            cursor.execute(
                "ALTER TABLE search_history ALTER COLUMN error_message TYPE TEXT"
            )
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_search_history_bot
                    ON search_history (bot_username, created_at DESC)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_search_history_free
                    ON search_history (free_search_consumed, created_at DESC)
            """)

            # ── Bots ↔ cuentas autorizadas ────────────────────────────────
            # Si un bot no tiene filas aquí se mantiene el comportamiento
            # histórico (todas las cuentas gratuitas habilitadas). En cuanto el
            # panel guarda una selección, el backend usa EXCLUSIVAMENTE esas
            # cuentas para ese bot.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS bot_accounts (
                    bot_username VARCHAR(80) NOT NULL,
                    account_id INTEGER NOT NULL REFERENCES telegram_accounts(id) ON DELETE CASCADE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (bot_username, account_id)
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_bot_accounts_bot
                    ON bot_accounts (bot_username)
            """)

            # ── Búsquedas gratuitas: cuota y reservas ─────────────────────
            # used = consultas exitosas consumidas. Las reservas en curso viven
            # en otra tabla y caducan; así una caída del proceso no bloquea al
            # usuario ni descuenta una búsqueda fallida.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS free_search_usage (
                    subject_type VARCHAR(24) NOT NULL,
                    subject_key VARCHAR(120) NOT NULL,
                    period_key VARCHAR(40) NOT NULL,
                    used INTEGER NOT NULL DEFAULT 0,
                    limit_count INTEGER NOT NULL,
                    window_start TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    window_end TIMESTAMPTZ,
                    blocked_until TIMESTAMPTZ,
                    last_success_at TIMESTAMPTZ,
                    user_id INTEGER,
                    ip VARCHAR(64),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (subject_type, subject_key, period_key)
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS free_search_reservations (
                    id BIGSERIAL PRIMARY KEY,
                    token UUID NOT NULL UNIQUE,
                    subject_type VARCHAR(24) NOT NULL,
                    subject_key VARCHAR(120) NOT NULL,
                    period_key VARCHAR(40) NOT NULL,
                    user_id INTEGER,
                    ip VARCHAR(64),
                    search_type VARCHAR(64),
                    state VARCHAR(16) NOT NULL DEFAULT 'reserved',
                    expires_at TIMESTAMPTZ NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    finalized_at TIMESTAMPTZ
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_free_reservations_subject
                    ON free_search_reservations
                    (subject_type, subject_key, period_key, state, expires_at)
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS ip_account_links (
                    ip VARCHAR(64) NOT NULL,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (ip, user_id)
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_ip_account_links_user
                    ON ip_account_links (user_id, last_seen_at DESC)
            """)

            # ── Geolocalización de IP (caché + auditoría de bloqueos) ─────
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS ip_geo_cache (
                    ip VARCHAR(64) PRIMARY KEY,
                    country_code VARCHAR(2),
                    country VARCHAR(100),
                    is_proxy BOOLEAN,
                    is_hosting BOOLEAN,
                    connection_type VARCHAR(40),
                    provider VARCHAR(40),
                    ok BOOLEAN NOT NULL DEFAULT FALSE,
                    error VARCHAR(200),
                    checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    expires_at TIMESTAMPTZ
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS geo_events (
                    id BIGSERIAL PRIMARY KEY,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    ip VARCHAR(64) NOT NULL,
                    user_id INTEGER,
                    country_code VARCHAR(2),
                    country VARCHAR(100),
                    allowed BOOLEAN,
                    action VARCHAR(32) NOT NULL,
                    reason VARCHAR(300),
                    is_proxy BOOLEAN,
                    is_hosting BOOLEAN,
                    provider VARCHAR(40),
                    user_agent VARCHAR(500)
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_geo_events_time
                    ON geo_events (created_at DESC)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_geo_events_ip
                    ON geo_events (ip, created_at DESC)
            """)

            self.conn.commit()
            cursor.close()
            print("Connected to PostgreSQL and tables initialized.")
        except Exception as err:
            print(f"Error connecting to PostgreSQL: {err}")

    async def disconnect(self):
        if self.conn:
            self.conn.close()

    async def _ensure_connection(self):
        if not self.conn or self.conn.closed:
            await self.connect()
        else:
            try:
                with self.conn.cursor() as cur:
                    cur.execute("SELECT 1")
            except Exception as e:
                print(f"Ping failed, reconnecting: {e}")
                await self.connect()

    # --- System Settings Methods ---
    async def get_all_settings(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT setting_key, setting_value, label FROM system_settings ORDER BY label ASC")
            res = cursor.fetchall()
            cursor.close()
            # Convert to dictionary for easy frontend parsing
            settings_dict = {}
            for r in res:
                settings_dict[r['setting_key']] = {
                    'value': r['setting_value'],
                    'label': r['label']
                }
            return settings_dict
        except Exception as e:
            print(f"Error get_all_settings: {e}")
            return {}

    async def update_user_role(self, user_id, role):
        """
        Cambia el rol de una cuenta.

        Sólo se acepta uno de los roles conocidos: `role` viaja desde el panel
        y un valor arbitrario dejaría cuentas en estados que el resto del
        código no contempla.
        """
        if role not in ('user', 'admin'):
            return False
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "UPDATE users SET role = %s WHERE id = %s", (role, int(user_id))
            )
            afectadas = cursor.rowcount
            self.conn.commit()
            return afectadas == 1
        except Exception as e:
            self.conn.rollback()
            print(f"Error update_user_role: {e}")
            return False
        finally:
            cursor.close()

    async def get_setting(self, key):
        """Valor actual de una clave de configuración (None si no existe)."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT setting_value FROM system_settings WHERE setting_key = %s", (key,)
            )
            fila = cursor.fetchone()
            cursor.close()
            return fila['setting_value'] if fila else None
        except Exception as e:
            print(f"Error get_setting: {e}")
            return None

    async def update_setting(self, key, value):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT INTO system_settings (setting_key, setting_value, label) 
                VALUES (%s, %s, %s) 
                ON CONFLICT (setting_key) DO UPDATE 
                SET setting_value = EXCLUDED.setting_value, updated_at = CURRENT_TIMESTAMP
            """, (key, value, key))
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error update_setting: {e}")
            return False

    # --- DNI Cache Methods ---
    async def get_dni(self, dni):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT data FROM personas WHERE dni = %s", (dni,))
            result = cursor.fetchone()
            cursor.close()
            if result:
                data = result['data']
                return data if isinstance(data, dict) else json.loads(data)
            return None
        except Exception: return None
    async def save_dni(self, dni, data):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            json_data = json.dumps(data)
            cursor.execute("""
            INSERT INTO personas (dni, data) VALUES (%s, %s) 
            ON CONFLICT (dni) DO UPDATE SET data = EXCLUDED.data
            """, (dni, json_data))
            self.conn.commit()
            cursor.close()
        except Exception as e: print(f"Error save_dni: {e}")

    # --- User Methods ---
    async def try_give_daily_credit(self, user_id):
        """
        Bono diario: 1 vez cada 24h y solo con el saldo a CERO.

        Reglas (todas en el mismo UPDATE condicional, atómicas):
        - `credits = 0`: si no, el usuario no recibe el bono.
        - nunca en premium/ilimitado.
        - pasadas 24h desde el último bono (`last_daily_credit`).
        - pasadas 24h desde el último uso premium (`last_premium_search`), con
          margen de un minuto porque `deduct_credits` sella
          last_premium_search = NOW() al dejar el saldo en 0.

        Antes la condición era `credits = 0 AND (last_premium_search IS NULL OR
        last_premium_search < now - 24h)` y NO miraba last_daily_credit: cada
        consulta con el saldo a 0 (o el simple refresco de /api/auth/me)
        regalaba el bono entero, sin límite diario real, y el bono se podía
        encadenar dejando siempre el saldo a 0.
        """
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            
            # Fetch the dynamic daily reward amount
            daily_reward_cost = await self.get_cost_for_option('daily_reward')
            daily_credits = daily_reward_cost if daily_reward_cost is not None else 5
            try:
                daily_credits = max(0, int(daily_credits))
            except (TypeError, ValueError):
                daily_credits = 5
            
            cursor.execute("""
                UPDATE users 
                SET credits = %s, last_daily_credit = CURRENT_TIMESTAMP
                WHERE id = %s 
                  AND COALESCE(is_premium, FALSE) = FALSE
                  AND (unlimited_until IS NULL OR unlimited_until <= CURRENT_TIMESTAMP)
                  AND credits = 0 
                  AND (last_daily_credit IS NULL OR last_daily_credit < CURRENT_TIMESTAMP - INTERVAL '24 hours')
                  AND (last_premium_search IS NULL OR last_premium_search < CURRENT_TIMESTAMP - INTERVAL '24 hours 1 minute')
            """, (daily_credits, user_id))
            
            rows = cursor.rowcount
            if rows > 0 and daily_credits > 0:
                cursor.execute("""
                    INSERT INTO credit_log (user_id, amount, reason, admin_email)
                    VALUES (%s, %s, %s, %s)
                """, (user_id, daily_credits, "Bono recarga 24h", "sistema"))
            
            self.conn.commit()
            cursor.close()
            return rows > 0
        except Exception as e:
            print(f"Error try_give_daily_credit: {e}")
            return False

    async def check_premium_eligibility(self, user_id):
        """Returns (is_eligible, remaining_time_str)"""
        # First, try to top up if applicable
        await self.try_give_daily_credit(user_id)

        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT is_premium, credits, last_daily_credit FROM users WHERE id = %s", (user_id,))
            user = cursor.fetchone()
            cursor.close()
            
            if not user: return False, "Usuario no encontrado"
            
            if user['is_premium']: return True, None # Unlimited

            credits = user.get('credits', 0)
            if credits > 0:
                return True, "credit"

            # If 0 credits, calculate remaining time for next gift
            last_gift = user.get('last_daily_credit')
            
            if not last_gift:
                # Should have been given by try_give_daily_credit if null? 
                # If we are here, something weird, or maybe just logic timing.
                # Assuming if null and 0 credits, we should have given it.
                # But if try_give... failed or conditions met?
                return False, "24h (Error lógica)"
            
            # Calculate Wait Time
            elapsed = get_now_lima().replace(tzinfo=None) - last_gift
            if elapsed < timedelta(hours=24):
                remaining = timedelta(hours=24) - elapsed
                hours, remainder = divmod(remaining.seconds, 3600)
                minutes, _ = divmod(remainder, 60)
                return False, f"{hours}h {minutes}m"
            
            # If > 24h but still 0 (maybe try_give didn't run effectively? re-run?)
            return False, "Recarga la página..."
            
        except Exception as e:
            return False, str(e)

    async def mark_premium_usage(self, user_id, usage_type="daily"):
        """
        Deducts 1 credit if available and updates timestamp.
        """
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            
            # 1. Try to deduct credit first
            cursor.execute("UPDATE users SET credits = credits - 1, last_premium_search = NOW() WHERE id = %s AND credits > 0", (user_id,))
            if cursor.rowcount > 0:
                self.conn.commit()
                cursor.close()
                return True # Credit used
            
            # 2. If no credit deducted, it must be daily free usage (though try_give should have given 1 credit before this if eligible)
            # But just in case, update timestamp.
            cursor.execute("UPDATE users SET last_premium_search = NOW() WHERE id = %s", (user_id,))
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error mark_premium_usage: {e}")
            return False

    async def add_credits(self, user_id, amount):
        """
        Admin: suma créditos a un usuario.

        Devuelve False si no hay usuario o si `amount` no es un entero
        positivo. Antes `credits + %s` aceptaba negativos (un "añadir" podía
        vaciar el saldo) y no comprobaba que el usuario existiera, pero el
        endpoint respondía "Credits added successfully" igualmente.
        """
        # `int()` a secas truncaba 1.5 → 1 y aceptaba `True` como 1 crédito.
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            return False
        if isinstance(amount, float) and not amount.is_integer():
            return False
        amount = int(amount)
        if amount <= 0 or amount > MAX_CREDIT_GRANT:
            return False
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "UPDATE users SET credits = credits + %s WHERE id = %s AND credits + %s <= %s",
                (amount, user_id, amount, MAX_CREDIT_BALANCE)
            )
            ok = cursor.rowcount == 1
            self.conn.commit()
            cursor.close()
            return ok
        except Exception:
            return False

    async def get_credit_log(self, user_id, limit=50):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                SELECT id, amount, reason, admin_email, created_at
                FROM credit_log
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT %s
            """, (user_id, limit))
            res = cursor.fetchall()
            cursor.close()
            for r in res:
                if isinstance(r['created_at'], datetime):
                    r['created_at'] = r['created_at'].isoformat()
            return res
        except Exception as e:
            print(f"Error get_credit_log: {e}")
            return []

    async def get_user_by_email(self, email):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
            user = cursor.fetchone()
            cursor.close()
            return user
        except Exception: return None

    async def create_user(self, email, password_hash, full_name, ip_address=None, verification_code=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            
            # Expiry: Now + 15 mins
            expires = None
            if verification_code:
                expires = get_now_lima().replace(tzinfo=None) + timedelta(minutes=15)
            
            is_verified = False if verification_code else True

            cursor.execute("""
            INSERT INTO users (email, password_hash, full_name, last_ip, role, status, verification_code, verification_expires, is_verified)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """, (email, password_hash, full_name, ip_address, 'user', 'active', verification_code, expires, is_verified))
            self.conn.commit()
            user_id = cursor.fetchone()['id']
            cursor.close()
            return await self.get_user_by_id(user_id)
        except Exception as e:
            print(f"Error create_user: {e}")
            return None
            
    async def verify_user_otp(self, email, code):
        await self._ensure_connection()
        try:
            user = await self.get_user_by_email(email)
            if not user: return False, "Usuario no encontrado"
            
            # If already verified, return success? Or specific message?
            if user['is_verified']: return True, "Ya verificado"
            
            if not user['verification_code'] or user['verification_code'] != code:
                return False, "Código incorrecto"
                
            if user['verification_expires'] and user['verification_expires'] < get_now_lima().replace(tzinfo=None):
                return False, "Código expirado"
            
            cursor = self.conn.cursor()
            cursor.execute("""
                UPDATE users 
                SET is_verified = TRUE, verification_code = NULL, verification_expires = NULL 
                WHERE id = %s
            """, (user['id'],))
            self.conn.commit()
            cursor.close()
            return True, "Verificado correctamente"
        except Exception as e:
            return False, str(e)

    async def get_user_by_id(self, user_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))
            user = cursor.fetchone()
            cursor.close()
            return user
        except Exception: return None

    async def create_firebase_user(self, email, firebase_uid, full_name, avatar_url, ip_address=None):
        await self._ensure_connection()
        try:
            # Check if exists by email first (link accounts logic simplification)
            existing = await self.get_user_by_email(email)
            if existing:
                # Update firebase_uid (google_id column) if missing, update avatar, last_ip, and ensure verified
                cursor = self.conn.cursor()
                cursor.execute("""
                UPDATE users SET google_id = %s, avatar_url = %s, last_ip = %s, is_verified = TRUE 
                WHERE id = %s
                """, (firebase_uid, avatar_url, ip_address, existing['id']))
                self.conn.commit()
                cursor.close()
                return await self.get_user_by_id(existing['id'])
            
            # Create new
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
            INSERT INTO users (email, google_id, full_name, avatar_url, last_ip, role, status, is_verified, created_at)
            VALUES (%s, %s, %s, %s, %s, 'user', 'active', TRUE, CURRENT_TIMESTAMP)
            RETURNING id
            """, (email, firebase_uid, full_name, avatar_url, ip_address))
            self.conn.commit()
            user_id = cursor.fetchone()['id']
            cursor.close()
            return await self.get_user_by_id(user_id)
        except Exception as e:
            print(f"Error create_firebase_user: {e}")
            return None

    # --- Referral & Promo Methods ---
    async def get_or_create_referral_code(self, user_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("SELECT referral_code FROM users WHERE id = %s", (user_id,))
            res = cursor.fetchone()
            if res and res[0]:
                cursor.close()
                return res[0]
            
            import secrets
            import string
            alphabet = string.ascii_uppercase + string.digits
            # Generate code until unique
            for _ in range(5):
                code = ''.join(secrets.choice(alphabet) for i in range(8))
                try:
                    cursor.execute("UPDATE users SET referral_code = %s WHERE id = %s", (code, user_id))
                    self.conn.commit()
                    cursor.close()
                    return code
                except Exception:
                    self.conn.rollback()
            cursor.close()
            return None
        except Exception as e:
            print(f"Error get_or_create_referral_code: {e}")
            return None

    async def get_user_by_referral_code(self, code):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT * FROM users WHERE referral_code = %s", (code,))
            user = cursor.fetchone()
            cursor.close()
            return user
        except Exception: return None

    async def process_referral(self, new_user_id, referral_code):
        """
        Bono de referidos: +15 al que invita, +10 al invitado.

        Solo se paga UNA vez por usuario invitado (no premium, no ya referido)
        y nunca a quien tiene el rol admin. `main.firebase_login` ya solo lo
        llama para usuarios nuevos, pero el candado vive aquí para que ningún
        otro camino (o un reintento) pueda repetir el bono.
        """
        if not referral_code: return False
        await self._ensure_connection()
        try:
            referrer = await self.get_user_by_referral_code(referral_code)
            if not referrer or referrer['id'] == new_user_id:
                return False
            if str(referrer.get('role') or '').lower() == 'admin':
                return False

            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT referred_by, COALESCE(is_premium, FALSE) AS is_premium, role "
                "FROM users WHERE id = %s",
                (new_user_id,)
            )
            invitado = cursor.fetchone()
            if not invitado or invitado.get('referred_by'):
                cursor.close()
                return False
            if str(invitado.get('role') or '').lower() == 'admin':
                cursor.close()
                return False

            # La marca del referido va primero: si algo falla después, el
            # ROLLBACK evita pagar dos veces el mismo alta.
            cursor.execute("UPDATE users SET referred_by = %s WHERE id = %s AND referred_by IS NULL",
                           (referrer['id'], new_user_id))
            if cursor.rowcount != 1:
                self.conn.rollback()
                cursor.close()
                return False
            cursor.execute("UPDATE users SET credits = credits + 15 WHERE id = %s", (referrer['id'],))
            cursor.execute("UPDATE users SET credits = credits + 10 WHERE id = %s", (new_user_id,))
            
            # Log for referrer
            cursor.execute("""
                INSERT INTO credit_log (user_id, amount, reason, admin_email)
                VALUES (%s, %s, %s, %s)
            """, (referrer['id'], 15, f"Bono por referir usuario", "sistema"))
            
            # Log for referred user
            cursor.execute("""
                INSERT INTO credit_log (user_id, amount, reason, admin_email)
                VALUES (%s, %s, %s, %s)
            """, (new_user_id, 10, f"Bono por usar código de referido", "sistema"))
            
            self.conn.commit()
            cursor.close()
            
            # Assuming log_credit_change exists (we will call it from main.py if not, but database.py might have it)
            return True, referrer['id']
        except Exception as e:
            try:
                self.conn.rollback()
            except Exception:
                pass
            print(f"Error process_referral: {e}")
            return False, None

    async def get_referred_users(self, user_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            # Retrieve referred users.
            cursor.execute("""
                SELECT id, full_name, email, created_at 
                FROM users 
                WHERE referred_by = %s 
                ORDER BY created_at DESC
            """, (user_id,))
            res = cursor.fetchall()
            cursor.close()
            # Convert datetime to ISO format string so FastAPI can serialize it
            for row in res:
                if 'created_at' in row and row['created_at']:
                    row['created_at'] = row['created_at'].isoformat()
            return res
        except Exception as e:
            print(f"Error get_referred_users: {e}")
            return []

    async def create_promo_request(self, user_id, tiktok_username, video_url):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT INTO promo_requests (user_id, tiktok_username, video_url) 
                VALUES (%s, %s, %s)
            """, (user_id, tiktok_username, video_url))
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error create_promo_request: {e}")
            return False

    async def get_all_promo_requests(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                SELECT p.*, u.email, u.full_name 
                FROM promo_requests p
                JOIN users u ON p.user_id = u.id
                ORDER BY p.created_at DESC
            """)
            res = cursor.fetchall()
            cursor.close()
            for r in res:
                r['created_at'] = iso(r['created_at'])
                r['reviewed_at'] = iso(r['reviewed_at'])
            return res
        except Exception: return []

    async def update_promo_request_status(self, req_id, status, admin_id):
        """
        Cambia el estado de una solicitud de promo.

        Solo sale de 'pending': devuelve el user_id si la transición ocurrió y
        None si no (inexistente o ya revisada). Esa condición es la que impide
        regalar varias veces el bono de 5 días al reintentar "Aprobar".
        """
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                UPDATE promo_requests 
                SET status = %s, reviewed_by = %s, reviewed_at = CURRENT_TIMESTAMP 
                WHERE id = %s AND COALESCE(status, 'pending') = 'pending'
                RETURNING user_id
            """, (status, admin_id, req_id))
            res = cursor.fetchone()
            self.conn.commit()
            cursor.close()
            return res['user_id'] if res else None
        except Exception:
            return None

    async def get_promo_history(self, user_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                SELECT * FROM promo_requests 
                WHERE user_id = %s 
                ORDER BY created_at DESC
            """, (user_id,))
            res = cursor.fetchall()
            cursor.close()
            for r in res:
                r['created_at'] = iso(r['created_at'])
                r['reviewed_at'] = iso(r['reviewed_at'])
            return res
        except Exception: return []

    async def acknowledge_promo(self, req_id, user_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                UPDATE promo_requests 
                SET user_notified = TRUE 
                WHERE id = %s AND user_id = %s
            """, (req_id, user_id))
            self.conn.commit()
            cursor.close()
            return True
        except Exception: return False

    # --- History Methods ---
    async def log_search(self, user_id, term, type, ip, device=None, browser=None,
                         os=None, user_agent=None, status='completed', provider=None,
                         operation_id=None, error_code=None, error_message=None,
                         duration_ms=None, attempted=True, result=None,
                         response_raw=None, query_payload=None, bot_username=None,
                         account_label=None, account_id=None,
                         free_search_consumed=False, free_search_kind=None,
                         free_search_remaining=None, free_search_limit=None,
                         geo_country=None, geo_proxy=None, geo_hosting=None,
                         geo_provider=None, geo_note=None):
        """Registra una consulta y devuelve su id (o None si no se guardó).

        Un fallo de base de datos ya no se silencia: se anota en stdout para
        poder diagnosticarlo. `operation_id` es único para que un reintento
        idempotente de la misma consulta no duplique el historial.
        """
        await self._ensure_connection()
        cursor = None
        try:
            term = (str(term) if term is not None else '')[:255]
            search_type = (str(type) if type is not None else 'desconocido')[:64]
            status = (str(status) if status is not None else 'completed')[:20]
            provider = (str(provider)[:80] if provider else None)
            error_code = (str(error_code)[:64] if error_code else None)
            error_message = (str(error_message)[:4000] if error_message else None)
            if response_raw is not None:
                response_raw = str(response_raw)[:200_000]
            cursor = self.conn.cursor()
            cursor.execute("""
            INSERT INTO search_history
                (user_id, search_term, search_type, ip_address, device, browser, os,
                 user_agent, status, provider, operation_id, error_code, error_message,
                 duration_ms, attempted, result, response_raw, query_payload,
                 bot_username, account_label, account_id,
                 free_search_consumed, free_search_kind, free_search_remaining,
                 free_search_limit, geo_country, geo_proxy, geo_hosting, geo_provider,
                 geo_note)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s::jsonb, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s)
            ON CONFLICT (operation_id) DO NOTHING
            RETURNING id
            """, (user_id, term, search_type, ip, device, browser, os, user_agent,
                  status, provider, operation_id, error_code, error_message,
                  int(duration_ms) if duration_ms is not None else None, bool(attempted),
                  json.dumps(result, default=str) if result is not None else None,
                  response_raw,
                  json.dumps(query_payload, default=str) if query_payload is not None else None,
                  bot_username, account_label, account_id,
                  bool(free_search_consumed), free_search_kind,
                  free_search_remaining, free_search_limit,
                  geo_country, geo_proxy, geo_hosting, geo_provider, geo_note))
            row = cursor.fetchone()
            self.conn.commit()
            return row[0] if row else None
        except Exception as e:
            try:
                self.conn.rollback()
            except Exception:
                pass
            print(f"[HISTORIAL] no se pudo guardar consulta user_id={user_id} tipo={type}: {e}")
            return None
        finally:
            if cursor:
                cursor.close()

    # --- Incidentes de consultas (error_incidents) ---
    async def save_error_incident(self, record: dict) -> bool:
        """Guarda un incidente estructurado. Un duplicado (dedupe_key) se ignora."""
        await self._ensure_connection()
        cursor = None
        try:
            payload = json.dumps(record, default=str, ensure_ascii=False)
            req = record.get('request') or {}
            bots = record.get('bots') or {}
            err = record.get('error') or {}
            res = record.get('resultado') or {}
            flags = res.get('flags') or {}
            outcome = 'no_results' if flags.get('no_results') else (
                'cancelled' if flags.get('cancelled') else (
                    'unexpected_response' if flags.get('unexpected_response') else (
                        'blocked' if flags.get('blocked') else (
                            'invalid_input' if flags.get('invalid_input') else (
                                'technical_failure' if flags.get('technical_failure') else 'other'
                            )
                        )
                    )
                )
            )
            created = record.get('timestamp')
            try:
                created_dt = datetime.fromisoformat(str(created).replace('Z', '+00:00'))
            except Exception:
                created_dt = datetime.now(timezone.utc)
            dedupe_key = str(record.get('dedupe_key') or record.get('incident_id') or '')[:500]
            incident_id = str(record.get('incident_id'))
            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT INTO error_incidents
                    (incident_id, dedupe_key, created_at, correlation_id, module,
                     query_type, bot, source, outcome, status_code, payload)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                ON CONFLICT (dedupe_key) DO NOTHING
                RETURNING incident_id
            """, (
                incident_id, dedupe_key, created_dt,
                str(record.get('correlation_id') or '')[:160] or None,
                str(req.get('modulo') or '')[:64] or None,
                str(req.get('tipo_consulta') or '')[:64] or None,
                str(bots.get('bot_final') or bots.get('servicio') or '')[:120] or None,
                str(err.get('generado_por') or '')[:40] or None,
                outcome[:40],
                err.get('http_status'),
                payload,
            ))
            cursor.fetchone()
            return True
        except Exception as e:
            try:
                self.conn.rollback()
            except Exception:
                pass
            print(f"[ERROR_INCIDENTS] no se pudo guardar en BD: {e}")
            return False
        finally:
            if cursor:
                cursor.close()

    async def fetch_error_incidents(self, desde=None, hasta=None, limit=None, offset=None):
        """Devuelve los payloads de incidentes en orden descendente."""
        await self._ensure_connection()
        cursor = None
        try:
            condiciones = []
            params = []
            if desde is not None:
                condiciones.append("created_at >= %s")
                params.append(desde)
            if hasta is not None:
                condiciones.append("created_at <= %s")
                params.append(hasta)
            where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
            sql = f"SELECT payload FROM error_incidents {where} ORDER BY created_at DESC"
            if limit is not None:
                sql += " LIMIT %s OFFSET %s"
                params.extend([int(limit), int(offset or 0)])
            cursor = self.conn.cursor()
            cursor.execute(sql, tuple(params))
            filas = cursor.fetchall() or []
            salida = []
            for fila in filas:
                valor = fila[0]
                if isinstance(valor, dict):
                    salida.append(valor)
                elif isinstance(valor, str):
                    try:
                        salida.append(json.loads(valor))
                    except Exception:
                        continue
            return salida
        except Exception as e:
            print(f"[ERROR_INCIDENTS] no se pudo leer de BD: {e}")
            return []
        finally:
            if cursor:
                cursor.close()

    async def delete_error_incidents_before(self, cutoff) -> int:
        """Borra incidentes anteriores al corte. Devuelve filas eliminadas."""
        await self._ensure_connection()
        cursor = None
        try:
            cursor = self.conn.cursor()
            cursor.execute("DELETE FROM error_incidents WHERE created_at < %s", (cutoff,))
            return int(cursor.rowcount or 0)
        except Exception as e:
            try:
                self.conn.rollback()
            except Exception:
                pass
            print(f"[ERROR_INCIDENTS] no se pudo purgar la BD: {e}")
            return 0
        finally:
            if cursor:
                cursor.close()

    async def get_user_history(self, user_id, limit=50, search_type=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            if search_type:
                cursor.execute("""
                SELECT id, search_term, search_type, ip_address, device, browser, os,
                       status, operation_id, error_code, error_message, duration_ms,
                       free_search_consumed,
                       free_search_kind, free_search_remaining, free_search_limit,
                       created_at
                FROM search_history
                WHERE user_id = %s AND search_type = %s
                ORDER BY created_at DESC LIMIT %s
                """, (user_id, search_type, limit))
            else:
                cursor.execute("""
                SELECT id, search_term, search_type, ip_address, device, browser, os,
                       status, operation_id, error_code, error_message, duration_ms,
                       free_search_consumed,
                       free_search_kind, free_search_remaining, free_search_limit,
                       created_at
                FROM search_history
                WHERE user_id = %s
                ORDER BY created_at DESC LIMIT %s
                """, (user_id, limit))
            res = cursor.fetchall()
            cursor.close()
            for r in res:
                r['created_at'] = iso(r['created_at'])
            return res
        except Exception: return []

    async def get_user_history_page(self, user_id, limit=20, offset=0, search_type=None,
                                    q=None, status=None, search_types=None):
        """Historial paginado del usuario (total real para la interfaz)."""
        await self._ensure_connection()
        limit = max(1, min(int(limit or 20), 100))
        offset = max(0, int(offset or 0))
        condiciones = ["user_id = %s"]
        params = [user_id]
        if search_type:
            condiciones.append("search_type = %s")
            params.append(search_type)
        if search_types:
            condiciones.append("search_type = ANY(%s)")
            params.append(list(search_types))
        if status:
            condiciones.append("status = %s")
            params.append(status)
        if q:
            condiciones.append("(search_term ILIKE %s OR search_type ILIKE %s)")
            like = f"%{q[:100]}%"
            params.extend([like, like])
        where = " AND ".join(condiciones)
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(f"SELECT COUNT(*) AS total FROM search_history WHERE {where}", tuple(params))
            total = int(cursor.fetchone()["total"] or 0)
            cursor.execute(f"""
                SELECT id, search_term, search_type, ip_address, device, browser, os,
                       status, operation_id, error_code, error_message, duration_ms,
                       free_search_consumed,
                       free_search_kind, free_search_remaining, free_search_limit,
                       created_at
                FROM search_history
                WHERE {where}
                ORDER BY created_at DESC, id DESC
                LIMIT %s OFFSET %s
            """, tuple(params + [limit, offset]))
            filas = cursor.fetchall()
            cursor.close()
            for fila in filas:
                if isinstance(fila.get("created_at"), datetime):
                    fila["created_at"] = iso(fila["created_at"])
                if fila.get("operation_id") is not None:
                    fila["operation_id"] = str(fila["operation_id"])
            return {"items": filas, "total": total, "limit": limit, "offset": offset}
        except Exception as e:
            print(f"Error get_user_history_page: {e}")
            return {"items": [], "total": 0, "limit": limit, "offset": offset}

    # --- Admin Methods ---

    async def get_admin_emails(self):
        """Returns a list of emails for all users with admin role."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT email FROM users WHERE role = 'admin'")
            rows = cursor.fetchall()
            cursor.close()
            return [row['email'] for row in rows if row.get('email')]
        except Exception as e:
            print(f"Error fetching admin emails: {e}")
            return []
    
    # --- Email outbox -------------------------------------------------
    async def enqueue_email(self, event_key, event_type, recipient, payload, purchase_id=None):
        """Encola un correo una sola vez por event_key.

        Devuelve True sólo cuando la fila es nueva. Un reintento de la misma
        compra nunca vuelve a encolar el aviso.
        """
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT INTO email_outbox
                    (event_key, event_type, purchase_id, recipient, payload)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (event_key) DO NOTHING
            """, (event_key, event_type, purchase_id, recipient, json.dumps(payload, default=str)))
            creada = cursor.rowcount == 1
            cursor.close()
            return creada
        except Exception as e:
            print(f"Error enqueue_email: {e}")
            return False

    async def claim_pending_emails(self, limit=10):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                UPDATE email_outbox
                SET status = 'pending', claimed_at = NULL
                WHERE status = 'sending'
                  AND claimed_at < CURRENT_TIMESTAMP - INTERVAL '10 minutes'
            """)
            cursor.execute("""
                UPDATE email_outbox
                SET status = 'sending', attempts = attempts + 1,
                    claimed_at = CURRENT_TIMESTAMP
                WHERE id IN (
                    SELECT id FROM email_outbox
                    WHERE status = 'pending'
                      AND next_attempt_at <= CURRENT_TIMESTAMP
                    ORDER BY id ASC
                    LIMIT %s
                    FOR UPDATE SKIP LOCKED
                )
                RETURNING *
            """, (limit,))
            filas = cursor.fetchall()
            cursor.close()
            return filas
        except Exception as e:
            print(f"Error claim_pending_emails: {e}")
            return []

    async def mark_email_sent(self, email_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                UPDATE email_outbox
                SET status = 'sent', sent_at = CURRENT_TIMESTAMP,
                    last_error = NULL, claimed_at = NULL
                WHERE id = %s
            """, (email_id,))
            cursor.close()
            return True
        except Exception as e:
            print(f"Error mark_email_sent: {e}")
            return False

    async def mark_email_failed(self, email_id, error, attempts, max_attempts=5):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            if attempts >= max_attempts:
                cursor.execute("""
                    UPDATE email_outbox
                    SET status = 'failed', last_error = %s, claimed_at = NULL
                    WHERE id = %s
                """, (str(error)[:2000], email_id))
            else:
                minutos = min(60, 1 * (3 ** max(0, attempts - 1)))
                cursor.execute("""
                    UPDATE email_outbox
                    SET status = 'pending', last_error = %s, claimed_at = NULL,
                        next_attempt_at = CURRENT_TIMESTAMP + INTERVAL '1 minute' * %s
                    WHERE id = %s
                """, (str(error)[:2000], minutos, email_id))
            cursor.close()
            return True
        except Exception as e:
            print(f"Error mark_email_failed: {e}")
            return False

    async def get_email_outbox(self, limit=30):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                SELECT id, event_key, event_type, purchase_id, recipient,
                       status, attempts, last_error, next_attempt_at, sent_at, created_at
                FROM email_outbox
                ORDER BY id DESC LIMIT %s
            """, (limit,))
            filas = cursor.fetchall()
            cursor.close()
            for fila in filas:
                for campo in ('next_attempt_at', 'sent_at', 'created_at'):
                    if fila.get(campo):
                        fila[campo] = iso(fila[campo])
            return filas
        except Exception as e:
            print(f"Error get_email_outbox: {e}")
            return []

    # --- Query recovery -----------------------------------------------
    async def begin_query_operation(self, query_id, user_id, method, path):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                DELETE FROM query_operations
                WHERE created_at < CURRENT_TIMESTAMP - INTERVAL '24 hours'
            """)
            cursor.execute("""
                INSERT INTO query_operations (id, user_id, method, path)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                RETURNING *
            """, (str(query_id), user_id, method, path))
            nueva = cursor.fetchone()
            if nueva:
                cursor.close()
                return "nueva", nueva
            cursor.execute("SELECT * FROM query_operations WHERE id = %s", (str(query_id),))
            existente = cursor.fetchone()
            cursor.close()
            return "existente", existente
        except Exception as e:
            print(f"Error begin_query_operation: {e}")
            return "error", None

    async def complete_query_operation(self, query_id, status_code, body, content_type, headers):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                UPDATE query_operations
                SET status = 'completed', response_status = %s,
                    response_body = %s, content_type = %s,
                    response_headers = %s, updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            """, (
                status_code, psycopg2.Binary(body or b''), content_type,
                json.dumps(headers or {}), str(query_id)
            ))
            cursor.close()
            return True
        except Exception as e:
            print(f"Error complete_query_operation: {e}")
            return False

    async def fail_query_operation(self, query_id, error):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                UPDATE query_operations
                SET status = 'failed', error_message = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            """, (str(error)[:2000], str(query_id)))
            cursor.close()
            return True
        except Exception as e:
            print(f"Error fail_query_operation: {e}")
            return False

    async def get_query_operation(self, query_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT * FROM query_operations WHERE id = %s", (str(query_id),))
            fila = cursor.fetchone()
            cursor.close()
            return fila
        except Exception as e:
            print(f"Error get_query_operation: {e}")
            return None

    async def delete_query_operation(self, query_id):
        """Elimina una operación que no debe reutilizarse (401/403)."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("DELETE FROM query_operations WHERE id = %s", (str(query_id),))
            cursor.close()
            return True
        except Exception as e:
            print(f"Error delete_query_operation: {e}")
            return False

    async def expire_stale_query_operation(self, query_id):
        """Marca como fallida una operación abandonada hace más de 10 minutos."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                UPDATE query_operations
                SET status = 'failed',
                    error_message = 'La consulta se interrumpió antes de terminar.',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s AND status = 'processing'
                  AND updated_at < CURRENT_TIMESTAMP - INTERVAL '10 minutes'
                RETURNING id
            """, (str(query_id),))
            fila = cursor.fetchone()
            cursor.close()
            return bool(fila)
        except Exception as e:
            print(f"Error expire_stale_query_operation: {e}")
            return False

    async def get_total_stats(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            
            cursor.execute("SELECT COUNT(*) as count FROM users")
            total_users = cursor.fetchone()['count']
            
            # La tabla correcta es search_history según el esquema
            cursor.execute("SELECT COUNT(*) as count FROM search_history")
            total_searches = cursor.fetchone()['count']
            
            # Consultas de hoy
            cursor.execute("SELECT COUNT(*) as count FROM search_history WHERE DATE(created_at AT TIME ZONE 'UTC' AT TIME ZONE 'America/Lima') = CURRENT_DATE")
            today_searches = cursor.fetchone()['count']
            
            # Ingresos totales
            cursor.execute("SELECT SUM(amount_soles) as total FROM credit_purchases WHERE status = 'approved'")
            row = cursor.fetchone()
            total_revenue = float(row['total']) if row and row['total'] else 0.0
            
            # Planes vendidos
            cursor.execute("SELECT COUNT(*) as count FROM credit_purchases WHERE status = 'approved'")
            total_purchases = cursor.fetchone()['count']
            
            # En PostgreSQL se usa TRUE para booleanos
            cursor.execute("SELECT COUNT(*) as count FROM users WHERE is_premium = TRUE")
            premium_users = cursor.fetchone()['count']
            
            cursor.close()
            return {
                "total_users": total_users,
                "total_searches": total_searches,
                "premium_users": premium_users,
                "today_searches": today_searches,
                "total_revenue": total_revenue,
                "total_purchases": total_purchases
            }
        except Exception as e: 
            print(f"Error get_total_stats: {e}")
            return {"total_users": 0, "total_searches": 0, "premium_users": 0, "today_searches": 0, "total_revenue": 0, "total_purchases": 0}

    async def get_daily_searches(self, limit=7):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
            SELECT DATE(created_at) as date, COUNT(*) as count 
            FROM search_history 
            GROUP BY DATE(created_at) 
            ORDER BY date DESC LIMIT %s
            """, (limit,))
            res = cursor.fetchall()
            cursor.close()
            return res
        except Exception: return []

    async def get_all_users(self, limit=50, offset=0, busqueda="", filtro="todos"):
        """
        Usuarios paginados, con búsqueda y filtros aplicados en la base de datos.

        Antes el panel filtraba solo los ~50 usuarios ya cargados: buscar a
        alguien de la página 4 no devolvía nada aunque existiera. Ahora la
        búsqueda y los filtros van en el WHERE.

        Args:
            limit:    tamaño de página.
            offset:   desplazamiento.
            busqueda: texto a buscar en nombre o correo (case-insensitive).
            filtro:   'todos' | 'premium' | 'admin' | 'banned'.
        """
        await self._ensure_connection()
        try:
            cond = []
            params = []
            if busqueda:
                cond.append("(full_name ILIKE %s OR email ILIKE %s)")
                patron = f"%{busqueda}%"
                params.extend([patron, patron])
            if filtro == "premium":
                cond.append("is_premium = TRUE")
            elif filtro == "admin":
                cond.append("role = 'admin'")
            elif filtro == "banned":
                cond.append("status IS DISTINCT FROM 'active'")
            where = f"WHERE {' AND '.join(cond)}" if cond else ""

            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(f"""
            SELECT id, email, full_name, role, status, is_premium, credits, last_login, last_ip, created_at
            FROM users
            {where}
            ORDER BY created_at DESC
            LIMIT %s OFFSET %s
            """, (*params, limit, offset))
            users = cursor.fetchall()
            cursor.close()
            for u in users:
                u['created_at'] = iso(u['created_at'])
                u['last_login'] = iso(u['last_login'])
            return users
        except Exception:
            return []

    async def count_users(self, busqueda="", filtro="todos"):
        """Total de usuarios que cumplen la búsqueda/filtro (para paginar)."""
        await self._ensure_connection()
        try:
            cond = []
            params = []
            if busqueda:
                cond.append("(full_name ILIKE %s OR email ILIKE %s)")
                patron = f"%{busqueda}%"
                params.extend([patron, patron])
            if filtro == "premium":
                cond.append("is_premium = TRUE")
            elif filtro == "admin":
                cond.append("role = 'admin'")
            elif filtro == "banned":
                cond.append("status IS DISTINCT FROM 'active'")
            where = f"WHERE {' AND '.join(cond)}" if cond else ""

            cursor = self.conn.cursor()
            cursor.execute(f"SELECT COUNT(*) FROM users {where}", tuple(params))
            total = cursor.fetchone()[0]
            cursor.close()
            return total
        except Exception:
            return 0

    async def update_user_status(self, user_id, status):
        # status: 'active', 'banned'
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("UPDATE users SET status = %s WHERE id = %s", (status, user_id))
            self.conn.commit()
            cursor.close()
            return True
        except Exception: return False

    async def toggle_premium(self, user_id, is_premium: bool):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("UPDATE users SET is_premium = %s WHERE id = %s", (is_premium, user_id))
            self.conn.commit()
            cursor.close()
            return True
        except Exception: return False
        
    async def ban_ip(self, ip, reason="Admin ban"):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("INSERT INTO banned_ips (ip_address, reason) VALUES (%s, %s) ON CONFLICT (ip_address) DO NOTHING", (ip, reason))
            self.conn.commit()
            cursor.close()
            return True
        except Exception: return False

    async def get_active_announcements(self):
         await self._ensure_connection()
         try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            # Limit 1 mostly recent active
            cursor.execute("SELECT * FROM announcements WHERE is_active = TRUE ORDER BY created_at DESC LIMIT 1")
            res = cursor.fetchall()
            cursor.close()
            return res
         except Exception as e:
            with open("error_log.txt", "w") as f:
                f.write(str(e))
            print(f"Error get_active_announcements: {e}")
            return []

    async def get_all_announcements(self):
         await self._ensure_connection()
         try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT * FROM announcements ORDER BY created_at DESC")
            res = cursor.fetchall()
            cursor.close()
            return res
         except Exception: return []

    async def create_announcement(self, title, message, user_id, frequency_minutes=60):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
            INSERT INTO announcements (title, message, created_by, frequency_minutes) VALUES (%s, %s, %s, %s)
            """, (title, message, user_id, frequency_minutes))
            self.conn.commit()
            cursor.close()
            return True
        except Exception: return False

    async def toggle_announcement_status(self, id, is_active):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("UPDATE announcements SET is_active = %s WHERE id = %s", (is_active, id))
            self.conn.commit()
            cursor.close()
            return True
        except Exception: return False
        
    # --- Notificaciones Específicas por Usuario ---
    async def create_user_notification(self, user_id, title, message):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT INTO notifications (user_id, title, message) 
                VALUES (%s, %s, %s)
            """, (user_id, title, message))
            return True
        except Exception as e:
            print(f"Error create_user_notification: {e}")
            return False

    async def get_unread_notifications(self, user_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                SELECT id, title, message, created_at 
                FROM notifications 
                WHERE user_id = %s AND is_read = FALSE 
                ORDER BY created_at DESC
            """, (user_id,))
            return cursor.fetchall()
        except Exception as e:
            print(f"Error get_unread_notifications: {e}")
            return []

    async def mark_notification_read(self, notification_id, user_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                UPDATE notifications 
                SET is_read = TRUE 
                WHERE id = %s AND user_id = %s
            """, (notification_id, user_id))
            return True
        except Exception as e:
            print(f"Error mark_notification_read: {e}")
            return False
        
    # ─── Bot CRUD Methods ─────────────────────────────────────────────────────

    async def get_all_bots(self):
        """Returns all bots from the database with their type."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT id, username, status, bot_type, is_available, last_checked FROM bots ORDER BY id")
            rows = cursor.fetchall()
            cursor.close()
            for r in rows:
                if hasattr(r.get('last_checked'), 'strftime'):
                    r['last_checked'] = iso(r['last_checked'])
            return rows
        except Exception as e:
            print(f"Error get_all_bots: {e}")
            return []

    @staticmethod
    def _nombre_bot(username: str) -> str:
        """Normaliza el username: sin '@' y sin espacios.

        El pool usa '@Nombre' (formato de Telegram) y el panel puede enviar
        cualquiera de los dos. Guardar siempre la misma forma evita filas
        duplicadas ('@Selene' y 'Selene') y 404 al cambiar el tipo.
        """
        return (username or "").strip().lstrip("@")

    async def create_bot(self, username: str, bot_type: str = 'dni') -> bool:
        """Registra un bot. Si ya existía desactivado, lo reactiva.

        Antes un INSERT plano fallaba con violación de UNIQUE cuando la fila
        ya existía, así que volver a añadir un bot borrado daba 409 "ya existe".
        """
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                INSERT INTO bots (username, bot_type, status, is_available)
                VALUES (%s, %s, 'active', TRUE)
                ON CONFLICT (username) DO UPDATE SET
                    bot_type = EXCLUDED.bot_type,
                    status = 'active',
                    is_available = TRUE,
                    last_checked = CURRENT_TIMESTAMP
                """,
                (self._nombre_bot(username), bot_type)
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error create_bot: {e}")
            return False

    async def delete_bot(self, username: str) -> bool:
        """Desactiva un bot (soft delete). Devuelve True si se pudo marcar.

        Antes esto era un DELETE de la fila. El problema: los bots del pool
        viven en config/bots.py y la mayoría NO tiene fila en `bots`, así que
        el DELETE afectaba 0 filas y el endpoint respondía 404 "no encontrado"
        aunque el bot existiera y se viera en el panel. Ahora se hace upsert de
        la fila con status='disabled', de modo que el borrado funciona para
        cualquier bot y además sobrevive a un reinicio del servidor.
        """
        await self._ensure_connection()
        try:
            nombre = self._nombre_bot(username)
            cursor = self.conn.cursor()
            cursor.execute(
                """
                INSERT INTO bots (username, bot_type, status, is_available)
                VALUES (%s, 'dni', 'disabled', FALSE)
                ON CONFLICT (username) DO UPDATE SET
                    status = 'disabled',
                    is_available = FALSE,
                    last_checked = CURRENT_TIMESTAMP
                """,
                (nombre,),
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error delete_bot: {e}")
            return False

    async def get_bots_desactivados(self) -> list[str]:
        """Usernames marcados como 'disabled' (para excluirlos del pool al arrancar)."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("SELECT username FROM bots WHERE status = 'disabled'")
            filas = cursor.fetchall()
            cursor.close()
            return [self._nombre_bot(f[0]) for f in filas if f and f[0]]
        except Exception as e:
            print(f"Error get_bots_desactivados: {e}")
            return []

    async def update_bot_type(self, username: str, bot_type: str) -> bool:
        """Set bot_type. Crea la fila si el bot solo existe en el pool (antes daba 404)."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                INSERT INTO bots (username, bot_type, status, is_available)
                VALUES (%s, %s, 'active', TRUE)
                ON CONFLICT (username) DO UPDATE SET bot_type = EXCLUDED.bot_type
                """,
                (self._nombre_bot(username), bot_type)
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error update_bot_type: {e}")
            return False

    # ─── Estado persistente de los bots (cooldown) ─────────────────────────────

    async def load_bot_states(self):
        """Filas de bot_state para restaurar cooldowns tras un reinicio."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT username, cooldown_until, status, last_error, last_ok_at, updated_at "
                "FROM bot_state"
            )
            rows = cursor.fetchall()
            cursor.close()
            return rows
        except Exception as e:
            print(f"Error load_bot_states: {e}")
            return []

    async def save_bot_state(self, username: str, cooldown_until=None,
                             status: str = "available", last_error=None,
                             last_ok_at=None) -> bool:
        """Guarda (upsert) el estado de un bot."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                INSERT INTO bot_state (username, cooldown_until, status, last_error, last_ok_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (username) DO UPDATE SET
                    cooldown_until = EXCLUDED.cooldown_until,
                    status = EXCLUDED.status,
                    last_error = EXCLUDED.last_error,
                    last_ok_at = EXCLUDED.last_ok_at,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (self._nombre_bot(username), cooldown_until, status, last_error, last_ok_at)
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error save_bot_state: {e}")
            return False

    # ─── Cuentas de Telegram ───────────────────────────────────────────────────

    async def get_telegram_accounts(self, include_secrets: bool = False):
        """
        Lista las cuentas de Telegram.

        `include_secrets=True` solo lo usa AccountManager para construir los
        clientes. El panel nunca recibe el session_string.
        """
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            if include_secrets:
                cursor.execute(
                    "SELECT id, label, api_id, api_hash, session_string, role, "
                    "enabled, priority, last_checked, last_status, created_at "
                    "FROM telegram_accounts ORDER BY priority ASC, id ASC"
                )
            else:
                cursor.execute(
                    "SELECT id, label, api_id, role, enabled, priority, "
                    "last_checked, last_status, created_at "
                    "FROM telegram_accounts ORDER BY priority ASC, id ASC"
                )
            rows = cursor.fetchall()
            cursor.close()
            for r in rows:
                if hasattr(r.get('last_checked'), 'strftime'):
                    r['last_checked'] = iso(r['last_checked'])
                if hasattr(r.get('created_at'), 'strftime'):
                    r['created_at'] = iso(r['created_at'])
                # Los secretos se guardan cifrados (AES-256-GCM). Aquí se
                # descifran sólo para quien de verdad va a usarlos (los
                # clientes de Telethon). Los registros antiguos en claro se
                # siguen leyendo tal cual, así la migración no corta servicio.
                if include_secrets:
                    try:
                        r['session_string'] = security_secrets.descifrar(r.get('session_string'))
                        r['api_hash'] = security_secrets.descifrar(r.get('api_hash'))
                    except security_secrets.ErrorCifrado as exc:
                        print(f"[SEGURIDAD] cuenta Telegram id={r.get('id')} ilegible: {exc}")
                        r['session_string'] = None
                        r['api_hash'] = None
            return rows
        except Exception as e:
            print(f"Error get_telegram_accounts: {e}")
            return []

    async def create_telegram_account(
        self,
        label: str,
        api_id: int,
        api_hash: str,
        session_string: str,
        role: str = 'free',
        priority: int = 100,
    ):
        """Inserta una cuenta y la devuelve completa (con session_string)."""
        await self._ensure_connection()
        try:
            # Cifrado ANTES de escribir: un `session_string` en claro es una
            # sesión de Telegram usable sin contraseña ni 2FA.
            api_hash_cifrado = security_secrets.cifrar(api_hash)
            sesion_cifrada = security_secrets.cifrar(session_string)
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "INSERT INTO telegram_accounts "
                "(label, api_id, api_hash, session_string, role, enabled, priority) "
                "VALUES (%s, %s, %s, %s, %s, TRUE, %s) "
                "RETURNING id, label, api_id, api_hash, session_string, role, "
                "enabled, priority",
                (label, int(api_id), api_hash_cifrado, sesion_cifrada, role, int(priority)),
            )
            row = cursor.fetchone()
            self.conn.commit()
            cursor.close()
            if row:
                # Al llamador se le devuelve lo que envió (útil para conectar
                # el cliente de inmediato); en la BD queda cifrado.
                row['session_string'] = session_string
                row['api_hash'] = api_hash
            return row
        except Exception as e:
            print(f"Error create_telegram_account: {e}")
            return None

    async def update_telegram_account(self, account_id: int, fields: dict) -> bool:
        """Actualiza label, role, enabled o priority de una cuenta."""
        allowed = {'label', 'role', 'enabled', 'priority'}
        updates = {k: v for k, v in (fields or {}).items() if k in allowed}
        if not updates:
            return False
        await self._ensure_connection()
        try:
            sets = ", ".join(f"{k} = %s" for k in updates)
            values = list(updates.values()) + [int(account_id)]
            cursor = self.conn.cursor()
            cursor.execute(
                f"UPDATE telegram_accounts SET {sets} WHERE id = %s", values
            )
            self.conn.commit()
            affected = cursor.rowcount
            cursor.close()
            return affected > 0
        except Exception as e:
            print(f"Error update_telegram_account: {e}")
            return False

    async def set_telegram_account_status(
        self, account_id: int, status: str
    ) -> None:
        """Guarda el resultado de la última prueba de la cuenta."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "UPDATE telegram_accounts SET last_checked = CURRENT_TIMESTAMP, "
                "last_status = %s WHERE id = %s",
                ((status or '')[:200], int(account_id)),
            )
            self.conn.commit()
            cursor.close()
        except Exception as e:
            print(f"Error set_telegram_account_status: {e}")

    async def delete_telegram_account(self, account_id: int) -> bool:
        """Elimina una cuenta por id."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("DELETE FROM telegram_accounts WHERE id = %s", (int(account_id),))
            self.conn.commit()
            affected = cursor.rowcount
            cursor.close()
            return affected > 0
        except Exception as e:
            print(f"Error delete_telegram_account: {e}")
            return False

    # ─── Admin History ─────────────────────────────────────────────────────────

    def _filtros_historial_admin(self, search_type=None, status=None, q=None,
                                 provider=None, desde=None, hasta=None, user_id=None,
                                 search_types=None, tipo_usuario=None):
        condiciones, params = [], []
        if search_type:
            condiciones.append("sh.search_type = %s")
            params.append(search_type)
        if search_types:
            condiciones.append("sh.search_type = ANY(%s)")
            params.append(list(search_types))
        if status:
            condiciones.append("sh.status = %s")
            params.append(status)
        if provider:
            condiciones.append("sh.provider = %s")
            params.append(provider)
        if user_id is not None:
            condiciones.append("sh.user_id = %s")
            params.append(int(user_id))
        if tipo_usuario == "registered":
            condiciones.append("sh.user_id IS NOT NULL")
        elif tipo_usuario == "guest":
            condiciones.append("sh.user_id IS NULL")
        if q:
            like = f"%{str(q)[:100]}%"
            condiciones.append("(sh.search_term ILIKE %s OR u.email ILIKE %s OR sh.search_type ILIKE %s OR sh.error_code ILIKE %s)")
            params.extend([like, like, like, like])
        if desde:
            condiciones.append("sh.created_at >= %s")
            params.append(desde)
        if hasta:
            condiciones.append("sh.created_at <= %s")
            params.append(hasta)
        return ("WHERE " + " AND ".join(condiciones)) if condiciones else "", params

    async def get_all_history(self, limit=200, offset=0, search_type=None, status=None,
                               q=None, provider=None, desde=None, hasta=None, user_id=None,
                               search_types=None, tipo_usuario=None):
        """Admin: historial de todos los usuarios, con estado y proveedor."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            where, params = self._filtros_historial_admin(
                search_type=search_type, status=status, q=q, provider=provider,
                desde=desde, hasta=hasta, user_id=user_id,
                search_types=search_types, tipo_usuario=tipo_usuario,
            )
            cursor.execute(f"""
                SELECT sh.id, sh.user_id, sh.search_term, sh.search_type, sh.ip_address,
                       sh.device, sh.browser, sh.os, sh.status, sh.provider, sh.operation_id,
                       sh.error_code, sh.error_message, sh.duration_ms, sh.attempted, sh.created_at,
                       sh.result, sh.response_raw, sh.query_payload, sh.bot_username,
                       sh.account_label, sh.account_id, sh.free_search_consumed,
                       sh.free_search_kind, sh.free_search_remaining, sh.free_search_limit,
                       sh.geo_country, sh.geo_proxy, sh.geo_hosting, sh.geo_provider,
                       sh.geo_note,
                       u.email as user_email, u.full_name as user_name
                FROM search_history sh
                LEFT JOIN users u ON sh.user_id = u.id
                {where}
                ORDER BY sh.created_at DESC, sh.id DESC
                LIMIT %s OFFSET %s
            """, tuple(params + [int(limit), int(offset)]))
            rows = cursor.fetchall()
            cursor.close()
            for r in rows:
                if hasattr(r.get('created_at'), 'strftime'):
                    r['created_at'] = iso(r['created_at'])
                if r.get('operation_id') is not None:
                    r['operation_id'] = str(r['operation_id'])
            return rows
        except Exception as e:
            print(f"Error get_all_history: {e}")
            return []

    async def contar_all_history(self, search_type=None, status=None, q=None,
                                 provider=None, desde=None, hasta=None, user_id=None,
                                 search_types=None, tipo_usuario=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            where, params = self._filtros_historial_admin(
                search_type=search_type, status=status, q=q, provider=provider,
                desde=desde, hasta=hasta, user_id=user_id,
                search_types=search_types, tipo_usuario=tipo_usuario,
            )
            cursor.execute(f"""
                SELECT COUNT(*) AS total
                FROM search_history sh
                LEFT JOIN users u ON sh.user_id = u.id
                {where}
            """, tuple(params))
            total = int(cursor.fetchone()["total"] or 0)
            cursor.close()
            return total
        except Exception as e:
            print(f"Error contar_all_history: {e}")
            return 0

    # ─── Credit Log Methods ────────────────────────────────────────────────────

    async def log_credit_change(self, user_id, amount, reason='', admin_email=''):
        """Log a credit add/remove action."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "INSERT INTO credit_log (user_id, amount, reason, admin_email) VALUES (%s, %s, %s, %s)",
                (user_id, amount, reason, admin_email)
            )
            self.conn.commit()
            cursor.close()
        except Exception as e:
            print(f"Error log_credit_change: {e}")



    async def remove_credits(self, user_id, amount):
        """Admin: resta créditos (clamp at 0). Devuelve el saldo final o None.

        Antes devolvía True siempre, incluso si el usuario no existía, y el
        endpoint registraba en credit_log la cantidad pedida aunque el saldo
        real solo bajara hasta 0 (auditoría inconsistente).
        """
        try:
            amount = int(amount)
        except (TypeError, ValueError):
            return None
        if amount <= 0:
            return None
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "UPDATE users SET credits = GREATEST(0, credits - %s) WHERE id = %s "
                "RETURNING credits",
                (amount, user_id)
            )
            fila = cursor.fetchone()
            self.conn.commit()
            cursor.close()
            if not fila:
                return None
            return int(fila['credits'])
        except Exception as e:
            print(f"Error remove_credits: {e}")
            return None

    # ═══════════════════════════════════════════════════════════════════════
    # SEGURIDAD ADMINISTRATIVA
    # Bitácora, sesiones revocables y segundo factor (TOTP).
    # Todo lo de este bloque es aditivo: no modifica los métodos anteriores.
    # ═══════════════════════════════════════════════════════════════════════

    async def registrar_evento_auditoria(self, accion, resultado, actor_user_id=None,
                                         actor_email=None, objetivo_user_id=None,
                                         objetivo_email=None, detalle=None, ip=None,
                                         user_agent=None, request_id=None):
        """Inserta una fila en `admin_audit_log` (sólo INSERT: es inmutable)."""
        await self._ensure_connection()
        import json
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                """
                INSERT INTO admin_audit_log
                    (actor_user_id, actor_email, accion, resultado, objetivo_user_id,
                     objetivo_email, detalle, ip, user_agent, request_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (actor_user_id, actor_email, accion, resultado, objetivo_user_id,
                 objetivo_email, json.dumps(detalle) if detalle else None,
                 ip, user_agent, request_id),
            )
            self.conn.commit()
            return True
        except Exception as e:
            self.conn.rollback()
            print(f"Error registrar_evento_auditoria: {e}")
            return False
        finally:
            cursor.close()

    async def get_auditoria(self, limit=100, offset=0, accion=None, actor_email=None,
                            resultado=None, objetivo=None, desde=None, hasta=None,
                            acciones=None):
        """Lee la bitácora con filtros, lo más reciente primero."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            condiciones = []
            parametros = []
            if accion:
                condiciones.append("accion = %s")
                parametros.append(accion)
            if acciones:
                condiciones.append("accion = ANY(%s)")
                parametros.append(list(acciones))
            if actor_email:
                condiciones.append("actor_email = %s")
                parametros.append(actor_email)
            if resultado:
                condiciones.append("resultado = %s")
                parametros.append(resultado)
            if objetivo:
                condiciones.append("(objetivo_email ILIKE %s OR CAST(objetivo_user_id AS TEXT) = %s OR actor_email ILIKE %s)")
                like = f"%{str(objetivo)[:100]}%"
                parametros.extend([like, str(objetivo).strip(), like])
            if desde:
                condiciones.append("creado_at >= %s")
                parametros.append(desde)
            if hasta:
                condiciones.append("creado_at <= %s")
                parametros.append(hasta)
            where = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
            parametros.extend([int(limit), int(offset)])
            cursor.execute(
                f"""
                SELECT id, creado_at, actor_user_id, actor_email, accion, resultado,
                       objetivo_user_id, objetivo_email, detalle, ip, user_agent, request_id
                FROM admin_audit_log
                {where}
                ORDER BY creado_at DESC
                LIMIT %s OFFSET %s
                """,
                tuple(parametros),
            )
            filas = cursor.fetchall()
            cursor.close()
            for fila in filas:
                if isinstance(fila.get("creado_at"), datetime):
                    fila["creado_at"] = fila["creado_at"].isoformat()
            return filas
        except Exception as e:
            print(f"Error get_auditoria: {e}")
            return []

    async def contar_auditoria_filtros(self, accion=None, actor_email=None, resultado=None,
                                       objetivo=None, desde=None, hasta=None, acciones=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            condiciones, parametros = [], []
            if accion:
                condiciones.append("accion = %s")
                parametros.append(accion)
            if acciones:
                condiciones.append("accion = ANY(%s)")
                parametros.append(list(acciones))
            if actor_email:
                condiciones.append("actor_email = %s")
                parametros.append(actor_email)
            if resultado:
                condiciones.append("resultado = %s")
                parametros.append(resultado)
            if objetivo:
                condiciones.append("(objetivo_email ILIKE %s OR CAST(objetivo_user_id AS TEXT) = %s OR actor_email ILIKE %s)")
                like = f"%{str(objetivo)[:100]}%"
                parametros.extend([like, str(objetivo).strip(), like])
            if desde:
                condiciones.append("creado_at >= %s")
                parametros.append(desde)
            if hasta:
                condiciones.append("creado_at <= %s")
                parametros.append(hasta)
            where = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
            cursor.execute(f"SELECT COUNT(*) AS total FROM admin_audit_log {where}", tuple(parametros))
            total = int(cursor.fetchone()["total"] or 0)
            cursor.close()
            return total
        except Exception as e:
            print(f"Error contar_auditoria_filtros: {e}")
            return 0

    async def get_auditoria_meta(self):
        """Catálogo de acciones/actores para los filtros de la interfaz."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT accion, COUNT(*) AS total FROM admin_audit_log "
                "GROUP BY accion ORDER BY total DESC, accion ASC"
            )
            acciones = [{"accion": r["accion"], "total": int(r["total"])} for r in cursor.fetchall()]
            cursor.execute(
                "SELECT DISTINCT actor_email FROM admin_audit_log "
                "WHERE actor_email IS NOT NULL ORDER BY actor_email"
            )
            actores = [r["actor_email"] for r in cursor.fetchall()]
            cursor.close()
            return {"acciones": acciones, "actores": actores}
        except Exception as e:
            print(f"Error get_auditoria_meta: {e}")
            return {"acciones": [], "actores": []}

    async def existe_auditoria_request(self, request_id):
        if not request_id:
            return False
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "SELECT 1 FROM admin_audit_log WHERE request_id = %s LIMIT 1",
                (str(request_id)[:64],),
            )
            ok = cursor.fetchone() is not None
            cursor.close()
            return ok
        except Exception:
            return False

    async def contar_auditoria(self, accion=None, desde=None):
        """Cuenta eventos (para indicadores del panel)."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            condiciones, parametros = [], []
            if accion:
                condiciones.append("accion = %s")
                parametros.append(accion)
            if desde:
                condiciones.append("creado_at >= %s")
                parametros.append(desde)
            where = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
            cursor.execute(f"SELECT COUNT(*) AS total FROM admin_audit_log {where}", tuple(parametros))
            total = cursor.fetchone()["total"]
            cursor.close()
            return int(total)
        except Exception as e:
            print(f"Error contar_auditoria: {e}")
            return 0

    async def crear_sesion(self, jti, user_id, email, expira_at, ip=None,
                            user_agent=None, es_admin=False):
        """Anota una sesión emitida para poder revocarla después."""
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                """
                INSERT INTO admin_sessions
                    (jti, user_id, email, expira_at, ip, user_agent, es_admin)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (jti) DO NOTHING
                """,
                (jti, user_id, email, expira_at, ip, user_agent, bool(es_admin)),
            )
            self.conn.commit()
            return True
        except Exception as e:
            self.conn.rollback()
            print(f"Error crear_sesion: {e}")
            return False
        finally:
            cursor.close()

    async def sesion_esta_revocada(self, jti):
        """True si la sesión está revocada o no existe (fail-closed)."""
        await self._ensure_connection()
        cursor = self.conn.cursor(cursor_factory=RealDictCursor)
        try:
            cursor.execute(
                "SELECT revocada_at FROM admin_sessions WHERE jti = %s", (jti,)
            )
            fila = cursor.fetchone()
            cursor.close()
            # Sin fila: sesión desconocida. Se trata como revocada para que un
            # token emitido antes de este cambio no quede fuera de control.
            if not fila:
                return True
            return fila["revocada_at"] is not None
        except Exception as e:
            cursor.close()
            print(f"Error sesion_esta_revocada: {e}")
            return True

    async def revocar_sesion(self, jti, revocada_por=None, motivo="logout"):
        """Revoca una sesión concreta."""
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                """
                UPDATE admin_sessions
                   SET revocada_at = NOW(), revocada_por = %s, motivo = %s
                 WHERE jti = %s AND revocada_at IS NULL
                """,
                (revocada_por, motivo[:100], jti),
            )
            afectadas = cursor.rowcount
            self.conn.commit()
            return afectadas > 0
        except Exception as e:
            self.conn.rollback()
            print(f"Error revocar_sesion: {e}")
            return False
        finally:
            cursor.close()

    async def revocar_sesiones_usuario(self, user_id, revocada_por=None, motivo="cierre_manual"):
        """Cierra todas las sesiones de un usuario. Devuelve cuántas cerró."""
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                """
                UPDATE admin_sessions
                   SET revocada_at = NOW(), revocada_por = %s, motivo = %s
                 WHERE user_id = %s AND revocada_at IS NULL
                """,
                (revocada_por, motivo[:100], int(user_id)),
            )
            afectadas = cursor.rowcount
            self.conn.commit()
            return afectadas
        except Exception as e:
            self.conn.rollback()
            print(f"Error revocar_sesiones_usuario: {e}")
            return 0
        finally:
            cursor.close()

    async def fijar_corte_tokens(self, email, instante):
        """
        Marca que todo token emitido ANTES de `instante` deja de valer.

        Se guarda en una tabla aparte (no en `users`) para no tocar la fila del
        usuario: revocar sesiones no es modificar su cuenta.
        """
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                """
                INSERT INTO token_cutoffs (email, corte, actualizado_at)
                VALUES (%s, %s, NOW())
                ON CONFLICT (email) DO UPDATE
                   SET corte = GREATEST(token_cutoffs.corte, EXCLUDED.corte),
                       actualizado_at = NOW()
                """,
                (email, float(instante)),
            )
            self.conn.commit()
            return 1
        except Exception as e:
            self.conn.rollback()
            print(f"Error fijar_corte_tokens: {e}")
            return 0
        finally:
            cursor.close()

    async def obtener_corte_tokens(self, email):
        """Devuelve el instante de corte (epoch) o None si nunca se fijó."""
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute("SELECT corte FROM token_cutoffs WHERE email = %s", (email,))
            fila = cursor.fetchone()
            return float(fila[0]) if fila else None
        except Exception as e:
            print(f"Error obtener_corte_tokens: {e}")
            return None
        finally:
            cursor.close()

    async def revocar_sesiones_administrativas(self, revocada_por=None):
        """Cierra todas las sesiones de cuentas con rol admin."""
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                """
                UPDATE admin_sessions s
                   SET revocada_at = NOW(), revocada_por = %s, motivo = 'invalidacion_global'
                  FROM users u
                 WHERE u.id = s.user_id
                   AND u.role = 'admin'
                   AND s.revocada_at IS NULL
                """,
                (revocada_por,),
            )
            afectadas = cursor.rowcount
            self.conn.commit()
            return afectadas
        except Exception as e:
            self.conn.rollback()
            print(f"Error revocar_sesiones_administrativas: {e}")
            return 0
        finally:
            cursor.close()

    async def listar_sesiones(self, solo_activas=True, limit=200):
        """Sesiones registradas, con la marca de si siguen vivas."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            filtro = "WHERE revocada_at IS NULL AND expira_at > NOW()" if solo_activas else ""
            cursor.execute(
                f"""
                SELECT s.id, s.jti, s.user_id, s.email, s.creada_at, s.expira_at,
                       s.ultima_vez, s.revocada_at, s.revocada_por, s.motivo,
                       s.ip, s.user_agent, u.role
                  FROM admin_sessions s
                  LEFT JOIN users u ON u.id = s.user_id
                  {filtro}
                 ORDER BY s.creada_at DESC
                 LIMIT %s
                """,
                (int(limit),),
            )
            filas = cursor.fetchall()
            cursor.close()
            for fila in filas:
                for campo in ("creada_at", "expira_at", "ultima_vez", "revocada_at"):
                    if isinstance(fila.get(campo), datetime):
                        fila[campo] = fila[campo].isoformat()
            return filas
        except Exception as e:
            print(f"Error listar_sesiones: {e}")
            return []

    async def listar_sesiones_historial(self, limit=50, offset=0, email=None,
                                        solo_admin=True, desde=None, hasta=None,
                                        incluir_historial=True):
        """Historial de sesiones (abiertas, cerradas, caducadas y revocadas)."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            condiciones, params = [], []
            if solo_admin:
                condiciones.append("(s.es_admin = TRUE OR u.role = 'admin')")
            if email:
                condiciones.append("s.email ILIKE %s")
                params.append(f"%{str(email)[:100]}%")
            if desde:
                condiciones.append("s.creada_at >= %s")
                params.append(desde)
            if hasta:
                condiciones.append("s.creada_at <= %s")
                params.append(hasta)
            if not incluir_historial:
                condiciones.append("s.revocada_at IS NULL AND s.expira_at > NOW()")
            where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
            cursor.execute(f"""
                SELECT s.id, s.jti, s.user_id, s.email, s.creada_at, s.expira_at,
                       s.ultima_vez, s.revocada_at, s.revocada_por, s.motivo,
                       s.ip, s.user_agent, s.es_admin, u.role,
                       CASE
                           WHEN s.revocada_at IS NOT NULL THEN 'revocada'
                           WHEN s.expira_at <= NOW() THEN 'caducada'
                           ELSE 'activa'
                       END AS estado
                  FROM admin_sessions s
                  LEFT JOIN users u ON u.id = s.user_id
                  {where}
                 ORDER BY s.creada_at DESC, s.id DESC
                 LIMIT %s OFFSET %s
            """, tuple(params + [int(limit), int(offset)]))
            filas = cursor.fetchall()
            cursor.close()
            for fila in filas:
                for campo in ("creada_at", "expira_at", "ultima_vez", "revocada_at"):
                    if isinstance(fila.get(campo), datetime):
                        fila[campo] = iso(fila[campo])
            return filas
        except Exception as e:
            print(f"Error listar_sesiones_historial: {e}")
            return []

    async def contar_sesiones_historial(self, email=None, solo_admin=True,
                                        desde=None, hasta=None, incluir_historial=True):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            condiciones, params = [], []
            if solo_admin:
                condiciones.append("(s.es_admin = TRUE OR u.role = 'admin')")
            if email:
                condiciones.append("s.email ILIKE %s")
                params.append(f"%{str(email)[:100]}%")
            if desde:
                condiciones.append("s.creada_at >= %s")
                params.append(desde)
            if hasta:
                condiciones.append("s.creada_at <= %s")
                params.append(hasta)
            if not incluir_historial:
                condiciones.append("s.revocada_at IS NULL AND s.expira_at > NOW()")
            where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
            cursor.execute(
                f"SELECT COUNT(*) AS total FROM admin_sessions s "
                f"LEFT JOIN users u ON u.id = s.user_id {where}",
                tuple(params),
            )
            total = int(cursor.fetchone()["total"] or 0)
            cursor.close()
            return total
        except Exception:
            return 0

    async def limpiar_sesiones_caducadas(self, dias=7):
        """Housekeeping: borra sesiones caducadas hace más de `dias`."""
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "DELETE FROM admin_sessions WHERE expira_at < NOW() - (%s || ' days')::interval",
                (str(int(dias)),),
            )
            afectadas = cursor.rowcount
            self.conn.commit()
            return afectadas
        except Exception as e:
            self.conn.rollback()
            print(f"Error limpiar_sesiones_caducadas: {e}")
            return 0
        finally:
            cursor.close()

    async def guardar_totp(self, user_id, secret_cifrado, activo=False, reset_state=True):
        """Guarda (o reemplaza) el secreto TOTP cifrado de un administrador.

        Al generar un secreto nuevo se reinician el último paso aceptado y los
        intentos fallidos. Sin esto, un administrador que desactivaba y volvía
        a configurar el OTP en el mismo periodo de 30 s podía recibir «código
        ya utilizado» porque el `ultimo_paso` del secreto anterior seguía
        guardado. La activación llama con ``reset_state=False`` para conservar
        el paso que se acaba de validar.
        """
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                """
                INSERT INTO admin_totp (user_id, secret_cifrado, activo, activado_at)
                VALUES (%s, %s, %s, CASE WHEN %s THEN NOW() ELSE NULL END)
                ON CONFLICT (user_id) DO UPDATE
                    SET secret_cifrado = EXCLUDED.secret_cifrado,
                        activo = EXCLUDED.activo,
                        activado_at = CASE WHEN EXCLUDED.activo THEN NOW() ELSE NULL END,
                        ultimo_paso = CASE WHEN %s THEN NULL ELSE admin_totp.ultimo_paso END,
                        intentos_fallidos = CASE WHEN %s THEN 0 ELSE admin_totp.intentos_fallidos END,
                        bloqueado_hasta = CASE WHEN %s THEN NULL ELSE admin_totp.bloqueado_hasta END
                """,
                (int(user_id), secret_cifrado, bool(activo), bool(activo),
                 bool(reset_state), bool(reset_state), bool(reset_state)),
            )
            self.conn.commit()
            return True
        except Exception as e:
            self.conn.rollback()
            print(f"Error guardar_totp: {e}")
            return False
        finally:
            cursor.close()

    async def obtener_totp(self, user_id):
        """Fila TOTP del administrador, o None si nunca la configuró."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT user_id, secret_cifrado, activo, ultimo_paso, activado_at "
                "FROM admin_totp WHERE user_id = %s",
                (int(user_id),),
            )
            fila = cursor.fetchone()
            cursor.close()
            if fila and isinstance(fila.get("activado_at"), datetime):
                fila["activado_at"] = fila["activado_at"].isoformat()
            return fila
        except Exception as e:
            print(f"Error obtener_totp: {e}")
            return None

    async def marcar_paso_totp(self, user_id, paso):
        """
        Registra el último paso aceptado. Devuelve False si el paso ya se usó.

        Es la pieza anti-reutilización: el UPDATE sólo tiene efecto si el paso
        nuevo es mayor que el guardado, así que dos peticiones simultáneas con
        el mismo código no pueden ambas tener éxito.
        """
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                """
                UPDATE admin_totp
                   SET ultimo_paso = %s
                 WHERE user_id = %s
                   AND (ultimo_paso IS NULL OR ultimo_paso < %s)
                """,
                (int(paso), int(user_id), int(paso)),
            )
            afectadas = cursor.rowcount
            self.conn.commit()
            return afectadas == 1
        except Exception as e:
            self.conn.rollback()
            print(f"Error marcar_paso_totp: {e}")
            return False
        finally:
            cursor.close()

    async def desactivar_totp(self, user_id):
        """Desactiva el segundo factor de un administrador."""
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "UPDATE admin_totp SET activo = FALSE WHERE user_id = %s", (int(user_id),)
            )
            self.conn.commit()
            return True
        except Exception as e:
            self.conn.rollback()
            print(f"Error desactivar_totp: {e}")
            return False
        finally:
            cursor.close()

    async def guardar_codigos_recuperacion(self, user_id, huellas):
        """Reemplaza los códigos de recuperación de un administrador."""
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute("DELETE FROM admin_recovery_codes WHERE user_id = %s", (int(user_id),))
            for huella in huellas:
                cursor.execute(
                    "INSERT INTO admin_recovery_codes (user_id, huella) VALUES (%s, %s)",
                    (int(user_id), huella),
                )
            self.conn.commit()
            return True
        except Exception as e:
            self.conn.rollback()
            print(f"Error guardar_codigos_recuperacion: {e}")
            return False
        finally:
            cursor.close()

    async def consumir_codigo_recuperacion(self, user_id, huella):
        """
        Marca un código de recuperación como usado.

        El UPDATE filtra por `usado_at IS NULL`, así que es atómico: un mismo
        código no puede canjearse dos veces aunque lleguen dos peticiones a la
        vez.
        """
        await self._ensure_connection()
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                """
                UPDATE admin_recovery_codes
                   SET usado_at = NOW()
                 WHERE user_id = %s AND huella = %s AND usado_at IS NULL
                """,
                (int(user_id), huella),
            )
            afectadas = cursor.rowcount
            self.conn.commit()
            return afectadas == 1
        except Exception as e:
            self.conn.rollback()
            print(f"Error consumir_codigo_recuperacion: {e}")
            return False
        finally:
            cursor.close()

    async def contar_codigos_recuperacion(self, user_id):
        """Cuántos códigos de recuperación quedan sin usar."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT COUNT(*) AS total FROM admin_recovery_codes "
                "WHERE user_id = %s AND usado_at IS NULL",
                (int(user_id),),
            )
            total = cursor.fetchone()["total"]
            cursor.close()
            return int(total)
        except Exception as e:
            print(f"Error contar_codigos_recuperacion: {e}")
            return 0

    # ─── IP Control Methods ────────────────────────────────────────────────────

    async def is_ip_banned(self, ip):
        """Returns True if the IP is in banned_ips."""
        if not ip or not self.conn: await self.connect()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT id FROM banned_ips WHERE ip_address = %s", (ip,))
            result = cursor.fetchone()
            cursor.close()
            return result is not None
        except Exception: return False

    async def get_user_by_ip(self, ip):
        """Returns the first user registered from this IP, or None."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT id, email, full_name FROM users WHERE last_ip = %s LIMIT 1",
                (ip,)
            )
            result = cursor.fetchone()
            cursor.close()
            return result
        except Exception: return None

    async def contar_usuarios_creados_desde_ip(self, ip, horas: int = 24) -> int:
        """Cuenta cuentas creadas recientemente desde una IP (anti-abuso suave)."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "SELECT COUNT(*) FROM users "
                "WHERE last_ip = %s AND created_at > NOW() - (%s * INTERVAL '1 hour')",
                (ip, int(horas)),
            )
            n = cursor.fetchone()[0]
            cursor.close()
            return int(n or 0)
        except Exception:
            return 0

    async def ban_ip_for_user(self, user_id, reason='Admin ban'):
        """Read user's last_ip and add it to banned_ips."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT last_ip FROM users WHERE id = %s", (user_id,))
            user = cursor.fetchone()
            cursor.close()
            if not user or not user.get('last_ip'):
                return False, "IP no encontrada para este usuario"
            ip = user['last_ip']
            ok = await self.ban_ip(ip, reason)
            return ok, ip
        except Exception as e:
            return False, str(e)

    async def get_user_detail(self, user_id):
        """Returns full user record + credit_log + recent search_history."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                SELECT id, email, full_name, role, status, is_premium, credits, has_bought_promo,
                       last_login, last_ip, created_at, unlimited_until, unlimited_started_at
                FROM users WHERE id = %s
            """, (user_id,))
            user = cursor.fetchone()
            cursor.close()
            if not user:
                return None

            # Revocar el paquete ilimitado cuando vence.
            #
            # Antes la condición incluía `and not user.get('is_premium')`, pero
            # aprobar una compra de días ilimitados pone is_premium = TRUE, así
            # que el bloque NUNCA se ejecutaba para esos usuarios: seguían con
            # el ilimitado activo para siempre. Ahora se revoca siempre que
            # unlimited_until haya pasado; se devuelve is_premium a FALSE solo si
            # ese mismo paquete lo había activado (un admin puede haberlo dado a
            # mano y en ese caso is_premium no lo puso el vencimiento).
            if user.get('unlimited_until'):
                unlimited_until = user['unlimited_until']
                if isinstance(unlimited_until, str):
                    try:
                        unlimited_until = datetime.fromisoformat(
                            unlimited_until.replace('Z', '+00:00')
                        ).replace(tzinfo=None)
                    except ValueError:
                        unlimited_until = None
                if hasattr(unlimited_until, 'tzinfo') and unlimited_until.tzinfo is not None:
                    unlimited_until = unlimited_until.replace(tzinfo=None)

                if unlimited_until and unlimited_until <= datetime.utcnow():
                    try:
                        exp_cursor = self.conn.cursor()
                        # Se guarda el instante de vencimiento en unlimited_until
                        # para que el frontend pueda avisar; unlimited_started_at
                        # se limpia. El acceso se corta con is_premium = FALSE.
                        exp_cursor.execute(
                            """UPDATE users
                               SET is_premium = FALSE,
                                   unlimited_started_at = NULL
                               WHERE id = %s""",
                            (user_id,)
                        )
                        exp_cursor.execute(
                            "INSERT INTO credit_log (user_id, amount, reason, admin_email) VALUES (%s, %s, %s, %s)",
                            (user_id, 0, "Plan ilimitado vencido — acceso revocado", "sistema")
                        )
                        self.conn.commit()
                        exp_cursor.close()
                        user['is_premium'] = False
                        user['unlimited_started_at'] = None
                        # Se conserva unlimited_until (ya pasado) para que el
                        # frontend muestre el aviso una sola vez.
                    except Exception as ex:
                        print(f"Error revoking expired unlimited (detail): {ex}")

            for f in ('last_login', 'created_at', 'unlimited_until', 'unlimited_started_at'):
                if isinstance(user.get(f), datetime):
                    user[f] = iso(user[f])
            user['credit_log'] = await self.get_credit_log(user_id, limit=50)
            user['search_history'] = await self.get_user_history(user_id, limit=100)
            user['ip_banned'] = False
            user['ip_ban_reason'] = None
            user['ip_banned_at'] = None
            if user.get('last_ip'):
                try:
                    ban_cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                    ban_cursor.execute(
                        "SELECT reason, banned_at FROM banned_ips WHERE ip_address = %s LIMIT 1",
                        (user['last_ip'],),
                    )
                    ban_row = ban_cursor.fetchone()
                    ban_cursor.close()
                    if ban_row:
                        user['ip_banned'] = True
                        user['ip_ban_reason'] = ban_row.get('reason')
                        if isinstance(ban_row.get('banned_at'), datetime):
                            user['ip_banned_at'] = iso(ban_row['banned_at'])
                        else:
                            user['ip_banned_at'] = ban_row.get('banned_at')
                except Exception as ex:
                    print(f"Error checking banned IP in get_user_detail: {ex}")
            return user
        except Exception as e:
            print(f"Error get_user_detail: {e}")
            return None

    async def delete_announcement(self, id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("DELETE FROM announcements WHERE id = %s", (id,))
            self.conn.commit()
            cursor.close()
            return True
        except Exception: return False

    # ─── Credit Cost Methods ──────────────────────────────────────────────────

    async def get_credit_costs(self):
        """Returns {option_id: {cost, label}} for all options."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT option_id, cost, label FROM credit_costs")
            rows = cursor.fetchall()
            cursor.close()
            return {r['option_id']: {'cost': r['cost'], 'label': r['label']} for r in rows}
        except Exception as e:
            print(f"Error get_credit_costs: {e}")
            return {}

    async def set_credit_cost(self, option_id, cost):
        """Admin: update the cost for an option."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            option_id = canonical_option_id(option_id)
            label = (PRICE_CATALOG.get(option_id) or {}).get("label") or option_id
            cursor.execute(
                """INSERT INTO credit_costs (option_id, cost, label)
                   VALUES (%s, %s, %s)
                   ON CONFLICT (option_id) DO UPDATE SET cost = EXCLUDED.cost, label = EXCLUDED.label""",
                (option_id, cost, label)
            )
            self.conn.commit()
            affected = cursor.rowcount
            cursor.close()
            return affected > 0
        except Exception as e:
            print(f"Error set_credit_cost: {e}")
            return False

    async def get_cost_for_option(self, option_id, default=1):
        """Devuelve la tarifa real configurada para la opción.

        - Las opciones gratuitas siempre cuestan 0 (no dependen de la tabla).
        - Si la fila existe, manda el valor configurado por el admin.
        - Si no existe, se usa el valor por defecto del catálogo (1 crédito
          para consultas de pago, 5 para `daily_reward`).
        """
        option_id = canonical_option_id(option_id)
        if option_id in FREE_OPTION_IDS:
            return 0
        # Regla fija: toda consulta de pago cuesta 1 crédito.
        if option_id in PRICE_CATALOG and option_id not in SYSTEM_OPTION_IDS:
            return 1
        costs = await self.get_credit_costs()
        if option_id in costs:
            return costs[option_id].get('cost', default)
        return int((PRICE_CATALOG.get(option_id) or {}).get('cost', 1))

    # -- Reservas de crédito de consultas en curso ---------------------- #

    def _reservas_vigentes(self, user_id):
        """Coste total reservado por consultas aún sin cobrar (poda las viejas)."""
        ahora = time.monotonic()
        vigentes = [
            r for r in self._reservas.get(user_id, [])
            if ahora - r[1] < RESERVA_TTL_SEGUNDOS
        ]
        if vigentes:
            self._reservas[user_id] = vigentes
        else:
            self._reservas.pop(user_id, None)
        return sum(r[0] for r in vigentes)

    def _reservar(self, user_id, coste):
        if coste and coste > 0:
            import uuid as _uuid
            rid = _uuid.uuid4().hex
            self._reservas.setdefault(user_id, []).append([float(coste), time.monotonic(), rid])
            return rid
        return None

    def liberar_reserva(self, user_id, rid=None):
        """Libera una reserva concreta (o todas si no se indica id)."""
        try:
            user_id = int(user_id)
        except (TypeError, ValueError):
            return
        if rid is None:
            self._reservas.pop(user_id, None)
            return
        pendientes = self._reservas.get(user_id) or []
        nuevas = [r for r in pendientes if len(r) < 3 or r[2] != rid]
        if nuevas:
            self._reservas[user_id] = nuevas
        else:
            self._reservas.pop(user_id, None)

    def _consumir_reserva(self, user_id, coste):
        """Quita la reserva más antigua al cobrar la consulta."""
        pendientes = self._reservas.get(user_id) or []
        if not pendientes:
            return
        pendientes.pop(0)
        if not pendientes:
            self._reservas.pop(user_id, None)

    def _liberar_reservas(self, user_id):
        """Suelta todas las reservas del usuario (consulta fallida/abortada)."""
        self._reservas.pop(user_id, None)

    async def check_credits_for_option(self, user_id, required_cost):
        """
        Returns (is_eligible, user_credits).
        Premium or active-unlimited users always pass.
        Non-premium: eligible only if credits >= required_cost.
        """
        await self.try_give_daily_credit(user_id)
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT is_premium, credits, unlimited_until FROM users WHERE id = %s",
                (user_id,)
            )
            user = cursor.fetchone()
            cursor.close()
            if not user:
                return False, 0
            # PRIMERO se mira si el paquete ilimitado venció.
            #
            # Antes se comprobaba is_premium antes que la fecha, y como comprar
            # días ilimitados pone is_premium = TRUE, quien había vencido
            # seguía entrando por la rama "premium permanente" con acceso
            # infinito. Ahora el vencimiento manda.
            vencido = False
            if user.get('unlimited_until'):
                unlimited_until = user['unlimited_until']
                if unlimited_until.tzinfo is not None:
                    unlimited_until = unlimited_until.replace(tzinfo=None)
                if unlimited_until <= datetime.utcnow():
                    vencido = True
                    try:
                        exp_cursor = self.conn.cursor()
                        # También se limpia unlimited_until: dejarla vencida
                        # permitía que una aprobación posterior con días no
                        # positivos volviera a "activar" Premium para siempre
                        # (ver approve_purchase).
                        exp_cursor.execute(
                            "UPDATE users SET is_premium = FALSE, unlimited_until = NULL, "
                            "unlimited_started_at = NULL WHERE id = %s",
                            (user_id,)
                        )
                        exp_cursor.execute(
                            "INSERT INTO credit_log (user_id, amount, reason, admin_email) VALUES (%s, %s, %s, %s)",
                            (user_id, 0, "Plan ilimitado vencido — acceso revocado", "sistema")
                        )
                        self.conn.commit()
                        exp_cursor.close()
                    except Exception:
                        pass

            # Premium permanente (dado a mano por un admin), sin fecha de fin.
            # Si is_premium es TRUE pero unlimited_until está VENCIDO, el acceso
            # ya se revocó arriba: no es un Premium permanente.
            if user['is_premium'] and not vencido:
                return True, -1  # -1 signals unlimited

            if vencido:
                return False, 0

            # Timed unlimited todavía vigente: ya se devolvió arriba.
            if user.get('unlimited_until'):
                return True, -1
            credits = user.get('credits', 0)
            # Se descuentan las consultas ya en curso: sin esto, dos peticiones
            # simultáneas con 1 crédito pasaban ambas y sólo se cobraba una.
            disponibles = credits - self._reservas_vigentes(user_id)
            if disponibles < required_cost:
                return False, credits
            rid = self._reservar(user_id, required_cost)
            if rid:
                try:
                    from query_context import registrar_reserva_credito
                    registrar_reserva_credito(user_id, rid)
                except Exception:
                    pass
            return True, credits
        except Exception as e:
            return False, 0

    # ------------------------------------------------------------------ #
    #  Credit Purchases                                                    #
    # ------------------------------------------------------------------ #

    async def ensure_default_costs(self):
        """Ensures all default tool costs exist in the DB."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            defaults = catalog_defaults()
            cursor.executemany(
                "INSERT INTO credit_costs (option_id, cost, label) VALUES (%s, %s, %s) ON CONFLICT (option_id) DO NOTHING",
                defaults
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error ensure_default_costs: {e}")
            return False

    async def deduct_credits(self, user_id, amount):
        """
        Descuenta `amount` créditos de forma atómica (si no es premium/ilimitado).

        Devuelve True si el usuario no paga (premium/ilimitado) o si el
        descuento se aplicó. Antes se leía is_premium/unlimited_until en una
        consulta y se descontaba en otra: entre ambas el estado podía cambiar
        (revocación, vencimiento) y se descontaba a un premium o se dejaba
        gratis a quien ya no lo era. Ahora la condición va en el mismo UPDATE.
        """
        amount = int(amount or 0)
        if amount < 0:
            return False
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT is_premium, unlimited_until FROM users WHERE id = %s",
                (user_id,)
            )
            u = cursor.fetchone()
            cursor.close()
            if not u:
                return False
            cursor = self.conn.cursor()
            cursor.execute(
                "UPDATE users SET credits = credits - %s, last_premium_search = CURRENT_TIMESTAMP "
                "WHERE id = %s AND credits >= %s "
                "AND COALESCE(is_premium, FALSE) = FALSE "
                "AND (unlimited_until IS NULL OR unlimited_until <= CURRENT_TIMESTAMP)",
                (amount, user_id, amount)
            )
            ok = cursor.rowcount > 0
            if ok:
                cursor.execute(
                    "INSERT INTO credit_log (user_id, amount, reason, admin_email) VALUES (%s, %s, %s, %s)",
                    (user_id, -amount, "Consumo por búsqueda", "sistema")
                )
            self.conn.commit()
            cursor.close()
            if ok:
                # La consulta ya se cobró: se suelta su reserva.
                self._consumir_reserva(user_id, amount)
                return True
            # No se descontó: es gratis solo si sigue siendo premium/ilimitado
            # (o si no le alcanzan los créditos, en cuyo caso falla).
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT COALESCE(is_premium, FALSE) AS is_premium, unlimited_until, credits "
                "FROM users WHERE id = %s",
                (user_id,)
            )
            ahora = cursor.fetchone()
            cursor.close()
            if not ahora:
                return False
            ilimitado = bool(ahora['is_premium']) or (
                ahora.get('unlimited_until') is not None
                and ahora['unlimited_until'] > datetime.utcnow()
            )
            if ilimitado:
                # No paga: su reserva tampoco debe seguir descontando saldo.
                self._consumir_reserva(user_id, amount)
            return ilimitado
        except Exception as e:
            print(f"Error deduct_credits: {e}")
            return False

    # ------------------------------------------------------------------ #
    #  Credit Purchases                                                    #
    # ------------------------------------------------------------------ #

    async def create_credit_purchase(self, user_id, plan_key, plan_label,
                                     amount_soles, credits_to_assign,
                                     is_premium_plan, payment_method, receipt_url,
                                     unlimited_days=None, receipt_data=None, receipt_mime='image/jpeg'):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            unlimited_expires_at = None
            if unlimited_days and unlimited_days > 0:
                unlimited_expires_at = datetime.utcnow() + timedelta(days=unlimited_days)
            cursor.execute("""
            INSERT INTO credit_purchases
                (user_id, plan_key, plan_label, amount_soles, credits_to_assign,
                 is_premium_plan, unlimited_days, unlimited_expires_at,
                 payment_method, receipt_image_url, status, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', CURRENT_TIMESTAMP)
            RETURNING id
            """, (user_id, plan_key, plan_label, amount_soles, credits_to_assign,
                   is_premium_plan, unlimited_days, unlimited_expires_at,
                   payment_method, receipt_url))
            row = cursor.fetchone()
            purchase_id = row['id'] if row else None
            if purchase_id and receipt_data:
                cursor.execute("""
                    INSERT INTO credit_purchase_receipts
                    (purchase_id, image_data, mime_type)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (purchase_id) DO UPDATE
                    SET image_data = EXCLUDED.image_data,
                        mime_type = EXCLUDED.mime_type
                """, (purchase_id, receipt_data, receipt_mime))
            self.conn.commit()
            cursor.close()
            return purchase_id
        except Exception as e:
            self.conn.rollback()
            print(f"Error create_credit_purchase: {e}")
            return None


    async def get_purchase_receipt(self, purchase_id):
        """Devuelve el comprobante privado y la URL legada de respaldo."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                SELECT r.image_data, r.mime_type, cp.receipt_image_url
                FROM credit_purchases cp
                LEFT JOIN credit_purchase_receipts r ON r.purchase_id = cp.id
                WHERE cp.id = %s
            """, (purchase_id,))
            row = cursor.fetchone()
            cursor.close()
            return dict(row) if row else None
        except Exception as e:
            print(f"Error get_purchase_receipt: {e}")
            return None

    async def save_purchase_receipt(self, purchase_id, data, mime_type='image/jpeg', clear_legacy_url=False):
        """Guarda/migra el comprobante en Postgres y elimina la URL pública."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT INTO credit_purchase_receipts (purchase_id, image_data, mime_type)
                VALUES (%s, %s, %s)
                ON CONFLICT (purchase_id) DO UPDATE
                SET image_data = EXCLUDED.image_data, mime_type = EXCLUDED.mime_type
            """, (purchase_id, data, mime_type))
            if clear_legacy_url:
                cursor.execute("UPDATE credit_purchases SET receipt_image_url = NULL WHERE id = %s", (purchase_id,))
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            self.conn.rollback()
            print(f"Error save_purchase_receipt: {e}")
            return False


    async def get_user_purchases(self, user_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                SELECT * FROM credit_purchases
                WHERE user_id = %s
                ORDER BY created_at DESC
            """, (user_id,))
            rows = cursor.fetchall()
            cursor.close()
            return rows
        except Exception as e:
            print(f"Error get_user_purchases: {e}")
            return []

    async def get_all_purchases(self, limit=200, status_filter=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            if status_filter:
                cursor.execute("""
                    SELECT cp.*, u.full_name, u.email,
                    rv.full_name AS reviewed_by_name, rv.email AS reviewed_by_email
                    FROM credit_purchases cp
                    JOIN users u ON u.id = cp.user_id
                    LEFT JOIN users rv ON rv.id = cp.reviewed_by
                    WHERE cp.status = %s
                    ORDER BY cp.created_at DESC
                    LIMIT %s
                """, (status_filter, limit))
            else:
                cursor.execute("""
                    SELECT cp.*, u.full_name, u.email,
                    rv.full_name AS reviewed_by_name, rv.email AS reviewed_by_email
                    FROM credit_purchases cp
                    JOIN users u ON u.id = cp.user_id
                    LEFT JOIN users rv ON rv.id = cp.reviewed_by
                    ORDER BY cp.created_at DESC
                    LIMIT %s
                """, (limit,))
            rows = cursor.fetchall()
            cursor.close()
            return rows
        except Exception as e:
            print(f"Error get_all_purchases: {e}")
            return []

    async def get_purchase_by_id(self, purchase_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                SELECT cp.*, u.full_name, u.email, u.credits, u.is_premium,
                    rv.full_name AS reviewed_by_name, rv.email AS reviewed_by_email
                FROM credit_purchases cp
                JOIN users u ON u.id = cp.user_id
                    LEFT JOIN users rv ON rv.id = cp.reviewed_by
                WHERE cp.id = %s
            """, (purchase_id,))
            row = cursor.fetchone()
            cursor.close()
            return row
        except Exception as e:
            print(f"Error get_purchase_by_id: {e}")
            return None

    async def approve_purchase(self, purchase_id, admin_id, *, actor=None,
                               request_id=None, ip=None, user_agent=None,
                               otp_proposito=None):
        """Aprueba una compra exactamente una vez, en una sola transacción.

        El SELECT ... FOR UPDATE + el lock serializan dos revisiones simultáneas.
        Un fallo a mitad de camino hace ROLLBACK: nunca queda un plan activado
        sin la compra marcada como aprobada.
        """
        async with self._purchase_lock:
            await self._ensure_connection()
            anterior_autocommit = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                cursor.execute("""
                    SELECT cp.*, u.email, u.full_name
                    FROM credit_purchases cp
                    JOIN users u ON u.id = cp.user_id
                    LEFT JOIN users rv ON rv.id = cp.reviewed_by
                    WHERE cp.id = %s
                    FOR UPDATE OF cp
                """, (purchase_id,))
                purchase = cursor.fetchone()
                if not purchase:
                    self.conn.rollback()
                    return False, "Solicitud no encontrada", None
                if purchase['status'] not in ('pending', 'processing'):
                    self.conn.rollback()
                    return False, "La solicitud ya fue procesada", None

                user_id = purchase['user_id']
                cursor.execute(
                    "SELECT credits, is_premium, unlimited_until FROM users WHERE id = %s",
                    (user_id,),
                )
                usuario_antes = cursor.fetchone() or {}
                es_ilimitado = bool(
                    purchase.get('is_premium_plan')
                    or (purchase.get('unlimited_days') and purchase['unlimited_days'] > 0)
                )
                # `credit_log.admin_email` debe ser el ADMIN que aprobó (no el
                # usuario revisado), para que la auditoría no atribuya la
                # concesión al correo del propio usuario.
                cursor.execute("SELECT email FROM users WHERE id = %s", (admin_id,))
                admin_fila = cursor.fetchone()
                admin_email = admin_fila['email'] if admin_fila else f"admin:{admin_id}"

                if es_ilimitado:
                    # OJO: `purchase.get('unlimited_days') or 30` convertía un
                    # 0 en 30 días. El respaldo de 30 sólo vale para compras
                    # antiguas que no guardaron duración (NULL).
                    days = purchase.get('unlimited_days')
                    if days is None:
                        days = 30
                    # `unlimited_until` puede ser una fecha YA VENCIDA (el
                    # aprobador no la limpia al vencer). La fórmula anterior
                    # partía de COALESCE(unlimited_until, now), así que con
                    # `days <= 0` el resultado quedaba en el pasado: is_premium
                    # seguía TRUE con fecha vencida y el usuario entraba por la
                    # rama de "Premium permanente" sin fecha de fin.
                    # Ahora la base es SIEMPRE ahora (o el vencimiento si aún es
                    # futuro) y la API exige días positivos.
                    try:
                        days = int(days)
                    except (TypeError, ValueError):
                        self.conn.rollback()
                        return False, "Días ilimitados inválidos", None
                    if days <= 0 or days > 3650:
                        self.conn.rollback()
                        return False, "Días ilimitados inválidos", None
                    cursor.execute("""
                        UPDATE users
                        SET is_premium = TRUE,
                            unlimited_until = GREATEST(
                                CASE WHEN unlimited_until > CURRENT_TIMESTAMP
                                     THEN unlimited_until ELSE CURRENT_TIMESTAMP END,
                                CURRENT_TIMESTAMP
                            ) + INTERVAL '1 day' * %s,
                            unlimited_started_at = COALESCE(unlimited_started_at, CURRENT_TIMESTAMP)
                        WHERE id = %s
                    """, (days, user_id))
                    motivo_log = f"Plan ilimitado aprobado: {purchase['plan_label']} ({days} días)"
                    cantidad_log = 0
                else:
                    credits = int(purchase.get('credits_to_assign') or 0)
                    if credits <= 0:
                        self.conn.rollback()
                        return False, "El paquete no acredita créditos", None
                    if credits > MAX_CREDIT_GRANT:
                        self.conn.rollback()
                        return False, "El paquete supera el máximo de créditos por compra", None
                    cursor.execute(
                        "UPDATE users SET credits = credits + %s "
                        "WHERE id = %s AND credits + %s <= %s",
                        (credits, user_id, credits, MAX_CREDIT_BALANCE)
                    )
                    if cursor.rowcount != 1:
                        self.conn.rollback()
                        return False, "El saldo del usuario supera el máximo permitido", None
                    motivo_log = f"Compra aprobada: {purchase['plan_label']}"
                    cantidad_log = credits

                if purchase.get('plan_key') == 'cr_promo_1sol':
                    cursor.execute("UPDATE users SET has_bought_promo = TRUE WHERE id = %s", (user_id,))

                # El log se escribe SIEMPRE: también para planes ilimitados
                # (antes `if cantidad_log` lo omitía cuando era 0, así que una
                # aprobación de Premium quedaba sin rastro en credit_log).
                cursor.execute("""
                    INSERT INTO credit_log (user_id, amount, reason, admin_email)
                    VALUES (%s, %s, %s, %s)
                """, (user_id, cantidad_log, motivo_log, admin_email))

                cursor.execute("""
                    UPDATE credit_purchases
                    SET status = 'approved', reviewed_by = %s, reviewed_at = CURRENT_TIMESTAMP
                    WHERE id = %s AND status IN ('pending', 'processing')
                """, (admin_id, purchase_id))
                if cursor.rowcount != 1:
                    self.conn.rollback()
                    return False, "La solicitud ya fue procesada", None

                mensaje_notificacion = (
                    f"Tu plan '{purchase['plan_label']}' fue aprobado. "
                    "Tus beneficios ya están activos."
                    if es_ilimitado else
                    f"Tu compra de '{purchase['plan_label']}' fue aprobada. "
                    f"Se acreditaron {cantidad_log} crédito(s) a tu cuenta."
                )
                cursor.execute("""
                    INSERT INTO notifications (user_id, title, message)
                    VALUES (%s, %s, %s)
                """, (user_id, "¡Compra aprobada! 🎉", mensaje_notificacion))

                cursor.execute(
                    "SELECT credits, is_premium, unlimited_until FROM users WHERE id = %s",
                    (user_id,),
                )
                usuario_despues = cursor.fetchone() or {}
                from security import audit as audit_mod
                self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.COMPRA_APROBADA,
                    resultado=audit_mod.Resultado.OK,
                    actor=actor or {"id": admin_id, "email": admin_email},
                    objetivo={"id": user_id, "email": purchase.get("email")},
                    detalle={
                        "compra_id": purchase_id,
                        "plan_key": purchase.get("plan_key"),
                        "plan_label": purchase.get("plan_label"),
                        "monto_soles": purchase.get("amount_soles"),
                        "metodo_pago": purchase.get("payment_method"),
                        "creditos_acreditados": cantidad_log,
                        "dias_ilimitados": int(purchase.get("unlimited_days") or 0) if es_ilimitado else 0,
                        "saldo_anterior": usuario_antes.get("credits"),
                        "saldo_posterior": usuario_despues.get("credits"),
                        "is_premium_anterior": usuario_antes.get("is_premium"),
                        "is_premium_posterior": usuario_despues.get("is_premium"),
                        "unlimited_until_anterior": usuario_antes.get("unlimited_until"),
                        "unlimited_until_posterior": usuario_despues.get("unlimited_until"),
                        "motivo": motivo_log,
                        "otp_verificado": True,
                        "otp_proposito": otp_proposito,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )

                self.conn.commit()
                resultado = dict(purchase)
                resultado['status'] = 'approved'
                resultado['reviewed_by'] = admin_id
                return True, "Aprobado correctamente", resultado
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Error approve_purchase: {e}")
                return False, "No se pudo aprobar la solicitud. Intenta nuevamente.", None
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior_autocommit
                except Exception:
                    pass

    async def reject_purchase(self, purchase_id, admin_id, reason, *, actor=None,
                              request_id=None, ip=None, user_agent=None,
                              otp_proposito=None):
        """Rechaza una solicitud pendiente y conserva el motivo y al revisor."""
        async with self._purchase_lock:
            await self._ensure_connection()
            anterior_autocommit = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                cursor.execute("""
                    SELECT cp.*, u.email, u.full_name
                    FROM credit_purchases cp
                    JOIN users u ON u.id = cp.user_id
                    LEFT JOIN users rv ON rv.id = cp.reviewed_by
                    WHERE cp.id = %s
                    FOR UPDATE OF cp
                """, (purchase_id,))
                purchase = cursor.fetchone()
                if not purchase:
                    self.conn.rollback()
                    return False, "Solicitud no encontrada", None
                if purchase['status'] not in ('pending', 'processing'):
                    self.conn.rollback()
                    return False, "La solicitud ya fue procesada", None

                cursor.execute("""
                    UPDATE credit_purchases
                    SET status = 'rejected', rejection_reason = %s,
                        reviewed_by = %s, reviewed_at = CURRENT_TIMESTAMP
                    WHERE id = %s
                """, ((reason or '').strip(), admin_id, purchase_id))
                cursor.execute("""
                    INSERT INTO notifications (user_id, title, message)
                    VALUES (%s, %s, %s)
                """, (
                    purchase['user_id'],
                    "Solicitud de compra rechazada",
                    "Tu solicitud de compra no pudo ser aprobada. Motivo: "
                    + ((reason or '').strip() or "no especificado")
                    + ". Puedes contactar a soporte si crees que es un error."
                ))
                from security import audit as audit_mod
                admin_fila = None
                cursor.execute("SELECT email FROM users WHERE id = %s", (admin_id,))
                admin_fila = cursor.fetchone()
                admin_email = (admin_fila or {}).get("email") or f"admin:{admin_id}"
                self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.COMPRA_RECHAZADA,
                    resultado=audit_mod.Resultado.OK,
                    actor=actor or {"id": admin_id, "email": admin_email},
                    objetivo={"id": purchase['user_id'], "email": purchase.get("email")},
                    detalle={
                        "compra_id": purchase_id,
                        "plan_key": purchase.get("plan_key"),
                        "plan_label": purchase.get("plan_label"),
                        "monto_soles": purchase.get("amount_soles"),
                        "motivo": (reason or '').strip(),
                        "otp_verificado": bool(otp_proposito),
                        "otp_proposito": otp_proposito,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                self.conn.commit()
                resultado = dict(purchase)
                resultado['status'] = 'rejected'
                resultado['rejection_reason'] = (reason or '').strip()
                resultado['reviewed_by'] = admin_id
                return True, "Rechazado correctamente", resultado
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Error reject_purchase: {e}")
                return False, "No se pudo rechazar la solicitud. Intenta nuevamente.", None
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior_autocommit
                except Exception:
                    pass

    async def set_purchase_processing(self, purchase_id, admin_id):
        """Marca una compra en revisión sin tocar solicitudes ya resueltas."""
        async with self._purchase_lock:
            await self._ensure_connection()
            try:
                cursor = self.conn.cursor()
                cursor.execute("""
                    UPDATE credit_purchases
                    SET status = 'processing', reviewed_by = %s,
                        reviewed_at = CURRENT_TIMESTAMP
                    WHERE id = %s AND status = 'pending'
                """, (admin_id, purchase_id))
                actualizada = cursor.rowcount == 1
                cursor.close()
                return actualizada
            except Exception as e:
                print(f"Error set_purchase_processing: {e}")
                return False

    # ─── Credit Packages (Global Config) ──────────────────────────────────────

    async def get_credit_packages(self, public_only=False):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            if public_only:
                cursor.execute("SELECT * FROM credit_packages WHERE is_active = TRUE ORDER BY price_soles ASC")
            else:
                cursor.execute("SELECT * FROM credit_packages ORDER BY price_soles ASC")
            return cursor.fetchall()
        except Exception as e:
            print(f"Error get_credit_packages: {e}")
            return []

    async def update_credit_package(self, package_id, name, price_soles, credits, is_premium, is_active, unlimited_days=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                UPDATE credit_packages
                SET name = %s, price_soles = %s, credits = %s, 
                    is_premium = %s, is_active = %s, unlimited_days = %s
                WHERE id = %s
            """, (name, price_soles, credits, is_premium, is_active, unlimited_days, package_id))
            self.conn.commit()
            return cursor.rowcount > 0
        except Exception as e:
            print(f"Error update_credit_package: {e}")
            return False

    async def get_credit_package_by_key(self, plan_key):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT * FROM credit_packages WHERE plan_key = %s", (plan_key,))
            return cursor.fetchone()
        except Exception as e:
            print(f"Error get_credit_package_by_key: {e}")
            return None

    # ------------------------------------------------------------------ #
    #  Unlimited Status                                                    #
    # ------------------------------------------------------------------ #

    async def get_unlimited_status(self, user_id):
        """Returns {active, unlimited_until, unlimited_started_at, days_remaining} for a user."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT unlimited_until, unlimited_started_at FROM users WHERE id = %s",
                (user_id,)
            )
            row = cursor.fetchone()
            cursor.close()
            if not row or not row.get('unlimited_until'):
                return {'active': False, 'unlimited_until': None, 'unlimited_started_at': None, 'days_remaining': 0}
            until = row['unlimited_until']
            now = datetime.utcnow()
            # Make offset-naive if needed
            if hasattr(until, 'tzinfo') and until.tzinfo is not None:
                from datetime import timezone
                now = datetime.now(timezone.utc)
            active = until > now
            delta = until - now
            days_remaining = max(0, delta.days) if active else 0
            return {
                'active': active,
                'unlimited_until': until.isoformat() if until else None,
                'unlimited_started_at': row['unlimited_started_at'].isoformat() if row.get('unlimited_started_at') else None,
                'days_remaining': days_remaining,
            }
        except Exception as e:
            print(f"Error get_unlimited_status: {e}")
            return {'active': False, 'unlimited_until': None, 'unlimited_started_at': None, 'days_remaining': 0}
    async def grant_unlimited_access(self, user_id, days):
        """Admin: otorga acceso ilimitado por N días (N > 0).

        Devuelve False si los días no son positivos o si el usuario no existe
        (antes el UPDATE no filtraba nada y respondía True igualmente).
        """
        try:
            days = int(days)
        except (TypeError, ValueError):
            return False
        if days <= 0 or days > 3650:
            return False
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                UPDATE users
                SET is_premium = TRUE,
                    unlimited_until = GREATEST(
                        CASE WHEN unlimited_until > CURRENT_TIMESTAMP
                             THEN unlimited_until ELSE CURRENT_TIMESTAMP END,
                        CURRENT_TIMESTAMP
                    ) + INTERVAL '1 day' * %s,
                    unlimited_started_at = COALESCE(unlimited_started_at, CURRENT_TIMESTAMP)
                WHERE id = %s
            """, (days, user_id))
            ok = cursor.rowcount == 1
            self.conn.commit()
            cursor.close()
            return ok
        except Exception as e:
            print(f"Error grant_unlimited_access: {e}")
            return False

    # --- Banners Methods ---
    async def get_active_banners(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                SELECT * FROM banners 
                WHERE is_active = TRUE 
                ORDER BY display_order ASC, created_at DESC
            """)
            res = cursor.fetchall()
            cursor.close()
            return res
        except Exception as e:
            print(f"Error get_active_banners: {e}")
            return []

    async def get_all_banners(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT * FROM banners ORDER BY display_order ASC, created_at DESC")
            res = cursor.fetchall()
            cursor.close()
            return res
        except Exception as e:
            print(f"Error get_all_banners: {e}")
            return []

    async def create_banner(self, title, image_url_desktop, image_url_mobile, target_url, display_order=0):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("""
                INSERT INTO banners (title, image_url_desktop, image_url_mobile, target_url, display_order)
                VALUES (%s, %s, %s, %s, %s) RETURNING *
            """, (title, image_url_desktop, image_url_mobile, target_url, display_order))
            res = cursor.fetchone()
            self.conn.commit()
            cursor.close()
            return res
        except Exception as e:
            print(f"Error create_banner: {e}")
            return None

    async def update_banner(self, banner_id, is_active=None, display_order=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            updates = []
            params = []
            if is_active != None:
                updates.append("is_active = %s")
                params.append(is_active)
            if display_order != None:
                updates.append("display_order = %s")
                params.append(display_order)
                
            if not updates:
                return True
                
            params.append(banner_id)
            query = f"UPDATE banners SET {', '.join(updates)} WHERE id = %s"
            cursor.execute(query, params)
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error update_banner: {e}")
            return False

    async def delete_banner(self, banner_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("DELETE FROM banners WHERE id = %s", (banner_id,))
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error delete_banner: {e}")
            return False

    async def revoke_unlimited_access(self, user_id):
        """Admin: revoca el acceso ilimitado."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("UPDATE users SET is_premium = FALSE, unlimited_until = NULL WHERE id = %s", (user_id,))
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error revoke_unlimited_access: {e}")
            return False

    # ═══════════════════════════════════════════════════════════════════════
    # HARDENING INTEGRAL — seguridad, auditoría, historial y alertas
    # ═══════════════════════════════════════════════════════════════════════

    # ── Auditoría transaccional ──────────────────────────────────────────
    def _insertar_auditoria_tx(self, cursor, *, accion, resultado, actor=None,
                               objetivo=None, detalle=None, request_id=None,
                               ip=None, user_agent=None):
        """INSERT de bitácora usando el cursor de una transacción en curso.

        No hace commit: la operación de negocio y su auditoría se confirman
        juntas. El detalle pasa por el saneador de security.audit.
        """
        from security.audit import sanear_detalle
        actor = actor or {}
        objetivo = objetivo or {}
        cursor.execute(
            """
            INSERT INTO admin_audit_log
                (actor_user_id, actor_email, accion, resultado, objetivo_user_id,
                 objetivo_email, detalle, ip, user_agent, request_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
            RETURNING id
            """,
            (
                actor.get("id"), actor.get("email"), accion, resultado,
                objetivo.get("id"), objetivo.get("email"),
                json.dumps(sanear_detalle(detalle), default=str) if detalle else None,
                ip, (str(user_agent)[:400] if user_agent else None), request_id,
            ),
        )
        fila = cursor.fetchone()
        if not fila:
            return None
        # El cursor de la transacción es RealDict; se admite también tupla
        # para no depender del tipo de cursor del llamador.
        if isinstance(fila, dict):
            return fila.get("id")
        return fila[0]

    async def es_admin_autorizado(self, email):
        """True si el correo está en la lista blanca administrativa de la BD."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "SELECT 1 FROM security_admin_allowlist "
                "WHERE lower(email) = lower(%s) AND activo LIMIT 1",
                ((email or "").strip(),),
            )
            ok = cursor.fetchone() is not None
            cursor.close()
            return ok
        except Exception:
            return False

    async def get_admin_allowlist(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT email, activo, motivo, creado_at "
                "FROM security_admin_allowlist ORDER BY creado_at ASC"
            )
            filas = cursor.fetchall()
            cursor.close()
            for f in filas:
                if isinstance(f.get("creado_at"), datetime):
                    f["creado_at"] = iso(f["creado_at"])
            return filas
        except Exception:
            return []

    # ── TOTP: intentos persistentes (sobreviven a reinicios) ─────────────
    async def obtener_bloqueo_totp(self, user_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                """
                SELECT intentos_fallidos,
                       COALESCE(GREATEST(0, EXTRACT(EPOCH FROM (bloqueado_hasta - NOW()))), 0) AS bloqueado
                  FROM admin_totp WHERE user_id = %s
                """,
                (int(user_id),),
            )
            fila = cursor.fetchone()
            cursor.close()
            if not fila:
                return {"intentos": 0, "bloqueado": 0}
            return {
                "intentos": int(fila.get("intentos_fallidos") or 0),
                "bloqueado": int(float(fila.get("bloqueado") or 0)),
            }
        except Exception:
            return {"intentos": 0, "bloqueado": 0}

    async def registrar_fallo_totp(self, user_id, max_intentos=5, bloqueo_segundos=900):
        """Incrementa el fallo de forma persistente y devuelve el bloqueo."""
        async with self._admin_tx_lock:
            await self._ensure_connection()
            anterior = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                cursor.execute(
                    "SELECT intentos_fallidos, "
                    "COALESCE(GREATEST(0, EXTRACT(EPOCH FROM (bloqueado_hasta - NOW()))), 0) AS bloqueado "
                    "FROM admin_totp WHERE user_id = %s FOR UPDATE",
                    (int(user_id),),
                )
                fila = cursor.fetchone()
                if not fila:
                    self.conn.commit()
                    return {"intentos": 0, "bloqueado": 0}
                bloqueado = int(float(fila.get("bloqueado") or 0))
                if bloqueado > 0:
                    self.conn.commit()
                    return {"intentos": int(fila.get("intentos_fallidos") or 0), "bloqueado": bloqueado}
                fallos = int(fila.get("intentos_fallidos") or 0) + 1
                if fallos >= int(max_intentos):
                    cursor.execute(
                        "UPDATE admin_totp SET intentos_fallidos = 0, "
                        "bloqueado_hasta = NOW() + (%s * INTERVAL '1 second'), "
                        "ultimo_fallo_at = NOW() WHERE user_id = %s "
                        "RETURNING COALESCE(GREATEST(0, EXTRACT(EPOCH FROM (bloqueado_hasta - NOW()))), 0) AS bloqueado",
                        (int(bloqueo_segundos), int(user_id)),
                    )
                    nuevo = cursor.fetchone()
                    self.conn.commit()
                    return {"intentos": 0, "bloqueado": int(float((nuevo or {}).get("bloqueado") or bloqueo_segundos))}
                cursor.execute(
                    "UPDATE admin_totp SET intentos_fallidos = %s, ultimo_fallo_at = NOW() "
                    "WHERE user_id = %s",
                    (fallos, int(user_id)),
                )
                self.conn.commit()
                return {"intentos": fallos, "bloqueado": 0}
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Error registrar_fallo_totp: {e}")
                return {"intentos": 0, "bloqueado": 0}
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior
                except Exception:
                    pass

    async def limpiar_intentos_totp(self, user_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "UPDATE admin_totp SET intentos_fallidos = 0, bloqueado_hasta = NULL "
                "WHERE user_id = %s",
                (int(user_id),),
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception:
            return False

    # ── Configuración de seguridad ───────────────────────────────────────
    async def get_security_config(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT key, value, updated_at, updated_by FROM security_config ORDER BY key"
            )
            filas = cursor.fetchall()
            cursor.close()
            return {
                f["key"]: {
                    "value": f["value"],
                    "updated_at": iso(f["updated_at"]) if isinstance(f.get("updated_at"), datetime) else f.get("updated_at"),
                    "updated_by": f.get("updated_by"),
                }
                for f in filas
            }
        except Exception as e:
            print(f"Error get_security_config: {e}")
            return {}

    async def set_security_config(self, key, value, actor=None, *, accion,
                                  detalle=None, request_id=None, ip=None,
                                  user_agent=None):
        """Actualiza un parámetro y deja la auditoría en la misma transacción."""
        async with self._admin_tx_lock:
            await self._ensure_connection()
            anterior = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                cursor.execute("SELECT value FROM security_config WHERE key = %s FOR UPDATE", (key,))
                fila = cursor.fetchone()
                old = fila["value"] if fila else None
                cursor.execute(
                    """
                    INSERT INTO security_config (key, value, updated_at, updated_by)
                    VALUES (%s, %s::jsonb, NOW(), %s)
                    ON CONFLICT (key) DO UPDATE
                       SET value = EXCLUDED.value, updated_at = NOW(), updated_by = EXCLUDED.updated_by
                    """,
                    (key, json.dumps(value), (actor or {}).get("email")),
                )
                info = dict(detalle or {})
                info.update({"clave": key, "anterior": old, "nuevo": value})
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=accion, resultado="ok", actor=actor,
                    detalle=info, request_id=request_id, ip=ip, user_agent=user_agent,
                )
                self.conn.commit()
                return {"ok": True, "anterior": old, "nuevo": value, "audit_id": audit_id}
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Error set_security_config({key}): {e}")
                return {"ok": False, "error": "No se pudo guardar la configuración de seguridad"}
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior
                except Exception:
                    pass

    # ── DNI de prueba ────────────────────────────────────────────────────
    async def listar_test_dnis(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT dni, descripcion, activo, creado_por, creado_at "
                "FROM test_dni_list ORDER BY creado_at ASC"
            )
            filas = cursor.fetchall()
            cursor.close()
            for f in filas:
                if isinstance(f.get("creado_at"), datetime):
                    f["creado_at"] = iso(f["creado_at"])
            return filas
        except Exception:
            return []

    async def es_dni_prueba(self, dni):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "SELECT 1 FROM test_dni_list WHERE dni = %s AND activo LIMIT 1",
                (str(dni),),
            )
            ok = cursor.fetchone() is not None
            cursor.close()
            return ok
        except Exception:
            return False

    async def contar_dni_repetido(self, user_id, dni, minutos):
        """Cuántas veces el usuario consultó el mismo DNI en la ventana."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT COUNT(*) FROM search_history
                 WHERE user_id = %s AND search_term = %s
                   AND length(search_term) = 8
                   AND created_at >= NOW() - (%s * INTERVAL '1 minute')
                   AND attempted = TRUE
                   AND status IN ('completed', 'no_results', 'failed')
                """,
                (int(user_id), str(dni), int(minutos)),
            )
            total = int(cursor.fetchone()[0] or 0)
            cursor.close()
            return total
        except Exception:
            return 0

    async def get_dnis_recientes(self, user_id, minutos, limit=500):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                """
                SELECT search_term, search_type, status, operation_id, created_at
                  FROM search_history
                 WHERE user_id = %s
                   AND search_term ~ '^[0-9]{8}$'
                   AND created_at >= NOW() - (%s * INTERVAL '1 minute')
                   AND attempted = TRUE
                   AND status IN ('completed', 'no_results', 'failed')
                 ORDER BY created_at ASC
                 LIMIT %s
                """,
                (int(user_id), int(minutos), int(limit)),
            )
            filas = cursor.fetchall()
            cursor.close()
            return filas
        except Exception:
            return []

    async def agregar_test_dni(self, dni, descripcion, actor=None, *, request_id=None, ip=None, user_agent=None):
        from security import audit as audit_mod
        async with self._admin_tx_lock:
            await self._ensure_connection()
            anterior = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                cursor.execute(
                    "INSERT INTO test_dni_list (dni, descripcion, activo, creado_por) "
                    "VALUES (%s, %s, TRUE, %s) ON CONFLICT (dni) DO NOTHING RETURNING dni",
                    (dni, (descripcion or "")[:255], (actor or {}).get("email")),
                )
                if not cursor.fetchone():
                    self.conn.rollback()
                    return {"ok": False, "error": "Ese DNI ya está en la lista de pruebas."}
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.TEST_DNI_AGREGADO,
                    resultado=audit_mod.Resultado.OK, actor=actor,
                    detalle={"dni_masked": audit_mod.enmascarar_dni(dni),
                             "descripcion": (descripcion or "")[:200]},
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                self.conn.commit()
                return {"ok": True, "audit_id": audit_id}
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Error agregar_test_dni: {e}")
                return {"ok": False, "error": "No se pudo agregar el DNI de prueba."}
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior
                except Exception:
                    pass

    async def eliminar_test_dni(self, dni, actor=None, *, request_id=None, ip=None, user_agent=None):
        from security import audit as audit_mod
        async with self._admin_tx_lock:
            await self._ensure_connection()
            anterior = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                cursor.execute("DELETE FROM test_dni_list WHERE dni = %s RETURNING dni, descripcion", (dni,))
                fila = cursor.fetchone()
                if not fila:
                    self.conn.rollback()
                    return {"ok": False, "error": "Ese DNI no está en la lista de pruebas."}
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.TEST_DNI_ELIMINADO,
                    resultado=audit_mod.Resultado.OK, actor=actor,
                    detalle={"dni_masked": audit_mod.enmascarar_dni(dni),
                             "descripcion": fila.get("descripcion")},
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                self.conn.commit()
                return {"ok": True, "audit_id": audit_id}
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Error eliminar_test_dni: {e}")
                return {"ok": False, "error": "No se pudo eliminar el DNI de prueba."}
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior
                except Exception:
                    pass

    async def listar_cuentas_prueba(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT user_id, email, activo, motivo, autorizado_por, creado_at "
                "FROM security_test_accounts WHERE activo = TRUE ORDER BY creado_at ASC"
            )
            filas = cursor.fetchall()
            cursor.close()
            for f in filas:
                if isinstance(f.get("creado_at"), datetime):
                    f["creado_at"] = iso(f["creado_at"])
            return filas
        except Exception:
            return []

    async def agregar_cuenta_prueba(self, user_id, email, motivo, actor=None, *, request_id=None, ip=None, user_agent=None):
        from security import audit as audit_mod
        async with self._admin_tx_lock:
            await self._ensure_connection()
            anterior = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                cursor.execute(
                    "INSERT INTO security_test_accounts (user_id, email, activo, motivo, autorizado_por) "
                    "VALUES (%s, %s, TRUE, %s, %s) "
                    "ON CONFLICT (user_id) DO UPDATE SET activo = TRUE, motivo = EXCLUDED.motivo, "
                    "autorizado_por = EXCLUDED.autorizado_por, email = EXCLUDED.email "
                    "RETURNING user_id",
                    (int(user_id), email, (motivo or "")[:255], (actor or {}).get("email")),
                )
                cursor.fetchone()
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.CUENTA_PRUEBA_AUTORIZADA,
                    resultado=audit_mod.Resultado.OK, actor=actor,
                    objetivo={"id": int(user_id), "email": email},
                    detalle={"motivo": (motivo or "")[:200]},
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                self.conn.commit()
                return {"ok": True, "audit_id": audit_id}
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Error agregar_cuenta_prueba: {e}")
                return {"ok": False, "error": "No se pudo autorizar la cuenta de prueba."}
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior
                except Exception:
                    pass

    async def eliminar_cuenta_prueba(self, user_id, actor=None, *, request_id=None, ip=None, user_agent=None):
        from security import audit as audit_mod
        async with self._admin_tx_lock:
            await self._ensure_connection()
            anterior = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                cursor.execute(
                    "DELETE FROM security_test_accounts WHERE user_id = %s "
                    "RETURNING user_id, email",
                    (int(user_id),),
                )
                fila = cursor.fetchone()
                if not fila:
                    self.conn.rollback()
                    return {"ok": False, "error": "Esa cuenta no estaba autorizada."}
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.CUENTA_PRUEBA_RETIRADA,
                    resultado=audit_mod.Resultado.OK, actor=actor,
                    objetivo={"id": int(user_id), "email": fila.get("email")},
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                self.conn.commit()
                return {"ok": True, "audit_id": audit_id}
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Error eliminar_cuenta_prueba: {e}")
                return {"ok": False, "error": "No se pudo retirar la autorización."}
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior
                except Exception:
                    pass

    # ── Eventos de abuso ─────────────────────────────────────────────────
    async def upsert_abuse_event(self, *, incident_key, kind, severity, user_id,
                                 user_email, query_count, window_start, window_end,
                                 dni_masked=None, details=None, operation_id=None,
                                 status='alertado', alert_event_id=None):
        """Crea/actualiza un incidente agrupado. Devuelve (id, creado, alertar).

        La clave de incidente incluye la ventana de enfriamiento, de modo que
        las alertas repetidas del mismo comportamiento se agrupan en una sola
        fila y una sola notificación por ventana.
        """
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                """
                INSERT INTO abuse_events
                    (incident_key, kind, severity, user_id, user_email, query_count,
                     window_start, window_end, dni_masked, details, operation_id,
                     status, alert_event_id, alerted_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s,
                        CASE WHEN %s IS NOT NULL THEN NOW() ELSE NULL END)
                ON CONFLICT (incident_key) DO UPDATE
                   SET detected_at = NOW(),
                       severity = EXCLUDED.severity,
                       query_count = GREATEST(abuse_events.query_count, EXCLUDED.query_count),
                       window_start = LEAST(abuse_events.window_start, EXCLUDED.window_start),
                       window_end = GREATEST(abuse_events.window_end, EXCLUDED.window_end),
                       details = EXCLUDED.details,
                       alert_event_id = COALESCE(abuse_events.alert_event_id, EXCLUDED.alert_event_id)
                RETURNING id, (xmax = 0) AS created, alert_event_id, alerted_at
                """,
                (incident_key, kind, severity, int(user_id) if user_id else None,
                 user_email, int(query_count or 0), window_start, window_end,
                 dni_masked, json.dumps(details or {}, default=str), operation_id,
                 status, alert_event_id, alert_event_id),
            )
            fila = cursor.fetchone()
            self.conn.commit()
            cursor.close()
            return {
                "id": fila["id"],
                "creado": bool(fila.get("created")),
                "alert_event_id": fila.get("alert_event_id"),
                "alertado": fila.get("alerted_at") is not None,
            }
        except Exception as e:
            try:
                self.conn.rollback()
            except Exception:
                pass
            print(f"Error upsert_abuse_event: {e}")
            return {"id": None, "creado": False, "alert_event_id": None, "alertado": False}

    async def marcar_abuse_alertado(self, event_id, alert_event_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "UPDATE abuse_events SET alert_event_id = %s, alerted_at = NOW() "
                "WHERE id = %s",
                (alert_event_id, event_id),
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception:
            return False

    async def listar_abuse_events(self, limit=50, offset=0, kind=None, user_id=None,
                                   severity=None, desde=None, hasta=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            condiciones, params = [], []
            if kind:
                condiciones.append("a.kind = %s")
                params.append(kind)
            if user_id is not None:
                condiciones.append("a.user_id = %s")
                params.append(int(user_id))
            if severity:
                condiciones.append("a.severity = %s")
                params.append(severity)
            if desde:
                condiciones.append("a.detected_at >= %s")
                params.append(desde)
            if hasta:
                condiciones.append("a.detected_at <= %s")
                params.append(hasta)
            where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
            cursor.execute(f"""
                SELECT a.*, u.full_name as user_name
                FROM abuse_events a
                LEFT JOIN users u ON u.id = a.user_id
                {where}
                ORDER BY a.detected_at DESC, a.id DESC
                LIMIT %s OFFSET %s
            """, tuple(params + [int(limit), int(offset)]))
            filas = cursor.fetchall()
            cursor.close()
            for f in filas:
                for campo in ("detected_at", "window_start", "window_end", "alerted_at", "created_at"):
                    if isinstance(f.get(campo), datetime):
                        f[campo] = iso(f[campo])
                if f.get("operation_id") is not None:
                    f["operation_id"] = str(f["operation_id"])
            return filas
        except Exception as e:
            print(f"Error listar_abuse_events: {e}")
            return []

    async def contar_abuse_events(self, kind=None, user_id=None, severity=None,
                                  desde=None, hasta=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            condiciones, params = [], []
            if kind:
                condiciones.append("kind = %s")
                params.append(kind)
            if user_id is not None:
                condiciones.append("user_id = %s")
                params.append(int(user_id))
            if severity:
                condiciones.append("severity = %s")
                params.append(severity)
            if desde:
                condiciones.append("detected_at >= %s")
                params.append(desde)
            if hasta:
                condiciones.append("detected_at <= %s")
                params.append(hasta)
            where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
            cursor.execute(f"SELECT COUNT(*) AS total FROM abuse_events {where}", tuple(params))
            total = int(cursor.fetchone()["total"] or 0)
            cursor.close()
            return total
        except Exception:
            return 0

    # ── Outbox de alertas WhatsApp ───────────────────────────────────────
    async def enqueue_alert(self, event_type, payload, event_id=None, occurred_at=None):
        import uuid as _uuid
        event_id = str(event_id or _uuid.uuid4())
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                  INSERT INTO alert_outbox (event_id, event_type, payload, status, occurred_at)
                  VALUES (%s, %s, %s::jsonb, 'pending', %s::timestamptz)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING id
                """,
                  (event_id, event_type, json.dumps(payload or {}, default=str),
                   occurred_at),
            )
            row = cursor.fetchone()
            self.conn.commit()
            cursor.close()
            return {"event_id": event_id, "encolado": bool(row)}
        except Exception as e:
            try:
                self.conn.rollback()
            except Exception:
                pass
            print(f"Error enqueue_alert: {e}")
            return {"event_id": event_id, "encolado": False}

    async def claim_pending_alerts(self, limit=10):
        """Toma un lote pendiente de forma atómica (varios workers no duplican)."""
        await self._ensure_connection()
        cursor = None
        try:
            anterior = self.conn.autocommit
            self.conn.autocommit = False
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                """
                SELECT id FROM alert_outbox
                 WHERE status = 'pending' AND next_attempt_at <= NOW()
                 ORDER BY id ASC
                 LIMIT %s
                 FOR UPDATE SKIP LOCKED
                """,
                (int(limit),),
            )
            ids = [r["id"] for r in cursor.fetchall()]
            filas = []
            if ids:
                cursor.execute(
                    """
                    UPDATE alert_outbox
                       SET status = 'sending', attempts = attempts + 1, claimed_at = NOW()
                     WHERE id = ANY(%s)
                    RETURNING id, event_id, event_type, payload, attempts, last_error, created_at, occurred_at
                    """,
                    (ids,),
                )
                filas = cursor.fetchall()
            self.conn.commit()
            return filas
        except Exception as e:
            try:
                self.conn.rollback()
            except Exception:
                pass
            print(f"Error claim_pending_alerts: {e}")
            return []
        finally:
            if cursor:
                cursor.close()
            try:
                self.conn.autocommit = anterior
            except Exception:
                pass

    async def mark_alert_sent(self, alert_id):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "UPDATE alert_outbox SET status = 'sent', sent_at = NOW(), last_error = NULL "
                "WHERE id = %s",
                (int(alert_id),),
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception:
            return False

    async def mark_alert_failed(self, alert_id, error, attempts, max_attempts=8):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            if int(attempts) >= int(max_attempts):
                cursor.execute(
                    "UPDATE alert_outbox SET status = 'failed', last_error = %s, claimed_at = NULL "
                    "WHERE id = %s",
                    (str(error)[:500], int(alert_id)),
                )
            else:
                espera = min(600, max(5, 5 * (2 ** max(0, int(attempts) - 1))))
                cursor.execute(
                    "UPDATE alert_outbox SET status = 'pending', last_error = %s, "
                    "next_attempt_at = NOW() + (%s * INTERVAL '1 second'), claimed_at = NULL "
                    "WHERE id = %s",
                    (str(error)[:500], espera, int(alert_id)),
                )
            self.conn.commit()
            cursor.close()
            return True
        except Exception:
            return False

    async def alert_outbox_stats(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT status, COUNT(*) AS n FROM alert_outbox GROUP BY status"
            )
            filas = cursor.fetchall()
            cursor.close()
            stats = {"pending": 0, "sending": 0, "sent": 0, "failed": 0}
            for f in filas:
                stats[f["status"]] = int(f["n"])
            return stats
        except Exception:
            return {"pending": 0, "sending": 0, "sent": 0, "failed": 0}

    async def listar_alert_outbox(self, limit=20):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT id, event_id, event_type, status, attempts, last_error, "
                "next_attempt_at, sent_at, created_at FROM alert_outbox "
                "ORDER BY id DESC LIMIT %s",
                (int(limit),),
            )
            filas = cursor.fetchall()
            cursor.close()
            for f in filas:
                for campo in ("next_attempt_at", "sent_at", "created_at"):
                    if isinstance(f.get(campo), datetime):
                        f[campo] = iso(f[campo])
            return filas
        except Exception:
            return []

    @asynccontextmanager
    async def _admin_transaction(self):
        """Transacción administrativa serializada con cursor RealDict."""
        async with self._admin_tx_lock:
            await self._ensure_connection()
            anterior = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                yield cursor
                self.conn.commit()
            except Exception:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior
                except Exception:
                    pass

    # ── Operaciones administrativas atómicas (cambio + auditoría) ────────
    async def admin_ajustar_creditos(self, actor, user_id, delta, motivo, *,
                                     accion, request_id=None, ip=None, user_agent=None,
                                     otp_proposito=None):
        """Suma/resta créditos, credit_log y auditoría en una sola transacción."""
        from security import audit as audit_mod
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Cantidad inválida"}
        if delta == 0 or abs(delta) > MAX_CREDIT_GRANT:
            return {"ok": False, "error": "Cantidad fuera de rango"}
        motivo = (motivo or ("Ajuste administrativo" if delta > 0 else "Deducción admin")).strip()[:200]
        try:
            async with self._admin_transaction() as cursor:
                cursor.execute(
                    "SELECT id, email, full_name, credits, status, role FROM users "
                    "WHERE id = %s FOR UPDATE",
                    (int(user_id),),
                )
                objetivo = cursor.fetchone()
                if not objetivo:
                    return {"ok": False, "error": "Usuario no encontrado", "status": 404}
                antes = int(objetivo.get("credits") or 0)
                if delta > 0:
                    efectivo = delta
                    despues = antes + delta
                    if despues > MAX_CREDIT_BALANCE:
                        return {"ok": False, "error": "El saldo superaría el máximo permitido", "status": 400}
                else:
                    efectivo = -min(antes, abs(delta))
                    if efectivo == 0:
                        return {"ok": False, "error": "El usuario no tiene créditos para descontar", "status": 400}
                    despues = antes + efectivo
                cursor.execute(
                    "UPDATE users SET credits = %s WHERE id = %s",
                    (despues, int(user_id)),
                )
                cursor.execute(
                    "INSERT INTO credit_log (user_id, amount, reason, admin_email) "
                    "VALUES (%s, %s, %s, %s)",
                    (int(user_id), efectivo, motivo, (actor or {}).get("email", "")),
                )
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=accion, resultado=audit_mod.Resultado.OK,
                    actor=actor, objetivo=objetivo,
                    detalle={
                        "cantidad": efectivo,
                        "saldo_anterior": antes,
                        "saldo_posterior": despues,
                        "motivo": motivo,
                        "otp_verificado": True,
                        "otp_proposito": otp_proposito,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                return {
                    "ok": True, "user_id": int(user_id), "email": objetivo.get("email"),
                    "antes": antes, "despues": despues, "efectivo": efectivo,
                    "motivo": motivo, "audit_id": audit_id,
                }
        except Exception as e:
            print(f"Error admin_ajustar_creditos: {e}")
            return {"ok": False, "error": "No se pudo modificar el saldo; no se aplicó ningún cambio", "status": 500}

    async def admin_cambiar_estado(self, actor, user_id, estado, motivo, *,
                                   accion, request_id=None, ip=None, user_agent=None,
                                   otp_proposito=None):
        from security import audit as audit_mod
        try:
            async with self._admin_transaction() as cursor:
                cursor.execute(
                    "SELECT id, email, full_name, credits, status, role, last_ip FROM users "
                    "WHERE id = %s FOR UPDATE",
                    (int(user_id),),
                )
                objetivo = cursor.fetchone()
                if not objetivo:
                    return {"ok": False, "error": "Usuario no encontrado", "status": 404}
                if int(user_id) == int((actor or {}).get("id") or -1):
                    return {"ok": False, "error": "Un administrador no puede cambiar su propio estado", "status": 403}
                antes = objetivo.get("status") or "active"
                if antes == estado:
                    return {"ok": False, "error": f"La cuenta ya está en estado {estado}", "status": 400}
                cursor.execute("UPDATE users SET status = %s WHERE id = %s", (estado, int(user_id)))
                ips_baneadas = []
                # Al banear una cuenta se bloquean también sus IP (última IP e
                # IP recientes de su historial) para que no siga consultando
                # como visitante anónimo las búsquedas gratuitas.
                if estado == "banned":
                    ips = set()
                    if (objetivo.get("last_ip") or "").strip():
                        ips.add(objetivo["last_ip"].strip()[:45])
                    for consulta in (
                        "SELECT DISTINCT ip_address FROM search_history "
                        "WHERE user_id = %s AND ip_address IS NOT NULL "
                        "AND btrim(ip_address) <> '' AND btrim(ip_address) <> 'unknown' "
                        "ORDER BY ip_address LIMIT 50",
                        "SELECT DISTINCT ip_address FROM ip_account_links "
                        "WHERE user_id = %s AND ip_address IS NOT NULL "
                        "AND btrim(ip_address) <> '' AND btrim(ip_address) <> 'unknown' "
                        "ORDER BY ip_address LIMIT 50",
                    ):
                        try:
                            cursor.execute(consulta, (int(user_id),))
                            for fila in cursor.fetchall() or []:
                                ip_val = str(fila.get("ip_address") or "").strip()[:45]
                                if ip_val:
                                    ips.add(ip_val)
                        except Exception:
                            pass
                    for ip_val in sorted(ips):
                        cursor.execute(
                            "INSERT INTO banned_ips (ip_address, reason) VALUES (%s, %s) "
                            "ON CONFLICT (ip_address) DO NOTHING",
                            (ip_val, (motivo or f"Estado de cuenta cambiado a «{estado}» por admin").strip()[:200]),
                        )
                        ips_baneadas.append(ip_val)
                motivo_log = (motivo or f"Estado de cuenta cambiado a «{estado}» por admin").strip()[:200]
                cursor.execute(
                    "INSERT INTO credit_log (user_id, amount, reason, admin_email) "
                    "VALUES (%s, %s, %s, %s)",
                    (int(user_id), 0, motivo_log, (actor or {}).get("email", "")),
                )
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=accion, resultado=audit_mod.Resultado.OK,
                    actor=actor, objetivo=objetivo,
                    detalle={
                        "estado_anterior": antes, "estado_nuevo": estado,
                        "motivo": motivo_log, "otp_verificado": bool(otp_proposito),
                        "otp_proposito": otp_proposito,
                        "ips_baneadas": ips_baneadas,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                return {
                    "ok": True, "user_id": int(user_id), "email": objetivo.get("email"),
                    "antes": antes, "despues": estado, "motivo": motivo_log,
                    "audit_id": audit_id, "ips_baneadas": ips_baneadas,
                }
        except Exception as e:
            print(f"Error admin_cambiar_estado: {e}")
            return {"ok": False, "error": "No se pudo cambiar el estado; no se aplicó ningún cambio", "status": 500}

    async def admin_cambiar_premium(self, actor, user_id, is_premium, motivo, *,
                                    request_id=None, ip=None, user_agent=None,
                                    otp_proposito=None):
        from security import audit as audit_mod
        try:
            async with self._admin_transaction() as cursor:
                cursor.execute(
                    "SELECT id, email, full_name, credits, status, role, is_premium, unlimited_until "
                    "FROM users WHERE id = %s FOR UPDATE",
                    (int(user_id),),
                )
                objetivo = cursor.fetchone()
                if not objetivo:
                    return {"ok": False, "error": "Usuario no encontrado", "status": 404}
                antes = bool(objetivo.get("is_premium"))
                if antes == bool(is_premium):
                    return {"ok": False, "error": "La membresía ya tiene ese valor", "status": 400}
                cursor.execute(
                    "UPDATE users SET is_premium = %s WHERE id = %s",
                    (bool(is_premium), int(user_id)),
                )
                motivo_log = (motivo or ("Premium otorgado por admin" if is_premium else "Premium retirado por admin"))[:200]
                cursor.execute(
                    "INSERT INTO credit_log (user_id, amount, reason, admin_email) "
                    "VALUES (%s, %s, %s, %s)",
                    (int(user_id), 0, motivo_log, (actor or {}).get("email", "")),
                )
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.PREMIUM_CAMBIADO,
                    resultado=audit_mod.Resultado.OK, actor=actor, objetivo=objetivo,
                    detalle={
                        "is_premium_anterior": antes, "is_premium_nuevo": bool(is_premium),
                        "motivo": motivo_log, "otp_verificado": True,
                        "otp_proposito": otp_proposito,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                return {
                    "ok": True, "user_id": int(user_id), "email": objetivo.get("email"),
                    "antes": antes, "despues": bool(is_premium), "motivo": motivo_log,
                    "audit_id": audit_id,
                }
        except Exception as e:
            print(f"Error admin_cambiar_premium: {e}")
            return {"ok": False, "error": "No se pudo cambiar la membresía; no se aplicó ningún cambio", "status": 500}

    async def admin_update_setting(self, actor, key, value, *, request_id=None,
                                   ip=None, user_agent=None, otp_proposito=None):
        """Cambia un flag global y deja auditoría en la misma transacción."""
        from security import audit as audit_mod
        try:
            async with self._admin_transaction() as cursor:
                cursor.execute(
                    "SELECT setting_value, label FROM system_settings WHERE setting_key = %s FOR UPDATE",
                    (key,),
                )
                fila = cursor.fetchone()
                if not fila:
                    return {"ok": False, "error": "Configuración no encontrada", "status": 404}
                anterior = fila.get("setting_value")
                cursor.execute(
                    "UPDATE system_settings SET setting_value = %s, updated_at = CURRENT_TIMESTAMP "
                    "WHERE setting_key = %s",
                    (bool(value), key),
                )
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.CONFIG_CAMBIADA,
                    resultado=audit_mod.Resultado.OK, actor=actor,
                    detalle={
                        "clave": key, "etiqueta": fila.get("label"),
                        "anterior": bool(anterior), "nuevo": bool(value),
                        "otp_verificado": True, "otp_proposito": otp_proposito,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                return {"ok": True, "anterior": bool(anterior),
                        "nuevo": bool(value), "audit_id": audit_id}
        except Exception as e:
            print(f"Error admin_update_setting: {e}")
            return {"ok": False, "error": "No se pudo guardar la configuración", "status": 500}

    async def admin_otorgar_ilimitado(self, actor, user_id, days, motivo, *,
                                       request_id=None, ip=None, user_agent=None,
                                       otp_proposito=None, origen="admin"):
        from security import audit as audit_mod
        try:
            days = int(days)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Días inválidos", "status": 400}
        if days <= 0 or days > 3650:
            return {"ok": False, "error": "Los días deben estar entre 1 y 3650", "status": 400}
        try:
            async with self._admin_transaction() as cursor:
                cursor.execute(
                    "SELECT id, email, full_name, credits, status, role, is_premium, "
                    "unlimited_until, unlimited_started_at FROM users WHERE id = %s FOR UPDATE",
                    (int(user_id),),
                )
                objetivo = cursor.fetchone()
                if not objetivo:
                    return {"ok": False, "error": "Usuario no encontrado", "status": 404}
                antes_until = objetivo.get("unlimited_until")
                antes_premium = bool(objetivo.get("is_premium"))
                cursor.execute(
                    """
                    UPDATE users
                       SET is_premium = TRUE,
                           unlimited_until = GREATEST(
                               CASE WHEN unlimited_until > CURRENT_TIMESTAMP
                                    THEN unlimited_until ELSE CURRENT_TIMESTAMP END,
                               CURRENT_TIMESTAMP
                           ) + INTERVAL '1 day' * %s,
                           unlimited_started_at = COALESCE(unlimited_started_at, CURRENT_TIMESTAMP)
                     WHERE id = %s
                    RETURNING unlimited_until
                    """,
                    (days, int(user_id)),
                )
                hasta = cursor.fetchone()["unlimited_until"]
                motivo_log = (motivo or f"Acceso ilimitado otorgado por {days} días")[:200]
                cursor.execute(
                    "INSERT INTO credit_log (user_id, amount, reason, admin_email) "
                    "VALUES (%s, %s, %s, %s)",
                    (int(user_id), 0, motivo_log, (actor or {}).get("email", "")),
                )
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.ILIMITADO_OTORGADO,
                    resultado=audit_mod.Resultado.OK, actor=actor, objetivo=objetivo,
                    detalle={
                        "dias": days, "origen": origen,
                        "is_premium_anterior": antes_premium,
                        "unlimited_until_anterior": iso(antes_until) if isinstance(antes_until, datetime) else antes_until,
                        "unlimited_until_nuevo": iso(hasta) if isinstance(hasta, datetime) else hasta,
                        "motivo": motivo_log, "otp_verificado": True,
                        "otp_proposito": otp_proposito,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                return {
                    "ok": True, "user_id": int(user_id), "email": objetivo.get("email"),
                    "dias": days, "unlimited_until": iso(hasta) if isinstance(hasta, datetime) else hasta,
                    "audit_id": audit_id, "motivo": motivo_log,
                }
        except Exception as e:
            print(f"Error admin_otorgar_ilimitado: {e}")
            return {"ok": False, "error": "No se pudo otorgar el acceso ilimitado", "status": 500}

    async def admin_revocar_ilimitado(self, actor, user_id, motivo, *,
                                       request_id=None, ip=None, user_agent=None,
                                       otp_proposito=None):
        from security import audit as audit_mod
        try:
            async with self._admin_transaction() as cursor:
                cursor.execute(
                    "SELECT id, email, full_name, credits, status, role, is_premium, "
                    "unlimited_until FROM users WHERE id = %s FOR UPDATE",
                    (int(user_id),),
                )
                objetivo = cursor.fetchone()
                if not objetivo:
                    return {"ok": False, "error": "Usuario no encontrado", "status": 404}
                antes_premium = bool(objetivo.get("is_premium"))
                antes_until = objetivo.get("unlimited_until")
                if not antes_premium and not antes_until:
                    return {"ok": False, "error": "El usuario no tiene acceso ilimitado activo", "status": 400}
                cursor.execute(
                    "UPDATE users SET is_premium = FALSE, unlimited_until = NULL, "
                    "unlimited_started_at = NULL WHERE id = %s",
                    (int(user_id),),
                )
                motivo_log = (motivo or "Acceso ilimitado revocado por admin")[:200]
                cursor.execute(
                    "INSERT INTO credit_log (user_id, amount, reason, admin_email) "
                    "VALUES (%s, %s, %s, %s)",
                    (int(user_id), 0, motivo_log, (actor or {}).get("email", "")),
                )
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.ILIMITADO_REVOCADO,
                    resultado=audit_mod.Resultado.OK, actor=actor, objetivo=objetivo,
                    detalle={
                        "is_premium_anterior": antes_premium,
                        "unlimited_until_anterior": iso(antes_until) if isinstance(antes_until, datetime) else antes_until,
                        "motivo": motivo_log, "otp_verificado": True,
                        "otp_proposito": otp_proposito,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                return {
                    "ok": True, "user_id": int(user_id), "email": objetivo.get("email"),
                    "audit_id": audit_id, "motivo": motivo_log,
                }
        except Exception as e:
            print(f"Error admin_revocar_ilimitado: {e}")
            return {"ok": False, "error": "No se pudo revocar el acceso ilimitado", "status": 500}

    async def admin_resolver_promo(self, actor, req_id, status, *,
                                    request_id=None, ip=None, user_agent=None,
                                    otp_proposito=None, dias=5):
        """Aprobar/rechazar promo y aplicar el bono en la misma transacción."""
        from security import audit as audit_mod
        if status not in ("approved", "rejected"):
            return {"ok": False, "error": "Estado inválido", "status": 400}
        try:
            async with self._admin_transaction() as cursor:
                cursor.execute(
                    "SELECT id, user_id, status FROM promo_requests WHERE id = %s FOR UPDATE",
                    (int(req_id),),
                )
                promo = cursor.fetchone()
                if not promo:
                    return {"ok": False, "error": "La solicitud no existe", "status": 404}
                if (promo.get("status") or "pending") != "pending":
                    return {"ok": False, "error": "La solicitud ya fue procesada", "status": 409}
                user_id = int(promo["user_id"])
                cursor.execute(
                    "SELECT id, email, full_name, credits, status, role, is_premium, "
                    "unlimited_until, unlimited_started_at FROM users WHERE id = %s FOR UPDATE",
                    (user_id,),
                )
                objetivo = cursor.fetchone()
                if not objetivo:
                    return {"ok": False, "error": "Usuario de la promo no encontrado", "status": 404}
                cursor.execute(
                    "UPDATE promo_requests SET status = %s, reviewed_by = %s, "
                    "reviewed_at = CURRENT_TIMESTAMP WHERE id = %s",
                    (status, int((actor or {}).get("id") or 0), int(req_id)),
                )
                if status == "approved":
                    antes_until = objetivo.get("unlimited_until")
                    cursor.execute(
                        """
                        UPDATE users
                           SET is_premium = TRUE,
                               unlimited_until = GREATEST(
                                   CASE WHEN unlimited_until > CURRENT_TIMESTAMP
                                        THEN unlimited_until ELSE CURRENT_TIMESTAMP END,
                                   CURRENT_TIMESTAMP
                               ) + INTERVAL '1 day' * %s,
                               unlimited_started_at = COALESCE(unlimited_started_at, CURRENT_TIMESTAMP)
                         WHERE id = %s
                        RETURNING unlimited_until
                        """,
                        (int(dias), user_id),
                    )
                    hasta = cursor.fetchone()["unlimited_until"]
                    motivo = f"Bono {dias} días ilimitados por Promo TikTok"
                    cursor.execute(
                        "INSERT INTO credit_log (user_id, amount, reason, admin_email) "
                        "VALUES (%s, %s, %s, %s)",
                        (user_id, 0, motivo, (actor or {}).get("email", "")),
                    )
                    audit_id = self._insertar_auditoria_tx(
                        cursor, accion=audit_mod.Accion.ILIMITADO_OTORGADO,
                        resultado=audit_mod.Resultado.OK, actor=actor, objetivo=objetivo,
                        detalle={
                            "dias": int(dias), "origen": "promo_tiktok", "req_id": int(req_id),
                            "unlimited_until_anterior": iso(antes_until) if isinstance(antes_until, datetime) else antes_until,
                            "unlimited_until_nuevo": iso(hasta) if isinstance(hasta, datetime) else hasta,
                            "motivo": motivo, "otp_verificado": True,
                            "otp_proposito": otp_proposito,
                        },
                        request_id=request_id, ip=ip, user_agent=user_agent,
                    )
                    return {
                        "ok": True, "user_id": user_id, "email": objetivo.get("email"),
                        "unlimited_until": iso(hasta) if isinstance(hasta, datetime) else hasta,
                        "audit_id": audit_id, "status": status,
                    }
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.PROMO_RECHAZADA,
                    resultado=audit_mod.Resultado.OK, actor=actor,
                    objetivo={"id": user_id},
                    detalle={"req_id": int(req_id), "motivo": "Solicitud de promo rechazada"},
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                return {"ok": True, "user_id": user_id, "audit_id": audit_id, "status": status}
        except Exception as e:
            print(f"Error admin_resolver_promo: {e}")
            return {"ok": False, "error": "No se pudo resolver la promo; no se aplicó ningún cambio", "status": 500}

    async def admin_banear_ip(self, actor, ip_address, reason, *, tambien_cuenta_id=None,
                               request_id=None, ip=None, user_agent=None, otp_proposito=None):
        from security import audit as audit_mod
        ip_address = (ip_address or "").strip()[:45]
        reason = (reason or "Admin ban").strip()[:200]
        try:
            async with self._admin_transaction() as cursor:
                objetivo = None
                if tambien_cuenta_id is not None:
                    cursor.execute(
                        "SELECT id, email, full_name, credits, status, role, last_ip FROM users "
                        "WHERE id = %s FOR UPDATE",
                        (int(tambien_cuenta_id),),
                    )
                    objetivo = cursor.fetchone()
                    if not objetivo:
                        return {"ok": False, "error": "Usuario no encontrado", "status": 404}
                    if not ip_address:
                        ip_address = (objetivo.get("last_ip") or "").strip()[:45]
                    if not ip_address:
                        return {"ok": False, "error": "El usuario no tiene una IP registrada", "status": 400}
                if not ip_address:
                    return {"ok": False, "error": "IP inválida", "status": 400}
                cursor.execute(
                    "SELECT id FROM banned_ips WHERE ip_address = %s", (ip_address,)
                )
                ya_existia = cursor.fetchone() is not None
                cursor.execute(
                    "INSERT INTO banned_ips (ip_address, reason) VALUES (%s, %s) "
                    "ON CONFLICT (ip_address) DO NOTHING",
                    (ip_address, reason),
                )
                audit_ids = []
                audit_ids.append(self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.IP_BANEADA,
                    resultado=audit_mod.Resultado.OK, actor=actor, objetivo=objetivo,
                    detalle={
                        "ip": ip_address, "motivo": reason, "ya_existia": ya_existia,
                        "otp_verificado": bool(otp_proposito), "otp_proposito": otp_proposito,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                ))
                estado_nuevo = None
                if tambien_cuenta_id is not None and objetivo:
                    estado_nuevo = "banned"
                    if (objetivo.get("status") or "active") != estado_nuevo:
                        cursor.execute(
                            "UPDATE users SET status = 'banned' WHERE id = %s",
                            (int(tambien_cuenta_id),),
                        )
                        cursor.execute(
                            "INSERT INTO credit_log (user_id, amount, reason, admin_email) "
                            "VALUES (%s, %s, %s, %s)",
                            (int(tambien_cuenta_id), 0,
                             f"Estado de cuenta cambiado a «banned» por admin (bloqueo de IP)",
                             (actor or {}).get("email", "")),
                        )
                        audit_ids.append(self._insertar_auditoria_tx(
                            cursor, accion=audit_mod.Accion.USUARIO_BANEADO,
                            resultado=audit_mod.Resultado.OK, actor=actor, objetivo=objetivo,
                            detalle={
                                "estado_anterior": objetivo.get("status"),
                                "estado_nuevo": "banned", "motivo": reason,
                                "ip": ip_address, "otp_verificado": bool(otp_proposito),
                                "otp_proposito": otp_proposito,
                            },
                            request_id=request_id, ip=ip, user_agent=user_agent,
                        ))
                return {
                    "ok": True, "ip": ip_address, "ya_existia": ya_existia,
                    "cuenta_baneada": estado_nuevo == "banned" if objetivo else False,
                    "audit_ids": audit_ids,
                }
        except Exception as e:
            print(f"Error admin_banear_ip: {e}")
            return {"ok": False, "error": "No se pudo banear la IP", "status": 500}

    async def listar_ips_baneadas(self):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                "SELECT id, ip_address, reason, banned_at FROM banned_ips "
                "ORDER BY banned_at DESC"
            )
            filas = cursor.fetchall()
            cursor.close()
            for f in filas:
                if isinstance(f.get("banned_at"), datetime):
                    f["banned_at"] = iso(f["banned_at"])
            return filas
        except Exception:
            return []

    async def admin_desbanear_ip(self, actor, ban_id, *, request_id=None, ip=None,
                                  user_agent=None, otp_proposito=None):
        from security import audit as audit_mod
        try:
            async with self._admin_transaction() as cursor:
                cursor.execute(
                    "SELECT id, ip_address, reason FROM banned_ips WHERE id = %s FOR UPDATE",
                    (int(ban_id),),
                )
                fila = cursor.fetchone()
                if not fila:
                    return {"ok": False, "error": "Registro de IP no encontrado", "status": 404}
                cursor.execute("DELETE FROM banned_ips WHERE id = %s", (int(ban_id),))
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.IP_DESBANEADA,
                    resultado=audit_mod.Resultado.OK, actor=actor,
                    detalle={
                        "ip": fila.get("ip_address"), "motivo": fila.get("reason"),
                        "otp_verificado": True, "otp_proposito": otp_proposito,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                return {"ok": True, "ip": fila.get("ip_address"), "audit_id": audit_id}
        except Exception as e:
            print(f"Error admin_desbanear_ip: {e}")
            return {"ok": False, "error": "No se pudo desbanear la IP", "status": 500}

    # ── Intentos administrativos denegados y multi-cuenta por IP ─────────
    async def registrar_intento_admin_denegado(self, ip_address, path="", method="",
                                                status_code=401, user_id=None,
                                                user_email=None):
        ip_address = (ip_address or "").strip()[:45]
        if not ip_address or ip_address == "unknown":
            return False
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                INSERT INTO admin_access_attempts
                    (ip_address, path, method, status_code, user_id, user_email)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    ip_address,
                    str(path or "")[:400],
                    str(method or "")[:16],
                    int(status_code or 401),
                    int(user_id) if user_id is not None else None,
                    str(user_email)[:255] if user_email else None,
                ),
            )
            cursor.close()
            return True
        except Exception as e:
            print(f"Error registrar_intento_admin_denegado: {e}")
            return False

    async def contar_intentos_admin_denegados(self, ip_address, window_minutes: int = 15):
        ip_address = (ip_address or "").strip()[:45]
        if not ip_address or ip_address == "unknown":
            return {"en_ventana": 0, "hoy": 0}
        await self._ensure_connection()
        try:
            window_minutes = max(1, min(1440, int(window_minutes or 15)))
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                """
                SELECT
                    COUNT(*) FILTER (
                        WHERE (created_at AT TIME ZONE 'America/Lima')::date
                              = (NOW() AT TIME ZONE 'America/Lima')::date
                          AND created_at >= NOW() - (%s * INTERVAL '1 minute')
                    ) AS en_ventana,
                    COUNT(*) FILTER (
                        WHERE (created_at AT TIME ZONE 'America/Lima')::date
                              = (NOW() AT TIME ZONE 'America/Lima')::date
                    ) AS hoy
                FROM admin_access_attempts
                WHERE ip_address = %s
                """,
                (window_minutes, ip_address),
            )
            fila = cursor.fetchone() or {}
            cursor.close()
            return {
                "en_ventana": int(fila.get("en_ventana") or 0),
                "hoy": int(fila.get("hoy") or 0),
            }
        except Exception as e:
            print(f"Error contar_intentos_admin_denegados: {e}")
            return {"en_ventana": 0, "hoy": 0}

    async def listar_ips_multicuenta(self, min_cuentas: int = 2, horas: int | None = None):
        """Lista IPs con múltiples cuentas no-administradoras."""
        await self._ensure_connection()
        try:
            from security import admin_auth
            admins_env = {e.strip().lower() for e in (admin_auth.lista_administradores_autorizados() or []) if e}
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            if horas and int(horas) > 0:
                cursor.execute(
                    """
                    SELECT id, email, full_name, role, status, last_ip, created_at
                    FROM users
                    WHERE last_ip IS NOT NULL AND TRIM(last_ip) <> ''
                      AND created_at > NOW() - (%s * INTERVAL '1 hour')
                    ORDER BY created_at DESC
                    """,
                    (int(horas),),
                )
            else:
                cursor.execute(
                    """
                    SELECT id, email, full_name, role, status, last_ip, created_at
                    FROM users
                    WHERE last_ip IS NOT NULL AND TRIM(last_ip) <> ''
                    ORDER BY created_at DESC
                    """
                )
            filas = cursor.fetchall() or []
            cursor.execute("SELECT ip_address FROM banned_ips")
            ips_baneadas = {r["ip_address"] for r in (cursor.fetchall() or [])}
            cursor.close()

            por_ip: dict[str, dict] = {}
            for u in filas:
                ip = (u.get("last_ip") or "").strip()
                if not ip or ip == "unknown":
                    continue
                email_low = (u.get("email") or "").strip().lower()
                es_admin = (u.get("role") == "admin") or (email_low in admins_env)
                grupo = por_ip.setdefault(ip, {
                    "ip_address": ip,
                    "tiene_admin": False,
                    "ip_baneada": ip in ips_baneadas,
                    "no_admin_total": 0,
                    "no_admin_activas": 0,
                    "no_admin_baneadas": 0,
                    "cuentas": [],
                })
                if es_admin:
                    grupo["tiene_admin"] = True
                else:
                    grupo["no_admin_total"] += 1
                    if (u.get("status") or "active") == "banned":
                        grupo["no_admin_baneadas"] += 1
                    else:
                        grupo["no_admin_activas"] += 1
                grupo["cuentas"].append({
                    "id": u.get("id"),
                    "email": u.get("email"),
                    "full_name": u.get("full_name"),
                    "role": u.get("role"),
                    "status": u.get("status") or "active",
                    "es_admin": es_admin,
                    "created_at": iso(u["created_at"]) if isinstance(u.get("created_at"), datetime) else u.get("created_at"),
                })

            resultado = [
                g for g in por_ip.values()
                if g["no_admin_total"] >= max(2, int(min_cuentas or 2))
            ]
            resultado.sort(key=lambda g: (g["no_admin_activas"], g["no_admin_total"]), reverse=True)
            return resultado
        except Exception as e:
            print(f"Error listar_ips_multicuenta: {e}")
            return []

    async def banear_cuentas_por_ip(self, actor, ip_address, reason, *,
                                    banear_ip: bool = True, horas: int | None = None,
                                    request_id=None, ip=None, user_agent=None,
                                    otp_proposito=None):
        """Banea todas las cuentas no-administradoras asociadas a una IP.

        Nunca banea administradores (por rol ni por ADMIN_EMAILS). Si algún
        administrador comparte esa IP, tampoco se bloquea la IP en `banned_ips`
        para no expulsar al propietario/admin del panel.
        """
        from security import admin_auth, audit as audit_mod
        ip_address = (ip_address or "").strip()[:45]
        reason = (reason or "Demasiadas cuentas creadas desde la misma IP").strip()[:200]
        if not ip_address or ip_address == "unknown":
            return {"ok": False, "error": "IP inválida", "status": 400}
        admins_env = {e.strip().lower() for e in (admin_auth.lista_administradores_autorizados() or []) if e}
        try:
            async with self._admin_transaction() as cursor:
                if horas and int(horas) > 0:
                    cursor.execute(
                        """
                        SELECT id, email, full_name, credits, status, role, last_ip
                        FROM users
                        WHERE last_ip = %s
                          AND created_at > NOW() - (%s * INTERVAL '1 hour')
                        FOR UPDATE
                        """,
                        (ip_address, int(horas)),
                    )
                else:
                    cursor.execute(
                        """
                        SELECT id, email, full_name, credits, status, role, last_ip
                        FROM users
                        WHERE last_ip = %s
                        FOR UPDATE
                        """,
                        (ip_address,),
                    )
                usuarios = cursor.fetchall() or []
                tiene_admin = False
                cuentas_baneadas = []
                for u in usuarios:
                    email_low = (u.get("email") or "").strip().lower()
                    if u.get("role") == "admin" or email_low in admins_env:
                        tiene_admin = True
                        continue
                    if (u.get("status") or "active") == "banned":
                        continue
                    cursor.execute(
                        "UPDATE users SET status = 'banned' WHERE id = %s",
                        (int(u["id"]),),
                    )
                    cursor.execute(
                        "INSERT INTO credit_log (user_id, amount, reason, admin_email) "
                        "VALUES (%s, %s, %s, %s)",
                        (int(u["id"]), 0, reason, (actor or {}).get("email", "sistema:auto_ban")),
                    )
                    self._insertar_auditoria_tx(
                        cursor, accion=audit_mod.Accion.USUARIO_BANEADO,
                        resultado=audit_mod.Resultado.OK, actor=actor, objetivo=u,
                        detalle={
                            "estado_anterior": u.get("status"),
                            "estado_nuevo": "banned",
                            "motivo": reason,
                            "ip": ip_address,
                            "origen": "multi_cuenta_ip",
                            "otp_proposito": otp_proposito,
                        },
                        request_id=request_id, ip=ip, user_agent=user_agent,
                    )
                    cuentas_baneadas.append({"id": u.get("id"), "email": u.get("email")})

                ip_baneada = False
                if banear_ip and not tiene_admin:
                    cursor.execute(
                        "INSERT INTO banned_ips (ip_address, reason) VALUES (%s, %s) "
                        "ON CONFLICT (ip_address) DO NOTHING",
                        (ip_address, reason),
                    )
                    self._insertar_auditoria_tx(
                        cursor, accion=audit_mod.Accion.IP_BANEADA,
                        resultado=audit_mod.Resultado.OK, actor=actor,
                        detalle={
                            "ip": ip_address, "motivo": reason,
                            "origen": "multi_cuenta_ip",
                            "cuentas_baneadas": len(cuentas_baneadas),
                            "otp_proposito": otp_proposito,
                        },
                        request_id=request_id, ip=ip, user_agent=user_agent,
                    )
                    ip_baneada = True
                return {
                    "ok": True,
                    "ip": ip_address,
                    "tiene_admin": tiene_admin,
                    "ip_baneada": ip_baneada,
                    "cuentas_baneadas": cuentas_baneadas,
                    "total_baneadas": len(cuentas_baneadas),
                }
        except Exception as e:
            print(f"Error banear_cuentas_por_ip({ip_address}): {e}")
            return {"ok": False, "error": "No se pudo banear las cuentas de esta IP", "status": 500}

    async def admin_revocar_rol_admin(self, actor, user_id, *, request_id=None,
                                       ip=None, user_agent=None, otp_proposito=None):
        from security import audit as audit_mod
        from security import admin_auth
        try:
            async with self._admin_transaction() as cursor:
                cursor.execute(
                    "SELECT id, email, full_name, credits, status, role FROM users "
                    "WHERE id = %s FOR UPDATE",
                    (int(user_id),),
                )
                objetivo = cursor.fetchone()
                if not objetivo:
                    return {"ok": False, "error": "Usuario no encontrado", "status": 404}
                if admin_auth.es_propietario(objetivo.get("email")):
                    return {"ok": False, "error": "La cuenta propietaria no puede degradarse", "status": 403}
                if (objetivo.get("role") or "") != "admin":
                    return {"ok": False, "error": "Esa cuenta no tiene rol de administrador", "status": 400}
                cursor.execute("UPDATE users SET role = 'user' WHERE id = %s", (int(user_id),))
                cursor.execute(
                    "UPDATE admin_sessions SET revocada_at = NOW(), revocada_por = %s, "
                    "motivo = 'rol_revocado' WHERE user_id = %s AND revocada_at IS NULL",
                    ((actor or {}).get("email", "propietario"), int(user_id)),
                )
                audit_id = self._insertar_auditoria_tx(
                    cursor, accion=audit_mod.Accion.ROL_CAMBIADO,
                    resultado=audit_mod.Resultado.OK, actor=actor, objetivo=objetivo,
                    detalle={
                        "de": "admin", "a": "user", "motivo": "Revocación de rol administrativo",
                        "otp_verificado": True, "otp_proposito": otp_proposito,
                    },
                    request_id=request_id, ip=ip, user_agent=user_agent,
                )
                return {"ok": True, "user_id": int(user_id), "email": objetivo.get("email"), "audit_id": audit_id}
        except Exception as e:
            print(f"Error admin_revocar_rol_admin: {e}")
            return {"ok": False, "error": "No se pudo revocar el rol", "status": 500}

    async def get_banned_query_terms(self, max_rows=10000):
        """Consultas ejecutadas por usuarios actualmente baneados.

        Se usa para detectar evasión de baneo: otra cuenta que repita una de
        esas búsquedas podrá ser bloqueada antes de consultar al bot. Solo se
        incluyen intentos que llegaron al servicio (completados, sin resultados
        o fallidos tras intentarse), no rechazos previos de cuota/seguridad.
        """
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                """
                SELECT sh.search_term, sh.search_type, sh.status,
                       u.id AS user_id
                  FROM search_history sh
                  LEFT JOIN users u ON u.id = sh.user_id
                 WHERE sh.search_term IS NOT NULL
                   AND btrim(sh.search_term) <> ''
                   AND (sh.status IN ('completed', 'no_results')
                        OR (sh.attempted = TRUE AND sh.status = 'failed'))
                   AND (
                       u.status = 'banned'
                       OR sh.ip_address IN (SELECT ip_address FROM banned_ips)
                   )
                 ORDER BY sh.created_at DESC
                 LIMIT %s
                """,
                (max(1, min(int(max_rows or 10000), 50000)),),
            )
            filas = cursor.fetchall()
            cursor.close()
            return filas
        except Exception as exc:
            print(f"Error get_banned_query_terms: {exc}")
            # `None` distingue un fallo de una lista legítimamente vacía. El
            # llamador no debe cachear un error como si fuera «no hay nada que
            # vigilar».
            return None

    async def auto_ban_usuario(self, user_id, motivo, *, usuario_email=None,
                               dni_masked=None, incident_key=None,
                               incident_kind="auto_ban", severity="alta",
                               audit_action=None, origin="sistema:auto_ban",
                               credit_reason="Baneo automático",
                               extra_details=None, request_id=None,
                               ip=None, user_agent=None):
        """Banea una cuenta de forma transaccional y deja auditoría/incidente.

        Es la pieza compartida por las reglas automáticas (DNI de prueba y
        repetición de consultas de usuarios baneados). Nunca guarda el término
        completo: la auditoría y `abuse_events` reciben solo la versión
        enmascarada. Las alertas se emiten después del COMMIT, en el llamador.
        """
        from security import audit as audit_mod
        try:
            async with self._admin_transaction() as cursor:
                cursor.execute(
                    "SELECT id, email, full_name, credits, status, role, last_ip FROM users "
                    "WHERE id = %s FOR UPDATE",
                    (int(user_id),),
                )
                objetivo = cursor.fetchone()
                if not objetivo:
                    return {"ok": False, "error": "Usuario no encontrado", "status": 404}
                if str(objetivo.get("role") or "").lower() == "admin":
                    return {"ok": False, "error": "No se puede banear automáticamente a un administrador",
                            "status": 403}
                estado_anterior = objetivo.get("status") or "active"
                ya_baneado = estado_anterior == "banned"
                if not ya_baneado:
                    cursor.execute(
                        "UPDATE users SET status = 'banned' WHERE id = %s", (int(user_id),)
                    )
                    cursor.execute(
                        "INSERT INTO credit_log (user_id, amount, reason, admin_email) "
                        "VALUES (%s, %s, %s, %s)",
                        (int(user_id), 0, (credit_reason or "Baneo automático")[:120],
                         "sistema:auto_ban"),
                    )
                # El baneo también bloquea la IP de la cuenta, incluso si la
                # cuenta ya estaba baneada, para impedir consultas anónimas.
                ips_auto = set()
                for ip_val in (ip, objetivo.get("last_ip")):
                    if ip_val and str(ip_val).strip() and str(ip_val).strip() != "unknown":
                        ips_auto.add(str(ip_val).strip()[:45])
                for consulta in (
                    "SELECT DISTINCT ip_address FROM search_history "
                    "WHERE user_id = %s AND ip_address IS NOT NULL "
                    "AND btrim(ip_address) <> '' AND btrim(ip_address) <> 'unknown' "
                    "ORDER BY ip_address LIMIT 50",
                    "SELECT DISTINCT ip_address FROM ip_account_links "
                    "WHERE user_id = %s AND ip_address IS NOT NULL "
                    "AND btrim(ip_address) <> '' AND btrim(ip_address) <> 'unknown' "
                    "ORDER BY ip_address LIMIT 50",
                ):
                    try:
                        cursor.execute(consulta, (int(user_id),))
                        for fila in cursor.fetchall() or []:
                            ip_val = str(fila.get("ip_address") or "").strip()[:45]
                            if ip_val:
                                ips_auto.add(ip_val)
                    except Exception:
                        pass
                for ip_val in sorted(ips_auto):
                    cursor.execute(
                        "INSERT INTO banned_ips (ip_address, reason) VALUES (%s, %s) "
                        "ON CONFLICT (ip_address) DO NOTHING",
                        (ip_val, (motivo or "Baneo automático")[:200]),
                    )
                detalle_base = {
                    "motivo": motivo,
                    "estado_anterior": estado_anterior,
                    "estado_nuevo": "banned",
                    "incidente": incident_key,
                    "origen": origin,
                }
                if dni_masked:
                    detalle_base["dni_masked"] = dni_masked
                if extra_details:
                    detalle_base.update(extra_details)
                audit_ids = []
                if audit_action is not None:
                    audit_ids.append(self._insertar_auditoria_tx(
                        cursor, accion=audit_action,
                        resultado=audit_mod.Resultado.OK,
                        actor={"email": "sistema:auto_ban"}, objetivo=objetivo,
                        detalle=detalle_base,
                        request_id=request_id, ip=ip, user_agent=user_agent,
                    ))
                if not ya_baneado:
                    audit_ids.append(self._insertar_auditoria_tx(
                        cursor, accion=audit_mod.Accion.AUTO_BAN,
                        resultado=audit_mod.Resultado.OK,
                        actor={"email": "sistema:auto_ban"}, objetivo=objetivo,
                        detalle=detalle_base,
                        request_id=request_id, ip=ip, user_agent=user_agent,
                    ))
                incident = None
                if incident_key:
                    cursor.execute(
                        """
                        INSERT INTO abuse_events
                            (incident_key, kind, severity, user_id, user_email, query_count,
                             window_start, window_end, dni_masked, details, status)
                        VALUES (%s, %s, %s, %s, %s, 1, NOW(), NOW(), %s, %s::jsonb, %s)
                        ON CONFLICT (incident_key) DO UPDATE
                           SET detected_at = NOW(), query_count = abuse_events.query_count + 1,
                               details = EXCLUDED.details, status = EXCLUDED.status
                        RETURNING id, (xmax = 0) AS created
                        """,
                        (incident_key, incident_kind, severity, int(user_id),
                         usuario_email or objetivo.get("email"),
                         dni_masked, json.dumps(detalle_base, default=str),
                         "auto_baneado" if not ya_baneado else "ya_baneado"),
                    )
                    incident = cursor.fetchone()
                return {
                    "ok": True, "user_id": int(user_id),
                    "email": objetivo.get("email"), "ya_baneado": ya_baneado,
                    "estado_anterior": estado_anterior, "estado_nuevo": "banned",
                    "dni_masked": dni_masked,
                    "incident_id": incident["id"] if incident else None,
                    "incident_created": bool(incident.get("created")) if incident else False,
                    "ips_baneadas": sorted(ips_auto),
                    "audit_ids": audit_ids,
                }
        except Exception as e:
            print(f"Error auto_ban_usuario: {e}")
            return {"ok": False, "error": "No se pudo aplicar el baneo automático", "status": 500}

    async def auto_ban_test_dni(self, user_id, dni, motivo, *, usuario_email=None,
                                 dni_masked=None, incident_key=None, request_id=None,
                                 ip=None, user_agent=None):
        """Banea una cuenta por uso de DNI de prueba y registra todo junto.

        Devuelve el incidente y los datos que permiten enviar alertas después
        del COMMIT. Nunca guarda el DNI completo en auditoría ni en el incidente.
        """
        from security import audit as audit_mod
        return await self.auto_ban_usuario(
            user_id, motivo, usuario_email=usuario_email,
            dni_masked=dni_masked or audit_mod.enmascarar_dni(dni),
            incident_key=incident_key, incident_kind="test_dni_used",
            severity="alta", audit_action=audit_mod.Accion.TEST_DNI_USED,
            origin="proteccion_dni_prueba",
            credit_reason="Baneo automático por uso de DNI de prueba",
            extra_details={"resultado": "baneo_automatico"},
            request_id=request_id, ip=ip, user_agent=user_agent,
        )

    # ═══════════════════════════════════════════════════════════════════════
    # BOTS ↔ CUENTAS AUTORIZADAS
    # ═══════════════════════════════════════════════════════════════════════

    async def get_all_bot_accounts(self):
        """{username_normalizado_sin_@: [account_id, ...]}"""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT bot_username, account_id FROM bot_accounts ORDER BY bot_username, account_id")
            filas = cursor.fetchall()
            cursor.close()
            salida: dict[str, list[int]] = {}
            for f in filas:
                salida.setdefault(self._nombre_bot(f["bot_username"]).lower(), []).append(int(f["account_id"]))
            return salida
        except Exception as e:
            print(f"Error get_all_bot_accounts: {e}")
            return {}

    async def get_bot_account_ids(self, username):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "SELECT account_id FROM bot_accounts WHERE lower(bot_username) = lower(%s) ORDER BY account_id",
                (self._nombre_bot(username),),
            )
            ids = [int(r[0]) for r in cursor.fetchall()]
            cursor.close()
            return ids
        except Exception:
            return []

    async def set_bot_accounts(self, username, account_ids):
        """Reemplaza la selección de cuentas de un bot (transaccional).

        La selección debe contener al menos una cuenta existente. Antes una
        lista vacía (o con IDs inexistentes) se guardaba como «sin filas» y el
        pool caía a usar TODAS las cuentas, justo lo contrario de lo pedido.
        Las llamadas nuevas exigen una selección explícita; los bots antiguos
        sin filas mantienen el comportamiento histórico hasta que se editen.
        """
        await self._ensure_connection()
        cursor = None
        try:
            clean = []
            for v in account_ids or []:
                try:
                    clean.append(int(v))
                except (TypeError, ValueError):
                    continue
            clean = sorted(set(clean))
            if not clean:
                return False
            cursor = self.conn.cursor()
            cursor.execute(
                "SELECT id FROM telegram_accounts WHERE id = ANY(%s)", (clean,)
            )
            existentes = {int(r[0]) for r in cursor.fetchall()}
            if existentes != set(clean):
                self.conn.rollback()
                return False
            cursor.execute(
                "DELETE FROM bot_accounts WHERE lower(bot_username) = lower(%s)",
                (self._nombre_bot(username),),
            )
            cursor.execute(
                "INSERT INTO bot_accounts (bot_username, account_id) "
                "SELECT %s, id FROM telegram_accounts WHERE id = ANY(%s) "
                "ON CONFLICT DO NOTHING",
                (self._nombre_bot(username), clean),
            )
            self.conn.commit()
            return True
        except Exception as e:
            try:
                self.conn.rollback()
            except Exception:
                pass
            print(f"Error set_bot_accounts: {e}")
            return False
        finally:
            if cursor:
                cursor.close()

    async def get_active_bots(self):
        """Bots no desactivados, con su tipo."""
        filas = await self.get_all_bots()
        return [b for b in filas if str(b.get("status") or "").lower() != "disabled"]

    async def get_bots_with_only_account(self, account_id):
        """Bots activos cuya única cuenta autorizada es `account_id`.

        Se usa para impedir que borrar una cuenta deje al bot sin ninguna fila
        en `bot_accounts` (lo que haría que el pool volviera a «todas»).
        """
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                """
                SELECT ba.bot_username
                  FROM bot_accounts ba
                  JOIN bots b
                    ON lower(b.username) = lower(ba.bot_username)
                  AND b.status <> 'disabled'
                 WHERE ba.bot_username IN (
                       SELECT bot_username FROM bot_accounts
                        WHERE account_id = %s
                 )
                 GROUP BY ba.bot_username
                HAVING COUNT(*) = 1
                   AND MAX(ba.account_id::int) = %s
                """,
                (int(account_id), int(account_id)),
            )
            filas = cursor.fetchall()
            cursor.close()
            return [f["bot_username"] for f in filas]
        except Exception as e:
            print(f"Error get_bots_with_only_account: {e}")
            return []

    # ═══════════════════════════════════════════════════════════════════════
    # BÚSQUEDAS GRATUITAS — cuota atómica
    # ═══════════════════════════════════════════════════════════════════════

    async def reserve_free_quota(self, subjects, *, token, user_id=None, ip=None,
                                 search_type=None, now=None):
        """Reserva una consulta gratuita para uno o varios sujetos.

        Cada sujeto es {subject_type, subject_key, period_key, limit_count,
        window_end, kind}. Los sujetos de un usuario registrado son su cuenta y
        la IP (ambos deben tener cupo). Devuelve {ok, reason, remaining, limit,
        next_available_at, subjects}.
        """
        from datetime import timezone as _tz
        now = now or datetime.now(_tz.utc)
        async with self._admin_tx_lock:
            await self._ensure_connection()
            anterior = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                # Limpieza oportunista de reservas viejas.
                cursor.execute(
                    "DELETE FROM free_search_reservations "
                    "WHERE (state <> 'reserved' AND finalized_at < NOW() - INTERVAL '7 days') "
                    "   OR (state = 'reserved' AND expires_at < NOW() - INTERVAL '1 day')"
                )
                estados = []
                for s in subjects:
                    st, sk, pk = s["subject_type"], s["subject_key"], s["period_key"]
                    limit = int(s["limit_count"])
                    window_end = s.get("window_end")
                    reset = False
                    # `ON CONFLICT DO NOTHING` + SELECT FOR UPDATE elimina la
                    # carrera cuando dos instancias intentan crear la misma
                    # fila a la vez (antes una recibía error de clave única y
                    # la otra continuaba). La fila queda bloqueada hasta el
                    # COMMIT, así que las reservas se serializan por sujeto.
                    cursor.execute(
                        "INSERT INTO free_search_usage "
                        "(subject_type, subject_key, period_key, used, limit_count, "
                        " window_start, window_end, user_id, ip) "
                        "VALUES (%s,%s,%s,0,%s,%s,%s,%s,%s) "
                        "ON CONFLICT (subject_type, subject_key, period_key) DO NOTHING",
                        (st, sk, pk, limit, now, window_end, user_id, ip),
                    )
                    cursor.execute(
                        "SELECT * FROM free_search_usage "
                        "WHERE subject_type=%s AND subject_key=%s AND period_key=%s FOR UPDATE",
                        (st, sk, pk),
                    )
                    row = cursor.fetchone()
                    if st in ("anonymous", "anon_ip"):
                        if row.get("window_end") and row["window_end"] <= now:
                            reset = True
                    else:
                        if row.get("blocked_until") and row["blocked_until"] <= now:
                            reset = True
                    if reset:
                        cursor.execute(
                            "UPDATE free_search_usage SET used=0, blocked_until=NULL, "
                            "window_start=%s, window_end=%s, updated_at=NOW() "
                            "WHERE subject_type=%s AND subject_key=%s AND period_key=%s RETURNING *",
                            (now, window_end, st, sk, pk),
                        )
                        row = cursor.fetchone()
                    cursor.execute(
                        "SELECT COUNT(*) AS n FROM free_search_reservations "
                        "WHERE subject_type=%s AND subject_key=%s AND period_key=%s "
                        "AND state='reserved' AND expires_at > %s",
                        (st, sk, pk, now),
                    )
                    activas = int((cursor.fetchone() or {}).get("n") or 0)
                    usadas = int(row.get("used") or 0)
                    restantes = max(0, limit - usadas - activas)
                    next_at = None
                    if usadas >= limit:
                        next_at = row.get("window_end") if st in ("anonymous", "anon_ip") else row.get("blocked_until")
                        if next_at is None and st not in ("anonymous", "anon_ip"):
                            next_at = now + timedelta(hours=float(s.get("window_hours") or 5.0))
                    elif usadas + activas >= limit:
                        next_at = now + timedelta(seconds=15)
                    estados.append({
                        "subject_type": st, "subject_key": sk, "period_key": pk,
                        "used": usadas, "active": activas, "limit": limit,
                        "remaining": restantes, "next_available_at": next_at,
                        "kind": s.get("kind"),
                    })
                # Todos los sujetos deben tener cupo; si alguno está lleno, no
                # se reserva ninguno (rollback total).
                bloqueado = [e for e in estados if e["used"] + e["active"] >= e["limit"]]
                if bloqueado:
                    self.conn.rollback()
                    remaining = min(e["remaining"] for e in estados)
                    next_candidates = [e["next_available_at"] for e in estados if e["next_available_at"]]
                    next_at = max(next_candidates) if next_candidates else None
                    in_flight = all(e["active"] > 0 and e["used"] < e["limit"] for e in bloqueado)
                    return {
                        "ok": False,
                        "reason": "in_flight" if in_flight else "quota_exhausted",
                        "remaining": remaining,
                        "limit": min(e["limit"] for e in estados),
                        "next_available_at": next_at,
                        "subjects": estados,
                        "kind": subjects[0].get("kind") if subjects else None,
                    }
                import uuid as _uuid
                tokens = []
                for e in estados:
                    # Una fila por sujeto, cada una con su propio token (la
                    # columna token es UNIQUE). El middleware finaliza todas.
                    tok = str(_uuid.uuid4())
                    tokens.append(tok)
                    cursor.execute(
                        "INSERT INTO free_search_reservations "
                        "(token, subject_type, subject_key, period_key, user_id, ip, "
                        " search_type, expires_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (tok, e["subject_type"], e["subject_key"], e["period_key"],
                         user_id, ip, (search_type or "")[:64], now + timedelta(minutes=10)),
                    )
                self.conn.commit()
                return {
                    "ok": True, "token": str(token), "tokens": tokens,
                    "remaining": min(e["remaining"] for e in estados),
                    "limit": min(e["limit"] for e in estados),
                    "next_available_at": None,
                    "subjects": estados,
                    "kind": subjects[0].get("kind") if subjects else None,
                }
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Error reserve_free_quota: {e}")
                return {"ok": False, "reason": "error", "error": "No se pudo verificar la cuota gratuita.",
                        "remaining": 0, "limit": 0, "next_available_at": None}
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior
                except Exception:
                    pass

    async def finalize_free_quota(self, token, *, now=None, consume=True,
                                  window_hours=5.0):
        """Confirma (consume=True) o libera las reservas de una búsqueda gratuita.

        `token` puede ser un token o una lista (los sujetos de un usuario
        registrado son su cuenta y la IP). Devuelve el cupo mínimo restante y
        la próxima disponibilidad más lejana.

        La operación es atómica para TODOS los sujetos: si falta una reserva o
        una fila de uso, no se consume ni libera ninguna a medias. Antes, con
        una cuenta registrada (dos sujetos), una finalización parcial podía
        descontar solo uno de los dos cupos.
        """
        from datetime import timezone as _tz
        now = now or datetime.now(_tz.utc)
        tokens = [str(x) for x in (token if isinstance(token, (list, tuple, set)) else [token]) if x]
        if not tokens:
            return {"ok": False, "error": "sin_reservas"}
        async with self._admin_tx_lock:
            await self._ensure_connection()
            anterior = self.conn.autocommit
            cursor = None
            try:
                self.conn.autocommit = False
                cursor = self.conn.cursor(cursor_factory=RealDictCursor)
                reservas = []
                errores = []
                for tok in tokens:
                    cursor.execute(
                        "SELECT * FROM free_search_reservations WHERE token=%s FOR UPDATE",
                        (tok,),
                    )
                    reserva = cursor.fetchone()
                    if not reserva:
                        errores.append(tok)
                    else:
                        reservas.append(reserva)
                if errores or len(reservas) != len(tokens):
                    self.conn.rollback()
                    return {
                        "ok": False, "found": len(reservas),
                        "consumed": False, "released": False,
                        "error": "reserva_no_encontrada", "errores": errores,
                        "remaining": None, "next_available_at": None,
                    }

                if not consume:
                    for reserva in reservas:
                        if reserva["state"] == "reserved":
                            cursor.execute(
                                "UPDATE free_search_reservations SET state='released', "
                                "finalized_at=NOW() WHERE id=%s", (reserva["id"],),
                            )
                    self.conn.commit()
                    return {
                        "ok": True, "found": len(reservas),
                        "consumed": False, "released": True,
                        "remaining": None, "next_available_at": None,
                        "tokens": tokens, "errores": [],
                    }

                min_restantes = None
                max_next = None
                for reserva in reservas:
                    if reserva["state"] not in ("consumed", "reserved"):
                        self.conn.rollback()
                        return {
                            "ok": False, "found": len(reservas),
                            "consumed": False, "released": False,
                            "error": "reserva_no_disponible",
                            "remaining": None, "next_available_at": None,
                        }
                    cursor.execute(
                        "SELECT * FROM free_search_usage WHERE subject_type=%s AND subject_key=%s "
                        "AND period_key=%s FOR UPDATE",
                        (reserva["subject_type"], reserva["subject_key"], reserva["period_key"]),
                    )
                    uso = cursor.fetchone()
                    if not uso:
                        self.conn.rollback()
                        return {
                            "ok": False, "found": len(reservas),
                            "consumed": False, "released": False,
                            "error": "uso_no_encontrado",
                            "remaining": None, "next_available_at": None,
                        }
                    usadas = int(uso.get("used") or 0)
                    limit = int(uso.get("limit_count") or 0)
                    blocked = None
                    if reserva["state"] == "reserved":
                        if usadas < limit:
                            usadas += 1
                            if (uso["subject_type"] not in ("anonymous", "anon_ip")
                                    and usadas >= limit):
                                blocked = now + timedelta(hours=float(window_hours or 5.0))
                            cursor.execute(
                                "UPDATE free_search_usage SET used=%s, last_success_at=%s, "
                                "blocked_until=COALESCE(%s, blocked_until), "
                                "window_end=COALESCE(%s, window_end), updated_at=NOW() "
                                "WHERE subject_type=%s AND subject_key=%s AND period_key=%s",
                                (usadas, now, blocked, blocked, reserva["subject_type"],
                                 reserva["subject_key"], reserva["period_key"]),
                            )
                        cursor.execute(
                            "UPDATE free_search_reservations SET state='consumed', "
                            "finalized_at=NOW() WHERE id=%s", (reserva["id"],),
                        )
                    restantes = max(0, limit - usadas)
                    min_restantes = (restantes if min_restantes is None
                                     else min(min_restantes, restantes))
                    if usadas >= limit:
                        next_at = (uso.get("window_end")
                                   if uso["subject_type"] in ("anonymous", "anon_ip")
                                   else blocked or uso.get("blocked_until"))
                        if next_at:
                            max_next = next_at if max_next is None else max(max_next, next_at)
                self.conn.commit()
                return {
                    "ok": True, "found": len(reservas),
                    "consumed": True,
                    "released": False,
                    "remaining": min_restantes,
                    "next_available_at": max_next,
                    "tokens": tokens, "errores": [],
                }
            except Exception as e:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                print(f"Error finalize_free_quota: {e}")
                return {"ok": False, "error": "No se pudo confirmar la cuota gratuita."}
            finally:
                if cursor:
                    cursor.close()
                try:
                    self.conn.autocommit = anterior
                except Exception:
                    pass

    async def get_free_quota_rows(self, subjects):
        """Lee (sin reservar) el estado de los sujetos para /free-search/status."""
        await self._ensure_connection()
        salida = []
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            for s in subjects:
                cursor.execute(
                    "SELECT * FROM free_search_usage WHERE subject_type=%s "
                    "AND subject_key=%s AND period_key=%s",
                    (s["subject_type"], s["subject_key"], s["period_key"]),
                )
                row = cursor.fetchone()
                salida.append({"subject": s, "row": row})
            cursor.close()
        except Exception as e:
            print(f"Error get_free_quota_rows: {e}")
            return None
        return salida

    async def count_active_free_reservations(self, subject_type, subject_key, period_key, now):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "SELECT COUNT(*) FROM free_search_reservations WHERE subject_type=%s "
                "AND subject_key=%s AND period_key=%s AND state='reserved' AND expires_at > %s",
                (subject_type, subject_key, period_key, now),
            )
            n = int(cursor.fetchone()[0] or 0)
            cursor.close()
            return n
        except Exception:
            return 0

    async def record_ip_account_link(self, ip, user_id):
        if not ip or not user_id:
            return False
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "INSERT INTO ip_account_links (ip, user_id, first_seen_at, last_seen_at) "
                "VALUES (%s,%s,NOW(),NOW()) ON CONFLICT (ip, user_id) DO UPDATE "
                "SET last_seen_at=NOW()",
                (str(ip)[:64], int(user_id)),
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception:
            return False

    # ═══════════════════════════════════════════════════════════════════════
    # GEOLOCALIZACIÓN DE IP
    # ═══════════════════════════════════════════════════════════════════════

    async def get_geo_cache(self, ip):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT * FROM ip_geo_cache WHERE ip=%s", (str(ip)[:64],))
            row = cursor.fetchone()
            cursor.close()
            return row
        except Exception:
            return None

    async def save_geo_cache(self, ip, *, country_code=None, country=None,
                             is_proxy=None, is_hosting=None, connection_type=None,
                             provider=None, ok=False, error=None, expires_at=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                INSERT INTO ip_geo_cache
                    (ip, country_code, country, is_proxy, is_hosting, connection_type,
                     provider, ok, error, checked_at, expires_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,NOW(),%s)
                ON CONFLICT (ip) DO UPDATE SET
                    country_code=EXCLUDED.country_code, country=EXCLUDED.country,
                    is_proxy=EXCLUDED.is_proxy, is_hosting=EXCLUDED.is_hosting,
                    connection_type=EXCLUDED.connection_type, provider=EXCLUDED.provider,
                    ok=EXCLUDED.ok, error=EXCLUDED.error, checked_at=NOW(),
                    expires_at=EXCLUDED.expires_at
                """,
                (str(ip)[:64], country_code, country, is_proxy, is_hosting,
                 connection_type, provider, bool(ok), (str(error)[:200] if error else None),
                 expires_at),
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error save_geo_cache: {e}")
            return False

    async def insert_geo_event(self, *, ip, action, allowed, reason=None,
                               country_code=None, country=None, user_id=None,
                               is_proxy=None, is_hosting=None, provider=None,
                               user_agent=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                INSERT INTO geo_events
                    (ip, user_id, country_code, country, allowed, action, reason,
                     is_proxy, is_hosting, provider, user_agent)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (str(ip)[:64], user_id, country_code, country, bool(allowed), action,
                 (str(reason)[:300] if reason else None), is_proxy, is_hosting,
                 provider, (str(user_agent)[:500] if user_agent else None)),
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error insert_geo_event: {e}")
            return False

    async def update_search_history_free(self, history_id, *, consumed,
                                         remaining=None, limit=None, kind=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "UPDATE search_history SET free_search_consumed=%s, "
                "free_search_remaining=COALESCE(%s, free_search_remaining), "
                "free_search_limit=COALESCE(%s, free_search_limit), "
                "free_search_kind=COALESCE(%s, free_search_kind) WHERE id=%s",
                (bool(consumed), remaining, limit, kind, int(history_id)),
            )
            self.conn.commit()
            cursor.close()
            return True
        except Exception as e:
            print(f"Error update_search_history_free: {e}")
            return False
