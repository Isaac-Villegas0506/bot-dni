"""
tests/unit/test_account_routing.py
----------------------------------
Verifica qué cuenta de Telegram ejecuta cada consulta.

Regla de negocio:
  - Cuenta 1 (role 'premium')  → solo @Bitxdatabot (consultas de pago).
  - Cuenta 2 (role 'free')     → solo consultas gratis (operadora, nombre,
                                  DNI básico, telx, cel, record, fiscalía).

Usa dobles de cliente, sin Telegram real ni base de datos.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from telegram.accounts import AccountManager, ROLE_FREE, ROLE_PREMIUM
import bot_client as bot_client_mod
from bot_client import BotClient


class FakeClient:
    """Cliente falso que registra a qué cuenta pertenece."""

    def __init__(self, label):
        self.label = label

    def is_connected(self):
        return True


def _manager(cuentas):
    """cuentas: lista de (label, role, priority). Crea el manager sin Telegram."""
    manager = AccountManager()
    for i, (label, role, priority) in enumerate(cuentas, start=1):
        manager._meta[i] = {
            "id": i,
            "label": label,
            "role": role,
            "enabled": True,
            "priority": priority,
        }
        manager._clients[i] = FakeClient(label)
    return manager


def _bot_client(manager):
    """BotClient con el manager dado y sin sesión del .env."""
    bc = BotClient.__new__(BotClient)
    bc.accounts = manager
    bc.client = None
    bc.client2 = None
    bc.premium_bot = "@Bitxdatabot"
    bc.bot_pool = None  # lo asigna main.py en el arranque
    return bc


def _run(coro):
    return asyncio.run(coro)


def test_gratis_solo_recibe_cuenta_free(capsys):
    bc = _bot_client(_manager([
        ("Cuenta 1", ROLE_PREMIUM, 10),
        ("Cuenta 2", ROLE_FREE, 20),
    ]))
    clientes = bc._free_clients("operadora")
    assert [c.label for c in clientes] == ["Cuenta 2"]
    assert "cuentas=['Cuenta 2']" in capsys.readouterr().out


def test_premium_solo_recibe_cuenta_premium(capsys):
    bc = _bot_client(_manager([
        ("Cuenta 1", ROLE_PREMIUM, 10),
        ("Cuenta 2", ROLE_FREE, 20),
    ]))
    cliente = bc._premium_client("dni")
    assert cliente.label == "Cuenta 1"
    assert "cuenta=Cuenta 1" in capsys.readouterr().out


def test_gratis_no_cae_a_la_cuenta_premium_si_no_hay_free():
    """Antes había fallback a self.client (cuenta 1). Ya no debe ocurrir."""
    bc = _bot_client(_manager([("Cuenta 1", ROLE_PREMIUM, 10)]))
    bc.client = FakeClient("Cuenta 1")  # la sesión del .env, que sería la premium
    assert bc._free_clients("dni_gratis") == []


def test_premium_no_cae_a_la_cuenta_free_si_no_hay_premium():
    bc = _bot_client(_manager([("Cuenta 2", ROLE_FREE, 20)]))
    bc.client = FakeClient("Cuenta 2")
    assert bc._premium_client("dni") is None


def test_consulta_gratis_sin_cuenta_free_falla_sin_tocar_premium():
    """Una consulta gratis real debe fallar, no ejecutarse con la cuenta premium."""
    bc = _bot_client(_manager([("Cuenta 1", ROLE_PREMIUM, 10)]))
    bc.bot_pool = None

    async def sin_red():
        return None

    bc._ensure_connection = sin_red
    try:
        _run(bc.query_operadora("987654321"))
    except Exception as e:
        assert "consultas gratuitas" in str(e)
    else:
        raise AssertionError("debía fallar sin cuenta gratis")


def test_consulta_bitx_sin_cuenta_premium_falla_sin_tocar_free():
    bc = _bot_client(_manager([("Cuenta 2", ROLE_FREE, 20)]))

    async def sin_red():
        return None

    bc._ensure_connection = sin_red
    try:
        _run(bc._bitx("dni", "12345678"))
    except Exception as e:
        assert "premium" in str(e)
    else:
        raise AssertionError("debía fallar sin cuenta premium")


def test_cada_consulta_gratis_usa_la_lista_free(monkeypatch):
    """
    Espía cada consulta gratis: todas deben recibir clientes con rol free
    y ninguna la cuenta premium.
    """
    bc = _bot_client(_manager([
        ("Cuenta 1", ROLE_PREMIUM, 10),
        ("Cuenta 2", ROLE_FREE, 20),
    ]))
    recibidos = {}

    async def espia(nombre):
        async def _fn(clients, *args, **kwargs):
            recibidos[nombre] = [c.label for c in clients]
            return {}
        return _fn

    async def sin_red():
        return None

    bc._ensure_connection = sin_red
    for attr, nombre in [
        ("query_bot", "dni_gratis"),
        ("query_operadora", "operadora"),
        ("query_telx", "telx"),
        ("query_cel", "cel"),
        ("query_record", "record"),
        ("query_fiscalia_bot", "fiscalia"),
    ]:
        fn = _run(espia(nombre))
        monkeypatch.setattr(bot_client_mod, {
            "dni_gratis": "query_dni_gratis",
            "operadora": "_query_operadora",
            "telx": "_query_telx",
            "cel": "_query_cel",
            "record": "_query_record",
            "fiscalia": "query_fiscalia",
        }[nombre], fn)
        if attr == "query_bot":
            _run(bc.query_bot("12345678"))
        elif attr == "query_fiscalia_bot":
            _run(bc.query_fiscalia_bot("12345678", "x"))
        else:
            _run(getattr(bc, attr)("987654321"))

    assert set(recibidos) == {
        "dni_gratis", "operadora", "telx", "cel", "record", "fiscalia",
    }, f"consultas que no llegaron al espía: {recibidos}"
    for nombre, labels in recibidos.items():
        assert labels == ["Cuenta 2"], f"{nombre} usó {labels}"
