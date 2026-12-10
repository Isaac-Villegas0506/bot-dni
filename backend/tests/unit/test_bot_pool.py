"""
tests/unit/test_bot_pool.py
───────────────────────────
Regresión del pool de bots gratis:

* rotación round-robin,
* cooldown individual de 60 s tras una consulta exitosa,
* un bot en cooldown no se entrega nunca,
* reserva atómica con peticiones simultáneas,
* política ante fallos (penalización corta + estado "error"),
* persistencia del cooldown para sobrevivir reinicios,
* la prueba individual del panel no aplica cooldown.

No requiere Telegram ni PostgreSQL.
"""

import asyncio
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest

import bot_pool as bp
from bot_pool import BotPool, BotsNoDisponiblesError, segundos_de_espera

BOTS = ["@A", "@B", "@C"]


def run(coro):
    return asyncio.run(coro)


# ── Rotación ─────────────────────────────────────────────────────────────────

def test_rotacion_round_robin_sin_cooldown():
    pool = BotPool(BOTS)

    async def flujo():
        vistos = []
        for _ in range(6):
            bot = await pool.acquire_bot(timeout=0)
            vistos.append(bot)
            await pool.release_bot(bot, outcome="sin_resultados")
        return vistos

    vistos = run(flujo())
    assert vistos[:3] == BOTS
    assert vistos[3:] == BOTS


def test_cooldown_tras_exito_y_vuelta_a_disponible(monkeypatch):
    pool = BotPool(BOTS)

    async def flujo():
        bot = await pool.acquire_bot([BOTS[0]], timeout=0)
        assert bot == BOTS[0]
        await pool.release_bot(bot, outcome="success")
        # En cooldown: no se entrega aunque se pida explícitamente.
        assert await pool.acquire_bot([BOTS[0]], timeout=0) is None
        estado = pool.get_pool_status()[BOTS[0]]
        assert estado["status"] == "cooldown"
        assert 50 <= estado["cooldown_remaining"] <= 60
        # Al pasar el tiempo vuelve a estar disponible.
        return estado

    run(flujo())

    # Se adelanta el reloj 61 s: el cooldown pertenece al bot, no al proceso.
    real = time.time
    monkeypatch.setattr(bp.time, "time", lambda: real() + 61)
    bot = run(pool.acquire_bot([BOTS[0]], timeout=0))
    assert bot == BOTS[0]
    run(pool.release_bot(bot, outcome="sin_resultados"))


def test_un_bot_en_cooldown_se_salta_y_se_usa_otro():
    pool = BotPool(BOTS)

    async def flujo():
        primero = await pool.acquire_bot(timeout=0)
        await pool.release_bot(primero, outcome="success")
        segundo = await pool.acquire_bot(timeout=0)
        return primero, segundo

    primero, segundo = run(flujo())
    assert primero == BOTS[0]
    assert segundo == BOTS[1]


# ── Concurrencia ─────────────────────────────────────────────────────────────

def test_reservas_simultaneas_no_comparten_bot():
    pool = BotPool(BOTS)

    async def flujo():
        bots = await asyncio.gather(*[pool.acquire_bot(timeout=1) for _ in range(3)])
        return bots

    bots = run(flujo())
    assert sorted(bots) == sorted(BOTS)
    assert len(set(bots)) == 3


def test_sin_bots_libres_lanza_error_con_reintento():
    pool = BotPool(BOTS)

    async def preparar():
        for b in BOTS:
            await pool.acquire_bot([b], timeout=0)
            await pool.release_bot(b, outcome="success")

    run(preparar())

    async def pedir():
        return await pool.acquire_para_consulta(timeout=0)

    with pytest.raises(BotsNoDisponiblesError) as exc:
        run(pedir())
    assert 1 <= exc.value.reintentar_en <= 60


def test_reserva_colgada_caduca_y_no_bloquea_para_siempre(monkeypatch):
    pool = BotPool(BOTS)
    run(pool.acquire_bot([BOTS[0]], timeout=0))  # nunca se libera (tarea muerta)

    # Antes del límite sigue ocupado.
    assert pool.esta_ocupado(BOTS[0])
    assert run(pool.acquire_bot([BOTS[0]], timeout=0)) is None

    real = time.time
    monkeypatch.setattr(bp.time, "time", lambda: real() + bp.MAX_OCUPADO_SEGUNDOS + 1)
    assert run(pool.acquire_bot([BOTS[0]], timeout=0)) == BOTS[0]


