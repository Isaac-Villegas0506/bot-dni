"""Recuperación idempotente de consultas interrumpidas.

El navegador manda un UUID en X-Query-Id. El middleware registra la
operación antes de ejecutar la consulta, guarda el resultado final y evita
que un reintento vuelva a cobrar créditos. Si el cliente se desconecta, la
tarea del endpoint se protege con asyncio.shield para que termine y quede
disponible.
"""
import asyncio
import json
import logging
import uuid as uuid_lib
from datetime import datetime, timezone

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

import bot_privacy
from query_context import mark_incident_cancelled, set_incident_error

logger = logging.getLogger(__name__)

MAX_CACHE_BYTES = 10 * 1024 * 1024
WAIT_SECONDS = 25

# Solo estas rutas generan consultas recuperables. Nunca se cachean
# autenticación, compras, pagos de paquetes ni operaciones administrativas.
PREFIJOS = (
    '/api/dni/',
    '/api/search/name',
    '/api/fiscalia/',
    '/api/reniec/',
    '/api/familiares/',
    '/api/telefono/',
    '/api/metadata',
    '/api/policiales/',
    '/api/penales/',
    '/api/judiciales/',
    '/api/delitos/',
    '/api/facial/',
    '/api/vehiculos/',
    '/api/actas/',
    '/api/sunat/',
    '/api/propiedades/',
    '/api/recetas/',
    '/api/descansos/',
    '/api/pagos/',
    '/api/venezolanos/',
    '/api/estudios/',
    '/api/gastos/',
)

# Cabeceras seguras de reproducir. Se omiten cookies, longitud y saltos
# de conexión; las respuestas de consulta no las necesitan.
CABECERAS_PERMITIDAS = {
    'content-disposition', 'cache-control', 'etag', 'last-modified',
    'access-control-allow-origin', 'access-control-allow-credentials', 'vary',
}


def es_ruta_recuperable(path: str, method: str) -> bool:
    if method not in ('GET', 'POST'):
        return False
    return any(path == p.rstrip('/') or path.startswith(p) for p in PREFIJOS)


def _uuid_valido(valor: str | None):
    if not valor:
        return None
    try:
        return str(uuid_lib.UUID(str(valor)))
    except Exception:
        return None


def _cabeceras_guardadas(response):
    guardadas = {}
    for nombre, valor in response.headers.items():
        if nombre.lower() in CABECERAS_PERMITIDAS:
            guardadas[nombre.lower()] = valor
    return guardadas


def _cuerpo_de_la_fila(fila):
    cuerpo = fila.get('response_body') or b''
    if isinstance(cuerpo, memoryview):
        cuerpo = cuerpo.tobytes()
    return bytes(cuerpo)


def _cabeceras_de_la_fila(fila):
    cabeceras = fila.get('response_headers') or {}
    if isinstance(cabeceras, str):
        import json
        try:
            cabeceras = json.loads(cabeceras)
        except Exception:
            cabeceras = {}
    return cabeceras


def respuesta_desde_fila(fila):
    cuerpo = _cuerpo_de_la_fila(fila)
    content_type = fila.get('content_type') or ''
    # El resultado cacheado se entrega también por /api/query-status, fuera del
    # middleware de historial: hay que ocultar aquí los nombres de bots.
    if cuerpo and ('json' in content_type.lower() or content_type.lower().startswith('text/')):
        try:
            texto = cuerpo.decode('utf-8', errors='replace')
            try:
                parsed = json.loads(texto)
                if isinstance(parsed, (dict, list)):
                    texto = json.dumps(bot_privacy.redactar_json(parsed), ensure_ascii=False)
                else:
                    texto = bot_privacy.redactar_texto(texto) or texto
            except (TypeError, ValueError):
                texto = bot_privacy.redactar_texto(texto) or texto
            cuerpo = texto.encode('utf-8')
        except Exception:
            pass
    return Response(
        content=cuerpo,
        status_code=int(fila.get('response_status') or 200),
        headers=_cabeceras_de_la_fila(fila),
        media_type=content_type or None,
    )


