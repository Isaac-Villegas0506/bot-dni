"""
Serialización de fechas conservando la zona horaria.

Problema que resuelve
---------------------
Las consultas devolvían `datetime` y la capa de datos lo convertía con
`strftime("%Y-%m-%d %H:%M:%S")`, que **descarta la zona horaria**. El frontend
recibía "2026-11-28 21:54:00" (UTC) y `new Date()` lo interpretaba como hora
local del navegador, así que en Lima mostraba 21:54 en vez de 16:54: cinco
horas de desfase.

Solución
--------
Convertir a ISO 8601 *con* zona: "2026-11-28T21:54:00+00:00". JavaScript lo
interpreta como UTC y `toLocaleString('es-PE', {timeZone:'America/Lima'})`
lo pasa a hora peruana correctamente.
"""
from __future__ import annotations

from datetime import date, datetime, timezone


def iso(valor):
    """
    Convierte una fecha/hora a ISO 8601 con zona horaria.

    - datetime con zona: se respeta su zona (Postgres devuelve timestamptz en UTC).
    - datetime sin zona: se asume UTC, que es lo que devuelve Supabase.
    - date suelto: se devuelve como "YYYY-MM-DD" (sin hora, no aplica zona).
    - None u otro tipo: se devuelve tal cual.
    """
    if valor is None:
        return None
    if isinstance(valor, datetime):
        if valor.tzinfo is None:
            valor = valor.replace(tzinfo=timezone.utc)
        return valor.isoformat(timespec="seconds")
    if isinstance(valor, date):
        return valor.isoformat()
    return valor


def iso_campos(fila: dict, *campos: str) -> dict:
    """Aplica iso() a los campos indicados de un dict, in-place."""
    for campo in campos:
        if campo in fila and fila[campo] is not None:
            fila[campo] = iso(fila[campo])
    return fila


def iso_lista(filas, *campos: str) -> list[dict]:
    """Aplica iso_campos() a cada fila de una lista."""
    for fila in filas:
        iso_campos(fila, *campos)
    return filas
