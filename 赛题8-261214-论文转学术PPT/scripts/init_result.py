# -*- coding: utf-8 -*-
"""Step 0 按执行协议先写 result.json 骨架（字段齐全、值占位、status=in_progress）。

为什么：评审最常读 result.json；若运行中途预算耗尽/中断，骨架能让缺口一眼可见，
后续 finalize_result.py 会用真实值整体覆盖它（契约字段以运行时 case.json 为准，不写死）。

用法：
  python scripts/init_result.py --case /input/case.json --out /app/output/result.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import contract_adapter  # noqa: E402

CORE_FIELDS = ("editable_deck", "slide_plan", "evidence_map", "speaker_notes",
               "rendered_previews", "render_log", "template_used", "verification",
               "deliverable", "gates", "template_fit", "gain_evidence", "render", "degrade_chain")


def main():
    ap = argparse.ArgumentParser(description="Q8 Step0：result.json 骨架（契约字段动态读取）")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--out", default="/app/output/result.json")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    if os.path.isfile(out) and not a.force:
        try:
            old = json.load(open(out, encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            old = {}
        if isinstance(old, dict) and old.get("status") != "in_progress":
            print(f"[init_result] 已有非骨架 result.json（status={old.get('status')}），保留；需要覆盖加 --force")
            return 0
    case_path = os.path.abspath(a.case)
    case = {}
    if os.path.isfile(case_path):
        try:
            case = json.load(open(case_path, encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"[init_result] case.json 解析失败: {e}")
    contract, src = contract_adapter.find_contract(case) if case else (None, "")
    contract = contract or {}
    skel = {}
    for name, spec in contract.items():
        t = str(spec.get("type") or "string").lower()
        skel[name] = {"array": [], "object": {}, "boolean": False,
                      "number": None, "integer": None}.get(t, None)
    # 常用增强块（契约外的补充字段，值占位；finalize 会用真值覆盖）
    for k in CORE_FIELDS:
        if k in skel:
            continue
        skel[k] = [] if k in ("slide_plan", "evidence_map", "rendered_previews", "degrade_chain") else (
            "deck.pptx" if k == "editable_deck" else ({} if k not in ("speaker_notes",) else ""))
    skel["case_id"] = case.get("case_id") or case.get("id") or "unknown"
    skel["status"] = "in_progress"
    skel["sources"] = []
    skel["uncertainty"] = [{"item": "skeleton_only",
                            "detail": "result.json 为运行前骨架（in_progress）；若看到本项说明运行未完成",
                            "action": "重跑 scripts/run_pipeline.py 生成完整交付"}]
    skel["changes"] = []
    skel["_skeleton"] = {
        "created_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "contract_source": src,
        "contract_fields": sorted(contract.keys()),
        "note": "契约字段动态读取自 case.json；最终值由 finalize_result.py 填充",
    }
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(skel, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[init_result] wrote skeleton {out}: contract_fields={len(contract)} ({src or 'none'}) status=in_progress")
    return 0


if __name__ == "__main__":
    main()
