"""统一信封与错误映射。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_health_envelope() -> None:
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body == {"success": True, "data": {"status": "ok", "env": body["data"]["env"]}, "error": None}


def test_unknown_path_is_enveloped() -> None:
    with TestClient(app) as client:
        response = client.get("/api/no-such-route")
    assert response.status_code == 404
    body = response.json()
    assert body["success"] is False
    assert body["data"] is None
    assert body["error"]["code"] == "NOT_FOUND"


def test_invalid_uuid_is_422_envelope(client, headers) -> None:
    response = client.get("/api/crm/companies/not-a-uuid/history", headers=headers)
    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "details" in body["error"]


def test_request_id_header_is_echoed_and_stored(client, headers) -> None:
    response = client.post(
        "/api/crm/companies",
        json={"name": "请求链路企业"},
        headers={**headers, "X-Request-Id": "req-envelope-1"},
    )
    assert response.status_code == 201
    assert response.headers["X-Request-Id"] == "req-envelope-1"

    company_id = response.json()["data"]["id"]
    history = client.get(f"/api/crm/companies/{company_id}/history", headers=headers).json()
    assert history["data"]["items"][0]["request_id"] == "req-envelope-1"


def test_generated_request_id_is_present(client, headers) -> None:
    response = client.get("/health", headers=headers)
    assert response.headers["X-Request-Id"]
