"""Utilidades para que las respuestas públicas no expongan nombres de bots.

Los nombres reales de los bots se guardan y muestran únicamente en el panel
administrativo y en el historial interno. Cualquier respuesta destinada al
usuario final se pasa por estas funciones antes de enviarse.

La lista de identificadores se alimenta de ``config.bots``, de las variables
de entorno y de los bots cargados en el pool/BD. Se reconoce tanto el nombre
con ``@`` como sin él, y además cualquier identificador de Telegram con forma
``@algo_bot``. Así un bot añadido desde el panel tampoco aparece en un mensaje
de error.
"""
from __future__ import annotations

import os
import re
from typing import Any, Iterable

_REPLACEMENT = "servicio de consulta"
_KNOWN: set[str] = set()

# Cualquier @usuario de Telegram que termine en «bot» (los bots de Telegram
# siempre terminan así). Se excluye el correo electrónico y las palabras
# normales sin @.
_RE_TELEGRAM_BOT = re.compile(r"(?<![\w@])@[A-Za-z0-9_]{3,}bot\b", re.IGNORECASE)

_RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def _normalizar(nombre: str | None) -> str:
    return (nombre or "").strip().lstrip("@").lower()


def _cargar_iniciales() -> None:
    try:
        from config import bots as cfg
        for valor in (getattr(cfg, "FREE_BOTS", []) or []):
            _KNOWN.add(_normalizar(valor))
        for nombre in ("PREMIUM_BOT", "NAME_SEARCH_BOT", "FISCALIA_BOT"):
            _KNOWN.add(_normalizar(getattr(cfg, nombre, None)))
    except Exception:
        pass
    for clave in ("BITX_BOT_USERNAME", "TARGET_BOT_USERNAME", "NAME_SEARCH_BOT",
                  "FISCALIA_BOT", "TELEFONIA_BOT_USERNAME"):
        _KNOWN.add(_normalizar(os.getenv(clave)))
    _KNOWN.discard("")


def register_bot_names(names: Iterable[str | None] | None) -> None:
    """Añade nombres de bots conocidos a la lista de redacción."""
    for nombre in names or []:
        n = _normalizar(nombre)
        if n:
            _KNOWN.add(n)


def _patron_conocidos() -> re.Pattern[str] | None:
    if not _KNOWN:
        return None
    # Los más largos primero para que un nombre contenido en otro no deje
    # una cola visible (p. ej. «@foo_bot» dentro de «@foo_bot_v2»).
    alternativas = "|".join(re.escape(n) for n in sorted(_KNOWN, key=len, reverse=True))
    return re.compile(
        rf"(?<![A-Za-z0-9_@])@?(?:{alternativas})(?![A-Za-z0-9_])",
        re.IGNORECASE,
    )


def redactar_texto(texto: str | None) -> str | None:
    """Sustituye nombres de bots por una etiqueta genérica.

    No toca correos electrónicos válidos. Si el texto no es una cadena, se
    devuelve tal cual para no alterar tipos numéricos o booleanos.
    """
    if not isinstance(texto, str) or not texto:
        return texto

    # Protegemos temporalmente los correos para que el patrón de bots no
    # pueda confundir la parte local de una dirección con un username.
    correos: list[str] = []

    def _guardar_correo(m: re.Match[str]) -> str:
        correos.append(m.group(0))
        return f"\x00CORREO{len(correos) - 1}\x00"

    protegido = _RE_EMAIL.sub(_guardar_correo, texto)
    patron = _patron_conocidos()
    if patron is not None:
        protegido = patron.sub(_REPLACEMENT, protegido)
    protegido = _RE_TELEGRAM_BOT.sub(_REPLACEMENT, protegido)
    for i, correo in enumerate(correos):
        protegido = protegido.replace(f"\x00CORREO{i}\x00", correo)
    return protegido


def redactar_json(valor: Any) -> Any:
    """Recorre un objeto JSON y redacta todas las cadenas que contenga."""
    if isinstance(valor, str):
        return redactar_texto(valor)
    if isinstance(valor, list):
        return [redactar_json(v) for v in valor]
    if isinstance(valor, tuple):
        return tuple(redactar_json(v) for v in valor)
    if isinstance(valor, dict):
        return {k: redactar_json(v) for k, v in valor.items()}
    return valor


_cargar_iniciales()
