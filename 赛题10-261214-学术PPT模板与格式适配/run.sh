#!/usr/bin/env bash
# Q10 学术 PPT 模板与格式适配 · 分阶段入口（v5 作者稿门）
# 默认 --phase prepare：只生成证据 brief 与作者骨架，等待 Agent 主笔；
# 主笔并 validate 通过后，用 Q10_PHASE=finish bash run.sh（或 --phase finish）完成套版与交付。
# 环境变量覆盖：Q10_CASE / Q10_INPUT / Q10_OUT / Q10_WORK / Q10_PHASE
set -euo pipefail
SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python "$SKILL_DIR/scripts/run_pipeline.py" \
  --case "${Q10_CASE:-/input/case.json}" \
  --input "${Q10_INPUT:-/input}" \
  --out "${Q10_OUT:-/app/output}" \
  --work "${Q10_WORK:-/app/work}" \
  --skill-dir "$SKILL_DIR" \
  --phase "${Q10_PHASE:-prepare}" \
  "$@"
