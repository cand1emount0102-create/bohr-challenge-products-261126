# 最小调用示例（示例，虚拟数据，非正式案例结果）

> 下面用一组**虚构**的输入说明接口与完整调用链；数字与论文名均为演示用，不来自平台正式案例，也不代表得分。

## 1. 示例输入

`demo/case.json`（节选）：

```json
{
  "case_id": "demo-001",
  "inputs": {"paper": "demo/paper.pdf", "template": "demo/template.pptx"},
  "constraints": {"language": "zh-CN", "duration_minutes": 12, "slide_limit": 10, "min_body_pt": 16},
  "output_contract": {
    "editable_deck": {"type": "string"},
    "slide_plan": {"type": "array"},
    "evidence_map": {"type": "array"},
    "speaker_notes": {"type": "string"},
    "rendered_previews": {"type": "array"},
    "render_log": {"type": "object"},
    "template_used": {"type": "object"},
    "verification": {"type": "object"}
  }
}
```

`demo/paper.pdf`：一篇虚构论文（Example Catalyst A 在 600 K 下稳定性由 41.0% 提升到 82.5%，Figure 1 为示意图，Figure 2 为性能曲线，Table 1 为对照表）。

## 2. 调用（2 次命令 + 1 次改写）

```bash
export SKILL_DIR=/skills/weekly-skill
# 第 0 步：先写 result.json 骨架（契约字段齐全、status=in_progress）
python "$SKILL_DIR/scripts/init_result.py" --case demo/case.json --out output/result.json
# 第 1 步：全链路草稿（inspect → analyze → figures → draft → narrative 工作表 → 证据闸门 → build → render → check → gain → finalize）
python "$SKILL_DIR/scripts/run_pipeline.py" --case demo/case.json --work work --outdir output
# 第 2 步：打开 work/narrative.json，填写每页 title / claim / bullets / notes（中文，保留数值/单位/图号）
#         空字段沿用草稿；也可单独验证合并结果：
#         python "$SKILL_DIR/scripts/apply_narrative.py" --work work
# 第 3 步：再跑同一条命令（合并改写 → 重建 → 渲染 → 自检 → result.json）
python "$SKILL_DIR/scripts/run_pipeline.py" --case demo/case.json --work work --outdir output
```

## 3. 示例 `work/narrative.json`（填写后，示意）

```json
{
  "how_to": "……（脚本生成的说明，原样保留）",
  "language": "zh-CN",
  "slides": [
    {
      "slide": 4,
      "role": "results_performance",
      "evidence": "Fig. 2, Table 1, Section 2, p.2",
      "figures": ["Fig. 2"],
      "keep_numbers": ["82.5%", "41.0%"],
      "draft": {"title": "…", "claim": "…", "bullets": ["…"], "notes": "…"},
      "title": "Fig. 2｜包覆样品 600 K 后保留 82.5% 活性",
      "claim": "包覆样品在 600 K 老化后保留 82.5% 初活性，明显高于裸样品的 41.0%",
      "bullets": [
        "包覆样品老化后保留 82.5%，裸样品仅 41.0%（Fig. 2）",
        "对照组成与测试条件见 Table 1；示意图见 Fig. 1（非实验数据）"
      ],
      "notes": "这一页只讲一个对比：先给 82.5% 与 41.0% 两个数，再说明两者测试条件相同；若被追问误差，回到论文原始曲线，不要在页面上补数。"
    }
  ]
}
```

合并后 `work/deck_spec.json` 的对应页（示意）：

```json
{
  "slide": 4,
  "role": "results_performance",
  "title": "Fig. 2｜包覆样品 600 K 后保留 82.5% 活性",
  "bullets": [
    "包覆样品老化后保留 82.5%，裸样品仅 41.0%（Fig. 2）",
    "对照组成与测试条件见 Table 1；示意图见 Fig. 1（非实验数据）"
  ],
  "figures": [{"ref": "Fig. 2", "path": "work/figures/fig02_data.png", "type": "data"}],
  "claim": "包覆样品在 600 K 老化后保留 82.5% 初活性，明显高于裸样品的 41.0%",
  "evidence": "Fig. 2, Table 1, Section 2, p.2",
  "notes": "这一页只讲一个对比：先给 82.5% 与 41.0% 两个数，再说明两者测试条件相同；若被追问误差，回到论文原始曲线，不要在页面上补数。"
}
```

