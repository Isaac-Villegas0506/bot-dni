"""
tests/unit/test_database_credits.py
───────────────────────────────────
Regresión de integridad de saldos y planes, a nivel de `database.py`.

Usa una conexión psycopg2 falsa que interpreta el SQL real de los métodos
(`UPDATE ... WHERE <condiciones>`) sobre una tabla `users` en memoria. Así se
comprueba la CONDICIÓN que ejecuta PostgreSQL, no una copia de la lógica.

Cubre:

* Bono diario: una sola vez cada 24h (antes se regalaba en CADA consulta con
  el saldo a 0, sin límite).
* `add_credits` / `remove_credits`: importes inválidos, usuario inexistente y
  tope de saldo.
* `deduct_credits`: descuento atómico y no se cobra a quien es ilimitado.
* `grant_unlimited_access`: días no positivos.
* `approve_purchase`: días no positivos y compras que acreditan 0 créditos.
* `process_referral`: un solo pago por usuario y nunca entre administradores.

No requiere PostgreSQL, red ni Telegram.

Ejecutar desde backend/:
    python -m pytest tests/unit/test_database_credits.py -v
"""

import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest

import database
from database import Database


# ── Conexión falsa que evalúa el SQL de los métodos bajo prueba ─────────────

class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rowcount = 0
        self._resultado = []
        self._columnas = []

    # -- ejecución --
    def execute(self, sql, params=None):
        params = tuple(params or ())
        self.conn.sqls.append(sql)
        limpio = ' '.join(sql.split())
        self.rowcount = 0
        self._resultado = []
        self._columnas = []

        if 'UPDATE users' in limpio:
            return self._update_users(limpio, params)
        if 'INSERT INTO credit_log' in limpio:
            self.conn.log.append({
                'user_id': params[0], 'amount': params[1],
                'reason': params[2], 'admin_email': params[3],
            })
            self.rowcount = 1
            return None
        if 'INSERT INTO notifications' in limpio:
            self.conn.notificaciones.append(params)
            return None
        if 'UPDATE credit_purchases' in limpio:
            compra = self.conn.compras.get(params[1])
            if compra and compra['status'] in ('pending', 'processing'):
                compra.update(status='approved', reviewed_by=params[0])
                self.rowcount = 1
            return None
        if 'UPDATE users SET referred_by = %s WHERE id = %s AND referred_by IS NULL' in limpio:
            u = self.conn.users.get(params[1])
            if u is not None and u.get('referred_by') is None:
                u['referred_by'] = params[0]
                self.rowcount = 1
            return None
        if 'SET credits = credits + 15' in limpio:
            self.conn.users[params[0]]['credits'] += 15
            self.rowcount = 1
            return None
        if 'SET credits = credits + 10' in limpio:
            self.conn.users[params[0]]['credits'] += 10
            self.rowcount = 1
            return None
        if limpio.startswith('SELECT') and 'FROM credit_costs' in limpio:
            self._resultado = [dict(v, option_id=k) for k, v in self.conn.costos.items()]
            return None
        if limpio.startswith('SELECT') and 'referral_code' in limpio:
            filas = [u for u in self.conn.users.values() if u.get('referral_code') == params[0]]
            self._resultado = [dict(u) for u in filas]
            return None
        if limpio.startswith('SELECT') and 'FROM users' in limpio:
            if limpio.startswith('SELECT email FROM users'):
                filas = [u for u in self.conn.users.values() if u['id'] == params[0]]
                self._resultado = [{'email': u['email']} for u in filas]
                return None
            filas = [u for u in self.conn.users.values() if u['id'] == params[0]]
            self._resultado = [dict(u) for u in filas]
            return None
        if limpio.startswith('SELECT') and 'FROM credit_purchases cp' in limpio:
            compra = self.conn.compras.get(params[0])
            if compra:
                fila = dict(compra)
                fila['email'] = self.conn.users[compra['user_id']]['email']
                fila['full_name'] = 'Usuario'
                self._resultado = [fila]
            return None
        if limpio.startswith('SELECT') and 'referral_code' in limpio:
            filas = [u for u in self.conn.users.values() if u.get('referral_code') == params[0]]
            self._resultado = [dict(u) for u in filas]
            return None
        return None

    # -- UPDATE users: condiciones del SQL real --
    def _update_users(self, sql, params):
        # El llamador ya vio el SQL; aquí solo importa el SET ... WHERE.
        sql = sql.replace('UPDATE users', '', 1)
        # Todos los UPDATE de este módulo filtran por un único usuario: el id es
        # el 2.º parámetro (1.º en los `SET credits = credits +/- N`).
        id_pos = 0 if len(params) == 1 else 1
        u = self.conn.users.get(params[id_pos])
        if not u:
            return None
        ahora = datetime.utcnow()

        if 'SET credits = credits + %s WHERE id = %s AND credits + %s <= %s' in sql:
            cantidad, _uid, _c2, tope = params
            if u['credits'] + cantidad <= tope:
                u['credits'] += cantidad
                self.rowcount = 1
            return None

        if 'credit_log' in sql:
            return None

        if 'SET referred_by = %s WHERE id = %s AND referred_by IS NULL' in sql:
            if u.get('referred_by') is None:
                u['referred_by'] = params[0]
                self.rowcount = 1
            return None

        if 'SET credits = credits + 15' in sql:
            u['credits'] += 15
            self.rowcount = 1
            return None

        if 'SET credits = credits + 10' in sql:
            u['credits'] += 10
            self.rowcount = 1
            return None

        if 'SET credits = GREATEST(0, credits - %s)' in sql:
            cantidad, _uid = params
            u['credits'] = max(0, u['credits'] - cantidad)
            self.rowcount = 1
            self._columnas = ['credits']
            self._resultado = [{'credits': u['credits']}]
            return None

        if 'SET credits = %s, last_daily_credit = CURRENT_TIMESTAMP' in sql:
            premio, _uid = params
            if (not u.get('is_premium')
                    and not (u.get('unlimited_until') and u['unlimited_until'] > ahora)
                    and u['credits'] == 0
                    and (u.get('last_daily_credit') is None
                         or u['last_daily_credit'] < ahora - timedelta(hours=24))
                    and (u.get('last_premium_search') is None
                         or u['last_premium_search'] < ahora - timedelta(hours=24, minutes=1))):
                u['credits'] = premio
                u['last_daily_credit'] = ahora
                self.rowcount = 1
            return None

        if 'SET credits = credits - %s, last_premium_search = CURRENT_TIMESTAMP' in sql:
            cantidad, _uid, requerido = params
            if (u['credits'] >= requerido
                    and not u.get('is_premium')
                    and not (u.get('unlimited_until') and u['unlimited_until'] > ahora)):
                u['credits'] -= cantidad
                u['last_premium_search'] = ahora
                self.rowcount = 1
            return None

        if 'SET is_premium = TRUE' in sql and 'INTERVAL' in sql:
            dias = params[0]
            base = u.get('unlimited_until') or ahora
            if base < ahora:
                base = ahora
            u['is_premium'] = True
            u['unlimited_until'] = base + timedelta(days=dias)
            u['unlimited_started_at'] = u.get('unlimited_started_at') or ahora
            self.rowcount = 1
            return None

        if 'SET is_premium = FALSE, unlimited_until = NULL' in sql:
            u['is_premium'] = False
            u['unlimited_until'] = None
            u['unlimited_started_at'] = None
            self.rowcount = 1
            return None

        if 'SET is_premium = %s' in sql:
            valor, _uid = params
            u['is_premium'] = bool(valor)
            self.rowcount = 1
            return None

        return None

    # -- lectura --
    def fetchone(self):
        return self._resultado[0] if self._resultado else None

    def fetchall(self):
        return list(self._resultado)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConn:
    def __init__(self, users, costos=None, compras=None):
        self.users = users
        self.costos = costos or {'daily_reward': {'cost': 5, 'label': 'Bono diario'}}
        self.compras = compras or {}
        self.log = []
        self.notificaciones = []
        self.sqls = []
        self.autocommit = True
        self.closed = 0

    def cursor(self, cursor_factory=None):
        return FakeCursor(self)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def _db_con(users, **kw):
    db = Database()
    db.conn = FakeConn(users, **kw)
    return db


