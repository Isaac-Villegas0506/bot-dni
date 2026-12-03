"""Pruebas del selector Gmail/Brevo sin tocar red ni credenciales reales."""

import os
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

import email_utils


class FakeSMTP:
    def __init__(self, host, port, timeout=30):
        self.host = host
        self.port = port
        self.llamadas = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def ehlo(self):
        self.llamadas.append("ehlo")

    def starttls(self):
        self.llamadas.append("starttls")

    def login(self, usuario, clave):
        self.llamadas.append(("login", usuario, bool(clave)))

    def send_message(self, msg):
        self.llamadas.append(("send", msg["To"]))


def _mensaje():
    msg = MIMEMultipart()
    msg["From"] = "Bot DNI <bot@example.com>"
    msg["To"] = "admin@example.com"
    msg["Subject"] = "Prueba"
    msg.attach(MIMEText("<p>Hola</p>", "html"))
    return msg


def test_gmail_es_el_proveedor_por_defecto(monkeypatch):
    monkeypatch.delenv("EMAIL_PROVIDER", raising=False)
    monkeypatch.setattr(email_utils, "SMTP_USER", "bot@example.com")
    monkeypatch.setattr(email_utils, "SMTP_PASS", "clave-de-aplicacion")
    creados = []

    def fake_smtp(host, port, timeout=30):
        servidor = FakeSMTP(host, port, timeout)
        creados.append(servidor)
        return servidor

    monkeypatch.setattr(email_utils.smtplib, "SMTP", fake_smtp)
    email_utils._send_email_sync(_mensaje())

    assert email_utils._proveedor_correo() == "gmail"
    assert creados[0].host == email_utils.SMTP_SERVER
    assert ("login", "bot@example.com", True) in creados[0].llamadas
    assert ("send", "admin@example.com") in creados[0].llamadas
    assert "starttls" in creados[0].llamadas


def test_brevo_solo_si_se_selecciona(monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "brevo")
    monkeypatch.setattr(email_utils.brevo_client, "brevo_configurado", lambda: True)
    enviado = {}

    def fake_brevo(**kwargs):
        enviado.update(kwargs)
        return True, "message-id"

    monkeypatch.setattr(email_utils.brevo_client, "enviar", fake_brevo)
    monkeypatch.setattr(
        email_utils.smtplib,
        "SMTP",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no debe usar SMTP")),
    )
    email_utils._send_email_sync(_mensaje())

    assert enviado["destinatario"] == "admin@example.com"
    assert enviado["asunto"] == "Prueba"
    assert "<p>Hola</p>" in enviado["html"]


def test_proveedor_invalido_falla_sin_enviar(monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "otro")
    try:
        email_utils._send_email_sync(_mensaje())
    except RuntimeError as exc:
        assert "EMAIL_PROVIDER inválido" in str(exc)
    else:
        raise AssertionError("debió fallar")
