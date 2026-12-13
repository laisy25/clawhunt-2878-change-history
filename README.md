# CRM 通用变更历史（S2-CRM-041）

[![ci](https://github.com/laisy25/clawhunt-2878-change-history/actions/workflows/ci.yml/badge.svg)](https://github.com/laisy25/clawhunt-2878-change-history/actions/workflows/ci.yml)

给 CRM 建一张只追加的变更历史表 `crm_change_log`，配一个按「对象注册表」计算差异的写入函数
`crm/history/recorder.py::record_change`，先把企业（company）接进来，并提供带游标分页的历史查询接口
`GET /api/crm/companies/{id}/history`。其余 7 类对象（contact / membership / interaction / lead /
opportunity / contract / payment_plan）已注册默认跟踪字段，各自的业务代码直接调用同一个写入函数即可。

- 技术栈：Python 3.11+（实测 3.14）、FastAPI、SQLAlchemy 2、Alembic、PostgreSQL 16（实测 16.9）
- 统一响应信封：`{"success": bool, "data": ..., "error": {"code", "message"} | null}`
- 数据全部为虚构测试数据，不含任何真实个人信息或企业信息

## 目录

```
app/
  main.py                   应用装配：请求 id 中间件、异常处理器、路由挂载
  core/envelope.py          统一信封与 AppError
  core/settings.py          配置只从环境变量读取（DATABASE_URL / CRM_HEALTH_LOG_MIN_DELTA）
  core/db.py                Base、TimestampMixin、请求级会话（成功 commit / 异常 rollback）
  core/patterns.py          游标编解码、手机号/邮箱/姓名脱敏
  core/context.py           request_id 上下文（一次请求内的历史行共用）
  iam/stub.py               S2-IAM 接口桩：X-User-Id / X-Org-Id / X-Permissions
crm/
  models/change_log.py      crm_change_log ORM（13 列 + CHECK + 索引）
  models/company.py         crm_company（本单接入的最小主档，含合并血缘）
  history/registry.py       注册表：跟踪字段、脱敏规则、数值抖动阈值、差异计算
  history/definitions.py    8 个对象的字段注册
  history/recorder.py       record_change（本单核心写入函数）
  history/query.py          历史查询：游标分页 + include_merged 递归血缘
  companies/service.py      企业写操作：创建/更新/删除/恢复/流转/合并，逐笔写历史
  companies/api.py          企业 HTTP 接口（含历史查询）
  companies/schemas.py      请求体校验
migrations/versions/20261213_0001_crm_change_log.py
                            建表 + 索引 + 只追加触发器 + 权限收口
tests/                      70 条 pytest（真实 PostgreSQL 16 + Alembic 迁移建库）
scripts/run_evidence.ps1    一键重跑三份主证据（pytest / 迁移 / HTTP）
scripts/demo_http.py        真实 uvicorn 的 HTTP 演示
scripts/inspect_schema.py   打印迁移产物（列/索引/触发器/CHECK/ACL）
scripts/harden_append_only.sql  DBA 收口应用角色权限的脚本
evidence/                   pytest.log / migration_cycle.log / http_demo.log / append_only_acl.log
```

## 快速开始

```bash
# 1) 起 PostgreSQL 16（或自备实例，改 DATABASE_URL 即可）
docker compose up -d

# 2) 依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"     # Windows
# source .venv/bin/activate && pip install -e ".[test]"    # macOS/Linux

# 3) 环境变量（见 .env.example）
export DATABASE_URL="postgresql+psycopg://postgres:postgres@127.0.0.1:5541/crm"
export CRM_HEALTH_LOG_MIN_DELTA=10

# 4) 迁移（建表 + 索引 + 只追加触发器）
python -m alembic upgrade head

# 5) 起服务
python -m uvicorn app.main:app --host 127.0.0.1 --port 8020

# 6) 查历史（IAM 桩用请求头传身份与权限码）
curl -H "X-User-Id: 11111111-1111-4111-8111-111111111111" \
     -H "X-Org-Id: 22222222-2222-4222-8222-222222222222" \
     -H "X-Permissions: crm.company.read" \
     "http://127.0.0.1:8020/api/crm/companies/<company-uuid>/history?limit=20&include_merged=true"
```

## 测试

```bash
# 测试库与开发库分开；首次执行需创建，pytest 会清空这个库。
docker compose exec postgres createdb -U postgres clawhunt_2878
export DATABASE_URL="postgresql+psycopg://postgres@127.0.0.1:5541/clawhunt_2878"
python -m pytest -v
```

`tests/conftest.py` 每次会话先清空 `crm_change_log / crm_company / alembic_version`，再执行
`alembic upgrade head` —— 测试跑的是**迁移产物**，不是 `Base.metadata.create_all` 的结果，所以触发器、
CHECK、索引都在被测范围内。测试库会被清空，别指向有数据的库。

跑完看 `evidence/pytest.log`（原始输出）与 `evidence/migration_cycle.log`（迁移三步）。
重新生成三份主证据（pytest / 迁移 / HTTP）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_evidence.ps1
```

应用角色 ACL 证据单独生成（见 `evidence/append_only_acl.log`）：

```bash
psql "$DATABASE_URL" -f scripts/harden_append_only.sql
```

## 写入函数

```python
from crm.history.recorder import Actor, record_change

record_change(
    session,                     # 调用方事务里的 Session；本函数不 commit
    object_type="company",       # 注册表里的对象类型
    object_id=company.id,        # UUID
    action="update",             # create/update/delete/restore/merge/split/status_change/event
    before=before_snapshot,      # 变更前快照 dict（create 传 None）
    after=after_snapshot,        # 变更后快照 dict（delete 传 None）
    actor=Actor(id=user_id, type="user", request_id="req-1"),
    reason="工商更名",            # 可选
    operation_id=operation_id,   # 可选：同一次合并/拆分涉及多行时共用
)
```

行为约定：

- **只追加**：不提供 update/delete 历史的入口，DB 层触发器再兜一道。
- **同事务**：函数内只 `add + flush`，不 commit；业务异常回滚时历史行一起回滚。
- **只记真正变化的字段**：`changes = {"字段": {"old": ..., "new": ...}}`；`update` 无实质变化时返回
  `None`、不落行（health_score 抖动就是靠这条规则静默）。
- **按动作区分 `changes`**：`create` 记录创建时非空字段（old=null）；`delete/restore/merge/split`
  的字段差异通常为空对象 `{}`，事件本身由 `action` + `reason` + `operation_id` 表达。
- **租户定位**：`org_id` 从 before/after 快照取，缺失直接 422；`site_id` 可空。
- **请求链路**：`actor.request_id` 优先，其次取当前 HTTP 请求的 `request_id`（中间件生成或透传
  `X-Request-Id`），同一请求写下的历史行可据此串起来。`request_id` 超过 64 字符会截断到 64，
  避免超过 `crm_change_log.request_id` 列宽导致写接口 500。

### 新增/调整对象的跟踪字段

```python
from crm.history.registry import FieldRule, registry

# 8 个内置对象已在 crm/history/definitions.py 注册；新对象或覆盖用 register
registry.register(
    "contract",                          # 必须是枚举里的 8 类之一
    [
        "status",                        # 普通字段：原值入 changes
        FieldRule("amount_cents"),       # 金额单位是分
        FieldRule("signed_at"),
        FieldRule("signer_phone", mask="phone"),   # 落库前脱敏；比较差异仍用原值
    ],
    replace=True,                        # 已注册时必须显式覆盖
)
```

`FieldRule` 还支持数值抖动阈值：`FieldRule("health_score", min_delta_env="CRM_HEALTH_LOG_MIN_DELTA",
default_min_delta=10)`，阈值每次调用实时读环境变量。company 的 8 个字段注册见
`crm/history/definitions.py`。

## 只追加与防篡改

三道防线，前两道在本仓库的迁移/代码里，第三道由 DBA 落地：

1. **触发器（迁移创建）**：`crm_change_log` 上 `BEFORE UPDATE / DELETE / TRUNCATE ... FOR EACH STATEMENT`
   统一 `RAISE EXCEPTION ... ERRCODE '42501'`。语句级触发器的好处是 `UPDATE ... WHERE false` 这种零行
   更新也会被拒；表 owner / superuser 同样拦得住，除非显式 `DISABLE TRIGGER`。
2. **表级授权（迁移 + DBA）**：迁移里已 `REVOKE UPDATE, DELETE, TRUNCATE ... FROM PUBLIC`；生产上应用
   连接串应使用独立角色，按 `scripts/harden_append_only.sql` 只授 `SELECT, INSERT`：
   ```sql
   GRANT SELECT, INSERT ON TABLE crm_change_log TO crm_app;
   REVOKE UPDATE, DELETE, TRUNCATE ON TABLE crm_change_log FROM crm_app;
   ```
3. **运维纪律**：维护窗口确需清理时，DBA 显式 `ALTER TABLE crm_change_log DISABLE TRIGGER USER`，
   操作完立即 `ENABLE TRIGGER USER`；应用角色不给表 owner、不给 DDL 权限。测试里的 `reset_tables`
   演示的正是这个受控动作。

CHECK 约束同时把 `object_type / action / actor_type` 的取值锁死在枚举内，`changes` 必须是 JSON 对象，
避免脏数据从 SQL 侧绕过应用层。

## 查询接口

`GET /api/crm/companies/{company_id}/history`

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `limit` | int | 20 | 1..100，超出返回 422 |
| `cursor` | str | 无 | 上一页响应里的 `next_cursor` |
| `include_merged` | bool | false | true 时一并返回「已并入本企业」的企业历史（递归血缘） |

响应 `data`：

```json
{
  "company_id": "...",
  "include_merged": false,
  "object_ids": ["..."],
  "limit": 20,
  "items": [
    {
      "id": "...", "org_id": "...", "site_id": null,
      "object_type": "company", "object_id": "...",
      "action": "update",
      "changes": {"name": {"old": "旧名", "new": "新名"}},
      "actor_id": "...", "actor_type": "user",
      "request_id": "...", "operation_id": null,
      "reason": "工商更名",
      "created_at": "2026-12-13T13:41:58.245985+00:00"
    }
  ],
  "next_cursor": "WyI...",
  "has_more": true
}
```

错误码：401 `UNAUTHENTICATED`（缺 `X-User-Id`）、403 `FORBIDDEN`（缺 `crm.company.read`）、
404 `NOT_FOUND`（不存在或跨租户）、409 `INVALID_STATE`（删除/恢复/合并的状态冲突）、
422 `VALIDATION_ERROR` / `CURSOR_INVALID` /
`IDENTITY_ORG_REQUIRED`（缺 `X-Org-Id` 数据范围）、500 `INTERNAL_ERROR`（未预期异常，仍走统一信封）。

数据范围是硬要求：企业接口（读和写）没有 `X-Org-Id` 一律 422 `IDENTITY_ORG_REQUIRED`，
不会因为「没带组织」就退化成全租户可读；带了别的组织则一律 404，不泄露存在性。

更新接口（`PATCH`）对 `name / lifecycle_status` 显式传 `null` 会在请求校验阶段返回 422，
不会等到写库时抛 `IntegrityError` 变成 500。

企业写接口（同样逐笔写历史）：`POST /api/crm/companies`、`PATCH /api/crm/companies/{id}`、
`DELETE /api/crm/companies/{id}`、`POST /api/crm/companies/{id}/restore`、
`POST /api/crm/companies/{id}/status`、`POST /api/crm/companies/{id}/merge`（body 里给 `target_company_id`）。
写操作需要 `crm.company.write`，且必须带 `X-Org-Id`。状态约束：已并入其他企业的企业不能
`restore`（`INVALID_STATE` 409）；已删除企业不能作为 `merge` 源；已删除或已并入的企业不能作为
`merge` 目标。

## 对接点

- **S2-IAM（身份/角色/数据范围）**：本仓库用 `app/iam/stub.py` 的请求头桩，权限码固定为
  `crm.company.read / crm.company.write`。正式接入时只替换 `get_principal` 的实现（换取真实 token 解析），
  路由和权限码不变。其余 7 个对象接入时按同一模式加自己的权限码。
- **企业表来源**：`crm_company` 是按本单需要落的最小主档（含 8 个跟踪字段 + `merged_into_id/merged_at`
  合并血缘）。若依赖工单 S2-CRM-040 提供正式企业表，保证列名/类型一致即可，把 model 的 `__tablename__`
  指过去、迁移改为引用即可；`crm_change_log` 与写入函数不依赖具体表结构。
- **其他 7 个对象**：各自工单只需 `registry.register(object_type, [...])` + 在业务写路径调用
  `record_change`，查询侧复用 `fetch_history`（对象表若也有合并/拆分血缘，可仿 `include_merged` 做递归）。

## 已知限制

- 历史表不做分区；单表数据量到亿级时建议按 `created_at` 月分区并保留本单索引。
- `include_merged` 递归按 `merged_into_id` 单向血缘走，不处理「拆分」产生的多父关系。
- 变更历史只覆盖本仓库内经过 service 的写路径；绕过 service 直接写业务表的脚本不会留痕，需要靠
  DB 权限约束（业务表只授给应用角色，脚本走应用接口）。
- `changes` 中的旧值来自调用方传入的 `before` 快照，快照必须在修改 ORM 对象**之前**取；服务层已按此实现。
- IAM 桩只用于联调，不做签名/过期校验，不能直接用于生产。