## 4. 示例输出

```text
output/
  deck.pptx               # 可编辑；继承模板母版/版式/主题/尺寸
  preview.pdf / preview_slideNN.png   # 有渲染器时产出；无渲染器则不存在（render.status=no_renderer）
  result.json             # 契约字段 + case_id/status/uncertainty + 证据包（deliverable/gates/template_fit/gain_evidence/render/degrade_chain/changelog）
  slide_plan.json  evidence_map.json  speaker_notes.md  _contract_report.json  usage_notes.md  reproduce.py
work/
  deck_spec.json（每页带 quotes）  narrative.json  narrative_report.json
  evidence_gate.json  verification.json  gain_evidence.json  build_report.json  render_log.json
```

`result.json` 片段（示例，字段名以运行时 `output_contract` 为准）：

```json
{
  "case_id": "demo-001",
  "status": "success",
  "editable_deck": "deck.pptx",
  "slide_plan": [{"slide": 1, "role": "title", "claim": "示例主张", "evidence": "Title, Abstract, p.1"}],
  "evidence_map": [{"slide": 1, "locator": "Title, Abstract, p.1", "refs": []}],
  "rendered_previews": ["preview.pdf", "preview_slide01.png"],
  "render_log": {"backend": "libreoffice", "status": "ok"},
  "verification": {"passed": 24, "total": 24, "critical_all_pass": true},
  "deliverable": {
    "slides_count": 9,
    "page_plan_summary": "封面1-背景1-方法1-结果3-局限1-结论1-备查1",
    "slides": [{
      "no": 4, "role": "results_performance",
      "title": "Fig. 2｜包覆样品 600 K 后保留 82.5% 活性",
      "claim": "包覆样品在 600 K 老化后保留 82.5% 初活性，明显高于裸样品的 41.0%",
      "bullets": ["包覆样品老化后保留 82.5%，裸样品仅 41.0%（Fig. 2）"],
      "figures": [{"ref": "Fig. 2", "caption": "…", "type": "data"}],
      "notes": "这一页只讲一个对比：先给 82.5% 与 41.0% 两个数…",
      "evidence": [{"type": "figure", "locator": "Fig. 2, p.3",
                    "quote": "…retains 82.5% of its initial activity after 600 K aging…", "page": 3}],
      "numeric_backed": true
    }]
  },
  "gates": {
    "quote_gate": {"status": "enforced", "checked": 14, "passed": 14, "fails": 0},
    "numeric_gate": {"status": "enforced", "checked": 9, "backed": 9, "unbacked": {}},
    "coverage_gate": {"status": "enforced", "slides_with_evidence": "9/9", "pass": true}
  },
  "template_fit": {"layout_match": "9/9", "footer_inherited": true, "theme_fonts_inherited": true,
                   "theme_colors_inherited": true, "slide_size_inherited": true},
  "render": {"backend": "libreoffice", "status": "ok", "pdf": "preview.pdf", "pngs": 9},
  "degrade_chain": [],
  "gain_evidence": {"baseline_type": "internal_proxy",
                    "current": {"quote_verified_rate": 1.0, "numeric_backed_rate": 1.0, "manual_recheck_pages": 0}}
}
```

> 说明：zh 任务首遍（未改写 narrative）`check_deck` 预期 23/24，唯一未过是 `language_style`（**非 critical 提示**），
> `status` 仍由真实缺口决定（无缺口即 `success`）；`gates.numeric_gate.unbacked` 与 `gain_evidence.manual_recheck_pages`
> 会提示哪些页仍需处理。按第 2 步改写后重跑，预期 24/24、`unbacked={}`。引文失败（`quote_gate.fails`）只报告不设 critical。
