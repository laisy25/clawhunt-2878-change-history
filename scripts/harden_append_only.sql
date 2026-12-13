-- 数据库层第二道防线：应用角色只读 + 只追加，没有 UPDATE/DELETE/TRUNCATE。
-- 由 DBA 在业务库执行一次（应用连接串使用 crm_app 角色，而不是表 owner/superuser）。
--
--   psql "$DATABASE_URL" -f scripts/harden_append_only.sql
--
-- 说明：
-- 1) 表 owner / superuser 天然带全部权限，触发器仍会拦住它们；但生产上应用不该用 owner 连接。
-- 2) 应用角色必须能 LOGIN：本脚本默认创建/修正 crm_app 为 LOGIN；DBA 还需按部署方式
--    为其设置密码或证书（例如 ALTER ROLE crm_app PASSWORD '...'），不要在生产使用 trust。
-- 3) 若角色已存在，脚本只保证 LOGIN 与表权限；角色属性/密码由 DBA 按需调整。
-- 4) 维护窗口确实要清历史时，由 DBA 显式 DISABLE TRIGGER USER 后操作，操作完立即 ENABLE。

\set ON_ERROR_STOP on

-- 1) 应用角色（默认 crm_app，按需改脚本里的角色名）
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'crm_app') THEN
        CREATE ROLE crm_app LOGIN;
    END IF;
END
$$;
-- 已存在的角色可能建成了 NOLOGIN（旧版脚本），这里纠正。
ALTER ROLE crm_app LOGIN;

-- 2) 基础连接与 schema 使用权限
GRANT USAGE ON SCHEMA public TO crm_app;

-- 3) 业务表：可读写（软删除，不物理删）
GRANT SELECT, INSERT, UPDATE ON TABLE crm_company TO crm_app;

-- 4) 变更历史：只允许追加和查询
REVOKE ALL ON TABLE crm_change_log FROM crm_app;
GRANT SELECT, INSERT ON TABLE crm_change_log TO crm_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON TABLE crm_change_log FROM crm_app;

-- 5) 其他表/序列的默认权限（按实际库调整）
-- GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO crm_app;

-- 6) 自检：期望 UPDATE/DELETE/TRUNCATE 全部为 f，SELECT/INSERT 为 t
SELECT
    has_table_privilege('crm_app', 'crm_change_log', 'SELECT')   AS can_select,
    has_table_privilege('crm_app', 'crm_change_log', 'INSERT')   AS can_insert,
    has_table_privilege('crm_app', 'crm_change_log', 'UPDATE')   AS can_update,
    has_table_privilege('crm_app', 'crm_change_log', 'DELETE')   AS can_delete,
    has_table_privilege('crm_app', 'crm_change_log', 'TRUNCATE') AS can_truncate;
