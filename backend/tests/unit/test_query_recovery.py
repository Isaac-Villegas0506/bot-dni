"""
tests/unit/test_query_recovery.py
---------------------------------
Pruebas de recuperación idempotente sin base de datos real.
Verifican que el cuerpo no se consuma dos veces, que un UUID ajeno
no filtre resultados y que 401/403 no dejen la consulta bloqueada.
"""

import sys
import os
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from query_recovery import QueryRecoveryMiddleware, es_ruta_recuperable


class FakeDB:
    def __init__(self):
        self.filas = {}
        self.deleted = []

    async def begin_query_operation(self, query_id, user_id, method, path):
        if query_id in self.filas:
            return "existente", dict(self.filas[query_id])
        fila = {
            "id": query_id, "user_id": user_id, "status": "processing",
            "response_status": None, "response_body": None,
            "content_type": None, "response_headers": None, "error_message": None,
        }
        self.filas[query_id] = fila
        return "nueva", dict(fila)

    async def complete_query_operation(self, query_id, status_code, body, content_type, headers):
        fila = self.filas[query_id]
        fila.update({
            "status": "completed", "response_status": status_code,
            "response_body": body, "content_type": content_type,
            "response_headers": headers,
        })
        return True

    async def fail_query_operation(self, query_id, error):
        self.filas[query_id]["status"] = "failed"
        return True

    async def delete_query_operation(self, query_id):
        self.deleted.append(query_id)
        self.filas.pop(query_id, None)
        return True

    async def get_query_operation(self, query_id):
        return dict(self.filas[query_id]) if query_id in self.filas else None

    async def expire_stale_query_operation(self, query_id):
        return False


async def resolver(authorization):
    if authorization == "Bearer uno":
        return {"id": 1}
    if authorization == "Bearer dos":
        return {"id": 2}
    return None


def build_client(db):
    app = FastAPI()
    app.add_middleware(QueryRecoveryMiddleware, db=db, resolve_user=resolver)

    @app.post("/api/familiares/texto")
    async def familiares():
        return JSONResponse({"ok": True, "dato": "privado"})

    @app.post("/api/otra/ruta")
    async def otra():
        return JSONResponse({"ok": False})

    return TestClient(app)


def test_clasificacion_de_rutas_recuperables():
    assert es_ruta_recuperable("/api/familiares/texto", "POST")
    assert es_ruta_recuperable("/api/dni/12345678", "GET")
    assert not es_ruta_recuperable("/api/purchases/", "POST")
    assert not es_ruta_recuperable("/api/admin/purchases/12/approve", "PUT")
    assert not es_ruta_recuperable("/api/familiares/texto", "DELETE")


def test_respuesta_no_vacia_y_cache_por_usuario():
    db = FakeDB()
    client = build_client(db)
    qid = str(uuid.uuid4())
    headers = {"Authorization": "Bearer uno", "X-Query-Id": qid}

    r1 = client.post("/api/familiares/texto", headers=headers)
    assert r1.status_code == 200
    assert r1.json() == {"ok": True, "dato": "privado"}

    # Mismo dueño: se sirve el resultado guardado sin volver a ejecutar.
    r2 = client.post("/api/familiares/texto", headers=headers)
    assert r2.status_code == 200
    assert r2.json() == r1.json()

    # Otro usuario con el mismo UUID no ve el contenido.
    r3 = client.post("/api/familiares/texto", headers={
        "Authorization": "Bearer dos", "X-Query-Id": qid,
    })
    assert r3.status_code == 404
    assert "privado" not in r3.text


def test_sin_uuid_no_interviene_el_cache():
    db = FakeDB()
    client = build_client(db)
    r = client.post("/api/familiares/texto", headers={"Authorization": "Bearer uno"})
    assert r.status_code == 200
    assert db.filas == {}


def test_401_elimina_la_operacion_para_poder_reintentar():
    db = FakeDB()
    app = FastAPI()
    app.add_middleware(QueryRecoveryMiddleware, db=db, resolve_user=resolver)

    @app.post("/api/familiares/texto")
    async def protegido():
        return JSONResponse(status_code=401, content={"detail": "Token requerido"})

    client = TestClient(app)
    qid = str(uuid.uuid4())
    r = client.post("/api/familiares/texto", headers={
        "Authorization": "Bearer uno", "X-Query-Id": qid,
    })
    assert r.status_code == 401
    assert db.deleted == [qid]


def test_500_marca_fallida_y_no_congela_el_error():
    db = FakeDB()
    app = FastAPI()
    app.add_middleware(QueryRecoveryMiddleware, db=db, resolve_user=resolver)

    intentos = {"n": 0}

    @app.post("/api/familiares/texto")
    async def falla():
        intentos["n"] += 1
        return JSONResponse(status_code=500, content={"detail": "Fallo interno de prueba"})

    client = TestClient(app)
    qid = str(uuid.uuid4())
    headers = {"Authorization": "Bearer uno", "X-Query-Id": qid}

    r1 = client.post("/api/familiares/texto", headers=headers)
    assert r1.status_code == 500
    assert r1.json()["detail"] == "Fallo interno de prueba"
    assert db.filas[qid]["status"] == "failed"

    # Reintentar el mismo UUID no devuelve otra vez el 500 congelado ni
    # vuelve a ejecutar el endpoint; informa que la operación falló.
    r2 = client.post("/api/familiares/texto", headers=headers)
    assert r2.status_code == 409
    assert "no se pudo completar" in r2.text
    assert intentos["n"] == 1


# ── No re-ejecutar mientras la primera petición sigue viva ───────────────────
# Regresión: un `asyncio.Lock` guardaba el estado "en curso" en la MISMA tarea,
# así que la segunda petición con el mismo X-Query-Id (doble clic, reintento
# automático del cliente, React StrictMode) volvía a ejecutar el endpoint. Para
# rutas de consulta eso significa consultar y descontar créditos dos veces: el
# endpoint devuelve 200 y deja el resultado guardado, y la segunda ejecución
# responde "no cobrado" aunque el bot ya se ejecutó.

def test_doble_peticion_simultanea_ejecuta_el_endpoint_una_sola_vez():
    import threading
    import time

    db = FakeDB()
    app = FastAPI()
    app.add_middleware(QueryRecoveryMiddleware, db=db, resolve_user=resolver)

    ejecuciones = {"n": 0}
    liberar = threading.Event()

    @app.post("/api/familiares/texto")
    async def lenta():
        ejecuciones["n"] += 1
        liberar.wait(5)
        return JSONResponse({"ok": True, "n": ejecuciones["n"]})

    client = TestClient(app)
    qid = str(uuid.uuid4())
    headers = {"Authorization": "Bearer uno", "X-Query-Id": qid}
    respuestas = {}

    def primera():
        respuestas["primera"] = client.post("/api/familiares/texto", headers=headers)

    hilo = threading.Thread(target=primera)
    hilo.start()
    time.sleep(0.3)
    # Llega la duplicada mientras la primera sigue ejecutándose.
    segunda = client.post("/api/familiares/texto", headers=headers)
    liberar.set()
    hilo.join(10)

    assert ejecuciones["n"] == 1, "el endpoint se ejecutó dos veces con el mismo X-Query-Id"
    assert respuestas["primera"].status_code == 200
    # La duplicada nunca re-ejecuta: o espera y recibe el mismo resultado, o
    # recibe 202 para que el cliente siga esperando.
    if segunda.status_code == 200:
        assert segunda.json() == respuestas["primera"].json()
    else:
        assert segunda.status_code == 202
        assert segunda.json()["code"] == "QUERY_IN_PROGRESS"