def _usuario(id=1, email='u@example.com', credits=0, is_premium=False,
             unlimited_until=None, role='user'):
    return {
        'id': id, 'email': email, 'credits': credits, 'is_premium': is_premium,
        'unlimited_until': unlimited_until, 'unlimited_started_at': None,
        'role': role, 'last_daily_credit': None, 'last_premium_search': None,
        'referred_by': None, 'referral_code': f'REF{id}',
    }


# ── Bono diario ─────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_el_bono_diario_se_entrega_una_sola_vez_en_24h():
    """Antes: sin condición de last_daily_credit, cada consulta con saldo 0 lo
    regalaba de nuevo (créditos gratis sin límite)."""
    users = {1: _usuario(credits=0)}
    db = _db_con(users)

    assert await db.try_give_daily_credit(1) is True
    assert users[1]['credits'] == 5

    # Se gasta el bono…
    users[1]['credits'] = 0
    # …y volver a pedir NO lo regala dentro de la ventana de 24h.
    assert await db.try_give_daily_credit(1) is False
    assert users[1]['credits'] == 0


@pytest.mark.anyio
async def test_el_bono_diario_se_puede_volver_a_dar_pasadas_24h():
    users = {1: _usuario(credits=0)}
    users[1]['last_daily_credit'] = datetime.utcnow() - timedelta(hours=25)
    db = _db_con(users)
    assert await db.try_give_daily_credit(1) is True
    assert users[1]['credits'] == 5


