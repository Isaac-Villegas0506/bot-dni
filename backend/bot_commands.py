"""
bot_commands.py
───────────────
Configuración persistente de los comandos que usa cada bot gratuito.

Tabla ``bot_commands`` (una fila por bot y tipo de consulta)::

    bot_username      VARCHAR(80)   -- sin '@'
    kind              VARCHAR(32)   -- por ahora solo 'dni'
    command_template  VARCHAR(120)  -- p. ej. '/dnix {dni}'
    priority          INTEGER       -- menor = se intenta primero
    enabled           BOOLEAN
    updated_at        TIMESTAMPTZ
    PRIMARY KEY (bot_username, kind)

Semilla inicial (idempotente): @InferNal_Node_bot → ``/dnix {dni}`` con
prioridad 10 y @SINGDATA_BOT → ``/dni {dni}`` con prioridad 20. La semilla se
inserta una sola vez por base de datos (marcador en ``bot_commands_meta``);
repetir listados no duplica ni pisa valores editados, y borrar una fila desde
el panel no hace que reaparezca sola.

Este módulo NO importa ``database`` ni FastAPI: las funciones reciben la
instancia ``db`` (la de ``main.py``) y usan ``db.conn`` /
``db._ensure_connection()``. Si no se pasa ``db`` se busca ``main.db`` si el
módulo ya está cargado. Si la tabla no existe o la base no responde, las
lecturas devuelven vacío y las escrituras devuelven ``None``/``False`` en vez
de tumbar la consulta.

Integración (la hace ``main.py``; ver ``bot_admin_api.create_router``):

* Startup, antes de reconstruir el pool::

      await bot_commands.ensure_default_bots(db)

  Garantiza que @InferNal_Node_bot y @SINGDATA_BOT existan en la tabla
  ``bots`` (tipo ``dni``) sin reactivar los que el admin desactivó.

* Startup y después de cada cambio del panel::

      await bot_commands.sync_pool(pool, db)

  Carga las filas de ``bot_commands`` en el ``BotPool`` en memoria.

* ``GET /api/admin/bots/commands?kind=dni``
                                    → ``{"ok": true, "kind": "dni", "commands": [...]}``.
* ``PUT /api/admin/bots/commands/{username}``
      body ``{"kind": "dni", "command_template": "/dnix {dni}",
               "priority": 10, "enabled": true}``
      → ``{"ok": true, "command": fila}``; 422 si el comando no es válido.
* ``DELETE /api/admin/bots/commands/{username}?kind=dni``
                                    → ``{"ok": true, "deleted": true|false}``.
* ``POST /api/admin/bots/commands/reorder``
      body ``{"kind": "dni", "usernames": ["InferNal_Node_bot", "SINGDATA_BOT"]}``
                                    → reasigna las prioridades en ese orden.
"""
from __future__ import annotations

import asyncio
import re
import sys
from typing import Any, Optional

KIND_DNI = "dni"
KINDS_VALIDOS = ("dni",)
MAX_COMMAND_LENGTH = 120
MAX_BOT_USERNAME_LENGTH = 80
DEFAULT_PRIORITY = 100

# Plantillas por defecto. El comando se asocia al bot; `{valor}` es alias de
# `{dni}` para futuros tipos de consulta.
DEFAULT_DNI_COMMAND_SINGDATA = "/dni {dni}"
DEFAULT_DNI_COMMAND_INFERNAL = "/dnix {dni}"

DEFAULT_DNI_COMMANDS = (
    {
        "bot_username": "InferNal_Node_bot",
        "kind": KIND_DNI,
        "command_template": DEFAULT_DNI_COMMAND_INFERNAL,
        "priority": 10,
        "enabled": True,
    },
    {
        "bot_username": "SINGDATA_BOT",
        "kind": KIND_DNI,
        "command_template": DEFAULT_DNI_COMMAND_SINGDATA,
        "priority": 20,
        "enabled": True,
    },
)

