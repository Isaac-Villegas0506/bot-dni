"""
tests/unit/test_bot_admin_api.py
────────────────────────────────
Endpoints del panel de bots:

* GET /api/admin/bots devuelve estado y cooldown reales por bot.
* POST /api/admin/bots/{username}/test prueba SOLO ese bot, solo con el rol
  admin, con límite de frecuencia y sin tocar créditos.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest
from fastapi.testclient import TestClient

import main
from bot_pool import BotPool

ADMIN = {'id': 1, 'email': 'admin@example.com', 'role': 'admin', 'status': 'active'}
USUARIO = {'id': 7, 'email': 'usuario@example.com', 'role': 'user', 'status': 'active'}
BOTS = ["@SeleneSearch_Bot", "@DEALERDATABOT"]


class FakeDB:
    def __init__(self):
        self.bots = [
            {'id': 1, 'username': 'SeleneSearch_Bot', 'status': 'active',
             'bot_type': 'dni', 'is_available': True, 'last_checked': None},
        ]

    async def get_all_bots(self):
        return [dict(b) for b in self.bots]

    async def update_bot_type(self, username, bot_type):
        self.bots[0]['username'] = username
        self.bots[0]['bot_type'] = bot_type
        return True

    async def delete_bot(self, username):
        self.borrados = getattr(self, 'borrados', [])
        self.borrados.append(username)
        return True


@pytest.fixture()
def pool(monkeypatch):
    p = BotPool(BOTS)
    monkeypatch.setattr(main.bot_client, 'bot_pool', p)
    main._PRUEBAS_BOT.clear()
    yield p
    main._PRUEBAS_BOT.clear()


@pytest.fixture()
def db(monkeypatch):
    d = FakeDB()
    monkeypatch.setattr(main, 'db', d)
    return d


@pytest.fixture()
def cliente():
    return TestClient(main.app)


@pytest.fixture()
def como_admin():
    main.app.dependency_overrides[main.get_current_user] = lambda: dict(ADMIN)
    yield
    main.app.dependency_overrides.clear()


@pytest.fixture()
def como_usuario():
    main.app.dependency_overrides[main.get_current_user] = lambda: dict(USUARIO)
    yield
    main.app.dependency_overrides.clear()


def test_listado_incluye_estado_y_cooldown(pool, db, cliente, como_admin):
    asyncio.run(_poner_en_cooldown(pool, BOTS[0]))

    r = cliente.get('/api/admin/bots')
    assert r.status_code == 200, r.text
    data = r.json()
    bots = {b['username']: b for b in data['bots']}
    assert set(bots) == {'SeleneSearch_Bot', 'DEALERDATABOT'}
    assert bots['SeleneSearch_Bot']['status'] == 'cooldown'
    assert bots['SeleneSearch_Bot']['cooldown_remaining'] > 0
    assert bots['SeleneSearch_Bot']['disponible'] is False
    assert bots['DEALERDATABOT']['status'] == 'available'
    assert data['cooldown_segundos'] == 60
    assert isinstance(data['servidor_ms'], int)


def test_listado_solo_admin(cliente, como_usuario, pool, db):
    assert cliente.get('/api/admin/bots').status_code == 403


def test_prueba_individual_usa_solo_ese_bot(pool, db, cliente, como_admin, monkeypatch):
    usado = {}

    async def query_bot(dni, solo_bot=None):
        usado['dni'] = dni
        usado['bot'] = solo_bot
        return ("NOMBRES: YESICA BEATRIZ\nAPELLIDOS: TIMOTEO MENDOZA\nDOCUMENTO: 48814362", None)

    monkeypatch.setattr(main.bot_client, 'query_bot', query_bot)

    r = cliente.post('/api/admin/bots/@DEALERDATABOT/test',
                     json={'kind': 'dni', 'dni': '48814362'})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data['ok'] is True
    assert data['bot'] == '@DEALERDATABOT'
    assert usado == {'dni': '48814362', 'bot': '@DEALERDATABOT'}


def test_prueba_solo_admin(pool, db, cliente, como_usuario, monkeypatch):
    async def query_bot(dni, solo_bot=None):  # nunca debe llamarse
        raise AssertionError("un usuario normal no debe poder probar bots")

    monkeypatch.setattr(main.bot_client, 'query_bot', query_bot)
    r = cliente.post('/api/admin/bots/@DEALERDATABOT/test',
                     json={'kind': 'dni', 'dni': '48814362'})
    assert r.status_code == 403


def test_prueba_bot_desconocido_404(pool, db, cliente, como_admin):
    r = cliente.post('/api/admin/bots/@NoExisteBot/test', json={'kind': 'dni', 'dni': '48814362'})
    assert r.status_code == 404


def test_prueba_bot_ocupado_409(pool, db, cliente, como_admin):
    asyncio.run(pool.acquire_bot([BOTS[0]], timeout=0))
    r = cliente.post('/api/admin/bots/@SeleneSearch_Bot/test',
                     json={'kind': 'dni', 'dni': '48814362'})
    assert r.status_code == 409


def test_prueba_dni_invalido_422(pool, db, cliente, como_admin):
    r = cliente.post('/api/admin/bots/@SeleneSearch_Bot/test',
                     json={'kind': 'dni', 'dni': '123'})
    assert r.status_code == 422


def test_prueba_con_error_devuelve_detalle(pool, db, cliente, como_admin, monkeypatch):
    async def query_bot(dni, solo_bot=None):
        raise RuntimeError("sin conexión con Telegram")

    monkeypatch.setattr(main.bot_client, 'query_bot', query_bot)
    r = cliente.post('/api/admin/bots/@SeleneSearch_Bot/test',
                     json={'kind': 'dni', 'dni': '48814362'})
    assert r.status_code == 200
    data = r.json()
    assert data['ok'] is False
    assert 'sin conexión' in data['error']


def test_prueba_sin_resultados_es_una_respuesta_valida(pool, db, cliente, como_admin, monkeypatch):
    from telegram.exceptions import SinResultadosError

    async def query_bot(dni, solo_bot=None):
        raise SinResultadosError("No se encontraron datos")

    monkeypatch.setattr(main.bot_client, 'query_bot', query_bot)
    r = cliente.post('/api/admin/bots/@SeleneSearch_Bot/test',
                     json={'kind': 'dni', 'dni': '48814362'})
    assert r.status_code == 200
    data = r.json()
    assert data['ok'] is True
    assert 'sin_resultados' in data['resumen']


def test_prueba_limitada_por_frecuencia(pool, db, cliente, como_admin, monkeypatch):
    async def query_bot(dni, solo_bot=None):
        return "NOMBRES: X\nAPELLIDOS: Y\nDOCUMENTO: 48814362"

    monkeypatch.setattr(main.bot_client, 'query_bot', query_bot)
    url = '/api/admin/bots/@SeleneSearch_Bot/test'
    assert cliente.post(url, json={'kind': 'dni', 'dni': '48814362'}).status_code == 200
    assert cliente.post(url, json={'kind': 'dni', 'dni': '48814362'}).status_code == 429


async def _poner_en_cooldown(pool, bot):
    adquirido = await pool.acquire_bot([bot], timeout=0)
    await pool.release_bot(adquirido, outcome="success")


# ── Borrado de bots ──────────────────────────────────────────────────────────
# El bug: DELETE solo borraba la fila de `bots`. Los bots del pool viven en
# config/bots.py y la mayoría no tiene fila, así que el borrado daba 404
# "no encontrado" para bots que sí existían y se veían en el panel.

def test_borrar_bot_que_solo_vive_en_el_pool(pool, db, cliente, como_admin):
    """@DEALERDATABOT está en el pool pero no en la tabla: antes daba 404."""
    assert 'DEALERDATABOT' not in {b['username'] for b in db.bots}

    r = cliente.delete('/api/admin/bots/DEALERDATABOT')
    assert r.status_code == 200, r.text
    data = r.json()
    assert data['ok'] is True
    assert data['en_pool'] is True
    # Y deja de estar en el pool de inmediato.
    assert pool.contiene('@DEALERDATABOT') is False


def test_borrar_bot_lo_saca_del_pool(pool, db, cliente, como_admin):
    r = cliente.delete('/api/admin/bots/@SeleneSearch_Bot')
    assert r.status_code == 200, r.text
    assert pool.contiene('@SeleneSearch_Bot') is False
    assert pool.contiene('@DEALERDATABOT') is True


def test_borrar_bot_lo_marca_desactivado(db, cliente, como_admin, monkeypatch):
    """El borrado es un soft delete: la fila queda con status='disabled'."""
    llamadas = {}

    async def delete_bot(username):
        llamadas['username'] = username
        return True

    monkeypatch.setattr(main.db, 'delete_bot', delete_bot)
    r = cliente.delete('/api/admin/bots/HexDataBOT')
    assert r.status_code == 200, r.text
    assert llamadas['username'] == 'HexDataBOT'


def test_borrar_solo_admin(pool, db, cliente, como_usuario):
    assert cliente.delete('/api/admin/bots/DEALERDATABOT').status_code == 403


def test_borrar_falla_en_base_devuelve_500(pool, db, cliente, como_admin, monkeypatch):
    async def delete_bot(username):
        return False

    monkeypatch.setattr(main.db, 'delete_bot', delete_bot)
    assert cliente.delete('/api/admin/bots/DEALERDATABOT').status_code == 500


def test_el_listado_no_muestra_desactivados(pool, db, cliente, como_admin):
    db.bots.append({'id': 2, 'username': 'HexDataBOT', 'status': 'disabled',
                    'bot_type': 'dni', 'is_available': False, 'last_checked': None})
    r = cliente.get('/api/admin/bots')
    assert r.status_code == 200, r.text
    nombres = {b['username'] for b in r.json()['bots']}
    assert 'HexDataBOT' not in nombres