# ── Política de errores ──────────────────────────────────────────────────────

def test_fallo_aplica_penalizacion_corta_y_estado_error():
    pool = BotPool(BOTS)

    async def flujo():
        bot = await pool.acquire_bot([BOTS[0]], timeout=0)
        await pool.release_bot(bot, outcome="error", error="timeout")
        return pool.get_pool_status()[BOTS[0]]

    estado = run(flujo())
    assert estado["status"] == "error"
    assert 1 <= estado["cooldown_remaining"] <= bp.COOLDOWN_ERROR_SEGUNDOS
    assert estado["last_error"] == "timeout"


def test_antispam_usa_los_segundos_que_indica_el_bot():
    pool = BotPool(BOTS)
    assert segundos_de_espera("Anti-spam activado. Debes esperar 15.5s") == 15.5
    assert segundos_de_espera("sin numeros") is None

    async def flujo():
        bot = await pool.acquire_bot([BOTS[0]], timeout=0)
        await pool.release_bot(bot, outcome="antispam", error="POR FAVOR ESPERA 15 SEGUNDOS", cooldown_segundos=15)
        return pool.get_pool_status()[BOTS[0]]

    estado = run(flujo())
    assert estado["status"] == "cooldown"
    assert 1 <= estado["cooldown_remaining"] <= 15


def test_prueba_individual_ignora_cooldown_y_no_lo_aplica():
    pool = BotPool(BOTS)

    async def flujo():
        bot = await pool.acquire_bot([BOTS[0]], timeout=0)
        await pool.release_bot(bot, outcome="success")
        antes = pool.get_pool_status()[BOTS[0]]["cooldown_remaining"]
        # La prueba del panel puede usar el bot aunque esté en cooldown...
        bot = await pool.acquire_bot([BOTS[0]], timeout=0, ignorar_cooldown=True)
        assert bot == BOTS[0]
        await pool.release_bot(bot, outcome="success", aplicar_cooldown=False)
        despues = pool.get_pool_status()[BOTS[0]]["cooldown_remaining"]
        return antes, despues

    antes, despues = run(flujo())
    assert antes > 0
    assert abs(antes - despues) <= 1


# ── Persistencia / reinicio ──────────────────────────────────────────────────

class FakeDBEstado:
    def __init__(self, filas):
        self.filas = filas
        self.guardados = []

    async def load_bot_states(self):
        return self.filas

    async def save_bot_state(self, username, cooldown_until=None, status="available",
                             last_error=None, last_ok_at=None):
        self.guardados.append({
            "username": username, "cooldown_until": cooldown_until,
            "status": status, "last_error": last_error, "last_ok_at": last_ok_at,
        })
        return True


def test_reinicio_conserva_el_cooldown():
    hasta = datetime.now(timezone.utc) + timedelta(seconds=42)
    viejo = datetime.now(timezone.utc) - timedelta(seconds=5)
    db = FakeDBEstado([
        {"username": "A", "cooldown_until": hasta, "status": "cooldown",
         "last_error": None, "last_ok_at": None},
        {"username": "B", "cooldown_until": viejo, "status": "cooldown",
         "last_error": None, "last_ok_at": None},
    ])
    pool = BotPool(BOTS)
    pool.bind_db(db)
    run(pool.restore())

    estado = pool.get_pool_status()
    assert estado["@A"]["status"] == "cooldown"
    assert 35 <= estado["@A"]["cooldown_remaining"] <= 42
    assert estado["@B"]["status"] == "available"
    assert run(pool.acquire_bot(["@B"], timeout=0)) == "@B"


def test_guardar_estado_al_terminar_una_consulta():
    db = FakeDBEstado([])
    pool = BotPool(BOTS)
    pool.bind_db(db)

    async def flujo():
        bot = await pool.acquire_bot([BOTS[0]], timeout=0)
        await pool.release_bot(bot, outcome="success")

    run(flujo())
    assert len(db.guardados) == 1
    guardado = db.guardados[0]
    assert guardado["username"] == BOTS[0]
    assert guardado["status"] == "cooldown"
    assert guardado["cooldown_until"] > datetime.now(timezone.utc)