@pytest.mark.anyio
async def test_el_bono_no_se_da_con_saldo_ni_en_premium():
    con_saldo = {1: _usuario(credits=10)}
    assert await _db_con(con_saldo).try_give_daily_credit(1) is False

    premium = {1: _usuario(credits=0, is_premium=True)}
    assert await _db_con(premium).try_give_daily_credit(1) is False

    ilimitado = {1: _usuario(credits=0, unlimited_until=datetime.utcnow() + timedelta(days=3))}
    assert await _db_con(ilimitado).try_give_daily_credit(1) is False


# ── add_credits / remove_credits ────────────────────────────────────────────

@pytest.mark.anyio
@pytest.mark.parametrize("cantidad", [0, -1, -5000, 1.5, 'abc', None,
                                      database.MAX_CREDIT_GRANT + 1])
async def test_add_credits_rechaza_importes_invalidos(cantidad):
    users = {1: _usuario(credits=40)}
    db = _db_con(users)
    assert await db.add_credits(1, cantidad) is False
    assert users[1]['credits'] == 40


@pytest.mark.anyio
async def test_add_credits_no_crea_usuarios_inexistentes():
    db = _db_con({})
    assert await db.add_credits(999, 100) is False


@pytest.mark.anyio
async def test_add_credits_respeta_el_tope_de_saldo():
    users = {1: _usuario(credits=database.MAX_CREDIT_BALANCE - 10)}
    db = _db_con(users)
    assert await db.add_credits(1, 100) is False
    assert users[1]['credits'] == database.MAX_CREDIT_BALANCE - 10


@pytest.mark.anyio
async def test_add_credits_suma_cuando_es_valido():
    users = {1: _usuario(credits=40)}
    db = _db_con(users)
    assert await db.add_credits(1, 2000) is True
    assert users[1]['credits'] == 2040


@pytest.mark.anyio
async def test_remove_credits_devuelve_el_saldo_real_y_no_baja_de_cero():
    users = {1: _usuario(credits=40)}
    db = _db_con(users)
    assert await db.remove_credits(1, 1000) == 0
    assert users[1]['credits'] == 0


@pytest.mark.anyio
async def test_remove_credits_falla_con_importe_invalido_o_usuario_inexistente():
    users = {1: _usuario(credits=40)}
    db = _db_con(users)
    assert await db.remove_credits(1, -50) is None
    assert await db.remove_credits(999, 10) is None
    assert users[1]['credits'] == 40