async def _consumir_respuesta(response):
    """Lee el cuerpo para poder guardarlo y reconstruye la respuesta."""
    if hasattr(response, 'body_iterator'):
        trozos = []
        total = 0
        demasiado_grande = False
        async for trozo in response.body_iterator:
            if isinstance(trozo, str):
                trozo = trozo.encode('utf-8')
            total += len(trozo)
            if total > MAX_CACHE_BYTES:
                demasiado_grande = True
                trozos.append(trozo)
                break
            trozos.append(trozo)
        cuerpo = b''.join(trozos)
        if demasiado_grande:
            # No se puede reconstruir un streaming ya consumido. Se devuelve
            # una respuesta clara; el cliente puede repetir con otro id.
            return None, b'', 413
    else:
        cuerpo = getattr(response, 'body', b'') or b''
        if len(cuerpo) > MAX_CACHE_BYTES:
            return None, b'', 413
    return cuerpo, response, 200


class QueryRecoveryMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, db, resolve_user):
        super().__init__(app)
        self.db = db
        self.resolve_user = resolve_user
        # Marca "en este proceso ya se está ejecutando este UUID". Es
        # imprescindible porque `begin_query_operation` devuelve 'nueva' también
        # para la duplicada que llega mientras la primera sigue en curso
        # (el registro existe con status 'processing', pero la API actual no
        # distingue "mía" de "ajena"). Sin esto, un doble clic ejecutaba el
        # endpoint dos veces; en las consultas de pago eso es doble consumo.
        self._en_curso: dict[str, str] = {}

    async def _usuario(self, request):
        try:
            return await self.resolve_user(request.headers.get('authorization'))
        except Exception:
            logger.warning('No se pudo resolver el usuario de la consulta', exc_info=True)
            return None

    async def _esperar_resultado(self, query_id, user_id):
        """Respuesta para una petición duplicada de una consulta ya en curso."""
        for _ in range(WAIT_SECONDS):
            await asyncio.sleep(1)
            try:
                await self.db.expire_stale_query_operation(query_id)
                actual = await self.db.get_query_operation(query_id)
            except Exception:
                logger.warning('No se pudo leer el estado de %s', query_id, exc_info=True)
                actual = None
            if not actual:
                break
            if actual.get('user_id') is not None and actual.get('user_id') != user_id:
                break
            if actual.get('status') == 'completed':
                return respuesta_desde_fila(actual)
            if actual.get('status') == 'failed':
                return JSONResponse(status_code=409, content={
                    'detail': 'La consulta se interrumpió antes de terminar. Inicia una nueva.',
                    'code': 'QUERY_FAILED',
                    'query_id': query_id,
                })
        return JSONResponse(
            status_code=202,
            headers={'Retry-After': '2'},
            content={
                'detail': 'La consulta sigue procesándose. Puedes esperar sin volver a enviarla.',
                'code': 'QUERY_IN_PROGRESS',
                'query_id': query_id,
            },
        )

    async def dispatch(self, request: Request, call_next):
        query_id = _uuid_valido(request.headers.get('x-query-id'))
        if not query_id or not es_ruta_recuperable(request.url.path, request.method):
            return await call_next(request)

        usuario = await self._usuario(request)
        user_id = usuario.get('id') if usuario else None

        if query_id in self._en_curso:
            return await self._esperar_resultado(query_id, user_id)

        self._en_curso[query_id] = 'processing'
        try:
            return await self._atender(request, call_next, query_id, user_id)
        finally:
            self._en_curso.pop(query_id, None)

    async def _atender(self, request: Request, call_next, query_id: str, user_id):
        estado, fila = await self.db.begin_query_operation(
            query_id, user_id, request.method, request.url.path
        )
        if estado == 'error' or not fila:
            return await call_next(request)

        if estado == 'existente':
            # No se expone el resultado de otra persona ni siquiera como
            # diferencia de estado.
            if fila.get('user_id') is not None and fila.get('user_id') != user_id:
                return JSONResponse(status_code=404, content={
                    'detail': 'No encontramos esa consulta.',
                    'code': 'QUERY_NOT_FOUND',
                })
            if fila.get('status') == 'completed':
                return respuesta_desde_fila(fila)
            if fila.get('status') == 'failed':
                return JSONResponse(status_code=409, content={
                    'detail': 'La consulta anterior se interrumpió y no se pudo completar. Inicia una nueva.',
                    'code': 'QUERY_FAILED',
                    'query_id': query_id,
                })

            # Sigue en curso (otro worker u otro proceso): esperar un poco antes
            # de devolver 202.
            for _ in range(WAIT_SECONDS):
                await asyncio.sleep(1)
                await self.db.expire_stale_query_operation(query_id)
                actual = await self.db.get_query_operation(query_id)
                if not actual:
                    break
                if actual.get('status') == 'completed':
                    return respuesta_desde_fila(actual)
                if actual.get('status') == 'failed':
                    return JSONResponse(status_code=409, content={
                        'detail': 'La consulta se interrumpió antes de terminar. Inicia una nueva.',
                        'code': 'QUERY_FAILED',
                        'query_id': query_id,
                    })
            return JSONResponse(
                status_code=202,
                headers={'Retry-After': '2'},
                content={
                    'detail': 'La consulta sigue procesándose. Puedes esperar sin volver a enviarla.',
                    'code': 'QUERY_IN_PROGRESS',
                    'query_id': query_id,
                },
            )

        # Operación nueva (ninguna otra petición con este UUID está viva en
        # este proceso: lo garantiza `_en_curso`). Se protege la tarea de una
        # desconexión del cliente.
        tarea = asyncio.create_task(call_next(request))
        try:
            response = await asyncio.shield(tarea)
        except asyncio.CancelledError:
            # El cliente se fue; se deja terminar el trabajo para que el
            # resultado quede recuperable, y después se propaga la cancelación.
            mark_incident_cancelled(
                "El cliente canceló o se desconectó antes de recibir la respuesta."
            )
            try:
                response = await tarea
            except Exception as exc:
                set_incident_error(
                    stage="query_recovery", exception=exc,
                    message="La tarea de la consulta se canceló o falló.",
                )
                await self.db.fail_query_operation(query_id, 'La tarea se canceló.')
                raise
        body_iterator = getattr(response, 'body_iterator', None)
        if body_iterator is None:
            # El trabajo YA terminó: no hay otra petición que pueda reutilizar el
            # UUID. Si el cuerpo no cabe en la caché (archivo grande) el registro
            # 'processing' debe desaparecer; de lo contrario, todos los reintentos
            # del mismo X-Query-Id recibirían 409 "se interrumpió" durante 30
            # minutos y el usuario acabaría pagando la consulta otra vez.
            self._en_curso.pop(query_id, None)
        try:
            cuerpo, response_original, codigo = await _consumir_respuesta(response)
        except Exception as exc:
            logger.warning('No se pudo leer la respuesta de la consulta', exc_info=True)
            set_incident_error(stage="query_recovery", exception=exc,
                               message='No se pudo leer la respuesta de la consulta.')
            await self.db.fail_query_operation(query_id, 'No se pudo leer la respuesta.')
            return response

        if cuerpo is None:
            # No recuperable: el UUID vuelve a quedar libre para que el cliente
            # pueda reintentar (y no quede atado a un 409/413 permanente).
            await self.db.delete_query_operation(query_id)
            return JSONResponse(
                status_code=413,
                content={
                    'detail': 'El archivo generado es demasiado grande para recuperarlo automáticamente. Vuelve a generarlo desde la página.',
                    'code': 'QUERY_RESULT_TOO_LARGE',
                    'query_id': query_id,
                },
            )

        if response_original.status_code in (401, 403):
            # Un token vencido no debe dejar la consulta atada a un 401 para
            # siempre; tras iniciar sesión se podrá reintentar con el mismo id.
            await self.db.delete_query_operation(query_id)
        elif response_original.status_code >= 500:
            # Un error del servidor no es un resultado definitivo: se marca como
            # fallido para no congelar el mismo 500 durante 30 minutos. El cliente
            # sabe que puede iniciar una consulta nueva sin reutilizar este UUID.
            logger.warning(
                "La consulta %s terminó con error HTTP %s",
                query_id, response_original.status_code,
            )
            await self.db.fail_query_operation(
                query_id, f"La consulta terminó con error HTTP {response_original.status_code}."
            )
        else:
            await self.db.complete_query_operation(
                query_id, response_original.status_code, cuerpo,
                response_original.headers.get('content-type'), _cabeceras_guardadas(response_original)
            )

        # Reconstruir la respuesta sin el cuerpo ya consumido.
        return Response(
            content=cuerpo,
            status_code=response_original.status_code,
            headers=_cabeceras_guardadas(response_original),
            media_type=response_original.headers.get('content-type'),
            background=response_original.background,
        )


def ahora_utc():
    return datetime.now(timezone.utc)
