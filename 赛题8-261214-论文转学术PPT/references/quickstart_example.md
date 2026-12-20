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

## 2. 调用

```bash
export SKILL_DIR=/skills/weekly-skill
# 第 1 步：全链路草稿（inspect → analyze → figures → draft → polish → build → render → check → finalize）
python "$SKILL_DIR/scripts/run_pipeline.py" --case demo/case.json --work work --outdir output
# 第 2 步：打开 work/deck_spec.json，把每页 bullets / notes 改写为中文
#         （不改数字、单位、Fig./Table 编号与 evidence 定位），再跑：
python "$SKILL_DIR/scripts/run_pipeline.py" --case demo/case.json --work work --outdir output
```

## 3. 示例 `deck_spec.json` 片段（示意，实际以改写稿为准）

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

表格页片段（原生 PPT 表格，`build_deck.py` 直接渲染为可编辑表格）：

```json
{
  "slide": 9,
  "role": "data_table",
  "title": "Table 1｜对照样品与老化后活性",
  "table": {
    "ref": "Table 1",
    "columns": ["Sample", "Fresh (%)", "Aged (%)"],
    "rows": [["Bare", "96.0", "41.0"], ["Coated", "97.5", "82.5"]]
  },
  "claim": "Table 1 汇总对照与包覆样品的新鲜/老化活性",
  "evidence": "Table 1, p.2"
}
```

## 4. 示例输出

```text
output/
  deck.pptx               # 可编辑；继承模板母版/版式/主题/尺寸
  preview.pdf / preview_slideNN.png
  result.json             # 覆盖 output_contract 全部字段 + case_id + status + uncertainty
  slide_plan.json  evidence_map.json  speaker_notes.md  _contract_report.json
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
  "render_log": {"backend": "libreoffice", "status": "success"},
  "verification": {"passed": 22, "total": 23, "critical_all_pass": true}
}
```

> 说明：`verification` 示例里的 `language_style` 若未达阈值会在 `checks` 中显示 `pass=false`（非 critical），按 SKILL Step 4 改写中文后重跑即可。
