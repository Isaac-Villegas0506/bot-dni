"""
tests/unit/test_email_outbox.py
--------------------------------
Pruebas del worker de correos: envío, reintento y tipos desconocidos.
No toca base de datos, red ni proveedores reales.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

import email_outbox
from email_utils import build_purchase_admin_email


class FakeDB:
    def __init__(self, filas):
        self.filas = filas
        self.sent = []
        self.failed = []

    async def claim_pending_emails(self, limit=10):
        return self.filas[:limit]

    async def mark_email_sent(self, email_id):
        self.sent.append(email_id)
        return True

    async def mark_email_failed(self, email_id, error, attempts, max_attempts=5):
        self.failed.append((email_id, error, attempts))
        return True


def test_admin_email_se_envia_y_marca_sent(monkeypatch):
    db = FakeDB([{
        "id": 7, "event_type": "purchase_admin", "recipient": "admin@example.com",
        "attempts": 1, "payload": {"plan_label": "Starter", "amount_soles": "2.00"},
    }])
    llamado = {}

    async def fake_send(recipient, payload):
        llamado["recipient"] = recipient
        llamado["payload"] = payload
        return True, "ok"

    monkeypatch.setattr(email_outbox, "send_purchase_admin_notification", fake_send)
    enviados = __import__("asyncio").run(email_outbox.process_email_outbox(db))

    assert enviados == 1
    assert db.sent == [7]
    assert db.failed == []
    assert llamado["recipient"] == "admin@example.com"
    assert llamado["payload"]["plan_label"] == "Starter"


def test_fallo_de_brevo_registra_reintento(monkeypatch):
    db = FakeDB([{
        "id": 8, "event_type": "purchase_admin", "recipient": "admin@example.com",
        "attempts": 2, "payload": {},
    }])

    async def fake_send(recipient, payload):
        return False, "Brevo: 403 SMTP no activado"

    monkeypatch.setattr(email_outbox, "send_purchase_admin_notification", fake_send)
    enviados = __import__("asyncio").run(email_outbox.process_email_outbox(db))

    assert enviados == 0
    assert db.sent == []
    assert db.failed[0][0] == 8
    assert db.failed[0][2] == 2
    assert "403" in db.failed[0][1]


def test_rechazo_envia_correo_al_usuario(monkeypatch):
    db = FakeDB([{
        "id": 9, "event_type": "purchase_rejected", "recipient": "user@example.com",
        "attempts": 1, "payload": {
            "to_email": "user@example.com", "plan_label": "Starter",
            "amount_soles": "2.00", "reason": "Comprobante ilegible",
        },
    }])
    capturado = {}

    async def fake_reject(to_email, plan_name, amount_soles, reason):
        capturado.update(locals())
        return True

    monkeypatch.setattr(email_outbox, "send_purchase_rejected_email", fake_reject)
    enviados = __import__("asyncio").run(email_outbox.process_email_outbox(db))

    assert enviados == 1
    assert db.sent == [9]
    assert capturado["to_email"] == "user@example.com"
    assert capturado["reason"] == "Comprobante ilegible"


def test_tipo_desconocido_se_marca_fallido_sin_enviar():
    db = FakeDB([{"id": 10, "event_type": "otro", "recipient": "x@example.com", "attempts": 1, "payload": {}}])
    enviados = __import__("asyncio").run(email_outbox.process_email_outbox(db))

    assert enviados == 0
    assert db.sent == []
    assert db.failed[0][0] == 10
    assert "no reconocido" in db.failed[0][1]


def test_payload_json_invalido_no_rompe_el_worker(monkeypatch):
    db = FakeDB([{
        "id": 11, "event_type": "purchase_admin", "recipient": "admin@example.com",
        "attempts": 1, "payload": "{no json",
    }])
    recibido = {}

    async def fake_send(recipient, payload):
        recibido["payload"] = payload
        return True, "ok"

    monkeypatch.setattr(email_outbox, "send_purchase_admin_notification", fake_send)
    assert __import__("asyncio").run(email_outbox.process_email_outbox(db)) == 1
    assert recibido["payload"] == {}


def test_asunto_y_campos_del_aviso_de_compra():
    subject, body = build_purchase_admin_email({
        "user_id": 77, "user_name": "Usuario Prueba",
        "user_email": "usuario@example.com", "plan_label": "Starter",
        "credits": 5, "amount_soles": "2.00", "payment_method": "yape",
        "created_at": "2026-12-02T18:31:00+00:00",
        "status_label": "Pendiente de verificación",
        "transaction_id": "compra-77", "purchase_id": 77,
    })
    assert subject == "Nueva solicitud de pago pendiente de verificación"
    for dato in ("Usuario Prueba", "usuario@example.com", "Starter", "5",
                 "2.00", "YAPE", "Pendiente de verificación",
                 "compra-77", "77"):
        assert dato in body