# Filas mínimas de la tabla `bots` que deben existir en cualquier base. El
# pool de DNI se construye con los bots activos de esa tabla; si faltara
# InferNal nunca se usaría aunque tuviera comando configurado, y si faltara
# SINGDATA no habría respaldo. `ensure_default_bots` las inserta sin tocar las
# filas existentes (status incluido).
DEFAULT_BOTS = (
    {"username": "InferNal_Node_bot", "bot_type": "dni"},
    {"username": "SINGDATA_BOT", "bot_type": "dni"},
)

# InferNal solo debe atender DNI. Si en una base antigua quedó como 'todas',
# `ensure_default_bots` lo corrige a 'dni' para que el pool no lo use como
# comodín de nombre/operadora. Otros tipos explícitos del admin se respetan.
_BOTS_TIPO_FORZADO_DNI = frozenset({"infernal_node_bot"})

# Prioridades por defecto que usa el pool cuando un bot DNI aún no tiene fila
# en `bot_commands` (respaldo histórico y arranques degradados).
_PRIORIDADES_POR_DEFECTO = {
    "infernal_node_bot": 10,
    "singdata_bot": 20,
}

# Bots cuyo comando DNI por defecto es /dnix (comparación sin '@' y en minúsculas).
_BOTS_COMANDO_DNIX = frozenset({"infernal_node_bot"})

_TABLA = "bot_commands"
_TABLA_META = "bot_commands_meta"
_SEED_MARKER = "dni_defaults_v1"
_COLUMNAS = "bot_username, kind, command_template, priority, enabled, updated_at"

_DDL_BOT_COMMANDS = f"""
CREATE TABLE IF NOT EXISTS {_TABLA} (
    bot_username VARCHAR(80) NOT NULL,
    kind VARCHAR(32) NOT NULL,
    command_template VARCHAR(120) NOT NULL,
    priority INTEGER NOT NULL DEFAULT 100,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (bot_username, kind)
)
"""

