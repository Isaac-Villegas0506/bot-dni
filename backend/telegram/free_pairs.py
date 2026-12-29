"""Selección y reserva de combinaciones (bot gratuito, cuenta de Telegram).

El anti-spam de los bots es por CUENTA, no por bot: la cuenta 1 puede estar
esperando con el bot 1 mientras la cuenta 2 sigue usando ese mismo bot 1. Por
eso la unidad de trabajo es la pareja (bot, cuenta):

* Cada petición reserva una pareja libre de forma atómica.
* Dos peticiones simultáneas nunca usan la misma cuenta con el mismo bot.
* Si la cuenta 1 está ocupada con el bot 1, la siguiente petición usa la
  cuenta 2 con el bot 1; si ambas están ocupadas o en espera, recién prueba el
  bot 2.
* El turno rota entre las cuentas habilitadas para repartir el trabajo.
"""
from __future__ import annotations

import threading

from telegram.accounts import account_manager

_turno_lock = threading.Lock()
_turno_global = 0


def siguiente_turno() -> int:
    """Devuelve un turno consecutivo seguro para hilos concurrentes."""
    global _turno_global
    with _turno_lock:
        turno = _turno_global
        _turno_global += 1
        return turno


def id_cuenta(cliente) -> int | None:
    """ID de la cuenta de Telegram según AccountManager (None si no se conoce)."""
    if cliente is None:
        return None
    try:
        return account_manager.id_of(cliente)
    except Exception:
        return None


def construir_pares(bots, clients, turno: int | None = None) -> list[tuple[str, object]]:
    """Devuelve [(bot, cuenta)] ordenados por prioridad de bot y turno de cuenta.

    `clients` puede ser una función ``bot -> [clientes]`` (respeta las cuentas
    autorizadas por bot) o una lista fija de clientes.
    """
    t = siguiente_turno() if turno is None else int(turno)
    pares: list[tuple[str, object]] = []
    desplazamiento = 0
    for bot in bots or []:
        if callable(clients):
            try:
                clientes = list(clients(bot) or [])
            except Exception:
                clientes = []
        else:
            clientes = list(clients or [])
        if not clientes:
            continue
        k = (t + desplazamiento) % len(clientes)
        orden = clientes[k:] + clientes[:k]
        for cliente in orden:
            pares.append((bot, cliente))
        desplazamiento += 1
    return pares


def soporta_pares(bot_pool) -> bool:
    """True si el pool maneja disponibilidad/reserva por (bot, cuenta)."""
    return bool(
        bot_pool is not None
        and hasattr(bot_pool, "reservar_par")
        and hasattr(bot_pool, "par_disponible")
        and hasattr(bot_pool, "marcar_par")
    )


def par_disponible(bot_pool, bot: str, cliente, ignorar_cooldown: bool = False) -> bool:
    if not soporta_pares(bot_pool):
        return True
    cid = id_cuenta(cliente)
    if cid is None:
        return True
    try:
        try:
            return bool(
                bot_pool.par_disponible(bot, cid, ignorar_cooldown=ignorar_cooldown)
            )
        except TypeError:
            return bool(bot_pool.par_disponible(bot, cid))
    except Exception:
        return True


def reservar_pareja(bot_pool, bot: str, cliente, ignorar_cooldown: bool = False) -> bool:
    """Reserva atómicamente la pareja; False si otra petición la tomó."""
    if not soporta_pares(bot_pool):
        return True
    cid = id_cuenta(cliente)
    if cid is None:
        return True
    try:
        try:
            return bool(
                bot_pool.reservar_par(bot, cid, ignorar_cooldown=ignorar_cooldown)
            )
        except TypeError:
            # Pool antiguo sin parámetro ignorar_cooldown: si se pide ignorar,
            # se limpia su espera antes de reservar (pruebas desde el panel).
            if ignorar_cooldown and hasattr(bot_pool, "liberar_par"):
                bot_pool.liberar_par(bot, cid)
            return bool(bot_pool.reservar_par(bot, cid))
    except Exception:
        return False


def soltar_pareja(bot_pool, bot: str, cliente) -> None:
    """Suelta la reserva sin aplicar espera (error no imputable a la cuenta)."""
    if not soporta_pares(bot_pool):
        return
    cid = id_cuenta(cliente)
    if cid is None:
        return
    try:
        bot_pool.liberar_par(bot, cid)
    except Exception:
        pass


def marcar_pareja(
    bot_pool,
    bot: str,
    cliente,
    outcome: str,
    error: str | None = None,
    segundos: int | None = None,
) -> None:
    """Registra el resultado en la pareja (bot, cuenta)."""
    if not soporta_pares(bot_pool):
        return
    cid = id_cuenta(cliente)
    if cid is None:
        return
    try:
        bot_pool.marcar_par(
            bot, cid, outcome=outcome, error=error, segundos=segundos
        )
    except Exception:
        pass


def espera_pareja(bot_pool, bot: str, cliente) -> int:
    """Segundos que faltan para que esa pareja vuelva a estar disponible."""
    if not soporta_pares(bot_pool):
        return 0
    cid = id_cuenta(cliente)
    if cid is None or not hasattr(bot_pool, "par_espera"):
        return 0
    try:
        return int(bot_pool.par_espera(bot, cid))
    except Exception:
        return 0
