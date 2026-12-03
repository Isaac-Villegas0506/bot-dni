"""Regresión: el preflight debe aceptar X-Query-Id y los 429 deben llevar CORS."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from fastapi.testclient import TestClient


def _client():
    from main import app
    return TestClient(app)


def _preflight_headers():
    return {
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,content-type,x-query-id",
    }


def test_preflight_accepts_x_query_id():
    client = _client()
    for _ in range(3):
        res = client.options("/api/dni/00000000", headers=_preflight_headers())
        assert res.status_code == 200, res.text
        assert "x-query-id" in res.headers["access-control-allow-headers"].lower()


def test_rate_limit_429_keeps_cors_headers(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_SEARCH_MAX", "1")
    client = _client()
    headers = {
        "Origin": "http://localhost:5173",
        "X-Forwarded-For": "203.0.113.99",
    }
    first = client.post("/api/metadata", json={}, headers=headers)
    second = client.post("/api/metadata", json={}, headers=headers)
    assert first.status_code != 429
    assert second.status_code == 429
    assert second.headers.get("access-control-allow-origin") == "http://localhost:5173"