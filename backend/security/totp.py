"""
security/totp.py
────────────────
Segundo factor TOTP (RFC 6238) para operaciones administrativas que mueven
créditos, más utilidades de cifrado para el secreto.

DECISIONES DE DISEÑO
─────────────────────
* **Sin dependencias nuevas**: HMAC-SHA1 + Base32 de la stdlib. Compatible con
  Google Authenticator, Microsoft Authenticator, Aegis, 1Password, etc.
  (6 dígitos, 30 s, algoritmo SHA1, que es lo que esperan todos por defecto).
* **El secreto nunca se guarda en claro en la BD**: se cifra con
  `OTP_ENCRYPTION_KEY`, una clave INDEPENDIENTE de `SECRET_KEY`. Rotar la
  clave de los JWT no invalida los códigos de recuperación, y filtrar la
  clave de los JWT no permite descifrar los secretos TOTP.
* **El QR sólo se enseña durante la configuración autenticada**: aquí se
  generan los datos (`otpauth://`), el endpoint decide cuándo mostrarlos.
* **Anti-reutilización**: se recuerda el último paso de tiempo aceptado por
  administrador. Un código no se puede reutilizar dos veces.
* **Anti-fuerza bruta**: ventana deslizante de intentos fallidos en memoria.
  El bloqueo se expresa en segundos y se consulta SIEMPRE antes de verificar.

Nada de esto autoriza por sí solo: la autorización vive en el endpoint, que
debe llamar a `verificar_codigo` y sólo entonces ejecutar la operación.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import os
import secrets
import struct
import time
from dataclasses import dataclass, field

# ── Parámetros TOTP ──────────────────────────────────────────────────────
DIGITOS = 6
PERIODO_SEGUNDOS = 30
ALGORITMO = "sha1"
# Ventana de tolerancia: ±1 periodo (±30 s) para relojes desfasados. Más ancho
# aumentaría la ventana de reutilización de un código.
VENTANA_TOLERANCIA = 1

# ── Límites anti-fuerza bruta ───────────────────────────────────────────
MAX_INTENTOS_FALLIDOS = 5
BLOQUEO_SEGUNDOS = 15 * 60

# ── Cifrado de secretos ─────────────────────────────────────────────────
# Prefijo de versión para poder migrar de algoritmo sin ambigüedad.
_PREFIJO_CIFRADO = "v1:"
_DOMINIO_CIFRADO = b"infodni-totp-v1"


class ErrorSeguridad(RuntimeError):
    """Configuración de seguridad ausente o inválida (no es culpa del usuario)."""


def _clave_cifrado() -> bytes:
    """
    Deriva la clave de cifrado a partir de `OTP_ENCRYPTION_KEY`.

    Se exige una clave propia: reutilizar `SECRET_KEY` mezclaría dominios
    (firmar sesiones y cifrar segundo factor) y una rotación de una rompería
    la otra. Longitud mínima 32 caracteres para que no sea adivinable.
    """
    cruda = (os.getenv("OTP_ENCRYPTION_KEY") or "").strip()
    if not cruda:
        raise ErrorSeguridad(
            "OTP_ENCRYPTION_KEY no configurada: el segundo factor no puede "
            "cifrarse ni verificarse."
        )
    if len(cruda) < 32:
        raise ErrorSeguridad("OTP_ENCRYPTION_KEY demasiado corta (mínimo 32 caracteres).")
    # HKDF-like: separa el dominio del TOTP del resto de usos de la clave.
    return hashlib.sha256(_DOMINIO_CIFRADO + cruda.encode("utf-8")).digest()


def _xor_stream(clave: bytes, nonce: bytes, longitud: int) -> bytes:
    """Generador pseudoaleatorio determinista a partir de HMAC-SHA256."""
    salida = bytearray()
    contador = 0
    while len(salida) < longitud:
        bloque = hmac.new(clave, nonce + struct.pack(">I", contador), hashlib.sha256).digest()
        salida.extend(bloque)
        contador += 1
    return bytes(salida[:longitud])


def _mac(clave: bytes, datos: bytes) -> bytes:
    """Etiqueta de autenticación (16 bytes) para detectar manipulación."""
    return hmac.new(clave, datos, hashlib.sha256).digest()[:16]


def cifrar_secreto(claro: str) -> str:
    """
    Cifra un secreto TOTP para guardarlo en PostgreSQL.

    Formato: ``v1:<base64(nonce || cifrado || mac)>``.
    Cifrado tipo flujo (HMAC-SHA256 en modo contador) + MAC de integridad.
    No es AES, pero cumple lo que necesitamos aquí sin añadir dependencias:
    confidencialidad frente a quien lea la tabla, e integridad frente a quien
    pueda escribir en ella (un MAC inválido = secreto rechazado).
    """
    clave = _clave_cifrado()
    datos = claro.encode("utf-8")
    nonce = secrets.token_bytes(16)
    flujo = _xor_stream(clave, nonce, len(datos))
    cifrado = bytes(a ^ b for a, b in zip(datos, flujo))
    mac = _mac(clave, nonce + cifrado)
    return _PREFIJO_CIFRADO + base64.b64encode(nonce + cifrado + mac).decode("ascii")


def descifrar_secreto(guardado: str) -> str:
    """Invierte `cifrar_secreto`. Lanza ErrorSeguridad si el MAC no cuadra."""
    if not guardado or not guardado.startswith(_PREFIJO_CIFRADO):
        raise ErrorSeguridad("Secreto TOTP con formato desconocido.")
    clave = _clave_cifrado()
    try:
        bruto = base64.b64decode(guardado[len(_PREFIJO_CIFRADO):], validate=True)
    except Exception as exc:  # noqa: BLE001 - base64 lanza varias cosas
        raise ErrorSeguridad("Secreto TOTP corrupto (base64).") from exc
    if len(bruto) < 32:
        raise ErrorSeguridad("Secreto TOTP corrupto (longitud).")
    nonce, cifrado, mac = bruto[:16], bruto[16:-16], bruto[-16:]
    if not hmac.compare_digest(mac, _mac(clave, nonce + cifrado)):
        # Integridad rota: alguien cambió la fila o la clave de cifrado.
        raise ErrorSeguridad("Secreto TOTP alterado (MAC inválido).")
    flujo = _xor_stream(clave, nonce, len(cifrado))
    return bytes(a ^ b for a, b in zip(cifrado, flujo)).decode("utf-8")


# ── Generación y verificación ──────────────────────────────────────────

def generar_secreto() -> str:
    """Genera un secreto TOTP nuevo (Base32, 32 bytes = 160 bits)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _cuenta_totp(secreto_b32: str, paso: int) -> str:
    """Código de 6 dígitos para un paso de tiempo concreto."""
    clave = base64.b32decode(secreto_b32.upper() + "=" * ((8 - len(secreto_b32) % 8) % 8))
    mensaje = struct.pack(">Q", paso)
    digest = hmac.new(clave, mensaje, ALGORITMO).digest()
    desplazamiento = digest[-1] & 0x0F
    truncado = struct.unpack(">I", digest[desplazamiento:desplazamiento + 4])[0] & 0x7FFFFFFF
    return str(truncado % (10 ** DIGITOS)).zfill(DIGITOS)


