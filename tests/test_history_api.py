"""历史查询接口：游标分页、权限码、include_merged、租户隔离、错误信封。"""
from __future__ import annotations

import uuid

from tests.support import principal


def _create(client, headers, name="历史查询企业", **extra):
    response = client.post("/api/crm/companies", json={"name": name, **extra}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _add_updates(client, headers, company_id: str, count: int) -> None:
    for index in range(count):
        response = client.patch(
            f"/api/crm/companies/{company_id}",
            json={"name": f"历史查询企业-{index:02d}", "reason": f"第 {index} 次更名"},
            headers=headers,
        )
        assert response.status_code == 200, response.text


def test_default_limit_is_20_and_max_is_100(client, headers) -> None:
    company = _create(client, headers)
    _add_updates(client, headers, company["id"], 25)

    first_page = client.get(f"/api/crm/companies/{company['id']}/history", headers=headers)
    assert first_page.status_code == 200
    body = first_page.json()
    assert body["success"] is True and body["error"] is None
    data = body["data"]
    assert data["limit"] == 20
    assert len(data["items"]) == 20
    assert data["has_more"] is True
    assert data["next_cursor"]

    full = client.get(f"/api/crm/companies/{company['id']}/history?limit=100", headers=headers).json()["data"]
    assert len(full["items"]) == 26
    assert full["has_more"] is False
    assert full["next_cursor"] is None


def test_limit_validation(client, headers) -> None:
    company = _create(client, headers)
    for bad in ("limit=101", "limit=0", "limit=-3", "limit=abc"):
        response = client.get(f"/api/crm/companies/{company['id']}/history?{bad}", headers=headers)
        assert response.status_code == 422, bad
        assert response.json()["success"] is False
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_cursor_pagination_walks_all_rows_without_duplicates(client, headers) -> None:
    company = _create(client, headers)
    _add_updates(client, headers, company["id"], 12)
    total = 13

    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        url = f"/api/crm/companies/{company['id']}/history?limit=5"
        if cursor:
            url += f"&cursor={cursor}"
        data = client.get(url, headers=headers).json()["data"]
        seen.extend(item["id"] for item in data["items"])
        pages += 1
        cursor = data["next_cursor"]
        if not cursor:
            break
        assert pages < 10, "翻页未终止"

    assert pages == 3
    assert len(seen) == total
    assert len(set(seen)) == total


def test_invalid_cursor_returns_422(client, headers) -> None:
    company = _create(client, headers)
    response = client.get(
        f"/api/crm/companies/{company['id']}/history?cursor=not-a-cursor", headers=headers
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CURSOR_INVALID"


def test_permission_and_identity_errors(client, headers) -> None:
    company = _create(client, headers)
    no_permission = {key: value for key, value in headers.items() if key != "X-Permissions"}
    no_permission["X-Permissions"] = "crm.company.write"

    forbidden = client.get(f"/api/crm/companies/{company['id']}/history", headers=no_permission)
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "FORBIDDEN"

    unauthenticated = client.get(f"/api/crm/companies/{company['id']}/history")
    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["error"]["code"] == "UNAUTHENTICATED"

    wildcard = dict(no_permission)
    wildcard["X-Permissions"] = "crm.*"
    assert client.get(f"/api/crm/companies/{company['id']}/history", headers=wildcard).status_code == 200


def test_cross_org_company_is_404(client, headers, org_id) -> None:
    company = _create(client, headers)
    other_org = dict(headers)
    other_org["X-Org-Id"] = str(uuid.uuid4())

    response = client.get(f"/api/crm/companies/{company['id']}/history", headers=other_org)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_unknown_company_is_404(client, headers) -> None:
    response = client.get(f"/api/crm/companies/{uuid.uuid4()}/history", headers=headers)
    assert response.status_code == 404


def test_include_merged_aggregates_sources(client, headers) -> None:
    target = _create(client, headers, name="存续企业A")
    source = _create(client, headers, name="被并企业B")

    merged = client.post(
        f"/api/crm/companies/{source['id']}/merge",
        json={"target_company_id": target["id"], "reason": "历史聚合演示"},
        headers=headers,
    )
    assert merged.status_code == 200, merged.text
    operation_id = merged.json()["data"]["operation_id"]

    without_merged = client.get(
        f"/api/crm/companies/{target['id']}/history?include_merged=false", headers=headers
    ).json()["data"]
    with_merged = client.get(
        f"/api/crm/companies/{target['id']}/history?include_merged=true", headers=headers
    ).json()["data"]

    assert without_merged["object_ids"] == [target["id"]]
    assert {item["object_id"] for item in without_merged["items"]} == {target["id"]}
    assert set(with_merged["object_ids"]) == {target["id"], source["id"]}
    assert {item["object_id"] for item in with_merged["items"]} == {target["id"], source["id"]}
    assert len(with_merged["items"]) > len(without_merged["items"])
    assert operation_id in {item["operation_id"] for item in with_merged["items"]}


def test_item_shape_and_ordering(client, headers) -> None:
    company = _create(client, headers)
    _add_updates(client, headers, company["id"], 2)

    data = client.get(
        f"/api/crm/companies/{company['id']}/history?include_merged=false", headers=headers
    ).json()["data"]
    item = data["items"][0]
    assert set(item) >= {
        "id",
        "org_id",
        "object_type",
        "object_id",
        "action",
        "changes",
        "actor_id",
        "actor_type",
        "request_id",
        "operation_id",
        "reason",
        "created_at",
    }
    assert item["object_type"] == "company"
    assert item["actor_type"] == "user"
    assert item["changes"]["name"]["new"].startswith("历史查询企业-")
    timestamps = [row["created_at"] for row in data["items"]]
    assert timestamps == sorted(timestamps, reverse=True)


def test_create_validation_errors(client, headers) -> None:
    blank = client.post("/api/crm/companies", json={"name": "   "}, headers=headers)
    assert blank.status_code == 422
    assert blank.json()["error"]["code"] == "VALIDATION_ERROR"

    extra_field = client.post(
        "/api/crm/companies", json={"name": "合法名称", "unknown_field": 1}, headers=headers
    )
    assert extra_field.status_code == 422

    bad_health = client.post(
        "/api/crm/companies", json={"name": "合法名称", "health_score": 140}, headers=headers
    )
    assert bad_health.status_code == 422
