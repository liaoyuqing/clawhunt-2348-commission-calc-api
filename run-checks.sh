#!/usr/bin/env bash
# clawhunt-2348 一键复跑：建环境 -> 装依赖 -> 迁移 -> 跑用例 -> 出验收状态表。
#
# 用法：
#   export COMMISSION_TEST_DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME"
#   ./run-checks.sh
#
# 不内置任何口令：连接串只从环境变量读取。
set -euo pipefail

cd "$(dirname "$0")"

VENV_DIR="${VENV_DIR:-.venv}"

if [ -z "${COMMISSION_TEST_DATABASE_URL:-}" ]; then
  echo "ERROR: 请先设置 COMMISSION_TEST_DATABASE_URL" >&2
  exit 2
fi

# 优先用 uv（更快），没有则用标准库 venv；有 uv 时必须 --seed 才会带上 pip。
if command -v uv >/dev/null 2>&1; then
  USE_UV=1
else
  USE_UV=0
fi

echo "== 1/5 创建虚拟环境 =="
if [ ! -d "$VENV_DIR" ]; then
  if [ "$USE_UV" = "1" ]; then
    uv venv "$VENV_DIR" --python 3.11 --seed
  else
    python3 -m venv "$VENV_DIR"
  fi
fi
PY="$VENV_DIR/bin/python"

echo "== 2/5 安装依赖 =="
if [ "$USE_UV" = "1" ]; then
  uv pip install --python "$PY" -r requirements.txt
else
  "$PY" -m pip install --upgrade pip
  "$PY" -m pip install -r requirements.txt
fi

echo "== 3/5 执行数据库迁移 =="
COMMISSION_DATABASE_URL="$COMMISSION_TEST_DATABASE_URL" "$PY" -m alembic upgrade head

echo "== 4/5 跑测试 =="
mkdir -p docs/checks
COMMISSION_DATABASE_URL="$COMMISSION_TEST_DATABASE_URL" "$PY" -m pytest -v | tee docs/checks/pytest.log

echo "== 5/5 生成验收状态表 =="
COMMISSION_DATABASE_URL="$COMMISSION_TEST_DATABASE_URL" "$PY" tools/ac_states.py | tee docs/checks/ac-states.log

echo "== 6/6 脱敏日志中的本机路径 =="
"$PY" tools/sanitize_logs.py docs/checks/pytest.log docs/checks/ac-states.log

echo "全部通过。"