def paso_actual(instante: float | None = None) -> int:
    """Número de periodo TOTP actual (epoch // 30)."""
    return int((time.time() if instante is None else instante) // PERIODO_SEGUNDOS)


def codigo_esperado(secreto_b32: str, instante: float | None = None) -> str:
    """Código válido ahora (útil para tests; en producción lo calcula el cliente)."""
    return _cuenta_totp(secreto_b32, paso_actual(instante))


def _codigo_valido(secreto_b32: str, codigo: str, instante: float | None) -> int | None:
    """
    Devuelve el PASO de tiempo que valida el código, o `None`.

    Devolver el paso (en vez de un booleano) permite el anti-reutilización:
    quien llama guarda el paso aceptado y rechaza ese paso en adelante.
    """
    if not codigo:
        return None
    limpio = "".join(c for c in codigo if c.isdigit())
    if len(limpio) != DIGITOS:
        return None
    base = paso_actual(instante)
    for desplazamiento in range(-VENTANA_TOLERANCIA, VENTANA_TOLERANCIA + 1):
        paso = base + desplazamiento
        if hmac.compare_digest(_cuenta_totp(secreto_b32, paso), limpio):
            return paso
    return None


def verificar_codigo(secreto_b32: str, codigo: str, ultimo_paso: int | None = None,
                     instante: float | None = None) -> int | None:
    """
    Verifica un código TOTP y aplica la protección anti-reutilización.

    `ultimo_paso` es el último paso ACEPTADO para este administrador (vive en
    la BD). Un código cuyo paso sea menor o igual a ese se rechaza: así el
    mismo código no sirve dos veces, aunque aún esté dentro de la ventana.

    Devuelve el paso aceptado (para persistirlo) o `None`.
    """
    paso = _codigo_valido(secreto_b32, codigo, instante)
    if paso is None:
        return None
    if ultimo_paso is not None and paso <= int(ultimo_paso):
        return None
    return paso


# ── URL y QR para la aplicación autenticadora ─────────────────────────

def url_otpauth(secreto_b32: str, correo: str, emisor: str = "Info DNI") -> str:
    """URI estándar `otpauth://` que consumen las apps autenticadoras."""
    from urllib.parse import quote

    etiqueta = quote(f"{emisor}:{correo}", safe="")
    parametros = {
        "secret": secreto_b32,
        "issuer": emisor,
        "algorithm": "SHA1",
        "digits": str(DIGITOS),
        "period": str(PERIODO_SEGUNDOS),
    }
    cadena = "&".join(f"{clave}={valor}" for clave, valor in parametros.items())
    return f"otpauth://totp/{etiqueta}?{cadena}"


def qr_svg(uri: str) -> str:
    """
    QR en SVG (vectorial, sin datos binarios) para mostrar en el panel.

    Se devuelve SVG y no PNG a propósito: se puede incrustar directamente en
    la respuesta JSON sin ficheros temporales ni escrituras en disco.
    """
    try:
        import qrcode
        import qrcode.image.svg as svg
    except Exception as exc:  # noqa: BLE001
        raise ErrorSeguridad("Generador de QR no disponible en el servidor.") from exc

    generador = qrcode.QRCode(image_factory=svg.SvgPathImage, box_size=10, border=2)
    generador.add_data(uri)
    generador.make(fit=True)
    imagen = generador.make_image()
    buffer = io.BytesIO()
    imagen.save(buffer)
    return buffer.getvalue().decode("utf-8")


# ── Códigos de recuperación ───────────────────────────────────────────

alfabeto_recuperacion = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sin 0/O/1/I


def generar_codigos_recuperacion(cantidad: int = 8, longitud: int = 10) -> list[str]:
    """Códigos de un solo uso, legibles y sin caracteres confundibles."""
    codigos: list[str] = []
    for _ in range(cantidad):
        crudo = "".join(secrets.choice(alfabeto_recuperacion) for _ in range(longitud))
        codigos.append(f"{crudo[:5]}-{crudo[5:]}")
    return codigos


def huella_codigo_recuperacion(codigo: str) -> str:
    """
    Huella con la que se guarda un código de recuperación.

    No se guardan en claro: se aplica SHA-256 sobre una forma normalizada e
    incluye el dominio para que un volcado de esa tabla no sirva para
    atacar otros hashes del sistema.
    """
    normalizado = "".join(c for c in (codigo or "").upper() if c.isalnum())
    return hashlib.sha256(b"infodni-recovery-v1:" + normalizado.encode("utf-8")).hexdigest()


@dataclass
class EstadoIntentos:
    """Ventana de intentos fallidos por administrador (en memoria del proceso)."""

    fallos: int = 0
    bloqueado_hasta: float = 0.0
    ultimo_fallo: float = field(default_factory=float)


_ESTADO_INTENTOS: dict[str, EstadoIntentos] = {}


def _estado(identificador: str) -> EstadoIntentos:
    return _ESTADO_INTENTOS.setdefault(identificador, EstadoIntentos())


def segundos_bloqueado(identificador: str, instante: float | None = None) -> int:
    """Segundos que le quedan de bloqueo (0 si no está bloqueado)."""
    ahora = time.time() if instante is None else instante
    estado = _estado(identificador)
    restante = estado.bloqueado_hasta - ahora
    return int(restante) if restante > 0 else 0


def registrar_fallo(identificador: str, instante: float | None = None) -> int:
    """
    Anota un intento fallido y devuelve los segundos de bloqueo resultantes.

    Al alcanzar `MAX_INTENTOS_FALLIDOS` se bloquea durante `BLOQUEO_SEGUNDOS`
    y se reinicia el contador: el siguiente bloqueo vuelve a exigir otros
    `MAX_INTENTOS_FALLIDOS` intentos.
    """
    ahora = time.time() if instante is None else instante
    estado = _estado(identificador)
    estado.fallos += 1
    estado.ultimo_fallo = ahora
    if estado.fallos >= MAX_INTENTOS_FALLIDOS:
        estado.bloqueado_hasta = ahora + BLOQUEO_SEGUNDOS
        estado.fallos = 0
        return BLOQUEO_SEGUNDOS
    return 0


def limpiar_intentos(identificador: str) -> None:
    """Se llama tras una verificación correcta (o tras reintentar la reautenticación)."""
    _ESTADO_INTENTOS.pop(identificador, None)


def reiniciar_estado_intentos() -> None:
    """Sólo para tests: vacía la ventana de intentos."""
    _ESTADO_INTENTOS.clear()