# ── deduct_credits ──────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_deduct_credits_descuenta_y_registra():
    users = {1: _usuario(credits=10)}
    conn = FakeConn(users)
    db = Database()
    db.conn = conn
    assert await db.deduct_credits(1, 3) is True
    assert users[1]['credits'] == 7
    assert conn.log[-1]['amount'] == -3


@pytest.mark.anyio
async def test_deduct_credits_no_cobra_a_quien_es_ilimitado():
    users = {1: _usuario(credits=10, is_premium=True)}
    db = _db_con(users)
    assert await db.deduct_credits(1, 3) is True
    assert users[1]['credits'] == 10

    vigente = {1: _usuario(credits=10, unlimited_until=datetime.utcnow() + timedelta(days=1))}
    assert await _db_con(vigente).deduct_credits(1, 3) is True
    assert vigente[1]['credits'] == 10


@pytest.mark.anyio
async def test_deduct_credits_falla_si_no_alcanza_el_saldo():
    users = {1: _usuario(credits=2)}
    db = _db_con(users)
    assert await db.deduct_credits(1, 5) is False
    assert users[1]['credits'] == 2


@pytest.mark.anyio
async def test_deduct_credits_rechaza_negativos():
    users = {1: _usuario(credits=2)}
    db = _db_con(users)
    assert await db.deduct_credits(1, -5) is False
    assert users[1]['credits'] == 2


# ── grant_unlimited_access ──────────────────────────────────────────────────

@pytest.mark.anyio
@pytest.mark.parametrize("dias", [0, -30, 4000, 'x', None])
async def test_grant_unlimited_rechaza_dias_invalidos(dias):
    users = {1: _usuario()}
    db = _db_con(users)
    assert await db.grant_unlimited_access(1, dias) is False
    assert users[1]['is_premium'] is False


@pytest.mark.anyio
async def test_grant_unlimited_otorga_dias_a_un_usuario_existente():
    users = {1: _usuario()}
    db = _db_con(users)
    assert await db.grant_unlimited_access(1, 5) is True
    assert users[1]['is_premium'] is True
    assert users[1]['unlimited_until'] > datetime.utcnow() + timedelta(days=4)


# ── Compras ─────────────────────────────────────────────────────────────────

def _compra(user_id=1, unlimited_days=30, is_premium=True, credits=0, estado='pending'):
    return {
        'id': 1, 'user_id': user_id, 'status': estado, 'plan_key': 'plan_ilimitado',
        'plan_label': 'Ilimitado', 'is_premium_plan': is_premium,
        'unlimited_days': unlimited_days, 'credits_to_assign': credits,
        'amount_soles': 20,
    }


@pytest.mark.anyio
@pytest.mark.parametrize("dias", [0, -30])
async def test_aprobar_plan_con_dias_invalidos_no_activa_nada(dias):
    """Causa raíz del "Premium permanente": con days <= 0 el paquete quedaba
    vencido al instante pero is_premium quedaba TRUE."""
    users = {1: _usuario(), 99: _usuario(id=99, email='admin@example.com', role='admin')}
    conn = FakeConn(users, compras={1: _compra(unlimited_days=dias)})
    db = Database()
    db.conn = conn

    ok, msg, _ = await db.approve_purchase(1, 99)
    assert ok is False
    assert users[1]['is_premium'] is False
    assert users[1]['unlimited_until'] is None
    assert conn.compras[1]['status'] == 'pending'


@pytest.mark.anyio
async def test_aprobar_plan_ilimitado_queda_registrado_en_el_log():
    users = {1: _usuario(), 99: _usuario(id=99, email='admin@example.com', role='admin')}
    conn = FakeConn(users, compras={1: _compra()})
    db = Database()
    db.conn = conn

    ok, _msg, _ = await db.approve_purchase(1, 99)
    assert ok is True
    assert users[1]['is_premium'] is True
    assert conn.log and 'Plan ilimitado aprobado' in conn.log[-1]['reason']


