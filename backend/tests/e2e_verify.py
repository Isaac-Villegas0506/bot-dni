"""Verificación E2E aislada contra PostgreSQL (schema temporal).

No usa la base real: crea un schema temporal, arranca la app con search_path
apuntando a él, ejecuta los escenarios y elimina el schema al terminar.
No envía consultas reales a Telegram ni WhatsApp: las llamadas externas se
sustituyen por dobles de prueba. Los escenarios de OTP, cuota, geobloqueo,
DNI de prueba, historial y bots sí recorren la app FastAPI y PostgreSQL reales.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import traceback
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
load_dotenv(BASE / ".env")
DATABASE_URL = os.environ["DATABASE_URL"]

SCHEMA = "botdni_e2e_" + uuid.uuid4().hex[:10]
ADMIN_EMAIL = "e2e-admin@example.invalid"


def create_schema():
    conn = psycopg2.connect(DATABASE_URL, connect_timeout=10)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(f"CREATE SCHEMA {SCHEMA}")
    cur.close()
    return conn


def drop_schema(conn):
    try:
        conn.autocommit = True
        cur = conn.cursor()
        cur.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        cur.close()
        conn.close()
    except Exception as exc:
        print("WARN no se pudo limpiar el schema:", exc)


admin_conn = create_schema()

# Variables de entorno ANTES de importar main. load_dotenv(override=False)
# respeta las ya definidas.
os.environ.update({
    "PGOPTIONS": f"-c search_path={SCHEMA}",
    "PYTHONIOENCODING": "utf-8",
    "ENVIRONMENT": "production",
    "SECRET_KEY": "e2e-" + "k" * 60,
    "JWT_REQUIRE_FPR": "true",
    "JWT_REQUIRE_IAT_AFTER": "",
    "ADMIN_EMAILS": ADMIN_EMAIL,
    "ADMIN_OWNER_EMAIL": ADMIN_EMAIL,
    "ALLOW_DEV_LOGIN": "true",
    "ENFORCE_TURNSTILE": "false",
    "TURNSTILE_SECRET_KEY": "",
    "OTP_ENCRYPTION_KEY": "e2e-otp-" + "z" * 48,
    "RATE_LIMIT_ENABLED": "false",
    "ALERTS_ENABLED": "false",
    "WHATSAPP_ALERTS_URL": "",
    "WHATSAPP_ALERTS_TOKEN": "",
    "FREE_SEARCH_LIMITS_ENABLED": "true",
    "GEO_BLOCK_ENABLED": "false",
    "GEO_BLOCK_PROXY": "false",
    "TELEGRAM_API_ID": "12345",
    "TELEGRAM_API_HASH": "e2e-dummy-hash",
    "TELEGRAM_SESSION_STRING": "",
    "TELEGRAM_API_ID_2": "",
    "TELEGRAM_API_HASH_2": "",
    "TELEGRAM_SESSION_STRING_2": "",
    "TELEGRAM_ENCRYPTION_KEY": "",
})

import httpx  # noqa: E402

import main  # noqa: E402
import geoip  # noqa: E402
from security import totp as totp_seguro  # noqa: E402
from telegram.exceptions import SinResultadosError  # noqa: E402

RESULTS = []


def check(name: str, ok: bool, detail: str = ""):
    RESULTS.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + ((" — " + detail) if detail else ""))


def now_utc():
    return datetime.now(timezone.utc)


def sql(query, params=()):
    cur = main.db.conn.cursor()
    try:
        cur.execute(query, params)
        try:
            rows = cur.fetchall()
        except Exception:
            rows = None
        main.db.conn.commit()
        return rows
    finally:
        cur.close()


async def go():
    await main.db.connect()
    # No conectar sesiones reales de Telegram; el gestor ya arrancó vacío.
    main.bot_client.accounts.loaded = True
    main.verify_turnstile = lambda *a, **k: asyncio.sleep(0)

    # ── Admin y usuarios de prueba ────────────────────────────────────────
    sql(
        "INSERT INTO users (email, full_name, role, status, is_verified, credits) "
        "VALUES (%s, %s, 'admin', 'active', TRUE, 0) RETURNING id",
        (ADMIN_EMAIL, "Admin E2E"),
    )
    admin_id = sql("SELECT id FROM users WHERE email=%s", (ADMIN_EMAIL,))[0][0]
    admin_token = main.create_access_token({"sub": ADMIN_EMAIL, "role": "admin"})
    await main.sesiones_seguras.abrir_sesion(
        main.db, main.decode_access_token(admin_token), admin_token, es_admin=True,
    )
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    async def make_user(tag):
        email = f"e2e-{tag}-{uuid.uuid4().hex[:8]}@example.invalid"
        sql(
            "INSERT INTO users (email, full_name, role, status, is_verified, credits) "
            "VALUES (%s, %s, 'user', 'active', TRUE, 0)",
            (email, f"Usuario {tag}"),
        )
        uid = sql("SELECT id FROM users WHERE email=%s", (email,))[0][0]
        token = main.create_access_token({"sub": email, "role": "user"})
        await main.sesiones_seguras.abrir_sesion(
            main.db, main.decode_access_token(token), token, es_admin=False,
        )
        return uid, email, {"Authorization": f"Bearer {token}"}

    user_id, user_email, user_headers = await make_user("registrado")
    user2_id, user2_email, user2_headers = await make_user("registrado2")

    await main._sincronizar_pool_bots()

    transport = httpx.ASGITransport(app=main.app, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # ── Búsqueda por DNI anónima: 2 exitosas / errores no consumen ─────
        anon_ip = "203.0.113.151"
        cached = {}
        for i in range(1, 8):
            dni = f"7011100{i}"
            cached[dni] = {
                "nombres": "JUAN CARLOS", "apellidos": "PEREZ GARCIA",
                "documento": dni, "genero": "MASCULINO",
                "fecha_nacimiento": "01/01/1990",
                "imagen_url": "/api/static/images/00000001_70688c1e29724582819115802c8ad87f.jpg",
            }
            await main.db.save_dni(dni, cached[dni])

        def xff(ip):
            return {"X-Forwarded-For": ip}

        r = await client.get("/api/free-search/status", headers=xff(anon_ip))
        st = r.json()
        check("estado inicial anónimo: 2/2", r.status_code == 200 and st.get("remaining") == 2 and st.get("limit") == 2,
              f"HTTP {r.status_code}, remaining={st.get('remaining')}")

        r = await client.get("/api/dni/70111001", headers=xff(anon_ip))
        check("1.ª consulta gratuita anónima exitosa", r.status_code == 200, f"HTTP {r.status_code}")

        # Error (sin resultados): no consume.
        async def falla_sin_resultados(dni, solo_bot=None):
            raise SinResultadosError("No se encontraron datos.")

        original_query_bot = main.bot_client.query_bot
        main.bot_client.query_bot = falla_sin_resultados
        r = await client.get("/api/dni/70999002", headers=xff(anon_ip))
        st = (await client.get("/api/free-search/status", headers=xff(anon_ip))).json()
        check("consulta sin resultados no consume cupo", r.status_code == 404 and st.get("remaining") == 1,
              f"HTTP {r.status_code}, remaining={st.get('remaining')}")

        async def falla_servidor(dni, solo_bot=None):
            raise RuntimeError("fallo interno simulado")

        main.bot_client.query_bot = falla_servidor
        r = await client.get("/api/dni/70999003", headers=xff(anon_ip))
        st = (await client.get("/api/free-search/status", headers=xff(anon_ip))).json()
        check("error del servidor no consume cupo", r.status_code == 500 and st.get("remaining") == 1,
              f"HTTP {r.status_code}, remaining={st.get('remaining')}")

        main.bot_client.query_bot = original_query_bot

        # Segunda exitosa => 0 restantes.
        r = await client.get("/api/dni/70111004", headers=xff(anon_ip))
        st = (await client.get("/api/free-search/status", headers=xff(anon_ip))).json()
        check("2.ª consulta gratuita anónima exitosa deja 0/2", r.status_code == 200 and st.get("remaining") == 0,
              f"HTTP {r.status_code}, remaining={st.get('remaining')}")

        r = await client.get("/api/dni/70111001", headers=xff(anon_ip))
        body = r.json()
        detail = body.get("detail") if isinstance(body, dict) else {}
        check("3.ª consulta anónima exige registro (429 FREE_SEARCH_LIMIT)",
              r.status_code == 429 and isinstance(detail, dict) and detail.get("code") == "FREE_SEARCH_LIMIT",
              f"HTTP {r.status_code}, code={detail.get('code') if isinstance(detail, dict) else None}")

        # Historial: éxito, sin resultados, error, éxito, bloqueada.
        rows = sql(
            "SELECT status, error_code, free_search_consumed, result IS NOT NULL, response_raw IS NOT NULL, "
            "query_payload IS NOT NULL, bot_username, account_label "
            "FROM search_history WHERE ip_address=%s AND search_term LIKE '70%%' ORDER BY id",
            (anon_ip,),
        )
        statuses = [r[0] for r in rows]
        check("historial guarda los 5 intentos con estados distintos",
              statuses == ["completed", "no_results", "failed", "completed", "blocked"],
              f"estados={statuses}")
        check("historial guarda resultado real y payload en la consulta exitosa",
              rows[0][3] is True and rows[0][4] is True and rows[0][5] is True,
              f"result={rows[0][3]}, raw={rows[0][4]}, payload={rows[0][5]}")
        consumos = [r[2] for r in rows]
        check("solo las consultas exitosas descuentan búsqueda gratuita",
              consumos == [True, False, False, True, False], f"consumos={consumos}")

        # Un error que mencione al bot no debe mostrar su nombre al usuario,
        # aunque el historial administrativo conserve el motivo original.
        leak_ip = "203.0.113.153"

        async def falla_con_nombre(dni, solo_bot=None):
            raise RuntimeError("POR FAVOR ESPERA 15s - @InferNal_Node_bot")

        main.bot_client.query_bot = falla_con_nombre
        r = await client.get("/api/dni/70999009", headers=xff(leak_ip))
        check("respuesta de error no expone el nombre del bot",
              r.status_code == 429 and "InferNal_Node_bot" not in r.text
              and "SINGDATA_BOT" not in r.text and "servicio de consulta" in r.text.lower(),
              f"HTTP {r.status_code}: {r.text[:220]}")
        leak_row = sql(
            "SELECT error_message FROM search_history WHERE ip_address=%s AND search_term='70999009' "
            "ORDER BY id DESC LIMIT 1", (leak_ip,),
        )
        check("historial administrativo conserva el motivo original con el bot",
              bool(leak_row) and "InferNal_Node_bot" in (leak_row[0][0] or ""), str(leak_row[:1]))
        main.bot_client.query_bot = original_query_bot

        # ── Registro: 4 búsquedas adicionales compartidas con la IP ───────
        r = await client.get("/api/dni/70111001", headers={**xff(anon_ip), **user_headers})
        check("usuario registrado recibe nuevo paquete (1/4)", r.status_code == 200, f"HTTP {r.status_code}")
        for i in range(2, 5):
            r = await client.get(f"/api/dni/7011100{i}", headers={**xff(anon_ip), **user_headers})
            if r.status_code != 200:
                break
        check("registrado puede consumir 4 búsquedas adicionales", r.status_code == 200, f"HTTP {r.status_code}")

        r = await client.get("/api/dni/70111001", headers={**xff(anon_ip), **user_headers})
        quota = r.json().get("detail", {}).get("quota", {}) if r.status_code == 429 else {}
        check("5.ª búsqueda del registrado se bloquea temporalmente", r.status_code == 429, f"HTTP {r.status_code}")
        next_at = quota.get("next_available_at")
        delta_hours = None
        if next_at:
            delta_hours = (datetime.fromisoformat(next_at.replace("Z", "+00:00")) - now_utc()).total_seconds() / 3600
        check("espera del registrado es de ~5 horas", delta_hours is not None and 4.85 <= delta_hours <= 5.05,
              f"delta={delta_hours:.2f}h" if delta_hours is not None else "sin next_available_at")

        # Otra cuenta en la misma IP no obtiene 4 búsquedas nuevas.
        r = await client.get("/api/dni/70111001", headers={**xff(anon_ip), **user2_headers})
        check("segunda cuenta en la misma IP no evade el límite", r.status_code == 429, f"HTTP {r.status_code}")

        # Simular el paso de las 5 horas en la BD.
        sql(
            "UPDATE free_search_usage SET blocked_until = NOW() - INTERVAL '1 minute', "
            "window_end = NOW() - INTERVAL '1 minute' WHERE subject_type IN ('user','ipreg') "
            "AND (subject_key = %s OR subject_key = %s)",
            (str(user_id), anon_ip),
        )
        r = await client.get("/api/dni/70111001", headers={**xff(anon_ip), **user_headers})
        st = (await client.get("/api/free-search/status", headers={**xff(anon_ip), **user_headers})).json()
        check("al terminar las 5 horas se recuperan 4 búsquedas (no se acumulan)",
              r.status_code == 200 and st.get("remaining") == 3 and st.get("limit") == 4,
              f"HTTP {r.status_code}, remaining={st.get('remaining')}/{st.get('limit')}")

        r = await client.get("/api/user/history", params={"paged": "true"}, headers=user_headers)
        user_hist = r.json() if r.status_code == 200 else {}
        items = user_hist.get("items") or []
        forbidden = ("provider", "bot_username", "account_label", "account_id")
        check("historial del usuario no expone bots ni cuentas internas",
              r.status_code == 200 and items and all(
                  not any(k in it for k in forbidden) for it in items
              ) and "InferNal_Node_bot" not in r.text and "SINGDATA_BOT" not in r.text,
              f"HTTP {r.status_code}, items={len(items)}")

        # ── Búsqueda por nombre: cuota y error sin resultados ─────────────
        name_ip = "203.0.113.152"

        async def nombre_ok(nombres, paterno, materno, solo_bot=None):
            return {"resultados": [{"documento": "70111001", "nombre_completo": "JUAN CARLOS PEREZ GARCIA",
                                    "edad": 36}], "total_count": 1, "archivo_url": None}

        original_name = main.bot_client.search_with_sirius
        main.bot_client.search_with_sirius = nombre_ok
        r = await client.get("/api/search/name", params={"nombres": "JUAN CARLOS", "ap_paterno": "PEREZ", "ap_materno": "GARCIA"}, headers=xff(name_ip))
        check("búsqueda por nombre exitosa consume 1/2", r.status_code == 200, f"HTTP {r.status_code}")
        name_first = r.json()
        row = sql("SELECT status, search_type, result IS NOT NULL, free_search_consumed FROM search_history WHERE ip_address=%s AND search_type='name' ORDER BY id DESC LIMIT 1", (name_ip,))[0]
        check("historial de búsqueda por nombre guarda tipo, resultado y consumo",
              row[0] == "completed" and row[1] == "name" and row[2] is True and row[3] is True, str(row))

        async def nombre_error(*a, **k):
            raise RuntimeError("fallo simulado")

        main.bot_client.search_with_sirius = nombre_error
        r = await client.get("/api/search/name", params={"nombres": "SIN RESULTADOS"}, headers=xff(name_ip))
        st = (await client.get("/api/free-search/status", headers=xff(name_ip))).json()
        check("búsqueda por nombre fallida no consume cupo", r.status_code == 500 and st.get("remaining") == 1,
              f"HTTP {r.status_code}, remaining={st.get('remaining')}, resultado={name_first.get('total_count')}")
        main.bot_client.search_with_sirius = nombre_ok

        # ── Geolocalización: país extranjero, fallo y proxy ───────────────
        os.environ["GEO_BLOCK_ENABLED"] = "true"
        geo_lookup_original = geoip.lookup
        bot_calls = {"n": 0}

        async def query_bot_contador(dni, solo_bot=None):
            bot_calls["n"] += 1
            raise RuntimeError("no debería llamarse")

        main.bot_client.query_bot = query_bot_contador

        async def lookup_extranjero(db, ip):
            return {"ok": True, "country_code": "US", "country": "Estados Unidos",
                    "is_proxy": False, "is_hosting": False, "connection_type": "isp",
                    "provider": "fakegeo", "cached": False, "error": None}

        geoip.lookup = lookup_extranjero
        foreign_ip = "8.8.4.4"
        r = await client.get("/api/dni/70111001", headers=xff(foreign_ip))
        body = r.json()
        check("IP extranjera bloqueada antes de la consulta",
              r.status_code == 403 and body.get("code") == "GEO_BLOCKED" and bot_calls["n"] == 0,
              f"HTTP {r.status_code}, code={body.get('code')}, bots={bot_calls['n']}")
        banned = sql("SELECT reason FROM banned_ips WHERE ip_address=%s", (foreign_ip,))
        check("IP extranjera queda registrada en bloqueos", bool(banned), str(banned[:1]))
        hist = sql("SELECT status, error_code, free_search_consumed FROM search_history WHERE ip_address=%s ORDER BY id DESC LIMIT 1", (foreign_ip,))[0]
        check("intento extranjero queda en historial como bloqueado",
              hist[0] == "blocked" and hist[1] == "geo_blocked" and hist[2] is False, str(hist))

        # Con geo desactivado, la IP baneada sigue bloqueada.
        os.environ["GEO_BLOCK_ENABLED"] = "false"
        r = await client.get("/api/dni/70111001", headers=xff(foreign_ip))
        check("IP baneada sigue bloqueada en solicitudes posteriores", r.status_code == 403, f"HTTP {r.status_code}")

        # Fallo del proveedor no bloquea.
        async def lookup_falla(db, ip):
            return {"ok": False, "country_code": None, "country": None, "is_proxy": None,
                    "is_hosting": None, "connection_type": None, "provider": None,
                    "cached": False, "error": "proveedor caído"}

        geoip.lookup = lookup_falla
        fail_ip = "8.8.8.8"
        r = await client.get("/api/dni/70111001", headers=xff(fail_ip))
        check("fallo temporal de geolocalización no genera bloqueo", r.status_code == 200, f"HTTP {r.status_code}")
        check("fallo de geolocalización no queda en banned_ips", not sql("SELECT 1 FROM banned_ips WHERE ip_address=%s", (fail_ip,)))

        # Señal de proxy: permitida por defecto, bloqueada si GEO_BLOCK_PROXY=true.
        async def lookup_proxy(db, ip):
            return {"ok": True, "country_code": "PE", "country": "Perú", "is_proxy": True,
                    "is_hosting": False, "connection_type": "hosting", "provider": "fakegeo",
                    "cached": False, "error": None}

        geoip.lookup = lookup_proxy
        os.environ["GEO_BLOCK_ENABLED"] = "true"
        os.environ["GEO_BLOCK_PROXY"] = "true"
        proxy_ip = "1.1.1.1"
        r = await client.get("/api/dni/70111001", headers=xff(proxy_ip))
        check("señal de proxy/VPN bloquea si GEO_BLOCK_PROXY=true",
              r.status_code == 403 and r.json().get("code") == "GEO_PROXY_BLOCKED", f"HTTP {r.status_code}")
        geoip.lookup = geo_lookup_original
        os.environ["GEO_BLOCK_ENABLED"] = "false"
        os.environ["GEO_BLOCK_PROXY"] = "false"

        # ── DNI de prueba: bloqueo de IP aun siendo anónimo ────────────────
        main.bot_client.query_bot = query_bot_contador
        bot_calls["n"] = 0
        test_ip = "203.0.113.160"
        r = await client.get("/api/dni/44445555", headers=xff(test_ip))
        body = r.json()
        check("DNI de prueba bloquea antes de contactar al bot",
              r.status_code == 403 and body.get("code") == "TEST_DNI_AUTO_BAN" and bot_calls["n"] == 0,
              f"HTTP {r.status_code}, code={body.get('code')}, bots={bot_calls['n']}")
        ban_row = sql("SELECT reason FROM banned_ips WHERE ip_address=%s", (test_ip,))
        check("DNI de prueba registra la IP y el motivo", bool(ban_row) and "DNI de prueba" in (ban_row[0][0] or ""), str(ban_row[:1]))
        r2 = await client.get("/api/dni/70111001", headers=xff(test_ip))
        check("IP bloqueada por DNI de prueba no puede seguir consultando", r2.status_code == 403, f"HTTP {r2.status_code}")
        main.bot_client.query_bot = original_query_bot

        # ── OTP: alta, QR, activación y operación protegida ────────────────
        r = await client.post("/api/admin/security/otp/setup", headers=admin_headers)
        setup = r.json()
        check("OTP alta genera QR SVG y secreto", r.status_code == 200
              and isinstance(setup.get("qr_svg"), str) and "<svg" in setup["qr_svg"]
              and bool(setup.get("secret")), f"HTTP {r.status_code}")
        if r.status_code == 200:
            secret = setup["secret"]
            code = totp_seguro.codigo_esperado(secret)
            r = await client.post("/api/admin/security/otp/activate", headers=admin_headers, json={"codigo": code})
            act = r.json()
            check("OTP se activa con código de 6 dígitos y entrega códigos de recuperación",
                  r.status_code == 200 and act.get("ok") is True and len(act.get("codigos_recuperacion") or []) == 8,
                  f"HTTP {r.status_code}, codigos={len(act.get('codigos_recuperacion') or [])}")
            if r.status_code == 200:
                st = (await client.get("/api/admin/security/status", headers=admin_headers)).json()
                check("estado administrativo refleja OTP activo", st.get("otp", {}).get("configurado") is True, str(st.get("otp")))
                # Código del siguiente periodo para una operación que exige OTP.
                code2 = totp_seguro.codigo_esperado(secret, time.time() + 30)
                r = await client.post("/api/admin/maintenance", headers=admin_headers,
                                      json={"enabled": False, "otp": code2})
                check("código OTP válido autoriza una operación administrativa", r.status_code == 200,
                      f"HTTP {r.status_code}: {r.text[:160]}")
                # Un código incorrecto debe rechazarse.
                r = await client.post("/api/admin/maintenance", headers=admin_headers,
                                      json={"enabled": False, "otp": "000000"})
                check("código OTP incorrecto se rechaza", r.status_code == 401, f"HTTP {r.status_code}")
            else:
                check("estado administrativo refleja OTP activo", False, "no se activó")
                check("código OTP válido autoriza una operación administrativa", False, "no se activó")
                check("código OTP incorrecto se rechaza", False, "no se activó")
        else:
            check("OTP se activa con código de 6 dígitos y entrega códigos de recuperación", False, str(setup)[:300])
            check("estado administrativo refleja OTP activo", False, "no se generó QR")
            check("código OTP válido autoriza una operación administrativa", False, "no se generó QR")
            check("código OTP incorrecto se rechaza", False, "no se generó QR")

        # ── Bots: alta, selección de cuentas, tipo y prueba del bot que fallaba ─
        sql(
            "INSERT INTO telegram_accounts (label, api_id, api_hash, session_string, role, enabled, priority) "
            "VALUES ('Cuenta E2E 1', 123456, 'hash', 'session', 'free', TRUE, 10), "
            "('Cuenta E2E 2', 123456, 'hash', 'session', 'both', TRUE, 20) RETURNING id"
        )
        accounts = sql("SELECT id, label FROM telegram_accounts ORDER BY id")
        acc1, acc2 = accounts[0][0], accounts[1][0]

        # Simular bot activo en PostgreSQL que no está en el pool en memoria.
        sql("INSERT INTO bots (username, bot_type, status, is_available) VALUES ('InferNal_Node_bot', 'nombre', 'active', TRUE)")
        bots_antes = await client.get("/api/admin/bots", headers=admin_headers)
        check("panel lista el bot de PostgreSQL aunque falte en el pool",
              bots_antes.status_code == 200
              and any(b.get("username", "").lower() == "infernal_node_bot" for b in bots_antes.json().get("bots", [])),
              f"HTTP {bots_antes.status_code}")

        async def fake_name_search(nombres, paterno, materno, solo_bot=None):
            return {"resultados": [{"documento": "70111001", "nombre_completo": "PRUEBA OK"}],
                    "total_count": 1, "archivo_url": None}

        main.bot_client.search_with_sirius = fake_name_search
        r = await client.post("/api/admin/bots/InferNal_Node_bot/test", headers=admin_headers,
                              json={"kind": "nombre", "nombres": "PRUEBA", "ap_paterno": "OK", "ap_materno": ""})
        body = r.json()
        check("probar InferNal_Node_bot ya no devuelve «no está en el pool activo»",
              r.status_code == 200 and body.get("ok") is True and "pool activo" not in r.text,
              f"HTTP {r.status_code}: {r.text[:200]}")
        pool = main.bot_client.bot_pool
        check("el bot se incorpora al pool al probarlo",
              bool(pool and any(pool._clave(b) == "infernal_node_bot" for b in pool.orden)),
              str(pool.orden if pool else None))

        r = await client.post("/api/admin/bots", headers=admin_headers,
                              json={"username": "Nuevo_Bot_E2E", "bot_type": "nombre", "account_ids": [acc1]})
        check("alta de bot con tipo y una cuenta seleccionada", r.status_code == 200, f"HTTP {r.status_code}: {r.text[:160]}")
        if r.status_code == 200:
            check("el tipo del bot queda guardado en el pool",
                  pool.type_of("@Nuevo_Bot_E2E") == "nombre", str(pool.type_of("@Nuevo_Bot_E2E")))
            check("el bot solo usa la cuenta seleccionada",
                  pool.account_ids_for("@Nuevo_Bot_E2E") == {acc1}, str(pool.account_ids_for("@Nuevo_Bot_E2E")))
            r = await client.put("/api/admin/bots/Nuevo_Bot_E2E", headers=admin_headers,
                                 json={"account_ids": [acc1, acc2]})
            check("edición de bot permite añadir otra cuenta",
                  r.status_code == 200 and pool.account_ids_for("@Nuevo_Bot_E2E") == {acc1, acc2},
                  f"HTTP {r.status_code}, cuentas={pool.account_ids_for('@Nuevo_Bot_E2E')}")
            r = await client.put("/api/admin/bots/Nuevo_Bot_E2E", headers=admin_headers,
                                 json={"bot_type": "operadora", "account_ids": [acc2]})
            check("edición de tipo y cuenta se refleja en el pool",
                  r.status_code == 200 and pool.type_of("@Nuevo_Bot_E2E") == "operadora"
                  and pool.account_ids_for("@Nuevo_Bot_E2E") == {acc2},
                  f"HTTP {r.status_code}, tipo={pool.type_of('@Nuevo_Bot_E2E')}, cuentas={pool.account_ids_for('@Nuevo_Bot_E2E')}")
            r = await client.put("/api/admin/bots/Nuevo_Bot_E2E", headers=admin_headers,
                                 json={"account_ids": []})
            check("no se puede dejar un bot sin ninguna cuenta autorizada", r.status_code == 422,
                  f"HTTP {r.status_code}")

        # Borrar la única cuenta de un bot activo debe impedirse.
        r = await client.delete(f"/api/admin/accounts/{acc2}", headers=admin_headers)
        check("no se puede borrar la única cuenta autorizada de un bot activo", r.status_code == 409,
              f"HTTP {r.status_code}: {r.text[:160]}")

        # ── Datos de alertas: sin nombre de bot y con campos reales ────────
        from history_alerts import build_consultation_payload

        payload = build_consultation_payload(
            meta={"search_type": "dni", "term": "70111001", "bot_username": "@InferNal_Node_bot",
                  "account_label": "Cuenta E2E 1", "provider": "InferNal_Node_bot",
                  "operation_id": "00000000-0000-0000-0000-000000000001", "error_code": ""},
            user={"id": user_id, "email": user_email}, estado="completed", status_code=200,
            result=cached["70111001"], error_detalle=None, duration_ms=120,
            free_info={"consumed": True, "remaining": 3, "limit": 4},
        )
        payload_text = json.dumps(payload, ensure_ascii=False)
        check("payload de alerta no incluye el username del bot",
              "InferNal_Node_bot" not in payload_text and "SINGDATA_BOT" not in payload_text, payload_text[:300])
        check("payload de alerta incluye dato, resultado, campos, cuenta y cuota",
              payload.get("search_term") == "70****01" and payload.get("result_fields")
              and payload.get("account_label") == "Cuenta E2E 1"
              and payload.get("free_search_consumed") is True and payload.get("free_search_limit") == 4,
              str({k: payload.get(k) for k in ("search_term", "account_label", "free_search_remaining", "free_search_limit")}))

    # ── Historial de usuario no expone bots/cuentas ────────────────────────
    # (se hace tras cerrar el cliente para simplificar)
    rows = sql("SELECT search_term, provider, bot_username FROM search_history WHERE user_id=%s ORDER BY id DESC LIMIT 1", (user_id,))
    check("historial administrativo conserva el proveedor/bot internamente", bool(rows) and rows[0][1] is not None, str(rows[:1]))


def main_sync():
    failed = []
    try:
        asyncio.run(go())
    except Exception:
        print("ERROR NO CONTROLADO EN E2E:")
        traceback.print_exc()
        check("ejecución E2E sin excepción no controlada", False)
    finally:
        failed = [r for r in RESULTS if not r[1]]
        print(f"\nRESULTADO E2E: {len(RESULTS) - len(failed)}/{len(RESULTS)} pruebas correctas")
        if failed:
            for n, _, d in failed:
                print("  FALLO:", n, "—", d)
        try:
            asyncio.run(main.db.disconnect())
        except Exception:
            pass
        drop_schema(admin_conn)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main_sync())
