"""
tests/unit/test_free_query_rotation.py
──────────────────────────────────────
Integración del pool con las consultas gratuitas reales:

* una consulta exitosa deja al bot en cooldown y la siguiente usa otro,
* un fallo penaliza al bot y se continúa con el siguiente,
* la prueba individual (`solo_bot`) usa ese bot aunque esté en cooldown,
* si todos están en cooldown se informa con `BotsNoDisponiblesError`.

Se sustituyen el cliente de Telegram y `asyncio.sleep`; no hay red.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest

from bot_pool import BotPool, BotsNoDisponiblesError
from telegram.bots.reniec import dni_gratis
from telegram.bots.telefonia import operadora

BOTS = ["@A", "@B", "@C"]


class FakeMsg:
    def __init__(self, text, mid=5):
        self.id = mid
        self.text = text
        self.media = None
        self.document = None


class FakeClient:
    """Devuelve la respuesta preparada para cada bot tras el envío."""

    def __init__(self, respuestas):
        self.respuestas = respuestas       # bot -> texto | Exception
        self.enviados = []                 # [(bot, comando)]
        self._ya_enviado = set()

    async def get_messages(self, bot, limit=1):
        if bot not in self._ya_enviado:
            return []                      # baseline antes de enviar
        r = self.respuestas[bot]
        if isinstance(r, Exception):
            raise r
        return [FakeMsg(r)]

    async def send_message(self, bot, texto):
        self.enviados.append((bot, texto))
        if isinstance(self.respuestas.get(bot), Exception):
            raise self.respuestas[bot]
        self._ya_enviado.add(bot)


DNI_OK = (
    "NOMBRES: YESICA BEATRIZ\n"
    "APELLIDOS: TIMOTEO MENDOZA\n"
    "DOCUMENTO: 48814362\n"
    "FECHA: 01/01/1990\n"
)

OP_OK = (
    "TELEFONO: 928669585\n"
    "OPERADOR: BITEL\n"
    "EMPRESA: VIETTEL PERU\n"
    "RUC: 20123456789\n"
    "FECHA: 01/01/2026\n"
)


@pytest.fixture(autouse=True)
def sin_esperas(monkeypatch):
    async def dormir(_segundos):
        return None
    monkeypatch.setattr(dni_gratis.asyncio, "sleep", dormir)
    monkeypatch.setattr(operadora.asyncio, "sleep", dormir)


def run(coro):
    return asyncio.run(coro)


def _pool():
    return BotPool(BOTS)


def test_dni_exitoso_deja_bot_en_cooldown_y_rota(tmp_path):
    pool = _pool()
    client = FakeClient({"@A": DNI_OK, "@B": DNI_OK, "@C": DNI_OK})

    texto, img = run(dni_gratis.query_dni_gratis([client], pool, "48814362", tmp_path))
    assert "YESICA" in texto
    assert img is None
    assert client.enviados[0][0] == "@A"
    assert pool.get_pool_status()["@A"]["status"] == "cooldown"

    # La segunda consulta no puede volver a usar @A.
    run(dni_gratis.query_dni_gratis([client], pool, "48814362", tmp_path))
    assert client.enviados[1][0] == "@B"
    assert pool.get_pool_status()["@B"]["status"] == "cooldown"


def test_fallo_penaliza_y_continua_con_el_siguiente(tmp_path):
    pool = _pool()
    client = FakeClient({"@A": RuntimeError("desconectado"), "@B": DNI_OK, "@C": DNI_OK})

    texto, _ = run(dni_gratis.query_dni_gratis([client], pool, "48814362", tmp_path))
    assert "YESICA" in texto
    assert [b for b, _ in client.enviados] == ["@A", "@B"]
    estado = pool.get_pool_status()
    assert estado["@A"]["status"] == "error"
    assert "desconectado" in (estado["@A"]["last_error"] or "")


def test_prueba_individual_usa_el_bot_aunque_este_en_cooldown(tmp_path):
    pool = _pool()
    client = FakeClient({"@A": DNI_OK, "@C": DNI_OK})

    async def preparar():
        bot = await pool.acquire_bot(["@C"], timeout=0)
        await pool.release_bot(bot, outcome="success")

    run(preparar())
    antes = pool.get_pool_status()["@C"]["cooldown_remaining"]

    texto, _ = run(dni_gratis.query_dni_gratis(
        [client], pool, "48814362", tmp_path, solo_bot="@C"
    ))
    assert "YESICA" in texto
    assert client.enviados == [("@C", "/dnix 48814362")]
    despues = pool.get_pool_status()["@C"]["cooldown_remaining"]
    assert abs(antes - despues) <= 1  # la prueba no reinicia el cooldown


def test_todos_en_cooldown_informa_sin_llamar_al_bot(tmp_path):
    pool = _pool()
    client = FakeClient({b: DNI_OK for b in BOTS})

    async def preparar():
        for b in BOTS:
            bot = await pool.acquire_bot([b], timeout=0)
            await pool.release_bot(bot, outcome="success")

    run(preparar())
    with pytest.raises(BotsNoDisponiblesError) as exc:
        run(dni_gratis.query_dni_gratis([client], pool, "48814362", tmp_path))
    assert exc.value.reintentar_en > 0
    assert client.enviados == []


def test_operadora_rota_entre_bots():
    pool = _pool()
    client = FakeClient({"@A": OP_OK, "@B": OP_OK, "@C": OP_OK})

    uno = run(operadora.query_operadora([client], "928669585", bot_pool=pool))
    dos = run(operadora.query_operadora([client], "928669585", bot_pool=pool))

    assert uno["operador"] == "BITEL"
    assert dos["operador"] == "BITEL"
    assert [b for b, _ in client.enviados] == ["@A", "@B"]
    assert pool.get_pool_status()["@A"]["status"] == "cooldown"
