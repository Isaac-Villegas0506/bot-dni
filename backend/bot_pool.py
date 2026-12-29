"""
bot_pool.py
───────────
Administra el pool de bots gratuitos de Telegram.

Reglas (ver AUDITORIA / requisitos del panel):

* Cada bot tiene su PROPIO cooldown. Tras una consulta gratuita exitosa queda
  60 s sin recibir otra, aunque el usuario que la pidió sea distinto.
* La selección es atómica: se hace dentro de un `asyncio.Lock` y se reserva el
  bot (contador de ocupados) antes de devolverlo. Dos peticiones simultáneas
  nunca obtienen el mismo bot si hay otro libre.
* Un bot en cooldown JAMÁS se entrega: se salta en la rotación, sin esperar a
  que Telegram responda "anti-spam".
* El estado se guarda en la tabla `bot_state` para sobrevivir reinicios. El
  cooldown se guarda como instante absoluto, así que un reinicio no lo reinicia.

El módulo no depende de FastAPI ni de la base de datos: si no hay `db` asociada
funciona igual en memoria (útil para pruebas y para arranques sin PostgreSQL).
"""
from __future__ import annotations

import asyncio
import math
import os
import threading
import time
from datetime import datetime, timezone
from typing import Iterable, List, Optional

from bot_commands import (
    DEFAULT_PRIORITY,
    default_command_template,
    default_priority,
)

# Cooldown por defecto tras una consulta exitosa (segundos). Configurable por
# entorno para poder bajarlo en pruebas sin tocar código.
COOLDOWN_SEGUNDOS = int(os.getenv("BOT_COOLDOWN_SECONDS", "5"))
# Penalización cuando el bot falla (desconexión, timeout, error del parser).
COOLDOWN_ERROR_SEGUNDOS = int(os.getenv("BOT_ERROR_COOLDOWN_SECONDS", "20"))
# Circuit breaker: fallos consecutivos antes de apartar temporalmente el bot.
BOT_BREAKER_FAIL_THRESHOLD = max(2, int(os.getenv("BOT_BREAKER_FAIL_THRESHOLD", "3")))
# Enfriamiento inicial al abrir el circuito (escala exponencialmente hasta MAX).
BOT_BREAKER_COOLDOWN_SECONDS = max(30, int(os.getenv("BOT_BREAKER_COOLDOWN_SECONDS", "120")))
BOT_BREAKER_MAX_COOLDOWN_SECONDS = max(
    BOT_BREAKER_COOLDOWN_SECONDS,
    int(os.getenv("BOT_BREAKER_MAX_COOLDOWN_SECONDS", "900")),
)
# Si una reserva queda colgada (tarea cancelada sin liberar), deja de contar
# como ocupada pasado este tiempo. Holgado: una consulta gratis tarda < 30 s.
MAX_OCUPADO_SEGUNDOS = int(os.getenv("BOT_MAX_BUSY_SECONDS", "120"))
# Tiempo máximo que una consulta gratuita espera a que se libere un bot.
ESPERA_BOT_SEGUNDOS = float(os.getenv("BOT_WAIT_SECONDS", "3"))


class BotsNoDisponiblesError(Exception):
    """No hay ningún bot libre: todos están ocupados o en cooldown."""

    def __init__(self, mensaje: str, reintentar_en: int = COOLDOWN_SEGUNDOS):
        super().__init__(mensaje)
        self.reintentar_en = max(1, int(reintentar_en))


def segundos_de_espera(texto: str) -> Optional[float]:
    """Extrae los segundos de un mensaje de anti-spam del bot ("... 15.5s")."""
    import re

    m = re.search(r"(\d+(?:[.,]\d+)?)\s*s(?:eg|egundos)?\b", texto or "", re.IGNORECASE)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


def _normalizar(nombre: str) -> str:
    return (nombre or "").strip().lstrip("@").lower()


