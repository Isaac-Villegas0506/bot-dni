"""
Normalización de imágenes subidas al panel.

Objetivo
--------
Servir el banner en **AVIF**, que pesa entre 40% y 60% menos que JPEG a igual
calidad, para que la web lo muestre mucho más rápido.

Pero AVIF no lo lee todo el mundo: navegadores anteriores a 2023 (Safari < 16,
Firefox < 93) y clientes de correo antiguos no lo soportan. Por eso el flujo es:

1. Se recibe la imagen en cualquier formato que Pillow abra (JPG, PNG, WebP,
   GIF, BMP, AVIF, HEIC).
2. Se redimensiona si excede el ancho máximo.
3. Se genera **AVIF** y, en paralelo, un **JPEG** de respaldo.
4. El frontend sirve AVIF con `<picture>` y cae al JPEG si el navegador no lo
   soporta.

Así se gana velocidad sin dejar a nadie fuera.
"""
from __future__ import annotations

import io
import logging

from PIL import Image

logger = logging.getLogger(__name__)

ANCHO_MAXIMO = 1920
CALIDAD_AVIF = 55     # AVIF q55 ≈ JPEG q85 en percepción, con ~half del peso
CALIDAD_JPEG = 88

_FIRMAS = (
    ("jpeg", b"\xff\xd8\xff"),
    ("png", b"\x89PNG\r\n\x1a\n"),
    ("gif", b"GIF87a"),
    ("gif", b"GIF89a"),
    ("bmp", b"BM"),
)


def _es_avif(content: bytes) -> bool:
    """AVIF/HEIF: el box 'ftyp' está en el byte 4 y el subtipo en el 8."""
    return len(content) > 12 and content[4:8] == b"ftyp" and content[8:12] in (
        b"avif", b"avis", b"heic", b"heix", b"mif1", b"msf1",
    )


def _es_webp(content: bytes) -> bool:
    return content[:4] == b"RIFF" and content[8:12] == b"WEBP"


def detectar_formato(content: bytes) -> str | None:
    """Extensión del formato según los primeros bytes, o None si no se reconoce."""
    if not content:
        return None
    if _es_avif(content):
        return "avif"
    if _es_webp(content):
        return "webp"
    for ext, firma in _FIRMAS:
        if content.startswith(firma):
            return ext
    return None


def _abrir(content: bytes) -> Image.Image:
    """Abre y normaliza a RGB (las transparencias se rellenan de blanco)."""
    try:
        imagen = Image.open(io.BytesIO(content))
        imagen.load()
    except Exception as e:
        raise ValueError(f"No se pudo abrir la imagen: {e}") from e

    if imagen.mode in ("RGBA", "LA", "P"):
        imagen = imagen.convert("RGBA")
        fondo = Image.new("RGB", imagen.size, (255, 255, 255))
        fondo.paste(imagen, mask=imagen.split()[-1])
        imagen = fondo
    elif imagen.mode != "RGB":
        imagen = imagen.convert("RGB")

    if imagen.width > ANCHO_MAXIMO:
        alto = round(imagen.height * ANCHO_MAXIMO / imagen.width)
        imagen = imagen.resize((ANCHO_MAXIMO, alto), Image.LANCZOS)
    return imagen


def a_avif(content: bytes) -> tuple[bytes, str]:
    """
    Convierte a AVIF para servirlo como formato principal.

    Si AVIF no está disponible en este entorno, devuelve JPEG para no romper la
    subida. En ese caso el llamador recibe extensión "jpg" y todo sigue igual.
    """
    imagen = _abrir(content)
    try:
        salida = io.BytesIO()
        imagen.save(salida, format="AVIF", quality=CALIDAD_AVIF, speed=6)
        datos = salida.getvalue()
        if datos:
            return datos, "avif"
    except Exception as e:
        logger.warning(f"AVIF no disponible, se usa JPEG: {e}")

    salida = io.BytesIO()
    imagen.save(salida, format="JPEG", quality=CALIDAD_JPEG, optimize=True)
    return salida.getvalue(), "jpg"


def a_jpeg(content: bytes) -> tuple[bytes, str]:
    """Convierte a JPEG. Se usa como respaldo y para imágenes no-banner."""
    imagen = _abrir(content)
    salida = io.BytesIO()
    imagen.save(salida, format="JPEG", quality=CALIDAD_JPEG, optimize=True)
    return salida.getvalue(), "jpg"


def miniatura_jpeg(content: bytes, max_size: int = 480, quality: int = 82) -> bytes:
    """Genera una miniatura JPEG para listados administrativos."""
    imagen = _abrir(content)
    imagen.thumbnail((max_size, max_size), Image.LANCZOS)
    salida = io.BytesIO()
    imagen.save(salida, format="JPEG", quality=quality, optimize=True)
    return salida.getvalue()

def a_avif_y_jpeg(content: bytes) -> tuple[tuple[bytes, str], tuple[bytes, str] | None]:
    """
    Devuelve (principal, respaldo).

    `principal` es AVIF cuando se puede generar; `respaldo` es siempre un JPEG
    (o None si AVIF no está disponible, porque entonces el principal ya es JPEG).
    """
    principal = a_avif(content)
    if principal[1] != "avif":
        return principal, None
    try:
        return principal, a_jpeg(content)
    except Exception as e:
        logger.warning(f"No se pudo generar el JPEG de respaldo: {e}")
        return principal, None
