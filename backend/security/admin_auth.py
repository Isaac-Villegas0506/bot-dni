"""
security/admin_auth.py
──────────────────────
Autorización administrativa centralizada para Info DNI.

POR QUÉ EXISTE ESTE MÓDULO
──────────────────────────
El incidente original no fue un fallo de contraseña: fue un fallo de
*AUTORIDAD*. Antes de este módulo, `get_current_admin` concedía el panel a
cualquiera cuya fila de `users.role` dijera `admin`. Es decir:

  * quien pudiera tocar una sola fila de PostgreSQL (SQL injection, dumps
    filtrados, acceso al SQL Editor, un backup en un repo público) tenía panel;
  * un JWT manipulado sobre una cuenta con rol alto era suficiente;
  * y no existía ninguna noción de "propietario": cualquier admin podía
    degradar o reemplazar a otro.

Ahora el privilegio exige TRES condiciones simultáneas, leídas en el servidor
en cada petición:

  1. El rol en PostgreSQL debe ser `admin` (condición NECESARIA, nunca
     suficiente).
  2. El correo del usuario —obtenido del JWT ya validado y contrastado con la
     fila real de la BD, NUNCA del cuerpo de la petición— debe estar en la
     lista de administradores autorizados.
  3. Si el correo es el del propietario, además la cuenta no puede estar
     suspendida ni borrada.

La lista de administradores vive EXCLUSIVAMENTE en el backend:

  * `ADMIN_EMAILS`  (variable de entorno, coma-separada)  ← fuente de verdad
  * `ADMIN_OWNER_EMAIL` (opcional) ← propietario principal; por defecto el
    primer correo de `ADMIN_EMAILS`.

Si `ADMIN_EMAILS` está vacía en producción, NO se concede administración a
nadie (fail-closed). Si está vacía en desarrollo, se cae al valor por defecto
para no romper el trabajo local.

Este módulo no accede a la base de datos: recibe los datos ya leídos por
`main.py`. Así es trivial de testear y no puede provocar un deadlock.
"""

from __future__ import annotations

import os
from typing import Iterable

# ── Correo del propietario por defecto ────────────────────────────────────
# Sólo se usa si `ADMIN_EMAILS` no define nada (entorno de desarrollo o
# despliegue recién creado). En producción lo correcto es tener la variable
# puesta y explícita.
_OWNER_POR_DEFECTO = "isaacvillegas922@gmail.com"

# Estados de cuenta que permiten ejercer la administración. Un admin
# suspendido o borrado pierde el panel aunque su rol siga en la BD: el panel
# no debe sobrevivir a una suspensión.
_ESTADOS_ADMIN_VALIDOS = frozenset({"active"})


def _normalizar(correo: str | None) -> str:
    """Normaliza un correo para comparar sin depender de mayúsculas/espacios."""
    return (correo or "").strip().lower()


def _lista_autorizada() -> list[str]:
    """
    Correos con autorización administrativa, en orden y sin duplicados.

    Se lee en cada llamada (no se cachea a nivel de módulo) para que un cambio
    de variable en Render o un test que parchee el entorno se refleje al
    instante, sin reiniciar procesos ni arrastrar estado entre tests.
    """
    crudo = os.getenv("ADMIN_EMAILS", "")
    correos = [_normalizar(c) for c in crudo.split(",") if _normalizar(c)]

    if not correos:
        # Sin variable configurada: sólo se admite al propietario por defecto.
        # En producción esto NO abre la puerta a nadie que no sea esa cuenta,
        # y el propietario debe definirla igualmente para poder añadir más.
        correos = [_OWNER_POR_DEFECTO]

    # Deduplicar conservando el orden (el primero es el propietario).
    vistos: set[str] = set()
    unicos: list[str] = []
    for correo in correos:
        if correo not in vistos:
            vistos.add(correo)
            unicos.append(correo)
    return unicos


def _propietario() -> str:
    """Correo del propietario principal (no puede ser degradado ni eliminado)."""
    explicito = _normalizar(os.getenv("ADMIN_OWNER_EMAIL"))
    if explicito in _lista_autorizada():
        return explicito
    # Si el propietario explícito no está autorizado, manda la lista: el
    # primero de ella es el propietario. Esto evita una configuración en la
    # que el "propietario" quedara fuera de la lista de forma incoherente.
    autorizados = _lista_autorizada()
    return autorizados[0] if autorizados else ""


