# 一键重新生成 evidence/ 下的三份主证据（pytest / 迁移三步 / HTTP 演示）。
# 应用角色 ACL 自检由 scripts/harden_append_only.sql 单独生成（见 README「只追加与防篡改」）。
# 用法：
#   $env:DATABASE_URL = "postgresql+psycopg://postgres@127.0.0.1:5541/clawhunt_2878"
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_evidence.ps1
param(
    [string]$DatabaseUrl = $env:DATABASE_URL
)

# 说明：原生命令会把警告写 stderr；这里统一交给 cmd /c 合并 2>&1，避免 PowerShell 把
# stderr 当成 NativeCommandError 混进「原始输出」。退出码显式检查。
$ErrorActionPreference = 'Continue'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

if (-not $DatabaseUrl) { throw 'DATABASE_URL 未设置（指向一个可清空的 PostgreSQL 16 库）' }
$env:DATABASE_URL = $DatabaseUrl
$env:APP_ENV = 'test'
$env:PYTHONIOENCODING = 'utf-8'

$python = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }
$quotedPython = '"' + $python + '"'

Write-Host "解释器: $python"
Write-Host "数据库: $DatabaseUrl"

$evidence = Join-Path $repo 'evidence'
New-Item -ItemType Directory -Force -Path $evidence | Out-Null

function Invoke-Logged {
    param(
        [string]$LogPath,
        [string]$Title,
        [string]$CommandLine
    )
    Add-Content -Path $LogPath -Value "`n### $Title" -Encoding utf8
    Add-Content -Path $LogPath -Value "命令: $CommandLine" -Encoding utf8
    $output = & cmd /c "$CommandLine 2>&1"
    $code = $LASTEXITCODE
    if ($null -eq $code) { $code = 0 }
    if ($output) { $output | Out-File -FilePath $LogPath -Append -Encoding utf8 }
    Add-Content -Path $LogPath -Value "EXITCODE=$code" -Encoding utf8
    Write-Host ("[{0}] exit={1}" -f $Title, $code)
    return $code
}

$codes = @()

# ── 1) pytest 原始输出 ────────────────────────────────────────────────────
$pytestLog = Join-Path $evidence 'pytest.log'
$header = @(
    '# pytest 原始输出（由 scripts/run_evidence.ps1 生成）',
    "时间: $(Get-Date -Format o)",
    "数据库: $DatabaseUrl",
    "解释器: $python",
    "PowerShell: $($PSVersionTable.PSVersion)",
    '# 说明：conftest 会清库并从 Alembic 迁移建表，测试跑在迁移产物上。',
    ''
) -join "`n"
Set-Content -Path $pytestLog -Value $header -Encoding utf8
$codes += Invoke-Logged $pytestLog 'pytest -v' "$quotedPython -m pytest -v -p no:randomly"

# ── 2) 迁移三步：upgrade / downgrade / upgrade ────────────────────────────
$migrationLog = Join-Path $evidence 'migration_cycle.log'
$header = @(
    '# Alembic 迁移三步实跑（由 scripts/run_evidence.ps1 生成）',
    "时间: $(Get-Date -Format o)",
    "数据库: $DatabaseUrl",
    "解释器: $python",
    '# 步骤：归零 -> upgrade head -> 结构快照 -> downgrade base -> 结构快照 -> upgrade head -> 结构快照',
    ''
) -join "`n"
Set-Content -Path $migrationLog -Value $header -Encoding utf8

$codes += Invoke-Logged $migrationLog '0) 归零 alembic downgrade base' "$quotedPython -m alembic downgrade base"
$codes += Invoke-Logged $migrationLog '0) 归零后的结构快照（crm_change_log 应为不存在）' "$quotedPython scripts/inspect_schema.py"
$codes += Invoke-Logged $migrationLog '1) alembic upgrade head' "$quotedPython -m alembic upgrade head"
$codes += Invoke-Logged $migrationLog '1) upgrade 后的结构快照（列/索引/触发器/CHECK）' "$quotedPython scripts/inspect_schema.py"
$codes += Invoke-Logged $migrationLog '2) alembic downgrade base' "$quotedPython -m alembic downgrade base"
$codes += Invoke-Logged $migrationLog '2) downgrade 后的结构快照（应为不存在）' "$quotedPython scripts/inspect_schema.py"
$codes += Invoke-Logged $migrationLog '3) 再次 alembic upgrade head' "$quotedPython -m alembic upgrade head"
$codes += Invoke-Logged $migrationLog '3) 再次 upgrade 后的结构快照' "$quotedPython scripts/inspect_schema.py"
$codes += Invoke-Logged $migrationLog '4) alembic current' "$quotedPython -m alembic current"
$codes += Invoke-Logged $migrationLog '4) alembic heads' "$quotedPython -m alembic heads"

# ── 3) HTTP 演示（真实 uvicorn + 真实 PostgreSQL） ────────────────────────
$httpLog = Join-Path $evidence 'http_demo.log'
$header = @(
    '# HTTP 演示实跑（由 scripts/run_evidence.ps1 生成）',
    "时间: $(Get-Date -Format o)",
    "数据库: $DatabaseUrl",
    "解释器: $python",
    '# 命令：python scripts/demo_http.py --reset',
    ''
) -join "`n"
Set-Content -Path $httpLog -Value $header -Encoding utf8
$codes += Invoke-Logged $httpLog 'HTTP 演示' "$quotedPython scripts/demo_http.py --reset"

# ── 汇总 ──────────────────────────────────────────────────────────────────
$failed = $codes | Where-Object { $_ -ne 0 }
Write-Host ""
if ($failed) {
    Write-Host "存在失败步骤：$($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "全部证据命令退出码为 0（不等于自报测试通过，请直接看日志内容）。" -ForegroundColor Green
exit 0
