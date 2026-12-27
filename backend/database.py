import psycopg2
from psycopg2.extras import RealDictCursor
import asyncio
import os
import json
import time
from datetime import datetime, timedelta
import pytz
from time_utils import iso, iso_lista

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
                search_term VARCHAR(255) NOT NULL,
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


            # Seed defaults (ON CONFLICT DO NOTHING so existing values aren't overwritten)
            defaults = [
                ('daily_reward',   5, 'Créditos Gratuitos Diarios'),
                ('c4_azul',        1, 'Ficha C4 Azul'),
                ('inscripcion',    1, 'Ficha de Inscripción'),
                ('virtual_azul',   1, 'DNI Azul Virtual'),
                ('amarillo',       1, 'DNI Amarillo Virtual'),
                ('familiares_pdf', 3, 'Familiares PDF + Fotos'),
                ('familiares_arbol_visual', 2, 'Familiares Arbol Visual (PDF + Fotos)'),
                ('familiares_texto', 1, 'Familiares Texto'),
                ('numeros_dni',    2, 'Ver Números de un DNI'),
                ('info_linea',     2, 'Información Completa de la Línea'),
                ('verificador_op', 0, 'Verificador de Operadora'),
                ('titular_numero', 2, 'Consulta Titular del Número'),
                ('dni_premium',    5, 'RENIEC Premium (C4 + Biometría)'),
                ('dni',            2, 'Denuncias por DNI'),
                ('placa',          2, 'Denuncias por Placa'),
                ('record_vehicular',2, 'Récord Vehicular'),
                ('voucher_yape',   3, 'Voucher Yape HD'),
                ('voucher_plin',   3, 'Voucher Plin HD'),
                ('voucher_bcp',    5, 'Voucher BCP HD'),
                ('voucher_ibk',    5, 'Voucher Interbank HD'),
                ('voucher_sco',    5, 'Voucher Scotiabank HD'),
                ('voucher_agora',  5, 'Voucher Ágora HD'),
                ('voucher_sipe',   5, 'Vouchers Múltiples Sipe'),
                ('nombres_venezuela', 10, 'Búsqueda por Nombres Venezuela'),
                ('cedula_venezolana', 15, 'Cédula Venezolana (foto + huella + firma)'),
                ('notas_minedu', 15, 'Notas MINEDU (certificados de estudio)'),
                ('titulos_sunedu', 15, 'Títulos SUNEDU (grados y títulos)'),
                ('compras_sunat', 25, 'Compras SUNAT (consumos de una persona)'),
                ('historial_trabajos', 25, 'Historial laboral (trabajos registrados)'),
                ('descanso_essalud', 25, 'Descanso médico EsSalud'),
                ('descanso_laluz', 25, 'Descanso médico La Luz'),
                ('descanso_minsa', 25, 'Descanso médico MINSA'),
            ]
            cursor.executemany(
                "INSERT INTO credit_costs (option_id, cost, label) VALUES (%s, %s, %s) ON CONFLICT (option_id) DO NOTHING",
                defaults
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
    async def log_search(self, user_id, term, type, ip, device=None, browser=None, os=None, user_agent=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
            INSERT INTO search_history (user_id, search_term, search_type, ip_address, device, browser, os, user_agent)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (user_id, term, type, ip, device, browser, os, user_agent))
            self.conn.commit()
            cursor.close()
        except Exception: pass

    async def get_user_history(self, user_id, limit=50, search_type=None):
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            if search_type:
                cursor.execute("""
                SELECT search_term, search_type, ip_address, device, browser, os, created_at
                FROM search_history
                WHERE user_id = %s AND search_type = %s
                ORDER BY created_at DESC LIMIT %s
                """, (user_id, search_type, limit))
            else:
                cursor.execute("""
                SELECT search_term, search_type, ip_address, device, browser, os, created_at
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

    async def get_all_history(self, limit=200, offset=0, search_type=None):
        """Admin: returns all users' search history joined with user info."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            if search_type:
                cursor.execute("""
                    SELECT sh.id, sh.search_term, sh.search_type, sh.ip_address, sh.device, sh.browser, sh.os, sh.created_at,
                           u.email as user_email, u.full_name as user_name
                    FROM search_history sh
                    LEFT JOIN users u ON sh.user_id = u.id
                    WHERE sh.search_type = %s
                    ORDER BY sh.created_at DESC
                    LIMIT %s OFFSET %s
                """, (search_type, limit, offset))
            else:
                cursor.execute("""
                    SELECT sh.id, sh.search_term, sh.search_type, sh.ip_address, sh.device, sh.browser, sh.os, sh.created_at,
                           u.email as user_email, u.full_name as user_name
                    FROM search_history sh
                    LEFT JOIN users u ON sh.user_id = u.id
                    ORDER BY sh.created_at DESC
                    LIMIT %s OFFSET %s
                """, (limit, offset))
            rows = cursor.fetchall()
            cursor.close()
            for r in rows:
                if hasattr(r.get('created_at'), 'strftime'):
                    r['created_at'] = iso(r['created_at'])
            return rows
        except Exception as e:
            print(f"Error get_all_history: {e}")
            return []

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

    async def get_auditoria(self, limit=100, offset=0, accion=None, actor_email=None):
        """Lee la bitácora, lo más reciente primero."""
        await self._ensure_connection()
        try:
            cursor = self.conn.cursor(cursor_factory=RealDictCursor)
            condiciones = []
            parametros = []
            if accion:
                condiciones.append("accion = %s")
                parametros.append(accion)
            if actor_email:
                condiciones.append("actor_email = %s")
                parametros.append(actor_email)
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
                INSERT INTO admin_sessions (jti, user_id, email, expira_at, ip, user_agent)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (jti) DO NOTHING
                """,
                (jti, user_id, email, expira_at, ip, user_agent),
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

    async def guardar_totp(self, user_id, secret_cifrado, activo=False):
        """Guarda (o reemplaza) el secreto TOTP cifrado de un administrador."""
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
                        activado_at = CASE WHEN EXCLUDED.activo THEN NOW() ELSE NULL END
                """,
                (int(user_id), secret_cifrado, bool(activo), bool(activo)),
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
            cursor.execute(
                """INSERT INTO credit_costs (option_id, cost, label) 
                   VALUES (%s, %s, %s)
                   ON CONFLICT (option_id) DO UPDATE SET cost = EXCLUDED.cost""",
                (option_id, cost, option_id)
            )
            self.conn.commit()
            affected = cursor.rowcount
            cursor.close()
            return affected > 0
        except Exception as e:
            print(f"Error set_credit_cost: {e}")
            return False

    async def get_cost_for_option(self, option_id, default=1):
        """Returns the integer cost for a single option_id."""
        costs = await self.get_credit_costs()
        return costs.get(option_id, {}).get('cost', default)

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
            self._reservas.setdefault(user_id, []).append([float(coste), time.monotonic()])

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
            self._reservar(user_id, required_cost)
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
            defaults = [
                ('c4_azul',        1, 'Ficha C4 Azul'),
                ('inscripcion',    1, 'Ficha de Inscripción'),
                ('virtual_azul',   1, 'DNI Azul Virtual'),
                ('amarillo',       1, 'DNI Amarillo Virtual'),
                ('familiares_pdf', 3, 'Familiares PDF + Fotos'),
                ('familiares_texto', 1, 'Familiares Texto'),
                ('numeros_dni',    2, 'Ver Números de un DNI'),
                ('info_linea',     2, 'Información Completa de la Línea'),
                ('verificador_op', 0, 'Verificador de Operadora'),
                ('titular_numero', 2, 'Consulta Titular del Número'),
                ('dni_premium',    5, 'RENIEC Premium (C4 + Biometría)'),
                ('busqueda_facial', 5, 'Búsqueda Facial Premium'),
                ('dni',            2, 'Denuncias por DNI'),
                ('placa',          2, 'Denuncias por Placa'),
                ('antecedentes_policiales', 2, 'Certificado de Antecedentes Policiales'),
                ('antecedentes_penales',    2, 'Certificado de Antecedentes Penales'),
                ('antecedentes_judiciales', 2, 'Certificado de Antecedentes Judiciales'),
                ('familiares_arbol_visual', 2, 'Ver Familiares (PDF + Fotos)'),
                ('metadata',       1, 'Info Global (Metadata)'),
                ('voucher_yape',   3, 'Voucher Yape HD'),
                ('voucher_plin',   3, 'Voucher Plin HD'),
                ('voucher_bcp',    5, 'Voucher BCP HD'),
                ('voucher_ibk',    5, 'Voucher Interbank HD'),
                ('voucher_sco',    5, 'Voucher Scotiabank HD'),
                ('voucher_agora',  5, 'Voucher Ágora HD'),
                ('voucher_sipe',   5, 'Vouchers Múltiples Sipe'),
                ('nombres_venezuela', 10, 'Búsqueda por Nombres Venezuela'),
                ('cedula_venezolana', 15, 'Cédula Venezolana (foto + huella + firma)'),
                ('notas_minedu', 15, 'Notas MINEDU (certificados de estudio)'),
                ('titulos_sunedu', 15, 'Títulos SUNEDU (grados y títulos)'),
                ('compras_sunat', 25, 'Compras SUNAT (consumos de una persona)'),
                ('historial_trabajos', 25, 'Historial laboral (trabajos registrados)'),
                ('descanso_essalud', 25, 'Descanso médico EsSalud'),
                ('descanso_laluz', 25, 'Descanso médico La Luz'),
                ('descanso_minsa', 25, 'Descanso médico MINSA'),
            ]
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

    async def approve_purchase(self, purchase_id, admin_id):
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

    async def reject_purchase(self, purchase_id, admin_id, reason):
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
