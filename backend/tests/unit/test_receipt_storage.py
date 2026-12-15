"""
Pruebas de privacidad y recuperación de comprobantes de pago.

Ejecutar desde backend/:
    python -m pytest tests/unit/test_receipt_storage.py -v

No usa la base de datos real ni servicios externos: sustituye el acceso a
datos y comprueba las rutas y cabeceras con TestClient.
"""

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.routing import Mount

import main

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z2S8AAAAASUVORK5CYII="
)


def test_static_receipts_are_not_public(tmp_path):
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    # El banner sigue un formato concreto ("banner_" + hash) para que el
    # prefijo "banner_" no haga público un comprobante cualquiera.
    (receipts / "banner_0efe0e27fcda429dbb98d920a72de182.png").write_bytes(PNG_1X1)
    (receipts / "banner_publico.png").write_bytes(PNG_1X1)
    (receipts / "comprobante_privado.png").write_bytes(PNG_1X1)
    app = Starlette(routes=[Mount("/static", app=main.ProtectedStaticFiles(directory=str(tmp_path)))])
    client = TestClient(app)

    assert client.get("/static/receipts/banner_0efe0e27fcda429dbb98d920a72de182.png").status_code == 200
    assert client.get("/static/receipts/banner_publico.png").status_code == 404
    assert client.get("/static/receipts/comprobante_privado.png").status_code == 404


def test_mime_is_detected_from_bytes_not_from_filename():
    assert main._mime_de_comprobante(PNG_1X1) == "image/png"
    assert main._mime_de_comprobante(b"no soy una imagen") is None


@pytest.mark.anyio
async def test_private_receipt_prefers_database_bytes(monkeypatch):
    async def fake_receipt(_purchase_id):
        return {"image_data": memoryview(PNG_1X1), "mime_type": "image/png", "receipt_image_url": None}

    monkeypatch.setattr(main.db, "get_purchase_receipt", fake_receipt)
    data, mime = await main._cargar_comprobante_privado(10)

    assert data == PNG_1X1
    assert mime == "image/png"


@pytest.mark.anyio
async def test_legacy_local_receipt_is_migrated_to_private_storage(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy.png"
    legacy.write_bytes(PNG_1X1)
    monkeypatch.setattr(main, "RECEIPTS_DIR", tmp_path)
    saved = {}

    async def fake_receipt(_purchase_id):
        return {"image_data": None, "mime_type": None, "receipt_image_url": "/api/static/receipts/legacy.png"}

    async def fake_save(purchase_id, data, mime, clear_legacy_url=False):
        saved.update({"purchase_id": purchase_id, "data": data, "mime": mime, "clear": clear_legacy_url})

    monkeypatch.setattr(main.db, "get_purchase_receipt", fake_receipt)
    monkeypatch.setattr(main.db, "save_purchase_receipt", fake_save)

    data, mime = await main._cargar_comprobante_privado(11)

    assert data == PNG_1X1
    assert mime == "image/png"
    assert saved == {"purchase_id": 11, "data": PNG_1X1, "mime": "image/png", "clear": True}


@pytest.mark.anyio
async def test_missing_or_traversal_receipt_returns_404(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "RECEIPTS_DIR", tmp_path)

    async def missing(_purchase_id):
        return {"image_data": None, "mime_type": None, "receipt_image_url": "/api/static/receipts/no-existe.png"}

    monkeypatch.setattr(main.db, "get_purchase_receipt", missing)
    with pytest.raises(HTTPException) as error:
        await main._cargar_comprobante_privado(12)
    assert error.value.status_code == 404

    async def traversal(_purchase_id):
        return {"image_data": None, "mime_type": None, "receipt_image_url": "/api/static/receipts/..%2Fsecreto.png"}

    monkeypatch.setattr(main.db, "get_purchase_receipt", traversal)
    with pytest.raises(HTTPException) as error:
        await main._cargar_comprobante_privado(13)
    assert error.value.status_code == 404


def test_receipt_endpoint_sets_private_headers(monkeypatch):
    async def fake_loader(_purchase_id):
        return PNG_1X1, "image/png"

    monkeypatch.setattr(main, "_cargar_comprobante_privado", fake_loader)
    main.app.dependency_overrides[main.get_current_admin] = lambda: {"id": 1, "is_admin": True}
    try:
        response = TestClient(main.app).get("/api/admin/purchases/10/receipt")
    finally:
        main.app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content == PNG_1X1
