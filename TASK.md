# 任务 #2878 · 【S2-CRM-041】会员空间平台 · 通用变更历史表与写入函数

本仓库为该工单的交付物：`crm_change_log` 迁移与只追加触发器、`crm/history/recorder.py` 写入函数、
企业对象接入、历史查询接口、pytest 用例、README（写入函数签名与注册方法）。

## 验收标准

1. 对 `crm_change_log` 执行 UPDATE 或 DELETE 被触发器拒绝（测试断言）。
2. 业务更新抛异常回滚后，`crm_change_log` 中没有对应记录（测试断言）。
3. 只改 `name` 时历史记录的 `changes` 只含 `name` 一个键（测试断言）。
4. `health_score` 从 60 变到 65 不记录、从 60 变到 72 记录（测试断言）。

逐条对应的用例见 `tests/test_ac1_append_only.py`、`tests/test_ac2_transaction.py`、
`tests/test_ac3_diff.py`、`tests/test_ac4_health_delta.py`；实跑记录见 `evidence/`。

## 本单范围

- 表：`crm_change_log`（13 列，只追加，索引 `(org_id, object_type, object_id, created_at DESC)`）。
- 写入函数：`record_change(session, object_type, object_id, action, before, after, actor, reason=None, operation_id=None)`。
- 注册表：8 个 CRM 对象各自注册跟踪字段；公司跟踪 name、short_name、uscc、industry_code、
  lifecycle_status、owner_user_id、staff_size、health_score。
- 企业接入：创建、更新、删除、恢复、生命周期流转、合并都写历史；health_score 变化小于
  `CRM_HEALTH_LOG_MIN_DELTA`（默认 10）时静默。
- 查询接口：`GET /api/crm/companies/{id}/history`，游标分页（默认 20、最大 100），
  `include_merged=true` 聚合已并入企业的历史，权限码 `crm.company.read`。

依赖 S2-IAM 用接口桩（`app/iam/stub.py`，请求头传身份与权限码），对接点见 README「对接点」。