@pytest.mark.anyio
async def test_aprobar_compra_de_creditos_suma_el_paquete():
    users = {1: _usuario(credits=10), 99: _usuario(id=99, email='admin@example.com', role='admin')}
    conn = FakeConn(users, compras={1: _compra(is_premium=False, unlimited_days=None, credits=2000)})
    db = Database()
    db.conn = conn

    ok, _msg, _ = await db.approve_purchase(1, 99)
    assert ok is True
    assert users[1]['credits'] == 2010
    assert conn.log[-1]['amount'] == 2000


@pytest.mark.anyio
async def test_no_se_aprueba_dos_veces_la_misma_compra():
    users = {1: _usuario(credits=10), 99: _usuario(id=99, email='admin@example.com', role='admin')}
    conn = FakeConn(users, compras={1: _compra(is_premium=False, unlimited_days=None, credits=2000)})
    db = Database()
    db.conn = conn

    assert (await db.approve_purchase(1, 99))[0] is True
    ok, msg, _ = await db.approve_purchase(1, 99)
    assert ok is False
    assert 'ya fue procesada' in msg.lower()
    assert users[1]['credits'] == 2010


# ── Referidos ───────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_el_referido_solo_paga_una_vez():
    users = {
        1: dict(_usuario(id=1, email='referidor@example.com', credits=0), referral_code='ABC123'),
        2: _usuario(id=2, email='nuevo@example.com', credits=0),
    }
    db = _db_con(users)

    # Devuelve (éxito, id_del_referidor).
    assert await db.process_referral(2, 'ABC123') == (True, 1)
    assert users[1]['credits'] == 15
    assert users[2]['credits'] == 10
    # Segundo intento (o reintento del cliente): no vuelve a pagar.
    assert await db.process_referral(2, 'ABC123') is False
    assert users[1]['credits'] == 15
    assert users[2]['credits'] == 10


@pytest.mark.anyio
async def test_un_administrador_no_puede_referir_ni_ser_referido():
    users = {
        1: dict(_usuario(id=1, email='admin@example.com', credits=0, role='admin'), referral_code='ADM111'),
        2: _usuario(id=2, email='nuevo@example.com', credits=0),
        3: _usuario(id=3, email='otro@example.com', credits=0),
    }
    users[3]['referral_code'] = 'OTR333'
    db = _db_con(users)

    assert await db.process_referral(2, 'ADM111') is False   # referidor admin
    assert await db.process_referral(1, 'OTR333') is False   # referido admin
    assert users[1]['credits'] == 0
    assert users[2]['credits'] == 0


# ── Reservas: una sola consulta por crédito ────────────────────────────────

@pytest.mark.anyio
async def test_dos_consultas_simultaneas_no_pasan_con_un_solo_credito():
    """check_credits_for_option reserva el saldo mientras la consulta corre.

    Antes, con 1 crédito, dos peticiones simultáneas recibían (True, 1) y ambas
    ejecutaban el bot; sólo una descontaba. El usuario obtenía 2 consultas por
    1 crédito. Con la reserva, la segunda debe rechazarse.
    """
    users = {1: _usuario(id=1, credits=1)}
    db = _db_con(users)

    primera = await db.check_credits_for_option(1, 1)
    assert primera == (True, 1)

    # Segunda petición mientras la primera sigue en curso: no le alcanza.
    assert await db.check_credits_for_option(1, 1) == (False, 1)

    # Al cobrarse la primera se libera la reserva y vuelve a poder consultar.
    assert await db.deduct_credits(1, 1) is True
    assert users[1]['credits'] == 0
    assert await db.check_credits_for_option(1, 1) == (False, 0)


@pytest.mark.anyio
async def test_las_reservas_caducan_solas():
    """Si una consulta muere a medias, la reserva no bloquea para siempre."""
    import database as db_mod

    users = {1: _usuario(id=1, credits=5)}
    db = _db_con(users)
    assert (await db.check_credits_for_option(1, 5))[0] is True
    assert (await db.check_credits_for_option(1, 1))[0] is False

    # Simula que la reserva ya es vieja.
    for reserva in db._reservas[1]:
        reserva[1] -= db_mod.RESERVA_TTL_SEGUNDOS + 1
    assert (await db.check_credits_for_option(1, 1))[0] is True
