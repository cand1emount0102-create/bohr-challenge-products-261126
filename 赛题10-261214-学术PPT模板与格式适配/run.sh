#!/usr/bin/env bash
# Q10 学术 PPT 模板与格式适配 · 一键入口
# 默认读取平台约定路径：/input/case.json、/input、/app/output、/app/work
# 可用环境变量覆盖：Q10_CASE / Q10_INPUT / Q10_OUT / Q10_WORK
set -euo pipefail
SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python "$SKILL_DIR/scripts/run_pipeline.py" \
  --case "${Q10_CASE:-/input/case.json}" \
  --input "${Q10_INPUT:-/input}" \
  --out "${Q10_OUT:-/app/output}" \
  --work "${Q10_WORK:-/app/work}" \
  --skill-dir "$SKILL_DIR" \
  "$@"
