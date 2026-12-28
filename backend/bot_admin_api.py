"""
bot_admin_api.py
────────────────
API administrativa para configurar los comandos de los bots gratuitos.

Se expone como factory para NO importar ``main`` (evita el import circular):

    import bot_admin_api
    app.include_router(bot_admin_api.create_router(db, get_current_admin))

Endpoints (todos con ``get_current_admin`` y auditoría):

* ``GET    /api/admin/bots/commands?kind=dni``
      → ``{"ok", "kind", "commands": [...], "sample_dni", "max_command_length"}``
* ``PUT    /api/admin/bots/commands/{username}``
      body ``{"kind": "dni", "command_template": "/dnix {dni}",
               "priority": 10, "enabled": true}``
      → ``{"ok", "command", "message"}``; valida comando, prioridad, bot activo
      y sincroniza el pool en caliente.
* ``DELETE /api/admin/bots/commands/{username}?kind=dni``
      → ``{"ok", "deleted", "kind", "bot_username"}``
* ``POST   /api/admin/bots/commands/reorder``
      body ``{"kind": "dni", "usernames": ["InferNal_Node_bot", "SINGDATA_BOT"]}``
      → reasigna las prioridades existentes en ese orden y sincroniza.

El pool se toma de ``bot_client.bot_pool`` (lo construye main.py). La base se
recibe por parámetro y la auditoría usa ``security.audit`` con esa misma db.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import bot_client
import bot_commands
from security import audit

logger = logging.getLogger(__name__)

KIND_POR_DEFECTO = bot_commands.KIND_DNI
DNI_EJEMPLO = "12345678"


class BotCommandUpdate(BaseModel):
    """Cuerpo de PUT /api/admin/bots/commands/{username}."""

    kind: str = KIND_POR_DEFECTO
    command_template: str = ""
    priority: Optional[Any] = None
    enabled: Optional[Any] = None


class BotCommandReorder(BaseModel):
    """Cuerpo de POST /api/admin/bots/commands/reorder."""

    kind: str = KIND_POR_DEFECTO
    usernames: list[str] = Field(default_factory=list)


def _kind_valido(kind: Any) -> str:
    k = bot_commands.normalize_kind(kind)
    if k not in bot_commands.KINDS_VALIDOS:
        raise HTTPException(
            422,
            f"Tipo de comando no soportado. Usa: {', '.join(bot_commands.KINDS_VALIDOS)}",
        )
    return k


def _pool_actual():
    return getattr(bot_client, "bot_pool", None)


def _clave(username: Any) -> str:
    return bot_commands.normalize_bot_username(username).lower()


async def _validar_bot_habilitado(db, pool, username: str) -> None:
    """El comando solo se guarda para un bot registrado y no desactivado.

    - Estar en el pool activo basta (incluye bots de respaldo de FREE_BOTS).
    - Si no está en el pool, se consulta la tabla ``bots``: una fila
      ``disabled`` se rechaza (no se configura un bot apagado).
    """
    nombre = bot_commands.normalize_bot_username(username)
    clave = _clave(nombre)
    if not clave:
        raise HTTPException(422, "Falta el username del bot.")
    if pool is not None:
        for candidato in getattr(pool, "orden", []) or []:
            if _clave(candidato) == clave:
                return
    try:
        filas = await db.get_all_bots()
    except Exception as exc:  # noqa: BLE001
        logger.warning("No se pudo verificar el bot @%s en BD: %s", nombre, exc)
        raise HTTPException(503, "No se pudo verificar el bot en la base de datos.")
    for fila in filas or []:
        if _clave(fila.get("username")) != clave:
            continue
        if str(fila.get("status") or "").strip().lower() == "disabled":
            raise HTTPException(
                409,
                f"El bot @{nombre} está desactivado. Actívalo antes de configurar su comando.",
            )
        return
    raise HTTPException(
        404,
        f"El bot @{nombre} no está registrado. Añádelo primero en «Gestión de Bots».",
    )


async def _auditar(db, admin, request, accion: str, resultado: str, detalle: dict) -> None:
    """Registra el cambio de comando; un fallo de bitácora no tumba la operación."""
    try:
        ok = await audit.registrar(
            db,
            audit.Accion.BOT_MODIFICADO,
            resultado,
            actor=admin,
            request=request,
            detalle={"accion": accion, **detalle},
        )
        if not ok:
            logger.error("No se pudo registrar en auditoría la acción %s: %s", accion, detalle)
    except Exception as exc:  # noqa: BLE001
        logger.error("Error al auditar la acción %s: %s", accion, exc)


async def _sincronizar_pool(pool, db) -> None:
    """Aplica los comandos guardados al pool en memoria."""
    if pool is None:
        logger.warning("No hay bot_pool activo: los comandos se guardaron pero no se aplicaron en caliente.")
        return
    try:
        await bot_commands.sync_pool(pool, db)
    except Exception as exc:  # noqa: BLE001
        logger.error("No se pudo sincronizar el pool de bots: %s", exc)
        raise HTTPException(503, "Se guardó el comando pero no se pudo aplicar al pool de bots.")


def create_router(db, get_current_admin) -> APIRouter:
    """Construye el router admin con la db y la dependencia de autenticación.

    No importa ``main``: el llamador pasa ``get_current_admin`` para que las
    rutas sigan protegidas exactamente igual que el resto del panel.
    """
    router = APIRouter(tags=["admin-bots-commands"])

    @router.get("/api/admin/bots/commands")
    async def list_bot_commands(
        kind: str = Query(KIND_POR_DEFECTO),
        admin: dict = Depends(get_current_admin),
    ):
        """Lista los comandos configurados (orden real por prioridad)."""
        k = _kind_valido(kind)
        try:
            filas = await bot_commands.list_commands(db, kind=k)
        except Exception as exc:  # noqa: BLE001
            logger.exception("No se pudieron listar los comandos de bots: %s", exc)
            raise HTTPException(500, "No se pudieron cargar los comandos de bots.")
        return {
            "ok": True,
            "kind": k,
            "commands": filas,
            "sample_dni": DNI_EJEMPLO,
            "max_command_length": bot_commands.MAX_COMMAND_LENGTH,
        }

    @router.put("/api/admin/bots/commands/{username}")
    async def update_bot_command(
        username: str,
        body: BotCommandUpdate,
        request: Request,
        admin: dict = Depends(get_current_admin),
    ):
        """Crea/actualiza el comando del bot y lo aplica al pool en caliente."""
        pool = _pool_actual()
        nombre = bot_commands.normalize_bot_username(username)
        detalle_base = {"bot": nombre}
        try:
            k = _kind_valido(body.kind)
            if not nombre:
                raise bot_commands.CommandValidationError("Falta el username del bot.")
            plantilla = bot_commands.validate_command_template(body.command_template)

            actual = await bot_commands.get_command(db, bot_username=nombre, kind=k)
            prioridad = bot_commands.validate_priority(
                body.priority
                if body.priority is not None
                else (
                    actual["priority"]
                    if actual
                    else bot_commands.default_priority(nombre, k)
                )
            )
            if body.enabled is not None:
                activo = bot_commands.validate_enabled(body.enabled)
            else:
                activo = bool(actual["enabled"]) if actual else True

            await _validar_bot_habilitado(db, pool, nombre)

            guardado = await bot_commands.save_command(
                db,
                bot_username=nombre,
                kind=k,
                command_template=plantilla,
                priority=prioridad,
                enabled=activo,
            )
            if guardado is None:
                raise HTTPException(
                    503, "No se pudo guardar el comando (base de datos no disponible)."
                )

            await _sincronizar_pool(pool, db)
        except bot_commands.CommandValidationError as exc:
            await _auditar(
                db, admin, request, "guardar_comando", audit.Resultado.FALLIDO,
                {**detalle_base, "error": str(exc)},
            )
            raise HTTPException(422, str(exc))
        except HTTPException as exc:
            await _auditar(
                db, admin, request, "guardar_comando", audit.Resultado.FALLIDO,
                {**detalle_base, "error": exc.detail},
            )
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Error guardando el comando de @%s: %s", nombre, exc)
            await _auditar(
                db, admin, request, "guardar_comando", audit.Resultado.FALLIDO,
                {**detalle_base, "error": "error_interno"},
            )
            raise HTTPException(500, "No se pudo guardar el comando del bot.")

        await _auditar(
            db, admin, request, "guardar_comando", audit.Resultado.OK,
            {
                "bot": nombre,
                "kind": k,
                "command_template": guardado["command_template"],
                "priority": guardado["priority"],
                "enabled": guardado["enabled"],
            },
        )
        return {
            "ok": True,
            "command": guardado,
            "message": f"Comando de @{nombre} guardado y aplicado.",
        }

    @router.delete("/api/admin/bots/commands/{username}")
    async def delete_bot_command(
        username: str,
        request: Request,
        kind: str = Query(KIND_POR_DEFECTO),
        admin: dict = Depends(get_current_admin),
    ):
        """Borra la fila de comando del bot y refresca el pool."""
        pool = _pool_actual()
        k = _kind_valido(kind)
        nombre = bot_commands.normalize_bot_username(username)
        if not nombre:
            raise HTTPException(422, "Falta el username del bot.")
        try:
            existente = await bot_commands.get_command(db, bot_username=nombre, kind=k)
            borrado = await bot_commands.delete_command(db, bot_username=nombre, kind=k)
            if existente is not None and not borrado:
                raise HTTPException(503, "No se pudo borrar el comando (base de datos no disponible).")
            await _sincronizar_pool(pool, db)
        except HTTPException as exc:
            await _auditar(
                db, admin, request, "borrar_comando", audit.Resultado.FALLIDO,
                {"bot": nombre, "kind": k, "error": exc.detail},
            )
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Error borrando el comando de @%s: %s", nombre, exc)
            await _auditar(
                db, admin, request, "borrar_comando", audit.Resultado.FALLIDO,
                {"bot": nombre, "kind": k, "error": "error_interno"},
            )
            raise HTTPException(500, "No se pudo borrar el comando del bot.")

        await _auditar(
            db, admin, request, "borrar_comando", audit.Resultado.OK,
            {"bot": nombre, "kind": k, "deleted": bool(borrado)},
        )
        return {
            "ok": True,
            "deleted": bool(borrado),
            "kind": k,
            "bot_username": nombre,
            "message": (
                f"Comando de @{nombre} eliminado."
                if borrado
                else f"@${nombre} no tenía comando configurado."
            ),
        }

    @router.post("/api/admin/bots/commands/reorder")
    async def reorder_bot_commands(
        body: BotCommandReorder,
        request: Request,
        admin: dict = Depends(get_current_admin),
    ):
        """Reasigna las prioridades existentes según ``usernames`` (menor primero)."""
        pool = _pool_actual()
        k = _kind_valido(body.kind)
        try:
            filas = await bot_commands.list_commands(db, kind=k)
        except Exception as exc:  # noqa: BLE001
            logger.exception("No se pudieron leer los comandos para reordenar: %s", exc)
            raise HTTPException(500, "No se pudieron cargar los comandos de bots.")
        if not filas:
            raise HTTPException(409, "No hay comandos configurados para reordenar.")

        actuales = {_clave(fila["bot_username"]): fila for fila in filas}
        pedidos: list[str] = []
        for username in body.usernames:
            nombre = bot_commands.normalize_bot_username(username)
            if not nombre:
                raise HTTPException(422, "La lista contiene un username vacío.")
            pedidos.append(nombre)
        claves_pedidas = [_clave(n) for n in pedidos]
        if len(set(claves_pedidas)) != len(claves_pedidas):
            raise HTTPException(422, "La lista de bots no puede repetir usernames.")
        if set(claves_pedidas) != set(actuales):
            raise HTTPException(
                422,
                "La lista debe incluir exactamente los bots con comando configurado.",
            )

        # Se conservan las prioridades existentes (p. ej. 10, 20, 50) y se
        # reparten en el nuevo orden; no se inventan valores nuevos.
        prioridades = sorted(int(fila["priority"]) for fila in filas)
        try:
            for nombre, prioridad in zip(pedidos, prioridades):
                fila = actuales[_clave(nombre)]
                guardado = await bot_commands.save_command(
                    db,
                    bot_username=fila["bot_username"],
                    kind=k,
                    command_template=fila["command_template"],
                    priority=prioridad,
                    enabled=fila["enabled"],
                )
                if guardado is None:
                    raise HTTPException(
                        503, "No se pudo reordenar (base de datos no disponible)."
                    )
            await _sincronizar_pool(pool, db)
            nuevas = await bot_commands.list_commands(db, kind=k)
        except HTTPException as exc:
            await _auditar(
                db, admin, request, "reordenar_comandos", audit.Resultado.FALLIDO,
                {"kind": k, "error": exc.detail},
            )
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Error reordenando comandos de bots: %s", exc)
            await _auditar(
                db, admin, request, "reordenar_comandos", audit.Resultado.FALLIDO,
                {"kind": k, "error": "error_interno"},
            )
            raise HTTPException(500, "No se pudieron reordenar los comandos.")

        await _auditar(
            db, admin, request, "reordenar_comandos", audit.Resultado.OK,
            {"kind": k, "orden": [fila["bot_username"] for fila in nuevas]},
        )
        return {"ok": True, "kind": k, "commands": nuevas}

    return router
