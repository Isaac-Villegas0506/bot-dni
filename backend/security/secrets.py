"""
security/secrets.py
───────────────────
Cifrado de secretos que se guardan en PostgreSQL (sobre todo credenciales de
Telegram: `api_hash` y `session_string`).

PROBLEMA QUE RESUELVE
─────────────────────
La tabla `telegram_accounts` guardaba `api_hash` y `session_string` en texto
plano. Un `session_string` de Telethon es una sesión iniciada: quien lo tenga
puede leer y enviar mensajes como esa cuenta, sin contraseña ni 2FA. Un volcado
de la base (el que ya ocurrió una vez) entregaba las dos cuentas del bot.

DISEÑO
──────
* Clave independiente en `TELEGRAM_ENCRYPTION_KEY` (nunca `SECRET_KEY`).
* AES-256-GCM: cifra y autentica en una sola pasada, nonce aleatorio por
  valor. Disponible vía `cryptography`, que ya era dependencia de
  `python-jose[cryptography]`, así que no se instala nada nuevo.
* Formato versionado `v1:<base64(nonce||cifrado||tag)>` para poder cambiar de
  algoritmo en el futuro sin ambigüedad.
* **Compatibilidad hacia atrás**: `descifrar()` devuelve el valor tal cual si
  no empieza por `v1:`. Así la migración puede hacerse en cualquier momento
  (los registros antiguos siguen funcionando en claro y se recifran poco a
  poco), y las sesiones de Telegram actuales NO se pierden. La escritura
  SIEMPRE cifra.
"""

from __future__ import annotations

import base64
import os

_PREFIJO = "v1:"
_LONGITUD_MINIMA_CLAVE = 32


class ErrorCifrado(RuntimeError):
    """Clave de cifrado ausente, inválida, o dato corrupto."""


def configurado() -> bool:
    """True si hay una `TELEGRAM_ENCRYPTION_KEY` utilizable."""
    return len((os.getenv("TELEGRAM_ENCRYPTION_KEY") or "").strip()) >= _LONGITUD_MINIMA_CLAVE


def _clave() -> bytes:
    cruda = (os.getenv("TELEGRAM_ENCRYPTION_KEY") or "").strip()
    if not cruda:
        raise ErrorCifrado("TELEGRAM_ENCRYPTION_KEY no configurada.")
    if len(cruda) < _LONGITUD_MINIMA_CLAVE:
        raise ErrorCifrado(
            f"TELEGRAM_ENCRYPTION_KEY demasiado corta (mínimo {_LONGITUD_MINIMA_CLAVE})."
        )
    # 32 bytes exactos para AES-256 a partir de una clave de longitud arbitraria.
    import hashlib

    return hashlib.sha256(b"infodni-telegram-v1" + cruda.encode("utf-8")).digest()


def _aes():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except Exception as exc:  # noqa: BLE001
        raise ErrorCifrado("`cryptography` no está disponible en el servidor.") from exc
    return AESGCM(_clave())


def cifrar(claro: str | None) -> str | None:
    """
    Cifra un secreto. Devuelve el valor original si ya estaba cifrado.

    Los `None` y las cadenas vacías se respetan tal cual: representan
    "sin valor" y no hay nada que proteger.
    """
    if not claro:
        return claro
    if claro.startswith(_PREFIJO):
        return claro  # ya cifrado: no se recifra
    nonce = os.urandom(12)
    paquete = _aes().encrypt(nonce, claro.encode("utf-8"), None)
    return _PREFIJO + base64.b64encode(nonce + paquete).decode("ascii")


def descifrar(guardado: str | None) -> str | None:
    """
    Descifra un secreto; si no estaba cifrado, lo devuelve tal cual.

    El modo permisivo es deliberado: es lo que permite migrar sin cortar el
    servicio. Un valor con prefijo `v1:` que no descifra SÍ es un error: o se
    rotó `TELEGRAM_ENCRYPTION_KEY` sin recifrar, o alguien manipuló la fila.
    """
    if not guardado:
        return guardado
    if not guardado.startswith(_PREFIJO):
        return guardado  # formato antiguo en claro (pendiente de migrar)
    try:
        bruto = base64.b64decode(guardado[len(_PREFIJO):], validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ErrorCifrado("Secreto cifrado corrupto (base64).") from exc
    if len(bruto) < 13:
        raise ErrorCifrado("Secreto cifrado corrupto (longitud).")
    nonce, paquete = bruto[:12], bruto[12:]
    try:
        return _aes().decrypt(nonce, paquete, None).decode("utf-8")
    except Exception as exc:  # noqa: BLE001
        raise ErrorCifrado(
            "No se pudo descifrar el secreto: ¿se rotó TELEGRAM_ENCRYPTION_KEY "
            "sin volver a cifrar los registros?"
        ) from exc


def esta_cifrado(valor: str | None) -> bool:
    """True si el valor ya está en el formato cifrado actual."""
    return bool(valor) and valor.startswith(_PREFIJO)


def enmascarar(valor: str | None, visibles: int = 4) -> str:
    """
    Representación segura de un secreto para respuestas de API y logs.

    Nunca devuelve el valor completo: sólo longitud y, si procede, el prefijo
    (suficiente para que el propietario reconozca de qué cuenta se trata sin
    exponer la credencial).
    """
    if not valor:
        return ""
    if len(valor) <= visibles:
        return "*" * len(valor)
    return valor[:visibles] + "*" * min(len(valor) - visibles, 8)
