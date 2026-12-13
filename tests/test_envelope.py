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


def test_long_request_id_is_truncated_instead_of_500(client, headers) -> None:
    """X-Request-Id 超过 request_id 列宽（64）时截断，不能让写接口 500。"""
    long_id = "req-" + "x" * 100

    response = client.post(
        "/api/crm/companies",
        json={"name": "长请求链路企业"},
        headers={**headers, "X-Request-Id": long_id},
    )
    assert response.status_code == 201, response.text
    assert response.headers["X-Request-Id"] == long_id[:64]

    company_id = response.json()["data"]["id"]
    history = client.get(f"/api/crm/companies/{company_id}/history", headers=headers).json()
    assert history["data"]["items"][0]["request_id"] == long_id[:64]


def test_request_id_at_column_limit_is_preserved(client, headers) -> None:
    request_id = "r" * 64
    response = client.post(
        "/api/crm/companies",
        json={"name": "请求链路边界企业"},
        headers={**headers, "X-Request-Id": request_id},
    )
    assert response.status_code == 201, response.text
    assert response.headers["X-Request-Id"] == request_id
    company_id = response.json()["data"]["id"]
    history = client.get(f"/api/crm/companies/{company_id}/history", headers=headers).json()
    assert history["data"]["items"][0]["request_id"] == request_id
