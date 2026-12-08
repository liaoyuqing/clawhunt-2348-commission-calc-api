# clawhunt-2348 一键复跑（Windows PowerShell 5.1 / 7 均可）。
#
# 用法：
#   $env:COMMISSION_TEST_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME"
#   ./run-checks.ps1
#
# 不内置任何口令：连接串只从环境变量读取。
#
# 本文件必须存为 UTF-8 with BOM + CRLF：Windows PowerShell 5.1 对无 BOM 文件按系统
# ANSI 代码页解析，中文文案会破坏字符串终止符（The string is missing the terminator）。
# 仓库根的 .gitattributes 已用 *.ps1 text eol=crlf 固定换行符。

$ErrorActionPreference = "Stop"

Set-Location -Path $PSScriptRoot

if (-not $env:COMMISSION_TEST_DATABASE_URL) {
    [Console]::Error.WriteLine("请先设置 COMMISSION_TEST_DATABASE_URL")
    exit 2
}

$venv = Join-Path $PSScriptRoot ".venv"
$py = Join-Path $venv "Scripts\python.exe"

# 解析 Python 解释器：优先 uv，其次 py 启动器，最后 PATH 里的 python/python3。
# 不直接依赖 "python" 一定在 PATH 上（Windows 上常见只有 py 启动器）。
$uv = Get-Command uv -ErrorAction SilentlyContinue
$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
$python3Cmd = Get-Command python3 -ErrorAction SilentlyContinue

# 跑外部命令：临时把 ErrorActionPreference 降为 Continue。
# 原因：PS 5.1 下把原生命令的 stderr 用 2>&1 并入管道时，会把 stderr 变成错误记录，
# 在 ErrorActionPreference=Stop 下直接终止脚本（pytest 的 DeprecationWarning 就会触发）。
# 退出码统一用 $LASTEXITCODE 判断，不靠异常。
function Invoke-Native {
    param(
        [string]$Exe,
        [string[]]$ExeArgs,
        [string]$LogPath = ""
    )
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($LogPath) {
            & $Exe @ExeArgs 2>&1 | Tee-Object -FilePath $LogPath
        } else {
            & $Exe @ExeArgs
        }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($code -ne 0) { exit $code }
}

Write-Host "== 1/5 创建虚拟环境 =="
if (-not (Test-Path $py)) {
    if ($uv) {
        Invoke-Native -Exe $uv.Source -ExeArgs @("venv", $venv, "--python", "3.11", "--seed")
    } elseif ($pyLauncher) {
        Invoke-Native -Exe $pyLauncher.Source -ExeArgs @("-3.11", "-m", "venv", $venv)
    } elseif ($pythonCmd) {
        Invoke-Native -Exe $pythonCmd.Source -ExeArgs @("-m", "venv", $venv)
    } elseif ($python3Cmd) {
        Invoke-Native -Exe $python3Cmd.Source -ExeArgs @("-m", "venv", $venv)
    } else {
        [Console]::Error.WriteLine("找不到 Python：请安装 Python 3.11+ 或 uv 后重试")
        exit 2
    }
}

Write-Host "== 2/5 安装依赖 =="
if ($uv) {
    Invoke-Native -Exe $uv.Source -ExeArgs @("pip", "install", "--python", $py, "-r", "requirements.txt")
} else {
    Invoke-Native -Exe $py -ExeArgs @("-m", "pip", "install", "--upgrade", "pip")
    Invoke-Native -Exe $py -ExeArgs @("-m", "pip", "install", "-r", "requirements.txt")
}

Write-Host "== 3/5 执行数据库迁移 =="
$env:COMMISSION_DATABASE_URL = $env:COMMISSION_TEST_DATABASE_URL
Invoke-Native -Exe $py -ExeArgs @("-m", "alembic", "upgrade", "head")

Write-Host "== 4/5 跑测试 =="
New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot "docs\checks") | Out-Null
Invoke-Native -Exe $py -ExeArgs @("-m", "pytest", "-v") -LogPath (Join-Path $PSScriptRoot "docs\checks\pytest.log")

Write-Host "== 5/5 生成验收状态表 =="
Invoke-Native -Exe $py -ExeArgs @("tools\ac_states.py") -LogPath (Join-Path $PSScriptRoot "docs\checks\ac-states.log")

Write-Host "== 6/6 脱敏日志中的本机路径 =="
Invoke-Native -Exe $py -ExeArgs @("tools\sanitize_logs.py", "docs\checks\pytest.log", "docs\checks\ac-states.log")

Write-Host "全部通过。"