class BotPool:
    """Pool de bots con rotación round-robin, reserva atómica y cooldown."""

    def __init__(self, bot_names: Iterable[str], cooldown_segundos: int = COOLDOWN_SEGUNDOS):
        # Se conservan los nombres tal y como los usa Telegram (con '@').
        self.orden: List[str] = list(dict.fromkeys(b for b in bot_names if b))
        self.bots = {bot: asyncio.Lock() for bot in self.orden}  # compatibilidad
        self.cooldown_segundos = int(cooldown_segundos)
        self._estado: dict[str, dict] = {
            bot: {
                "cooldown_hasta": 0.0,   # epoch (segundos)
                "status": "available",   # available | busy | cooldown | error
                "last_error": None,
                "last_ok": 0.0,
                "ultimo_uso": 0.0,
                "consecutive_failures": 0,
                "breaker_state": "closed",  # closed | open | half_open
                "breaker_trips": 0,
                "breaker_opened_at": 0.0,
                "breaker_reason": None,
                "total_failures": 0,
                "total_success": 0,
            }
            for bot in self.orden
        }
        self._ocupados: dict[str, list[float]] = {bot: [] for bot in self.orden}
        # Tipo de cada bot (dni, nombre, operadora, todas) y cuentas autorizadas.
        # Sin filas en bot_accounts el bot usa todas las cuentas gratuitas
        # habilitadas (comportamiento histórico).
        self._bot_types: dict[str, str] = {bot: "todas" for bot in self.orden}
        self._bot_accounts: dict[str, set[int]] = {}
        # Comandos por tipo y bot: {kind: {username_normalizado: {...}}}.
        # Solo DNI usa esta configuración; nombre/operadora/etc. siguen con su
        # selección histórica por tipo. Se carga desde la BD con
        # bot_commands.sync_pool(pool, db) / pool.load_bot_commands().
        self._bot_commands: dict[str, dict[str, dict]] = {}
        self._lock = asyncio.Lock()
        self._cursor = 0
        self._db = None
        self._db_lock = asyncio.Lock()
        # Disponibilidad por COMBINACIÓN (bot, cuenta): cada cuenta tiene su
        # propio límite de espera con cada bot. Así un anti-spam de la cuenta 1
        # no bloquea a la cuenta 2 con el mismo bot.
        #   {(bot, account_id): {"cooldown_hasta", "ultimo_uso", "ultimo_ok",
        #                        "ultimo_error", "ultimo_estado"}}
        self._pares: dict[tuple[str, int], dict] = {}
        self._reserva_lock = threading.Lock()
        print(f"[POOL] BotPool inicializado con {len(self.orden)} bots: {', '.join(self.orden)}")

    # ── Tipo y cuentas autorizadas ────────────────────────────────────────

    @staticmethod
    def _clave(nombre: str) -> str:
        return _normalizar(nombre)

    def set_bot_types(self, tipos: dict[str, str]) -> None:
        """Asigna el tipo configurado a cada bot del pool."""
        for bot in self.orden:
            t = tipos.get(self._clave(bot)) or tipos.get(bot) or "todas"
            self._bot_types[bot] = str(t or "todas").lower()

    def set_bot_accounts(self, mapping: dict[str, list[int]]) -> None:
        """Carga/actualiza las cuentas autorizadas por bot (clave sin '@')."""
        self._bot_accounts = {
            str(k).lower(): {int(i) for i in (v or [])}
            for k, v in (mapping or {}).items()
        }

    def set_accounts_for(self, bot: str, account_ids) -> None:
        clave = self._clave(bot)
        ids = {int(i) for i in (account_ids or [])}
        if ids:
            self._bot_accounts[clave] = ids
        else:
            self._bot_accounts.pop(clave, None)

    def account_ids_for(self, bot: str) -> set[int] | None:
        """Cuentas autorizadas del bot, o None si no hay restricción explícita."""
        ids = self._bot_accounts.get(self._clave(bot))
        return set(ids) if ids else None

    def type_of(self, bot: str) -> str:
        return self._bot_types.get(bot) or self._bot_types.get(
            next((b for b in self.orden if self._clave(b) == self._clave(bot)), ""), "todas"
        )

    # ── Comandos configurables (solo DNI) ────────────────────────────────

    @staticmethod
    def _kind(kind: str | None) -> str:
        k = str(kind or "").strip().lower()
        return "dni" if k == "dni_gratis" else k

    def set_bot_commands(self, commands: dict[str, dict[str, dict]] | None) -> None:
        """Carga la configuración de comandos que devuelve ``bot_commands``.

        Formato: ``{kind: {username_normalizado: {bot_username,
        command_template, priority, enabled}}}``. Se normalizan las claves de
        bot (sin '@' y en minúsculas) para que da igual cómo venga el username.
        """
        mapa: dict[str, dict[str, dict]] = {}
        for kind, por_bot in (commands or {}).items():
            k = self._kind(kind)
            if not k or not isinstance(por_bot, dict):
                continue
            for clave, cfg in por_bot.items():
                if not isinstance(cfg, dict):
                    continue
                nombre_bot = cfg.get("bot_username") or clave
                nombre = self._clave(nombre_bot)
                if not nombre:
                    continue
                try:
                    prioridad = int(cfg.get("priority", DEFAULT_PRIORITY))
                except (TypeError, ValueError):
                    prioridad = DEFAULT_PRIORITY
                enabled = cfg.get("enabled", True)
                if isinstance(enabled, str):
                    enabled = enabled.strip().lower() not in ("0", "false", "no", "off", "")
                mapa.setdefault(k, {})[nombre] = {
                    "bot_username": str(nombre_bot).strip().lstrip("@"),
                    "command_template": str(cfg.get("command_template") or ""),
                    "priority": prioridad,
                    "enabled": bool(enabled),
                }
        self._bot_commands = mapa

    async def load_bot_commands(self) -> dict[str, dict[str, dict]]:
        """Recarga los comandos desde la BD asociada (``bind_db``)."""
        if self._db is None:
            return {}
        try:
            import bot_commands
            mapa = await bot_commands.load_command_map(self._db)
        except Exception as exc:  # la BD no debe tumbar una consulta
            print(f"[POOL] No se pudieron cargar los comandos de bots: {exc}")
            return {}
        self.set_bot_commands(mapa)
        return mapa

    def command_config(self, bot: str, kind: str = "dni") -> dict | None:
        """Fila de configuración del comando del bot, o None si no tiene."""
        k = self._kind(kind)
        cfg = (self._bot_commands.get(k) or {}).get(self._clave(bot))
        return dict(cfg) if cfg else None

    def command_for(self, bot: str, kind: str = "dni") -> str | None:
        """Plantilla del comando del bot (con ``{dni}``/``{valor}``).

        Si el bot no tiene fila en ``bot_commands`` se devuelve la plantilla
        histórica de DNI (InferNal → ``/dnix {dni}``; resto → ``/dni {dni}``)
        para que ``solo_bot`` y arranques sin semilla sigan funcionando. Para
        tipos distintos de DNI no hay comandos configurables: devuelve None.
        """
        k = self._kind(kind)
        cfg = (self._bot_commands.get(k) or {}).get(self._clave(bot))
        if cfg is not None:
            return cfg.get("command_template") or None
        if k == "dni":
            return default_command_template(bot, k)
        return None

    def command_priority(self, bot: str, kind: str = "dni") -> int:
        """Prioridad efectiva del bot (menor = primero)."""
        k = self._kind(kind)
        cfg = (self._bot_commands.get(k) or {}).get(self._clave(bot))
        if cfg is not None:
            try:
                return int(cfg.get("priority", DEFAULT_PRIORITY))
            except (TypeError, ValueError):
                return DEFAULT_PRIORITY
        if k == "dni":
            return default_priority(bot, k)
        return DEFAULT_PRIORITY

    def command_enabled(self, bot: str, kind: str = "dni") -> bool:
        """False solo si la fila de ``bot_commands`` existe y está deshabilitada."""
        k = self._kind(kind)
        cfg = (self._bot_commands.get(k) or {}).get(self._clave(bot))
        if cfg is None:
            return True
        return bool(cfg.get("enabled", True))

    def _dni_candidates(self) -> List[str]:
        """Candidatos DNI en orden de prioridad (menor primero).

        Con comandos cargados, SOLO participan los bots que tienen fila DNI
        habilitada en ``bot_commands``; un bot deshabilitado no se usa y los
        bots de tipo ``dni``/``todas`` sin fila no entran. Si no hay ninguna
        configuración cargada se mantiene la selección histórica por tipo
        (bots ``dni``; si no hay, los ``todas``), ordenada solo para DNI por su
        prioridad histórica (InferNal antes que SINGDATA).
        """
        configs = self._bot_commands.get("dni") or {}
        if configs:
            ordenados: list[tuple[int, int, str]] = []
            for indice, bot in enumerate(self.orden):
                cfg = configs.get(self._clave(bot))
                if not cfg or not cfg.get("enabled", True):
                    continue
                try:
                    prioridad = int(cfg.get("priority", DEFAULT_PRIORITY))
                except (TypeError, ValueError):
                    prioridad = DEFAULT_PRIORITY
                ordenados.append((prioridad, indice, bot))
            ordenados.sort(key=lambda t: (t[0], t[1]))
            return [bot for _, _, bot in ordenados]

        especificos = [b for b in self.orden if self.type_of(b) == "dni"]
        if not especificos:
            especificos = [b for b in self.orden if self.type_of(b) == "todas"]
        return sorted(
            especificos,
            key=lambda b: (default_priority(b, "dni"), self.orden.index(b)),
        )

    def candidates_for(self, kind: str | None) -> List[str]:
        """Bots del pool aptos para un tipo de consulta.

        Los bots asignados explícitamente a ese tipo tienen prioridad. Los
        bots ``todas`` son el respaldo cuando no existe ninguno específico;
        así un bot de nombre no se usa para DNI ni al revés.

        Solo DNI aplica la prioridad de ``bot_commands``; el resto de tipos
        conserva intacta la selección histórica.
        """
        if not kind:
            return list(self.orden)
        k = self._kind(kind)
        if k == "dni":
            return self._dni_candidates()
        especificos = [b for b in self.orden if self.type_of(b) == k]
        if especificos:
            return especificos
        if k in ("nombre", "operadora"):
            # Los bots marcados como 'dni' también atienden /nmdb y /op: si no
            # se incluyen, al forzar los bots a 'dni' esas consultas se quedan
            # sin candidatos y responden 503 tras cada despliegue.
            return [b for b in self.orden if self.type_of(b) in ("todas", "dni")]
        return [b for b in self.orden if self.type_of(b) == "todas"]

    def add_bot(self, bot_name: str, bot_type: str = "todas", account_ids=None) -> bool:
        """Añade un bot en caliente (panel: alta de bot)."""
        nombre = _normalizar(bot_name)
        if not nombre:
            return False
        existente = next((b for b in self.orden if self._clave(b) == nombre), None)
        clave = existente or (bot_name if str(bot_name).startswith("@") else f"@{nombre}")
        if existente is None:
            self.orden.append(clave)
            self.bots[clave] = asyncio.Lock()
            self._estado[clave] = {
                "cooldown_hasta": 0.0, "status": "available",
                "last_error": None, "last_ok": 0.0, "ultimo_uso": 0.0,
                "consecutive_failures": 0, "breaker_state": "closed",
                "breaker_trips": 0, "breaker_opened_at": 0.0,
                "breaker_reason": None, "total_failures": 0,
                "total_success": 0,
            }
            self._ocupados[clave] = []
            print(f"[POOL] Bot {clave} añadido en caliente ({len(self.orden)} activos)")
        self._bot_types[clave] = str(bot_type or "todas").lower()
        self.set_accounts_for(clave, account_ids)
        return True

    def update_bot(self, bot_name: str, bot_type: str | None = None, account_ids=None,
                   cambiar_cuentas: bool = False) -> bool:
        clave = next((b for b in self.orden if self._clave(b) == self._clave(bot_name)), None)
        if not clave:
            return False
        if bot_type:
            self._bot_types[clave] = str(bot_type).lower()
        if cambiar_cuentas:
            self.set_accounts_for(clave, account_ids)
        return True

    # ── Persistencia ─────────────────────────────────────────────────────

    def bind_db(self, db) -> None:
        """Asocia la base de datos para guardar/restaurar cooldowns."""
        self._db = db

    async def restore(self) -> None:
        """Recupera cooldowns guardados (sobreviven a un reinicio del servidor)."""
        if self._db is None:
            return
        try:
            filas = await self._db.load_bot_states()
        except Exception as e:  # la BD no debe impedir arrancar
            print(f"[POOL] No se pudo restaurar el estado de los bots: {e}")
            return
        ahora = time.time()
        for fila in filas or []:
            bot = next(
                (b for b in self.orden if _normalizar(b) == _normalizar(fila.get("username"))),
                None,
            )
            if not bot:
                continue
            hasta = fila.get("cooldown_until")
            if isinstance(hasta, datetime):
                hasta = hasta.timestamp()
            elif isinstance(hasta, (int, float)):
                hasta = float(hasta)
            else:
                hasta = 0.0
            estado = self._estado[bot]
            estado["cooldown_hasta"] = max(0.0, hasta)
            estado["last_error"] = fila.get("last_error")
            ok = fila.get("last_ok_at")
            if isinstance(ok, datetime):
                estado["last_ok"] = ok.timestamp()
            if estado["cooldown_hasta"] > ahora:
                estado["status"] = "cooldown"
            elif estado["last_error"]:
                estado["status"] = "available"
        print(f"[POOL] Estado restaurado para {len(self.orden)} bots")

    async def _persistir(self, bot: str) -> None:
        if self._db is None:
            return
        e = self._estado[bot]
        hasta = e["cooldown_hasta"]
        try:
            async with self._db_lock:
                await self._db.save_bot_state(
                    username=bot,
                    cooldown_until=(
                        datetime.fromtimestamp(hasta, tz=timezone.utc) if hasta > 0 else None
                    ),
                    status=e["status"],
                    last_error=e["last_error"],
                    last_ok_at=(
                        datetime.fromtimestamp(e["last_ok"], tz=timezone.utc)
                        if e["last_ok"] > 0
                        else None
                    ),
                )
        except Exception as e:
            # Nunca romper una consulta por no poder guardar telemetría.
            print(f"[POOL] No se pudo guardar el estado de {bot}: {e}")

    # ── Estado interno ───────────────────────────────────────────────────

    def _podar_ocupados(self, bot: str, ahora: float) -> None:
        vivos = [t for t in self._ocupados.get(bot, []) if ahora - t < MAX_OCUPADO_SEGUNDOS]
        self._ocupados[bot] = vivos

    def _disponible(self, bot: str, ahora: float, ignorar_cooldown: bool = False) -> bool:
        self._podar_ocupados(bot, ahora)
        if self._ocupados.get(bot):
            return False
        if ignorar_cooldown:
            return True
        e = self._estado[bot]
        if e["cooldown_hasta"] <= ahora:
            # Recuperación automática: al vencer el enfriamiento pasa a half_open
            # para permitir una consulta controlada de comprobación.
            if e.get("breaker_state") == "open":
                e["breaker_state"] = "half_open"
            return True
        return False

    def _pares_ocupados(self, bot: str, ahora: float) -> int:
        """Reservas activas por combinación (bot, cuenta) para este bot."""
        return sum(
            1 for (b, _cid), datos in self._pares.items()
            if b == bot and datos.get("ocupado_hasta", 0.0) > ahora
        )

    def _breaker_bloqueado(self, bot: str, ahora: float) -> bool:
        """True si el circuit breaker del bot está abierto y aún en enfriamiento."""
        e = self._estado.get(bot) or {}
        return (
            e.get("breaker_state") == "open"
            and e.get("cooldown_hasta", 0.0) > ahora
        )

    def _estado_publico_bot(self, bot: str, ahora: float) -> dict:
        self._podar_ocupados(bot, ahora)
        e = self._estado[bot]
        restante = max(0.0, e["cooldown_hasta"] - ahora)
        if e.get("breaker_state") == "open" and restante <= 0:
            e["breaker_state"] = "half_open"
        ocupados_pares = self._pares_ocupados(bot, ahora)
        ocupados_total = len(self._ocupados.get(bot, [])) + ocupados_pares
        if ocupados_total:
            status = "busy"
        elif restante > 0:
            # Tras un fallo, el panel muestra "error" mientras dura la penalización.
            status = "error" if e["status"] == "error" else "cooldown"
        else:
            status = "available"
        return {
            "username": bot,
            "busy": ocupados_total,
            "status": status,
            "disponible": status == "available",
            "cooldown_remaining": int(math.ceil(restante)),
            "cooldown_until": (
                int((ahora + restante) * 1000) if restante > 0 else None
            ),
            "last_error": e["last_error"],
            "last_ok_at": (
                datetime.fromtimestamp(e["last_ok"], tz=timezone.utc).isoformat()
                if e["last_ok"] > 0
                else None
            ),
            "ultimo_uso": e["ultimo_uso"] or None,
            "breaker_state": e.get("breaker_state", "closed"),
            "consecutive_failures": int(e.get("consecutive_failures", 0)),
            "breaker_trips": int(e.get("breaker_trips", 0)),
            "breaker_reason": e.get("breaker_reason"),
            "breaker_opened_at": (
                datetime.fromtimestamp(e["breaker_opened_at"], tz=timezone.utc).isoformat()
                if e.get("breaker_opened_at", 0.0) > 0
                else None
            ),
            "total_failures": int(e.get("total_failures", 0)),
            "total_success": int(e.get("total_success", 0)),
        }

    # ── Selección ────────────────────────────────────────────────────────

    async def acquire_bot(
        self,
        bot_list: Optional[List[str]] = None,
        timeout: float = 5.0,
        ignorar_cooldown: bool = False,
    ) -> Optional[str]:
        """
        Reserva un bot disponible.

        `bot_list` limita los candidatos (p. ej. un bot concreto para una prueba
        del panel). Sin lista se rota por todo el pool en orden round-robin.
        `timeout` es lo máximo que espera si todos están ocupados/en cooldown;
        con 0 devuelve None de inmediato.
        """
        candidatos = [b for b in (bot_list or self.orden) if b in self._estado]
        if not candidatos:
            return None
        limite = time.time() + max(0.0, timeout)
        while True:
            async with self._lock:
                ahora = time.time()
                n = len(self.orden)
                # Rotación: empieza por el bot siguiente al último entregado.
                inicio = self._cursor % n if n else 0
                orden_rotado = self.orden[inicio:] + self.orden[:inicio]
                for bot in orden_rotado:
                    if bot not in candidatos:
                        continue
                    if not self._disponible(bot, ahora, ignorar_cooldown):
                        continue
                    self._ocupados[bot].append(ahora)
                    e = self._estado[bot]
                    e["status"] = "busy"
                    e["ultimo_uso"] = ahora
                    self._cursor = (self.orden.index(bot) + 1) % n if n else 0
                    return bot
            if time.time() >= limite:
                return None
            await asyncio.sleep(min(0.25, max(0.01, limite - time.time())))

    def espera_minima(self) -> int:
        """Segundos hasta que se libere el primer bot (0 si hay alguno libre)."""
        ahora = time.time()
        if any(self._disponible(bot, ahora) for bot in self.orden):
            return 0
        restantes = [
            max(0.0, self._estado[bot]["cooldown_hasta"] - ahora) for bot in self.orden
        ]
        return max(1, int(math.ceil(min(restantes)))) if restantes else self.cooldown_segundos

    async def acquire_para_consulta(self, timeout: float = ESPERA_BOT_SEGUNDOS) -> str:
        """Como `acquire_bot` pero lanza `BotsNoDisponiblesError` si no hay ninguno."""
        bot = await self.acquire_bot(timeout=timeout)
        if bot:
            return bot
        raise BotsNoDisponiblesError(
            "Todos los bots están ocupados o en espera. "
            "Vuelve a intentarlo en unos segundos.",
            reintentar_en=self.espera_minima(),
        )

    async def release_bot(
        self,
        bot_name: str,
        outcome: str = "success",
        error: Optional[str] = None,
        cooldown_segundos: Optional[int] = None,
        aplicar_cooldown: bool = True,
    ) -> None:
        """
        Libera la reserva y aplica la política de cooldown.

        outcome:
          * "success"        → cooldown normal (60 s por defecto)
          * "sin_resultados" → el bot respondió bien; sin cooldown
          * "antispam"       → cooldown = segundos indicados por el bot (o 60)
          * "error"          → penalización corta (20 s) y estado "error"
        """
        if bot_name not in self._estado:
            return
        async with self._lock:
            ahora = time.time()
            self._podar_ocupados(bot_name, ahora)
            if self._ocupados.get(bot_name):
                self._ocupados[bot_name].pop()
            e = self._estado[bot_name]
            e["status"] = "available"
            # Una respuesta válida ("success" o "sin_resultados") confirma que
            # el bot funciona: se resetea el circuit breaker automáticamente.
            if outcome in ("success", "sin_resultados"):
                if e.get("breaker_state") != "closed":
                    print(f"[POOL] Circuit breaker CERRADO (recuperado): {bot_name}")
                e["consecutive_failures"] = 0
                e["breaker_state"] = "closed"
                e["breaker_reason"] = None
                e["breaker_opened_at"] = 0.0
                if outcome == "success":
                    e["total_success"] = int(e.get("total_success", 0)) + 1
            elif outcome == "error":
                e["consecutive_failures"] = int(e.get("consecutive_failures", 0)) + 1
                e["total_failures"] = int(e.get("total_failures", 0)) + 1

            segundos = 0
            breaker_abierto = False
            if outcome == "error":
                # El circuit breaker se evalúa SIEMPRE, aunque el cooldown por
                # pareja (bot, cuenta) esté desactivado: un bot que dejó de
                # responder debe apartarse tras superar el umbral.
                e["last_error"] = error or "Error de conexión con el bot"
                if e["consecutive_failures"] >= BOT_BREAKER_FAIL_THRESHOLD:
                    e["breaker_trips"] = int(e.get("breaker_trips", 0)) + 1
                    e["breaker_state"] = "open"
                    e["breaker_opened_at"] = ahora
                    e["breaker_reason"] = e["last_error"]
                    backoff = BOT_BREAKER_COOLDOWN_SECONDS * (2 ** min(4, e["breaker_trips"] - 1))
                    segundos = int(cooldown_segundos or min(BOT_BREAKER_MAX_COOLDOWN_SECONDS, backoff))
                    breaker_abierto = True
                    print(
                        f"[POOL] Circuit breaker ABIERTO para {bot_name} "
                        f"({e['consecutive_failures']} fallos consecutivos, enfriamiento {segundos}s): {e['last_error']}"
                    )
                elif aplicar_cooldown:
                    segundos = int(cooldown_segundos or COOLDOWN_ERROR_SEGUNDOS)
            elif aplicar_cooldown:
                if outcome == "success":
                    segundos = int(cooldown_segundos or self.cooldown_segundos)
                    e["last_ok"] = ahora
                    e["last_error"] = None
                elif outcome == "antispam":
                    segundos = int(cooldown_segundos or self.cooldown_segundos)
                    e["last_error"] = error or "El bot pidió esperar"
                elif outcome == "sin_resultados":
                    e["last_error"] = None
            if segundos > 0:
                e["cooldown_hasta"] = max(e["cooldown_hasta"], ahora + segundos) if breaker_abierto else ahora + segundos
                e["status"] = "cooldown" if outcome != "error" else "error"
            guardar = (aplicar_cooldown or breaker_abierto) and outcome in ("success", "antispam", "error")
        if guardar:
            await self._persistir(bot_name)

    # ── Estado para el panel ─────────────────────────────────────────────

    def get_pool_status(self) -> dict:
        """Estado por bot. Compatible con claves antiguas (`locked`)."""
        ahora = time.time()
        salida = {}
        for bot in self.orden:
            pub = self._estado_publico_bot(bot, ahora)
            pub["locked"] = pub["status"] == "busy"
            pub["acquire_time"] = self._estado[bot]["ultimo_uso"]
            salida[bot] = pub
        return salida

    def estado_publico(self) -> List[dict]:
        ahora = time.time()
        return [self._estado_publico_bot(bot, ahora) for bot in self.orden]

    def esta_ocupado(self, bot_name: str) -> bool:
        if bot_name not in self._estado:
            return False
        ahora = time.time()
        self._podar_ocupados(bot_name, ahora)
        return bool(self._ocupados.get(bot_name)) or self._pares_ocupados(bot_name, ahora) > 0

    # ── Disponibilidad por COMBINACIÓN (bot, cuenta) ─────────────────────────
    # El cooldown por bot se conserva (una consulta ocupada retrasa al bot),
    # pero el anti-spam real de Telegram es por CUENTA: la cuenta 1 puede quedar
    # en espera con un bot mientras la cuenta 2 sigue disponible con el mismo bot.
    # Por eso cada pareja (bot, account_id) lleva su propio cooldown y su
    # último error, y la rotación elige la pareja libre más conveniente.

    def _par(self, bot: str, account_id) -> dict:
        clave = (bot, int(account_id) if account_id is not None else 0)
        datos = self._pares.get(clave)
        if datos is None:
            datos = {
                "cooldown_hasta": 0.0,
                "ultimo_uso": 0.0,
                "ultimo_ok": 0.0,
                "ultimo_error": None,
                "ultimo_estado": "available",
                "ocupado_hasta": 0.0,
            }
            self._pares[clave] = datos
        return datos

    def par_disponible(self, bot: str, account_id, ignorar_cooldown: bool = False) -> bool:
        """True si esa cuenta puede usar ese bot ahora mismo (ni espera ni reserva)."""
        if bot not in self._estado:
            return False
        ahora = time.time()
        if not ignorar_cooldown and self._breaker_bloqueado(bot, ahora):
            return False
        datos = self._pares.get((bot, int(account_id) if account_id is not None else 0))
        if not datos:
            return True
        if not ignorar_cooldown and datos["cooldown_hasta"] > ahora:
            return False
        return datos["ocupado_hasta"] <= ahora

    def reservar_par(self, bot: str, account_id, ignorar_cooldown: bool = False) -> bool:
        """Reserva la combinación (bot, cuenta) de forma atómica.

        Evita que dos peticiones simultáneas usen la misma pareja. Devuelve True
        si quedó reservada para quien llama, False si está en espera o ya tomada.
        La reserva caduca sola pasado ``MAX_OCUPADO_SEGUNDOS`` (tarea muerta).
        """
        if bot not in self._estado:
            return False
        with self._reserva_lock:
            datos = self._par(bot, account_id)
            ahora = time.time()
            if not ignorar_cooldown and self._breaker_bloqueado(bot, ahora):
                return False
            if not ignorar_cooldown and datos["cooldown_hasta"] > ahora:
                return False
            if datos["ocupado_hasta"] > ahora:
                return False
            datos["ocupado_hasta"] = ahora + MAX_OCUPADO_SEGUNDOS
            if bot in self._estado:
                self._estado[bot]["ultimo_uso"] = ahora
            return True

    def par_espera(self, bot: str, account_id) -> int:
        """Segundos que faltan para que la pareja (bot, cuenta) vuelva a estar libre."""
        datos = self._pares.get((bot, int(account_id) if account_id is not None else 0))
        if not datos:
            return 0
        return max(0, int(math.ceil(datos["cooldown_hasta"] - time.time())))

    def marcar_par(
        self,
        bot: str,
        account_id,
        outcome: str = "success",
        error: Optional[str] = None,
        segundos: Optional[int] = None,
    ) -> None:
        """Registra el resultado de una consulta para la pareja (bot, cuenta).

        ``outcome``: success | antispam | error | sin_resultados.
        Solo la pareja afectada entra en espera: las demás cuentas con el mismo
        bot no se tocan.
        """
        if bot not in self._estado:
            return
        datos = self._par(bot, account_id)
        ahora = time.time()
        datos["ocupado_hasta"] = 0.0
        datos["ultimo_uso"] = ahora
        datos["ultimo_estado"] = outcome
        if outcome == "success":
            datos["ultimo_ok"] = ahora
            datos["ultimo_error"] = None
            espera = int(segundos or self.cooldown_segundos)
        elif outcome == "antispam":
            datos["ultimo_error"] = error or "La cuenta pidió esperar"
            espera = int(segundos or self.cooldown_segundos)
        elif outcome == "error":
            datos["ultimo_error"] = error or "Error de conexión con el bot"
            espera = int(segundos or COOLDOWN_ERROR_SEGUNDOS)
        else:  # sin_resultados: la cuenta respondió bien, no hay espera
            datos["ultimo_error"] = None
            espera = 0
        if espera > 0:
            datos["cooldown_hasta"] = ahora + espera

    def liberar_par(self, bot: str, account_id) -> None:
        """Suelta la reserva de la pareja sin poner cooldown (fallo no penalizable)."""
        datos = self._pares.get((bot, int(account_id) if account_id is not None else 0))
        if datos:
            datos["ocupado_hasta"] = 0.0

    def espera_minima_par(self, bot: str, cuenta_ids: List[int]) -> int:
        """Segundos hasta que alguna de esas cuentas pueda usar ese bot."""
        esperas = [self.par_espera(bot, cid) for cid in cuenta_ids or []]
        return min(esperas) if esperas else 0

    def estado_pares(self) -> List[dict]:
        """Estado de las combinaciones (para el panel y los registros)."""
        ahora = time.time()
        salida = []
        for (bot, account_id), datos in sorted(self._pares.items()):
            salida.append({
                "bot": bot,
                "account_id": account_id,
                "disponible": datos["cooldown_hasta"] <= ahora,
                "espera_segundos": max(0, int(math.ceil(datos["cooldown_hasta"] - ahora))),
                "ultimo_uso": datos["ultimo_uso"],
                "ultimo_error": datos["ultimo_error"],
                "ultimo_estado": datos["ultimo_estado"],
            })
        return salida

    def get_available_bots(self) -> List[str]:
        ahora = time.time()
        return [bot for bot in self.orden if self._disponible(bot, ahora)]

    def contiene(self, bot_name: str) -> bool:
        return bot_name in self._estado

    def quitar(self, bot_name: str) -> bool:
        """Saca un bot del pool en caliente (panel: borrar bot).

        Devuelve True si estaba y se quitó. El bot deja de recibir consultas
        de inmediato, sin esperar a reiniciar el servidor.
        """
        clave = next(
            (b for b in self.orden if _normalizar(b) == _normalizar(bot_name)),
            None,
        )
        if not clave:
            return False
        self.orden = [b for b in self.orden if b != clave]
        self._estado.pop(clave, None)
        self._ocupados.pop(clave, None)
        self.bots.pop(clave, None)
        self._bot_types.pop(clave, None)
        self._bot_accounts.pop(self._clave(clave), None)
        if self.orden:
            self._cursor %= len(self.orden)
        else:
            self._cursor = 0
        print(f"[POOL] Bot {clave} retirado del pool ({len(self.orden)} activos)")
        return True