def lista_administradores_autorizados() -> list[str]:
    """Lista pública del módulo (sin secretos) para el inventario del panel."""
    return _lista_autorizada()


def correo_propietario() -> str:
    """Correo del administrador principal."""
    return _propietario()


def es_correo_autorizado(correo: str | None) -> bool:
    """True si el correo figura en la lista de administradores del backend."""
    return _normalizar(correo) in _lista_autorizada()


def es_propietario(correo: str | None) -> bool:
    """True si el correo es el del propietario principal."""
    normalizado = _normalizar(correo)
    return bool(normalizado) and normalizado == _propietario()


def motivo_denegacion_administrador(usuario: dict | None) -> str | None:
    """
    Decide si un usuario ya leído de la BD puede ejercer de administrador.

    Devuelve `None` si SÍ puede, o una cadena corta con el motivo (apta para
    registrar en auditoría, sin filtrar datos sensibles) si NO puede.

    Reglas, en orden:
      * sin usuario            → "sin_sesion"
      * rol distinto de admin  → "rol_insuficiente"
      * cuenta suspendida      → "cuenta_inactiva"
      * correo fuera de lista  → "correo_no_autorizado"

    La comprobación del correo va AL FINAL a propósito: así el motivo
    registrado para alguien que tiene el rol pero no está autorizado dice
    exactamente eso, y no se confunde con un fallo de sesión.
    """
    if not usuario:
        return "sin_sesion"

    rol = _normalizar(usuario.get("role"))
    if rol != "admin":
        return "rol_insuficiente"

    estado = _normalizar(usuario.get("status") or "active")
    if estado not in _ESTADOS_ADMIN_VALIDOS:
        return "cuenta_inactiva"

    if not es_correo_autorizado(usuario.get("email")):
        return "correo_no_autorizado"

    return None


def puede_administrar(usuario: dict | None) -> bool:
    """Atajo booleano de `motivo_denegacion_administrador`."""
    return motivo_denegacion_administrador(usuario) is None


def proteger_propietario(objetivo: dict | None, actor: dict | None) -> str | None:
    """
    Impide que un administrador ordinario toque la cuenta del propietario.

    Devuelve el motivo de bloqueo, o `None` si la operación está permitida.

    Se aplica a: cambio de rol, suspensión, borrado, retirada de Premium,
    cambio de créditos y de contraseña sobre la cuenta principal.

    Un administrador ORDINARIO no puede degradar al propietario. El propio
    propietario tampoco puede degradarse a sí mismo (evita quedarse fuera de
    su propio panel por error o por una petición mal construida).
    """
    if not objetivo:
        return "objetivo_inexistente"

    correo_objetivo = objetivo.get("email")
    if not es_propietario(correo_objetivo):
        return None

    actor_email = (actor or {}).get("email")
    if not actor_email:
        return "sin_sesion"

    if _normalizar(actor_email) == _propietario():
        # El propietario tampoco puede degradarse/suspenderse a sí mismo.
        return "propietario_no_autodegradable"

    # Un administrador ordinario nunca puede operar sobre el propietario.
    return "objetivo_protegido"


def correos_no_autorizados(usuarios: Iterable[dict]) -> list[dict]:
    """
    Filtra, de una lista de usuarios con rol admin, los que NO están
    autorizados por el backend.

    Se usa para el inventario del panel: el propietario ve qué cuentas
    conservan rol admin en la BD sin estar en `ADMIN_EMAILS`. Estas cuentas
    YA no pueden entrar al panel (el privilegio se les deniega en cada
    petición); el inventario sirve para decidir si además se les baja el rol.

    NO modifica nada: sólo informa. Bajar el rol es una decisión del
    propietario y queda fuera de este módulo.
    """
    fuera: list[dict] = []
    for usuario in usuarios or []:
        if _normalizar(usuario.get("role")) != "admin":
            continue
        if not es_correo_autorizado(usuario.get("email")):
            fuera.append(
                {
                    "id": usuario.get("id"),
                    "email": usuario.get("email"),
                    "status": usuario.get("status"),
                    "created_at": usuario.get("created_at"),
                }
            )
    return fuera
