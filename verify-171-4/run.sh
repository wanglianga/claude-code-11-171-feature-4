#!/usr/bin/env bash
# 171-4 真实浏览器一键验证：
#   1) 构建前端（含 React 父应用与 /console 轻量复核台两个入口）
#   2) 用独立 SQLite 重新播种 171-4 场景（ben: 甲 P/Q、乙 R；duty: 甲乙两区值班审核员）
#   3) 启动 FastAPI（托管 dist；裁定原文配套延迟 c1=750ms / c2=110ms）
#   4) 运行 Playwright + 真实 Chromium 的 44 项断言，证据写入 evidence/
#   5) 关闭服务
#
# 依赖：仓库根 .venv（backend/requirements.txt）、frontend/node_modules（npm install）、
#       可用的 Playwright Chromium（本环境已预装于 /home/node/.cache/ms-playwright，
#       全局 playwright@1.65.1 位于 /opt/node-22/lib/node_modules）。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
PY="${PYTHON:-$REPO/.venv/bin/python}"
NODE="${NODE:-/opt/node-22/bin/node}"
NPM="${NPM:-/opt/node-22/bin/npm}"
[ -x "$NPM" ] || NPM="npm"
DB_PATH="${DB_PATH:-/tmp/1714-verify/app.db}"
PORT="${PORT:-8000}"
export APP_DB_PATH="$DB_PATH"
export STATIC_DIR="$REPO/frontend/dist"
export CONSOLE_RULING_DELAY_C1_MS="${CONSOLE_RULING_DELAY_C1_MS:-750}"
export CONSOLE_RULING_DELAY_C2_MS="${CONSOLE_RULING_DELAY_C2_MS:-110}"

mkdir -p "$(dirname "$DB_PATH")" "$HERE/evidence"
rm -f "$DB_PATH"

echo "[run] 1/4 构建前端（tsc + vite，多入口）"
( cd "$REPO/frontend" && "$NPM" run build )

echo "[run] 2/4 播种 171-4 场景库：$DB_PATH"
( cd "$REPO/backend" && "$PY" seed_data.py )

echo "[run] 3/4 启动 FastAPI :$PORT"
( cd "$REPO/backend" && "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" ) \
  > /tmp/1714-uvicorn.log 2>&1 &
SRV_PID=$!
cleanup() { kill "$SRV_PID" 2>/dev/null || true; wait "$SRV_PID" 2>/dev/null || true; }
trap cleanup EXIT

for i in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then break; fi
  sleep 0.5
done
curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null
echo "[run] 服务就绪：$(cat /tmp/1714-uvicorn.log | tail -1)"

echo "[run] 4/4 运行真实浏览器验证（44 项断言）"
( cd "$HERE" && BASE_URL="http://127.0.0.1:$PORT" "$NODE" browser_verify.mjs )

echo "[run] 证据目录：$HERE/evidence（browser-evidence.json、13 张截图、run-console.log）"
