"""
telegram/accounts.py
────────────────────
Gestor de CUENTAS de Telegram (sesiones) para el sistema.

PROBLEMA QUE RESUELVE
─────────────────────
Antes había exactamente dos cuentas, cableadas al .env:

    TELEGRAM_SESSION_STRING     → cuenta 1
    TELEGRAM_SESSION_STRING_2   → cuenta 2

y los bots gratuitos elegían entre ellas con `random.choice([client, client2])`.
Cuando una cuenta pierde el acceso a los bots gratuitos, la mitad de las
consultas gratis fallaban sin que hubiera forma de arreglarlo desde el panel.

Ahora las cuentas viven en la tabla `telegram_accounts` y cada una declara
para qué sirve:

    role = 'free'     → solo consultas gratuitas
    role = 'premium'  → solo consultas de pago (@Bitxdatabot)
    role = 'both'     → ambas

Los bots gratuitos usan únicamente las cuentas con role 'free' o 'both'
(ver `free_clients()`). Las consultas premium usan SIEMPRE una sola cuenta
fija, `ivi_xc` (ver `premium_client()`): no rotan entre cuentas ni hacen
respaldo en otra cuenta. Si esa cuenta no está disponible, la consulta
premium falla en vez de usar una cuenta equivocada.

SEGURIDAD
─────────
El session_string es una credencial completa: quien lo tenga puede usar la
cuenta. Nunca se devuelve al frontend (`list_accounts()` lo enmascara) y solo
se lee de la base para construir el cliente.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession

ROLE_FREE = "free"
ROLE_PREMIUM = "premium"
ROLE_BOTH = "both"
VALID_ROLES = (ROLE_FREE, ROLE_PREMIUM, ROLE_BOTH)

# Cuenta fija que atiende TODAS las consultas premium del bot @BitxData.
# Se puede sobreescribir con PREMIUM_ACCOUNT_ID, pero nunca se usa otra cuenta
# como respaldo si esta falla o está deshabilitada.
PREMIUM_ACCOUNT_LABEL = os.getenv("PREMIUM_ACCOUNT_LABEL", "ivi_xc")

# Cuánto se espera a que Telegram responda al probar una cuenta.
TEST_TIMEOUT = 25


def normalize_role(role: str | None) -> str:
    """Devuelve un rol válido; 'free' si viene vacío o desconocido."""
    value = (role or "").strip().lower()
    return value if value in VALID_ROLES else ROLE_FREE


def mask_session(session_string: str | None) -> str:
    """Muestra solo las puntas del session_string, nunca el valor completo."""
    if not session_string:
        return ""
    s = str(session_string)
    if len(s) <= 12:
        return "•" * len(s)
    return f"{s[:6]}…{s[-4:]}"


class AccountManager:
    """
    Mantiene los clientes de Telegram conectados y decide cuál se usa.

    - `load(db)` lee las cuentas de la base (sembrando desde el .env la
      primera vez) y construye un TelegramClient por cuenta.
    - `free_clients()` devuelve las cuentas habilitadas para lo gratis.
    - `premium_client()` devuelve la cuenta de las consultas de pago.
    """

    def __init__(self) -> None:
        self._clients: dict[int, TelegramClient] = {}
        self._meta: dict[int, dict[str, Any]] = {}
        self._pending: dict[str, dict[str, Any]] = {}
        self._rr = 0
        self._lock = asyncio.Lock()
        self.loaded = False
        self._db = None

    # ── Construcción ─────────────────────────────────────────────────────

    @staticmethod
    def _build_client(meta: dict[str, Any]) -> TelegramClient:
        return TelegramClient(
            StringSession(meta["session_string"]),
            int(meta["api_id"]),
            str(meta["api_hash"]),
        )

    async def load(self, db) -> None:
        """Carga las cuentas desde la base y conecta los clientes."""
        async with self._lock:
            self._db = db
            try:
                rows = await db.get_telegram_accounts(include_secrets=True)
            except Exception as e:
                print(f"[CUENTAS] No se pudieron leer de la base: {e}")
                rows = []

            if not rows:
                rows = await self._seed_from_env(db)

            self._clients.clear()
            self._meta.clear()

            for row in rows:
                await self._register(row)

            self.loaded = True
            print(
                f"[CUENTAS] {len(self._clients)} cuenta(s) cargada(s): "
                f"{len(self.free_clients())} gratis, "
                f"{1 if self.premium_client() else 0} premium"
            )

    async def _seed_from_env(self, db) -> list[dict[str, Any]]:
        """
        Siembra la tabla con las cuentas del .env la primera vez.

        La cuenta 1 queda como 'premium' y la 2 como 'free', que es el estado
        real hoy: lo premium funciona en la primera y lo gratis ya no.
        """
        seeds: list[dict[str, Any]] = []

        api_id = os.getenv("TELEGRAM_API_ID")
        api_hash = os.getenv("TELEGRAM_API_HASH")
        session_1 = os.getenv("TELEGRAM_SESSION_STRING")
        if api_id and api_hash and session_1:
            seeds.append({
                "label": "Cuenta 1",
                "api_id": int(api_id),
                "api_hash": api_hash,
                "session_string": session_1,
                "role": os.getenv("TELEGRAM_ACCOUNT_1_ROLE", ROLE_PREMIUM),
                "priority": 10,
            })

        api_id_2 = os.getenv("TELEGRAM_API_ID_2") or api_id
        api_hash_2 = os.getenv("TELEGRAM_API_HASH_2") or api_hash
        session_2 = os.getenv("TELEGRAM_SESSION_STRING_2")
        if api_id_2 and api_hash_2 and session_2:
            seeds.append({
                "label": "Cuenta 2",
                "api_id": int(api_id_2),
                "api_hash": api_hash_2,
                "session_string": session_2,
                "role": os.getenv("TELEGRAM_ACCOUNT_2_ROLE", ROLE_FREE),
                "priority": 20,
            })

        if not seeds:
            return []

        created: list[dict[str, Any]] = []
        for seed in seeds:
            try:
                row = await db.create_telegram_account(
                    label=seed["label"],
                    api_id=seed["api_id"],
                    api_hash=seed["api_hash"],
                    session_string=seed["session_string"],
                    role=seed["role"],
                    priority=seed["priority"],
                )
                if row:
                    created.append(row)
            except Exception as e:
                print(f"[CUENTAS] No se pudo sembrar {seed['label']}: {e}")

        if created:
            print(f"[CUENTAS] Sembradas {len(created)} cuenta(s) desde el .env")
        return created

    async def _register(self, row: dict[str, Any]) -> None:
        """Crea el cliente de una cuenta y lo deja en los índices."""
        account_id = int(row["id"])
        meta = {
            "id": account_id,
            "label": row.get("label") or f"Cuenta {account_id}",
            "api_id": row["api_id"],
            "api_hash": row["api_hash"],
            "session_string": row["session_string"],
            "role": normalize_role(row.get("role")),
            "enabled": bool(row.get("enabled", True)),
            "priority": int(row.get("priority") or 100),
        }
        self._meta[account_id] = meta
        try:
            client = self._build_client(meta)
            await self._connect(client)
            self._clients[account_id] = client
        except Exception as e:
            print(f"[CUENTAS] {meta['label']} no conectó: {e}")

    @staticmethod
    async def _connect(client: TelegramClient) -> bool:
        try:
            if not client.is_connected():
                await client.connect()
            return bool(await client.is_user_authorized())
        except Exception as e:
            print(f"[CUENTAS] Error conectando: {e}")
            return False

    async def reload(self, db) -> None:
        """Reconecta todo desde la base. Se llama tras crear/editar cuentas."""
        await self.stop_all()
        await self.load(db)

    async def stop_all(self) -> None:
        for client in list(self._clients.values()):
            try:
                if client.is_connected():
                    await client.disconnect()
            except Exception:
                pass
        self._clients.clear()
        self._meta.clear()

    async def ensure_connected(self) -> None:
        """Reconecta cualquier cliente que se haya caído."""
        for account_id, client in list(self._clients.items()):
            if not self._meta.get(account_id, {}).get("enabled", True):
                continue
            try:
                if not client.is_connected():
                    await client.connect()
            except Exception as e:
                print(f"[CUENTAS] No se pudo reconectar #{account_id}: {e}")

    # ── Selección ────────────────────────────────────────────────────────

    def _sorted_ids(self, roles: tuple[str, ...], account_ids=None) -> list[int]:
        permitidas = None
        if account_ids is not None:
            permitidas = {int(x) for x in account_ids}
        ids = [
            account_id
            for account_id, meta in self._meta.items()
            if meta["enabled"]
            and meta["role"] in roles
            and account_id in self._clients
            and (permitidas is None or account_id in permitidas)
        ]
        ids.sort(key=lambda i: (self._meta[i]["priority"], i))
        return ids

    def free_clients(self) -> list[TelegramClient]:
        """Cuentas habilitadas para consultas gratuitas, en orden de prioridad."""
        return [self._clients[i] for i in self._sorted_ids((ROLE_FREE, ROLE_BOTH))]

    def clients_for_bot(self, allowed_account_ids=None) -> list[TelegramClient]:
        """Cuentas gratuitas autorizadas para un bot concreto.

        `None` = sin restricción explícita (todas las gratuitas habilitadas).
        Si hay selección, solo se devuelven esas cuentas y NUNCA se cae a otras
        no autorizadas.
        """
        if allowed_account_ids is None:
            return self.free_clients()
        return [
            self._clients[i]
            for i in self._sorted_ids((ROLE_FREE, ROLE_BOTH), account_ids=allowed_account_ids)
        ]

    def id_of(self, client: TelegramClient | None) -> int | None:
        for account_id, c in self._clients.items():
            if c is client:
                return account_id
        return None

    async def mark_unavailable(self, client: TelegramClient | None, reason: str,
                               fatal: bool = True) -> None:
        """Marca una cuenta como no utilizable (sesión baneada/inválida, etc.)."""
        account_id = self.id_of(client)
        if account_id is None:
            return
        meta = self._meta.get(account_id)
        if not meta:
            return
        if fatal:
            meta["enabled"] = False
        label = meta.get("label") or f"Cuenta {account_id}"
        print(f"[CUENTAS] {label} marcada como no disponible: {(reason or '')[:180]}")
        try:
            if self._db is not None:
                if fatal:
                    await self._db.update_telegram_account(account_id, {"enabled": False})
                await self._db.set_telegram_account_status(
                    account_id, f"ERROR: {(reason or 'fallo')[:180]}"
                )
        except Exception:
            pass

    def has_clients(self) -> bool:
        """True si ya hay cuentas de PostgreSQL cargadas en memoria."""
        return bool(self._clients)

    def premium_account_id(self) -> int | None:
        """ID de la única cuenta autorizada para el bot premium.

        Prioridad de selección:
        1. PREMIUM_ACCOUNT_ID (fijo por entorno), si está configurado.
        2. La cuenta con etiqueta `ivi_xc` (u PREMIUM_ACCOUNT_LABEL).
        3. Si no existe esa etiqueta, una sola cuenta premium/both estable
           (menor prioridad e ID), siempre la misma.

        No hay rotación ni segunda cuenta de respaldo.
        """
        fijo = (os.getenv("PREMIUM_ACCOUNT_ID") or "").strip()
        if fijo:
            try:
                account_id = int(fijo)
            except ValueError:
                return None
            meta = self._meta.get(account_id)
            if not meta or not meta.get("enabled", True):
                return None
            if meta.get("role") not in (ROLE_PREMIUM, ROLE_BOTH):
                return None
            return account_id if account_id in self._clients else None

        etiqueta = (PREMIUM_ACCOUNT_LABEL or "").strip().lower()
        for account_id, meta in sorted(
            self._meta.items(),
            key=lambda item: (item[1].get("priority", 100), item[0]),
        ):
            if (meta.get("label") or "").strip().lower() != etiqueta:
                continue
            if not meta.get("enabled", True):
                return None
            if meta.get("role") not in (ROLE_PREMIUM, ROLE_BOTH):
                return None
            return account_id if account_id in self._clients else None

        ids = self._sorted_ids((ROLE_PREMIUM, ROLE_BOTH))
        return ids[0] if ids else None

    def premium_client(self) -> TelegramClient | None:
        """Cliente de la cuenta fija de consultas de pago (sin respaldo)."""
        account_id = self.premium_account_id()
        if account_id is None:
            return None
        return self._clients.get(account_id)

    def label_of(self, client: TelegramClient | None) -> str | None:
        """Nombre de la cuenta a la que pertenece un cliente (para logs)."""
        for account_id, c in self._clients.items():
            if c is client:
                return self._meta[account_id]["label"]
        return None

    def client_by_id(self, account_id: int) -> TelegramClient | None:
        """Cliente de una cuenta concreta (para diagnóstico administrativo)."""
        return self._clients.get(int(account_id))

    def status(self) -> list[dict[str, Any]]:
        """Estado de las cuentas en memoria (sin session_string)."""
        out = []
        for account_id, meta in self._meta.items():
            client = self._clients.get(account_id)
            try:
                connected = bool(client and client.is_connected())
            except Exception:
                connected = False
            out.append({
                "id": account_id,
                "label": meta["label"],
                "role": meta["role"],
                "enabled": meta["enabled"],
                "priority": meta["priority"],
                "connected": connected,
            })
        out.sort(key=lambda a: (a["priority"], a["id"]))
        return out

    # ── Prueba de una cuenta ─────────────────────────────────────────────

    async def test(self, account_id: int) -> dict[str, Any]:
        """Comprueba que la sesión sigue autorizada en Telegram."""
        client = self._clients.get(account_id)
        meta = self._meta.get(account_id)
        if not client or not meta:
            return {"ok": False, "error": "Cuenta no cargada"}

        try:
            if not client.is_connected():
                await client.connect()
            authorized = await asyncio.wait_for(
                client.is_user_authorized(), timeout=TEST_TIMEOUT
            )
            if not authorized:
                return {"ok": False, "error": "La sesión no está autorizada"}

            me = await asyncio.wait_for(client.get_me(), timeout=TEST_TIMEOUT)
            nombre = " ".join(
                p for p in [getattr(me, "first_name", None), getattr(me, "last_name", None)] if p
            ).strip()
            return {
                "ok": True,
                "username": getattr(me, "username", None),
                "name": nombre or None,
                "phone": getattr(me, "phone", None),
            }
        except asyncio.TimeoutError:
            return {"ok": False, "error": "Telegram no respondió a tiempo"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ── Login interactivo (alta de una cuenta nueva) ─────────────────────

    async def login_start(self, api_id: int, api_hash: str, phone: str) -> dict[str, Any]:
        """
        Paso 1: pide a Telegram el código de acceso para un número nuevo.

        Devuelve un `login_token` que el panel reenvía junto al código.
        """
        client = TelegramClient(StringSession(), int(api_id), str(api_hash))
        try:
            await client.connect()
            sent = await client.send_code_request(phone)
            token = os.urandom(16).hex()
            self._pending[token] = {
                "client": client,
                "phone": phone,
                "api_id": int(api_id),
                "api_hash": str(api_hash),
                "phone_code_hash": sent.phone_code_hash,
                "needs_password": False,
            }
            return {"ok": True, "login_token": token}
        except Exception as e:
            try:
                await client.disconnect()
            except Exception:
                pass
            return {"ok": False, "error": str(e)}

    async def login_verify(
        self, login_token: str, code: str, password: str | None = None
    ) -> dict[str, Any]:
        """
        Paso 2: confirma el código (y la contraseña 2FA si la cuenta la tiene).

        Si sale bien, devuelve el session_string para guardarlo como cuenta.
        """
        pending = self._pending.get(login_token)
        if not pending:
            return {"ok": False, "error": "El proceso de login expiró. Empieza de nuevo."}

        client: TelegramClient = pending["client"]
        try:
            # El intento anterior pudo cerrar la conexión (el código incorrecto
            # o la petición de contraseña 2FA pasan por el finally). Reconectar
            # conserva la sesión y permite reintentar con la contraseña sin
            # pedir un código nuevo.
            if not client.is_connected():
                await client.connect()
            if pending.get("needs_password"):
                # El código ya fue aceptado en un intento anterior; el cliente
                # está esperando únicamente la contraseña 2FA. Reenviar el
                # código aquí haría que Telegram respondiera
                # PhoneCodeInvalidError porque ya quedó consumido.
                if not password:
                    return {
                        "ok": False,
                        "needs_password": True,
                        "error": "La cuenta tiene verificación en dos pasos. Escribe la contraseña.",
                    }
                await client.sign_in(password=password)
            else:
                try:
                    await client.sign_in(
                        phone=pending["phone"],
                        code=code,
                        phone_code_hash=pending["phone_code_hash"],
                    )
                except SessionPasswordNeededError:
                    pending["needs_password"] = True
                    if not password:
                        return {
                            "ok": False,
                            "needs_password": True,
                            "error": "La cuenta tiene verificación en dos pasos. Escribe la contraseña.",
                        }
                    await client.sign_in(password=password)

            if not await client.is_user_authorized():
                return {"ok": False, "error": "Telegram no autorizó la sesión"}

            me = await client.get_me()
            session_string = client.session.save()
            nombre = " ".join(
                p for p in [getattr(me, "first_name", None), getattr(me, "last_name", None)] if p
            ).strip()

            self._pending.pop(login_token, None)
            return {
                "ok": True,
                "session_string": session_string,
                "api_id": pending["api_id"],
                "api_hash": pending["api_hash"],
                "phone": pending["phone"],
                "username": getattr(me, "username", None),
                "name": nombre or None,
            }
        except Exception as e:
            return {"ok": False, "error": str(e)}
        finally:
            try:
                if client.is_connected():
                    await client.disconnect()
            except Exception:
                pass


# Instancia única — se importa desde bot_client.py y main.py
account_manager = AccountManager()
