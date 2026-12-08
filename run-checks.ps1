# clawhunt-2348 一键复跑（Windows PowerShell）。
#
# 用法：
#   $env:COMMISSION_TEST_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME"
#   ./run-checks.ps1
#
# 不内置任何口令：连接串只从环境变量读取。
$ErrorActionPreference = "Stop"

Set-Location -Path $PSScriptRoot

if (-not $env:COMMISSION_TEST_DATABASE_URL) {
    Write-Error "请先设置 COMMISSION_TEST_DATABASE_URL"
    exit 2
}

$venv = Join-Path $PSScriptRoot ".venv"
$py = Join-Path $venv "Scripts\python.exe"
$uv = Get-Command uv -ErrorAction SilentlyContinue

Write-Host "== 1/5 创建虚拟环境 =="
if (-not (Test-Path $venv)) {
    if ($uv) {
        & uv venv $venv --python 3.11 --seed
    } else {
        python -m venv $venv
    }
}

Write-Host "== 2/5 安装依赖 =="
if ($uv) {
    & uv pip install --python $py -r requirements.txt
} else {
    & $py -m pip install --upgrade pip
    & $py -m pip install -r requirements.txt
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "== 3/5 执行数据库迁移 =="
$env:COMMISSION_DATABASE_URL = $env:COMMISSION_TEST_DATABASE_URL
& $py -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "== 4/5 跑测试 =="
New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot "docs\checks") | Out-Null
& $py -m pytest -v 2>&1 | Tee-Object -FilePath (Join-Path $PSScriptRoot "docs\checks\pytest.log")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "== 5/5 生成验收状态表 =="
& $py tools\ac_states.py 2>&1 | Tee-Object -FilePath (Join-Path $PSScriptRoot "docs\checks\ac-states.log")

Write-Host "== 6/6 脱敏日志中的本机路径 =="
& $py tools\sanitize_logs.py docs\checks\pytest.log docs\checks\ac-states.log
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "全部通过。"
