"""回归用例（第一轮审改补）：租户数据范围缺失、NOT NULL 列显式 null、未预期异常的信封。

这三个场景都是审改时实跑暴露出来的：
- 不带 X-Org-Id 时读企业明细/历史曾返回 200（等于全租户可读，失败开放）；
- PATCH {"name": null} 曾直接抛 IntegrityError，返回纯文本 500，破坏统一信封；
- 未注册 Exception handler 时任何未预期异常都会漏出纯文本 500。
"""
from __future__ import annotations

import uuid


def _create(client, headers, name="范围回归企业"):
    response = client.post("/api/crm/companies", json={"name": name}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def test_history_requires_org_scope(client, headers) -> None:
    """缺 X-Org-Id 必须失败关闭，不能把别家企业的历史读出来。"""
    company = _create(client, headers)
    scoped = {key: value for key, value in headers.items() if key != "X-Org-Id"}

    response = client.get(f"/api/crm/companies/{company['id']}/history", headers=scoped)
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "IDENTITY_ORG_REQUIRED"
    assert body["data"] is None


def test_detail_requires_org_scope(client, headers) -> None:
    company = _create(client, headers)
    scoped = {key: value for key, value in headers.items() if key != "X-Org-Id"}

    response = client.get(f"/api/crm/companies/{company['id']}", headers=scoped)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "IDENTITY_ORG_REQUIRED"


def test_scope_still_sees_own_tenant(client, headers) -> None:
    """加了数据范围校验后，正常带 X-Org-Id 的读写不受影响。"""
    company = _create(client, headers)
    assert client.get(f"/api/crm/companies/{company['id']}", headers=headers).status_code == 200
    assert client.get(f"/api/crm/companies/{company['id']}/history", headers=headers).status_code == 200


def test_patch_explicit_null_name_is_422(client, headers) -> None:
    company = _create(client, headers)

    response = client.patch(
        f"/api/crm/companies/{company['id']}", json={"name": None}, headers=headers
    )
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"

    # 业务数据未被写坏
    detail = client.get(f"/api/crm/companies/{company['id']}", headers=headers).json()["data"]
    assert detail["name"] == "范围回归企业"


def test_patch_explicit_null_lifecycle_status_is_422(client, headers) -> None:
    company = _create(client, headers)

    response = client.patch(
        f"/api/crm/companies/{company['id']}",
        json={"lifecycle_status": None},
        headers=headers,
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_patch_whitespace_only_name_is_422(client, headers) -> None:
    """Create 已拒绝全空白 name；Update 也必须拒绝，不能把 '   ' 写进主档。"""
    company = _create(client, headers, name="空白名称回归企业")

    response = client.patch(
        f"/api/crm/companies/{company['id']}",
        json={"name": "   "},
        headers=headers,
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    detail = client.get(f"/api/crm/companies/{company['id']}", headers=headers).json()["data"]
    assert detail["name"] == "空白名称回归企业"


def test_unexpected_exception_returns_envelope(client, headers, monkeypatch) -> None:
    """未预期异常也要走统一信封，不能是纯文本 Internal Server Error。"""
    import crm.companies.api as api_module

    def boom(*args, **kwargs):
        raise RuntimeError("未预期异常回归")

    monkeypatch.setattr(api_module, "create_company", boom)

    response = client.post("/api/crm/companies", json={"name": "信封回归企业"}, headers=headers)
    assert response.status_code == 500, response.text
    body = response.json()
    assert body["success"] is False
    assert body["data"] is None
    assert body["error"]["code"] == "INTERNAL_ERROR"


def test_record_change_requires_org_in_snapshot() -> None:
    """写入函数缺 org_id 时 422，不能落一条无主历史。"""
    import pytest

    from app.core.envelope import AppError
    from crm.history.recorder import Actor, record_change

    with pytest.raises(AppError) as info:
        record_change(
            object(),  # 到 _org_and_site 就抛错，用不到 session
            "company",
            uuid.uuid4(),
            "update",
            {"name": "无租户"},
            {"name": "无租户2"},
            Actor(id=uuid.uuid4()),
        )
    assert info.value.code == "HISTORY_ORG_REQUIRED"
    assert info.value.status_code == 422
