#!/usr/bin/env bash
# 导出一份可分享的干净仓库（不含 .git / 本机运行产物 / 设备抓包 / 本地 AI 规则）。
# 用法: scripts/export_clean_repo.sh [输出文件]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/dist/roco-arena-clean.tar.gz}"
mkdir -p "$(dirname "$OUT")"
cd "$ROOT"
tar -czf "$OUT" \
  --exclude='.git' \
  --exclude='.venv' \
  --exclude='.pytest_cache' \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='.env' \
  --exclude='.env.*' \
  --exclude='AGENTS.md' \
  --exclude='data/device' \
  --exclude='data/replays' \
  --exclude='data/roco.db' \
  --exclude='data/roco.db-*' \
  --exclude='data/selfplay_battle_log.json' \
  --exclude='dist' \
  .
echo "wrote $OUT"