_DDL_META = f"""
CREATE TABLE IF NOT EXISTS {_TABLA_META} (
    meta_key VARCHAR(64) PRIMARY KEY,
    meta_value VARCHAR(200) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""


class CommandValidationError(ValueError):
    """El username, el comando o la prioridad no son válidos."""


# ── Normalización y validación ──────────────────────────────────────────────

def normalize_bot_username(username: Any) -> str:
    """Username sin '@' ni espacios (misma forma que la tabla ``bots``)."""
    return str(username or "").strip().lstrip("@")


def _clave(username: Any) -> str:
    return normalize_bot_username(username).lower()


def normalize_kind(kind: Any) -> str:
    """Normaliza el tipo; ``dni_gratis`` es alias de ``dni``."""
    k = str(kind or KIND_DNI).strip().lower()
    return KIND_DNI if k == "dni_gratis" else k


def default_command_template(bot_username: str, kind: str = KIND_DNI) -> str:
    """Plantilla por defecto según el bot (InferNal → /dnix; resto → /dni)."""
    k = normalize_kind(kind)
    if k != KIND_DNI:
        return ""
    if _clave(bot_username) in _BOTS_COMANDO_DNIX:
        return DEFAULT_DNI_COMMAND_INFERNAL
    return DEFAULT_DNI_COMMAND_SINGDATA


def default_priority(bot_username: str, kind: str = KIND_DNI) -> int:
    """Prioridad histórica del bot cuando no hay fila en ``bot_commands``.

    InferNal (10) va antes que SINGDATA (20); cualquier otro bot queda al
    final (``DEFAULT_PRIORITY``). Solo aplica a DNI: otros tipos no usan la
    tabla de comandos.
    """
    if normalize_kind(kind) != KIND_DNI:
        return DEFAULT_PRIORITY
    return _PRIORIDADES_POR_DEFECTO.get(_clave(bot_username), DEFAULT_PRIORITY)


def validate_command_template(template: Any) -> str:
    """Valida y devuelve la plantilla limpia. Lanza CommandValidationError."""
    if not isinstance(template, str):
        raise CommandValidationError("El comando debe ser texto.")
    if not template.strip():
        raise CommandValidationError("El comando no puede estar vacío.")
    # Se comprueba antes de strip(): un salto de línea al final también se rechaza.
    if "\n" in template or "\r" in template:
        raise CommandValidationError("El comando no puede contener saltos de línea.")
    limpio = template.strip()
    if len(limpio) > MAX_COMMAND_LENGTH:
        raise CommandValidationError(
            f"El comando es demasiado largo (máximo {MAX_COMMAND_LENGTH} caracteres)."
        )
    if any(ord(c) < 32 for c in limpio):
        raise CommandValidationError("El comando contiene caracteres de control no permitidos.")
    if not re.match(r"^/[A-Za-z0-9_]+", limpio):
        raise CommandValidationError("El comando debe empezar por '/' (ejemplo: /dnix {dni}).")
    if "{dni}" not in limpio and "{valor}" not in limpio:
        raise CommandValidationError(
            "El comando debe incluir {dni} (o {valor}) donde va el número de documento."
        )
    return limpio


def format_command(template: str, valor: Any) -> str:
    """Sustituye {dni}/{valor} por el valor saneado y devuelve el mensaje final."""
    limpio = validate_command_template(template)
    v = "" if valor is None else str(valor).strip()
    if not v:
        raise CommandValidationError("Falta el valor para el comando.")
    if len(v) > 64 or any(ch.isspace() or ord(ch) < 32 for ch in v):
        raise CommandValidationError("El valor del comando no es válido.")
    # replace() en vez de str.format(): no interpreta llaves ajenas ni format specs.
    return limpio.replace("{dni}", v).replace("{valor}", v)


def validate_priority(priority: Any) -> int:
    if priority is None or priority == "":
        return DEFAULT_PRIORITY
    try:
        p = int(priority)
    except (TypeError, ValueError):
        raise CommandValidationError("La prioridad debe ser un número entero.")
    if p < 0 or p > 10000:
        raise CommandValidationError("La prioridad debe estar entre 0 y 10000.")
    return p


def _a_bool(valor: Any, defecto: bool = True) -> bool:
    if isinstance(valor, str):
        return valor.strip().lower() not in ("0", "false", "no", "off", "")
    if valor is None:
        return defecto
    return bool(valor)


def validate_enabled(enabled: Any, defecto: bool = True) -> bool:
    """Normaliza el flag ``enabled`` que llega del panel (bool, 0/1, 'true'/'no')."""
    return _a_bool(enabled, defecto)


# ── Acceso a la base de datos ───────────────────────────────────────────────

_db_lock = asyncio.Lock()


def _resolver_db(db: Any = None) -> Any:
    if db is not None:
        return db
    main = sys.modules.get("main")
    return getattr(main, "db", None) if main is not None else None


async def _conectar(db: Any) -> bool:
    """Asegura la conexión (con reconexión de ``Database._ensure_connection``)."""
    if db is None:
        return False
    try:
        ensure = getattr(db, "_ensure_connection", None)
        if callable(ensure):
            await ensure()
    except Exception as exc:
        print(f"[BOT_COMMANDS] No se pudo asegurar la conexión: {exc}")
    conn = getattr(db, "conn", None)
    return conn is not None and not getattr(conn, "closed", 0)


def _rollback(conn: Any) -> None:
    try:
        if conn is not None:
            conn.rollback()
    except Exception:
        pass


async def _operar(db: Any, fn, default: Any = None) -> Any:
    """Ejecuta ``fn(conn)`` bajo lock, con commit y un reintento tras rollback."""
    db = _resolver_db(db)
    if db is None:
        return default
    async with _db_lock:
        if not await _conectar(db):
            return default
        conn = db.conn
        for intento in (1, 2):
            try:
                resultado = fn(conn)
                conn.commit()
                return resultado
            except Exception as exc:
                _rollback(conn)
                if intento == 2:
                    print(f"[BOT_COMMANDS] Error de base de datos: {exc}")
                    return default
        return default


def _crear_tabla_sync(conn: Any) -> None:
    cur = conn.cursor()
    try:
        cur.execute(_DDL_BOT_COMMANDS)
        cur.execute(_DDL_META)
    finally:
        cur.close()


def _filas_a_dicts(cursor: Any, filas: Any) -> list[dict]:
    columnas = [d[0] for d in (getattr(cursor, "description", None) or [])]
    salida: list[dict] = []
    for fila in filas or []:
        if isinstance(fila, dict):
            salida.append(dict(fila))
        elif columnas:
            salida.append(dict(zip(columnas, fila)))
    return salida


def _serializar_fila(fila: dict) -> dict:
    actualizado = fila.get("updated_at")
    if actualizado is not None and hasattr(actualizado, "isoformat"):
        actualizado = actualizado.isoformat()
    elif actualizado is not None:
        actualizado = str(actualizado)
    return {
        "bot_username": normalize_bot_username(fila.get("bot_username")),
        "kind": normalize_kind(fila.get("kind")),
        "command_template": str(fila.get("command_template") or ""),
        "priority": (
            int(fila["priority"]) if fila.get("priority") is not None else DEFAULT_PRIORITY
        ),
        "enabled": bool(fila.get("enabled")),
        "updated_at": actualizado,
    }


def _contar_kind(cur: Any, kind: str) -> int:
    cur.execute(f"SELECT COUNT(*) FROM {_TABLA} WHERE kind = %s", (kind,))
    fila = cur.fetchone()
    if not fila:
        return 0
    valor = fila[0] if not isinstance(fila, dict) else next(iter(fila.values()))
    return int(valor or 0)


def _sembrar_sync(conn: Any, force: bool = False) -> int:
    """Inserta la semilla si aún no se sembró (marcador en bot_commands_meta)."""
    cur = conn.cursor()
    try:
        if not force:
            cur.execute(
                f"SELECT 1 FROM {_TABLA_META} WHERE meta_key = %s", (_SEED_MARKER,)
            )
            if cur.fetchone() is not None:
                return 0
        antes = _contar_kind(cur, KIND_DNI)
        for d in DEFAULT_DNI_COMMANDS:
            cur.execute(
                f"INSERT INTO {_TABLA} "
                "(bot_username, kind, command_template, priority, enabled, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP) "
                "ON CONFLICT (bot_username, kind) DO NOTHING",
                (
                    d["bot_username"],
                    d["kind"],
                    d["command_template"],
                    int(d["priority"]),
                    bool(d["enabled"]),
                ),
            )
        despues = _contar_kind(cur, KIND_DNI)
        cur.execute(
            f"INSERT INTO {_TABLA_META} (meta_key, meta_value, updated_at) "
            "VALUES (%s, %s, CURRENT_TIMESTAMP) "
            "ON CONFLICT (meta_key) DO UPDATE SET "
            "meta_value = EXCLUDED.meta_value, updated_at = CURRENT_TIMESTAMP",
            (_SEED_MARKER, "1"),
        )
        return max(0, despues - antes)
    finally:
        cur.close()


# ── API pública ─────────────────────────────────────────────────────────────

async def ensure_schema(db: Any = None) -> bool:
    """Crea bot_commands y su tabla de marcador si no existen."""
    def _fn(conn):
        _crear_tabla_sync(conn)
        return True

    return bool(await _operar(db, _fn, False))


async def ensure_default_bots(db: Any = None) -> dict:
    """Asegura las filas mínimas de ``bots`` de forma idempotente.

    - Inserta @InferNal_Node_bot y @SINGDATA_BOT como ``dni`` activos si no
      existen (comparando sin '@' y sin distinguir mayúsculas).
    - **Nunca reactiva** un bot que el admin haya desactivado: las filas
      existentes conservan su ``status``.
    - Si @InferNal_Node_bot existía con tipo vacío o ``todas``, lo corrige a
      ``dni`` para que no actúe como comodín de otras consultas.

    Devuelve ``{"ok": bool, "inserted": int, "updated": int}``. No lanza si la
    base no está disponible: informa ``ok=False`` para que el arranque siga.
    """
    def _fn(conn):
        cur = conn.cursor()
        try:
            existentes: dict[str, dict[str, str]] = {}
            try:
                cur.execute("SELECT username, bot_type, status FROM bots")
                filas = cur.fetchall() or []
                columnas = [d[0] for d in (getattr(cur, "description", None) or [])]
                for fila in filas:
                    if isinstance(fila, dict):
                        registro = dict(fila)
                    elif columnas:
                        registro = dict(zip(columnas, fila))
                    else:
                        continue
                    nombre = normalize_bot_username(registro.get("username"))
                    if not nombre:
                        continue
                    existentes[nombre.lower()] = {
                        "username": nombre,
                        "bot_type": str(registro.get("bot_type") or "").strip().lower(),
                    }
            except Exception as exc:
                print(f"[BOT_COMMANDS] No se pudo leer la tabla bots: {exc}")
                return {"inserted": 0, "updated": 0, "error": str(exc)}

            insertados = 0
            actualizados = 0
            for defecto in DEFAULT_BOTS:
                clave = defecto["username"].lower()
                actual = existentes.get(clave)
                if actual is None:
                    # DO NOTHING: si otra instancia ya lo insertó no se pisa.
                    # No se usa el create_bot del panel porque ese reactiva.
                    cur.execute(
                        "INSERT INTO bots (username, bot_type, status, is_available) "
                        "VALUES (%s, %s, 'active', TRUE) "
                        "ON CONFLICT (username) DO NOTHING",
                        (defecto["username"], defecto["bot_type"]),
                    )
                    if (cur.rowcount or 0) > 0:
                        insertados += 1
                    continue
                if (clave in _BOTS_TIPO_FORZADO_DNI
                        and actual["bot_type"] in ("", "todas")):
                    # Solo cambia el tipo; status (disabled incluido) queda igual.
                    cur.execute(
                        "UPDATE bots SET bot_type = 'dni' WHERE username = %s",
                        (actual["username"],),
                    )
                    actualizados += max(0, cur.rowcount or 0)
            return {"inserted": insertados, "updated": actualizados}
        finally:
            cur.close()

    resultado = await _operar(db, _fn, None)
    if resultado is None:
        return {"ok": False, "inserted": 0, "updated": 0}
    return {"ok": True, **resultado}


async def seed_defaults(db: Any = None, force: bool = False) -> int:
    """Siembra los comandos DNI por defecto (una vez; ``force=True`` restaura los ausentes)."""
    def _fn(conn):
        _crear_tabla_sync(conn)
        return _sembrar_sync(conn, force=force)

    return int(await _operar(db, _fn, 0) or 0)


async def list_commands(
    db: Any = None, kind: Optional[str] = None, seed: bool = True
) -> list[dict]:
    """Lista las filas configuradas; por defecto asegura esquema y semilla."""
    k = normalize_kind(kind) if kind else None

    def _fn(conn):
        _crear_tabla_sync(conn)
        if seed:
            _sembrar_sync(conn)
        cur = conn.cursor()
        try:
            if k:
                cur.execute(
                    f"SELECT {_COLUMNAS} FROM {_TABLA} WHERE kind = %s "
                    "ORDER BY priority ASC, lower(bot_username) ASC",
                    (k,),
                )
            else:
                cur.execute(
                    f"SELECT {_COLUMNAS} FROM {_TABLA} "
                    "ORDER BY kind ASC, priority ASC, lower(bot_username) ASC"
                )
            return [_serializar_fila(f) for f in _filas_a_dicts(cur, cur.fetchall())]
        finally:
            cur.close()

    return list(await _operar(db, _fn, []) or [])


async def get_command(
    db: Any = None, bot_username: str = "", kind: str = KIND_DNI
) -> Optional[dict]:
    nombre = normalize_bot_username(bot_username)
    if not nombre:
        return None
    k = normalize_kind(kind)

    def _fn(conn):
        _crear_tabla_sync(conn)
        cur = conn.cursor()
        try:
            cur.execute(
                f"SELECT {_COLUMNAS} FROM {_TABLA} "
                "WHERE lower(bot_username) = lower(%s) AND kind = %s LIMIT 1",
                (nombre, k),
            )
            filas = _filas_a_dicts(cur, cur.fetchall())
            return _serializar_fila(filas[0]) if filas else None
        finally:
            cur.close()

    return await _operar(db, _fn, None)


async def save_command(
    db: Any = None,
    bot_username: str = "",
    kind: str = KIND_DNI,
    command_template: str = "",
    priority: Any = DEFAULT_PRIORITY,
    enabled: Any = True,
) -> Optional[dict]:
    """Crea/actualiza el comando de un bot. Lanza CommandValidationError si no es válido.

    Devuelve la fila guardada, o ``None`` si la base de datos no está disponible.
    """
    nombre = normalize_bot_username(bot_username)
    if not nombre:
        raise CommandValidationError("Falta el username del bot.")
    if len(nombre) > MAX_BOT_USERNAME_LENGTH or any(ord(c) < 33 for c in nombre):
        raise CommandValidationError("El username del bot no es válido.")
    k = normalize_kind(kind)
    if k not in KINDS_VALIDOS:
        raise CommandValidationError(
            f"Tipo de comando no soportado. Usa: {', '.join(KINDS_VALIDOS)}"
        )
    plantilla = validate_command_template(command_template)
    prioridad = validate_priority(priority)
    activo = _a_bool(enabled)

    def _fn(conn):
        _crear_tabla_sync(conn)
        cur = conn.cursor()
        try:
            # Evita filas duplicadas si el mismo bot se guardó con otro casing/@.
            cur.execute(
                f"DELETE FROM {_TABLA} WHERE kind = %s "
                "AND lower(bot_username) = lower(%s) AND bot_username <> %s",
                (k, nombre, nombre),
            )
            cur.execute(
                f"INSERT INTO {_TABLA} "
                "(bot_username, kind, command_template, priority, enabled, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP) "
                "ON CONFLICT (bot_username, kind) DO UPDATE SET "
                "command_template = EXCLUDED.command_template, "
                "priority = EXCLUDED.priority, "
                "enabled = EXCLUDED.enabled, "
                "updated_at = CURRENT_TIMESTAMP "
                f"RETURNING {_COLUMNAS}",
                (nombre, k, plantilla, prioridad, activo),
            )
            filas = _filas_a_dicts(cur, cur.fetchall())
            if not filas:
                cur.execute(
                    f"SELECT {_COLUMNAS} FROM {_TABLA} "
                    "WHERE bot_username = %s AND kind = %s",
                    (nombre, k),
                )
                filas = _filas_a_dicts(cur, cur.fetchall())
            if filas:
                return _serializar_fila(filas[0])
            return {
                "bot_username": nombre,
                "kind": k,
                "command_template": plantilla,
                "priority": prioridad,
                "enabled": activo,
                "updated_at": None,
            }
        finally:
            cur.close()

    return await _operar(db, _fn, None)


async def delete_command(
    db: Any = None, bot_username: str = "", kind: str = KIND_DNI
) -> bool:
    """Elimina la fila del bot; True si existía y se borró."""
    nombre = normalize_bot_username(bot_username)
    if not nombre:
        return False
    k = normalize_kind(kind)

    def _fn(conn):
        _crear_tabla_sync(conn)
        cur = conn.cursor()
        try:
            cur.execute(
                f"DELETE FROM {_TABLA} WHERE lower(bot_username) = lower(%s) AND kind = %s",
                (nombre, k),
            )
            return (cur.rowcount or 0) > 0
        finally:
            cur.close()

    return bool(await _operar(db, _fn, False))


async def load_command_map(
    db: Any = None, kind: Optional[str] = None, seed: bool = True
) -> dict[str, dict[str, dict]]:
    """Devuelve ``{kind: {bot_normalizado: {bot_username, command_template, priority, enabled}}}``.

    Las claves de bot van sin '@' y en minúsculas, que es como las normaliza
    ``BotPool``. Incluye filas deshabilitadas para que el pool sepa que existe
    configuración y no caiga al comportamiento histórico.
    """
    filas = await list_commands(db, kind=kind, seed=seed)
    mapa: dict[str, dict[str, dict]] = {}
    for fila in filas:
        k = fila["kind"]
        clave = _clave(fila["bot_username"])
        mapa.setdefault(k, {})[clave] = {
            "bot_username": fila["bot_username"],
            "command_template": fila["command_template"],
            "priority": fila["priority"],
            "enabled": fila["enabled"],
        }
    return mapa


async def sync_pool(pool: Any, db: Any = None) -> dict[str, dict[str, dict]]:
    """Carga los comandos desde la BD y los aplica al BotPool en memoria."""
    mapa = await load_command_map(db)
    if pool is not None and hasattr(pool, "set_bot_commands"):
        pool.set_bot_commands(mapa)
    return mapa
