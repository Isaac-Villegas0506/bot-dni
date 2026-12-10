"""
tests/unit/test_credit_authorization.py
───────────────────────────────────────
Regresión de seguridad para créditos, planes y permisos de administración.

Cubre los defectos encontrados en la auditoría:

1. Autorización: ningún endpoint que toque créditos, Premium, roles o paquetes
   puede ser usado por una cuenta normal (antes dependía sólo del panel web).
2. Validación de importes: no se aceptan créditos negativos ni fuera de rango,
   ni días ilimitados no positivos.
3. Idempotencia: aprobar dos veces una promo no regala el bono dos veces.
4. Auditoría: el `credit_log` registra el cambio EFECTIVO, no el solicitado.
5. IP del cliente: `X-Forwarded-For` no se puede falsificar desde Internet.

No requiere base de datos, Telegram ni red: se sustituye `main.db` por un
registro en memoria y se usan `dependency_overrides` para los permisos.

Ejecutar desde backend/:
    python -m pytest tests/unit/test_credit_authorization.py -v
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest
from fastapi.testclient import TestClient

import main

USUARIO_NORMAL = {'id': 7, 'email': 'usuario@example.com', 'role': 'user', 'status': 'active'}
ADMIN = {'id': 1, 'email': 'admin@example.com', 'role': 'admin', 'status': 'active'}


# ── Base de datos en memoria ────────────────────────────────────────────────

class FakeDB:
    def __init__(self):
        self.usuarios = {
            1: {'id': 1, 'email': 'admin@example.com', 'role': 'admin', 'credits': 0,
                'is_premium': False, 'unlimited_until': None, 'status': 'active'},
            7: {'id': 7, 'email': 'usuario@example.com', 'role': 'user', 'credits': 40,
                'is_premium': False, 'unlimited_until': None, 'status': 'active'},
        }
        self.log = []
        self.regalos_ilimitados = []
        self.paquetes = {}
        self.compras = {}
        self.promo_estado = {}

    # — usuarios —
    async def get_user_by_id(self, user_id):
        u = self.usuarios.get(int(user_id))
        return dict(u) if u else None

    async def update_user_status(self, user_id, status):
        u = self.usuarios.get(int(user_id))
        if not u:
            return False
        u['status'] = status
        return True

    async def add_credits(self, user_id, amount):
        u = self.usuarios.get(int(user_id))
        if not u or not isinstance(amount, int) or amount <= 0:
            return False
        if u['credits'] + amount > main.MAX_CREDIT_GRANT * 10:
            return False
        u['credits'] += amount
        return True

    async def remove_credits(self, user_id, amount):
        u = self.usuarios.get(int(user_id))
        if not u or not isinstance(amount, int) or amount <= 0:
            return None
        u['credits'] = max(0, u['credits'] - amount)
        return u['credits']

    async def toggle_premium(self, user_id, valor):
        u = self.usuarios.get(int(user_id))
        if not u:
            return False
        u['is_premium'] = bool(valor)
        return True

    async def log_credit_change(self, user_id, amount, reason='', admin_email=''):
        self.log.append({'user_id': user_id, 'amount': amount,
                         'reason': reason, 'admin_email': admin_email})
        return True

    # — planes ilimitados —
    async def grant_unlimited_access(self, user_id, days):
        self.regalos_ilimitados.append((int(user_id), days))
        u = self.usuarios.get(int(user_id))
        if u:
            u['is_premium'] = True
        return True

    async def revoke_unlimited_access(self, user_id):
        return True

    # — promos —
    async def update_promo_request_status(self, req_id, status, admin_id):
        if self.promo_estado.get(req_id) is not None:
            return None  # ya revisada: el UPDATE ... WHERE status='pending' no toca filas
        self.promo_estado[req_id] = status
        return 7

    # — ajustes del sistema —
    async def get_all_settings(self):
        return {}

    # — paquetes y compras —
    async def get_credit_package_by_key(self, key):
        return self.paquetes.get(key)

    async def create_credit_purchase(self, **kw):
        self.compras[len(self.compras) + 1] = dict(kw, id=len(self.compras) + 1)
        return len(self.compras)

    async def update_credit_package(self, *a, **kw):
        return True

    async def enqueue_email(self, **kw):
        return True


@pytest.fixture()
def fake_db(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(main, 'db', db)
    return db


@pytest.fixture()
def cliente():
    """Sin `with`: no ejecutamos startup/shutdown (tocan BD y bots reales)."""
    return TestClient(main.app)


@pytest.fixture()
def como_usuario():
    main.app.dependency_overrides[main.get_current_user] = lambda: dict(USUARIO_NORMAL)
    yield
    main.app.dependency_overrides.clear()


@pytest.fixture()
def como_admin():
    main.app.dependency_overrides[main.get_current_user] = lambda: dict(ADMIN)
    yield
    main.app.dependency_overrides.clear()


# ── 1. Autorización ─────────────────────────────────────────────────────────
# Antes: estas rutas sólo se protegían en el panel React (RequireAdmin), así
# que con cualquier JWT de usuario normal se podía escribir en ellas.

RUTAS_DE_DINERO = [
    ('post', '/api/admin/users/7/credits', {'amount': 2000}),
    ('delete', '/api/admin/users/7/credits', {'amount': 10}),
    ('put', '/api/admin/users/7/premium', {'is_premium': True}),
    ('put', '/api/admin/users/7/status', {'status': 'active'}),
    ('post', '/api/admin/users/7/unlimited', {'days': 3650}),
    ('post', '/api/admin/users/7/unlimited/revoke', None),
    ('put', '/api/admin/credits/costs/dni', {'cost': 0}),
    ('post', '/api/admin/promos/1/status', {'status': 'approved'}),
    ('put', '/api/admin/credit-packages/1', {
        'name': 'x', 'price_soles': 1, 'credits': 100, 'is_premium': False,
        'is_active': True, 'unlimited_days': None,
    }),
    ('put', '/api/admin/purchases/1/approve', None),
    ('put', '/api/admin/purchases/1/reject', {'reason': 'no vale'}),
    ('put', '/api/admin/settings/clave', {'value': 'x'}),
    ('post', '/api/admin/ban_ip', {'ip': '8.8.8.8'}),
    # Rutas que antes validaban el rol a mano con el header Authorization.
    ('get', '/api/admin/banners', None),
    ('delete', '/api/admin/banners/1', None),
    ('get', '/api/admin/email/campaign/status', None),
    ('post', '/api/admin/email/campaign/stop', None),
    ('post', '/api/admin/email/campaign/start', {'plantilla': 'visual'}),
    ('post', '/api/admin/email/campaign/test', {'email': 'x@y.com'}),
]


def _llamar(cliente, metodo, ruta, cuerpo):
    if cuerpo is None:
        return getattr(cliente, metodo)(ruta)
    return cliente.request(metodo.upper(), ruta, json=cuerpo)


@pytest.mark.parametrize("metodo,ruta,cuerpo", RUTAS_DE_DINERO)
def test_usuario_normal_no_puede_tocar_dinero_ni_permisos(metodo, ruta, cuerpo, como_usuario, cliente):
    r = _llamar(cliente, metodo, ruta, cuerpo)
    assert r.status_code == 403, f"{metodo.upper()} {ruta} respondió {r.status_code}: {r.text}"
    assert "administrador" in r.text.lower()


@pytest.mark.parametrize("metodo,ruta,cuerpo", RUTAS_DE_DINERO[:6])
def test_sin_token_tampoco_se_puede(metodo, ruta, cuerpo, cliente):
    r = _llamar(cliente, metodo, ruta, cuerpo)
    assert r.status_code == 401, f"{metodo.upper()} {ruta} respondió {r.status_code}: {r.text}"


def test_no_existe_endpoint_para_cambiar_de_rol(como_usuario, cliente):
    """El rol sólo se cambia a mano en la base de datos: no hay ruta HTTP."""
    rutas = {getattr(r, 'path', '') for r in main.app.routes}
    assert not any(p.endswith('/role') for p in rutas), sorted(p for p in rutas if 'admin' in p)


# ── 2. Validación de importes ───────────────────────────────────────────────

def test_no_se_pueden_regalar_creditos_negativos(como_admin, fake_db, cliente):
    r = cliente.post('/api/admin/users/7/credits', json={'amount': -5000})
    assert r.status_code == 400, r.text
    assert fake_db.usuarios[7]['credits'] == 40, "el saldo no debe cambiar"


def test_no_se_pueden_regalar_creditos_por_encima_del_tope(como_admin, fake_db, cliente):
    r = cliente.post('/api/admin/users/7/credits', json={'amount': main.MAX_CREDIT_GRANT + 1})
    assert r.status_code == 400, r.text
    assert fake_db.log == []


def test_no_se_puede_descontar_un_importe_negativo(como_admin, fake_db, cliente):
    r = cliente.request('DELETE', '/api/admin/users/7/credits', json={'amount': -100})
    assert r.status_code == 400, r.text
    assert fake_db.usuarios[7]['credits'] == 40


def test_el_log_registra_el_descuento_efectivo_no_el_pedido(como_admin, fake_db, cliente):
    """Antes: descontar 1000 con saldo 40 anotaba -1000 en credit_log."""
    r = cliente.request('DELETE', '/api/admin/users/7/credits', json={'amount': 1000})
    assert r.status_code == 200, r.text
    assert fake_db.usuarios[7]['credits'] == 0
    assert fake_db.log[-1]['amount'] == -40


@pytest.mark.parametrize("dias", [0, -30, 99999])
def test_dias_ilimitados_fuera_de_rango_se_rechazan(dias, como_admin, fake_db, cliente):
    r = cliente.post('/api/admin/users/7/unlimited', json={'days': dias})
    assert r.status_code == 400, r.text
    assert fake_db.regalos_ilimitados == []


def test_el_premium_otorgado_queda_auditado(como_admin, fake_db, cliente):
    r = cliente.put('/api/admin/users/7/premium', json={'is_premium': True})
    assert r.status_code == 200, r.text
    assert fake_db.usuarios[7]['is_premium'] is True
    assert any('Premium otorgado' in e['reason'] for e in fake_db.log)


# ── 3. Idempotencia de promociones ──────────────────────────────────────────

def test_aprobar_dos_veces_una_promo_no_regala_el_bono_dos_veces(como_admin, fake_db, cliente):
    r1 = cliente.post('/api/admin/promos/1/status', json={'status': 'approved'})
    r2 = cliente.post('/api/admin/promos/1/status', json={'status': 'approved'})
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 409, r2.text
    assert fake_db.regalos_ilimitados == [(7, 5)], fake_db.regalos_ilimitados


def test_estado_de_promo_invalido_se_rechaza(como_admin, fake_db, cliente):
    r = cliente.post('/api/admin/promos/1/status', json={'status': 'approved_and_paid'})
    assert r.status_code == 400, r.text


# ── 4. Paquetes coherentes (origen de los planes "permanentes") ─────────────

def test_un_paquete_ilimitado_sin_dias_no_se_puede_comprar(fake_db, cliente, como_usuario):
    fake_db.paquetes['malo'] = {
        'name': 'Ilimitado', 'price_soles': 1.0, 'credits': 0,
        'is_premium': True, 'is_active': True, 'unlimited_days': 0,
    }
    r = cliente.post(
        '/api/purchases/',
        data={'plan_key': 'malo', 'payment_method': 'yape'},
        files={'receipt': ('c.png', b'\x89PNG\r\n\x1a\n', 'image/png')},
    )
    assert r.status_code == 400, r.text
    assert fake_db.compras == {}, "no debe quedar una compra pendiente aprobable"


def test_no_se_puede_desactivar_la_duracion_de_un_paquete_ilimitado(como_admin, cliente):
    r = cliente.put('/api/admin/credit-packages/1', json={
        'name': 'Premium', 'price_soles': 20, 'credits': 0,
        'is_premium': True, 'is_active': True, 'unlimited_days': 0,
    })
    assert r.status_code == 400, r.text


def test_no_se_pueden_poner_creditos_negativos_en_un_paquete(como_admin, cliente):
    r = cliente.put('/api/admin/credit-packages/1', json={
        'name': 'Pack', 'price_soles': 5, 'credits': -100,
        'is_premium': False, 'is_active': True, 'unlimited_days': None,
    })
    assert r.status_code == 400, r.text


# ── 5. Búsqueda por nombre: no se puede inyectar en el comando del bot ─────

@pytest.mark.parametrize("nombre", [
    "JUAN|PEREZ|GARCIA",       # separador de campos del comando /nmdb
    "../../etc/passwd",        # traversal en el nombre del archivo descargado
    "JUAN;rm -rf /",
    "JUAN\x00PEREZ",
    "J" * 200,
])
def test_la_busqueda_por_nombre_rechaza_caracteres_peligrosos(nombre, fake_db, cliente):
    r = cliente.get('/api/search/name', params={'nombres': nombre})
    assert r.status_code == 400, r.text
    assert fake_db.compras == {}


def test_la_busqueda_por_nombre_acepta_un_nombre_normal(como_usuario, cliente, monkeypatch):
    llamado = {}

    async def falso(nombres, paterno, materno):
        llamado.update(nombres=nombres)
        return {'resultados': [{'documento': '12345678'}], 'archivo_url': None}

    import bot_client
    monkeypatch.setattr(main.bot_client, 'search_with_sirius', falso)
    r = cliente.get('/api/search/name', params={'nombres': 'Juan', 'ap_paterno': 'Pérez'})
    assert r.status_code == 200, r.text
    assert llamado['nombres'] == 'Juan'


# ── 6. Superficie expuesta ─────────────────────────────────────────────────

def test_el_esquema_openapi_no_se_publica_en_produccion():
    """En producción /docs y /openapi.json enumeran toda la API sin auth."""
    import importlib
    import os
    previos = {k: os.environ.get(k) for k in ('ENVIRONMENT', 'ALLOWED_ORIGINS')}
    try:
        os.environ['ENVIRONMENT'] = 'production'
        os.environ.setdefault('ALLOWED_ORIGINS', 'https://app.example.com')
        main2 = importlib.reload(main)
        assert main2.app.openapi_url is None
        assert main2.app.docs_url is None
    finally:
        for clave, valor in previos.items():
            if valor is None:
                os.environ.pop(clave, None)
            else:
                os.environ[clave] = valor
        importlib.reload(main)


# ── 7. IP del cliente detrás de proxy ───────────────────────────────────────

def _peticion(ip_cliente, xff=None):
    from starlette.requests import Request
    cabeceras = []
    if xff:
        cabeceras.append((b'x-forwarded-for', xff.encode()))
    alcance = {
        'type': 'http', 'method': 'GET', 'path': '/', 'headers': cabeceras,
        'client': (ip_cliente, 12345), 'server': ('testserver', 80),
        'scheme': 'http', 'query_string': b'', 'http_version': '1.1',
    }
    return Request(alcance)


def test_xff_se_ignora_si_la_conexion_no_viene_de_un_proxy_de_confianza():
    """Antes: `X-Forwarded-For: 1.2.3.4` bastaba para saltarse el rate limit y
    para envenenar `last_ip` / `banned_ips` (banear la IP de cualquiera)."""
    from middleware.rate_limit import ip_del_cliente
    assert ip_del_cliente(_peticion('203.0.113.9', '1.2.3.4')) == '203.0.113.9'


def test_xff_se_usa_cuando_la_conexion_viene_del_proxy_de_confianza():
    from middleware.rate_limit import ip_del_cliente
    assert ip_del_cliente(_peticion('127.0.0.1', '198.51.100.7')) == '198.51.100.7'


def test_se_toma_el_ultimo_salto_no_confiable_de_la_cadena():
    """Un cliente puede inventar saltos a la izquierda, pero no a la derecha."""
    from middleware.rate_limit import ip_del_cliente
    assert ip_del_cliente(_peticion('127.0.0.1', '6.6.6.6, 198.51.100.7')) == '198.51.100.7'


def test_xff_con_basura_no_rompe_la_resolucion():
    from middleware.rate_limit import ip_del_cliente
    assert ip_del_cliente(_peticion('127.0.0.1', 'no-es-una-ip')) == '127.0.0.1'


# ── 8. Segregación de funciones: el admin no se autoasigna nada ────────────

def test_un_admin_no_puede_anadirse_creditos_a_si_mismo(como_admin, cliente, fake_db):
    r = cliente.post('/api/admin/users/1/credits', json={'amount': 2000, 'reason': 'ajuste'})
    assert r.status_code == 403, r.text
    assert fake_db.usuarios[1]['credits'] == 0
    assert fake_db.log == []


def test_un_admin_no_puede_activarse_premium_a_si_mismo(como_admin, cliente, fake_db):
    r = cliente.put('/api/admin/users/1/premium', json={'is_premium': True})
    assert r.status_code == 403, r.text
    assert fake_db.usuarios[1]['is_premium'] is False


def test_un_admin_no_puede_activarse_ilimitado_a_si_mismo(como_admin, cliente, fake_db):
    r = cliente.post('/api/admin/users/1/unlimited', json={'days': 365})
    assert r.status_code == 403, r.text
    assert fake_db.regalos_ilimitados == []


def test_un_admin_no_puede_cambiar_su_propio_estado(como_admin, cliente, fake_db):
    r = cliente.put('/api/admin/users/1/status', json={'status': 'banned'})
    assert r.status_code == 403, r.text


@pytest.mark.parametrize('estado', ['admin', 'vip', '', 'ACTIVO', 'active; DROP TABLE users'])
def test_estado_de_usuario_invalido_se_rechaza(estado, como_admin, cliente, fake_db):
    r = cliente.put('/api/admin/users/7/status', json={'status': estado})
    assert r.status_code == 400, r.text
    assert fake_db.usuarios[7]['status'] == 'active'


def test_estado_valido_se_aplica_y_queda_registrado(como_admin, cliente, fake_db):
    r = cliente.put('/api/admin/users/7/status', json={'status': 'suspended'})
    assert r.status_code == 200, r.text
    assert fake_db.usuarios[7]['status'] == 'suspended'
    assert any('suspend' in e['reason'].lower() for e in fake_db.log)
