# 配置文件结构（示意，非真实案例数据）

## 1. `style_config.json`

```json
{
  "config_version": "1.0",
  "theme": "case-derived-series-style",
  "style": "token-driven; see style_rules",
  "tokens": {
    "palette": {"primary": "#3366cc", "secondary": "#cc6633"},
    "color": {"primary": "#3366cc", "secondary": "#cc6633"},
    "font": {"family": "Helvetica", "body_size": 14, "title_size": 18, "weight": "normal"},
    "stroke": {"width": 1.2, "emphasis_width": 2.0},
    "icon": {"set": "solid-filled", "rule": "同类对象同一图标"},
    "structure": {"background": "#ffffff", "ink": "#1f2933", "frame": "#6b7280"}
  },
  "style_rules": [
    {"id": "S1", "rule": "同一对象跨图同一形态与同一令牌色"},
    {"id": "S2", "rule": "字体只用 tokens.font.family，字号两档"},
    {"id": "S3", "rule": "线宽两档"},
    {"id": "S4", "rule": "结构色不参与语义配色"}
  ],
  "apply_to_new_figure": "读取本配置版本与 tokens；不得新建色板",
  "source": {"assets": "<case 给的素材路径>", "discovery": {}},
  "changes": [],
  "uncertainty": []
}
```

字段约定：

- `config_version`：新增/替换图稿时复用同一版本；规则变更必须递增。
- `tokens.palette`：案例真值或 task.md 明示值；`tokens.color` 与它同源，供不同命名读取。
- `tokens.structure`：背景/墨色/框线，属于排版结构色，**不算**科学语义配色。
- `style_rules`：可被人和脚本共同引用的规则 ID；`build_series.py` 按 S1–S4 实现。
- `uncertainty`：色板不足、字体未指定、素材冲突等，必须写明，不允许静默补齐后当作真值。

### 降级规则

| 缺失项 | 降级 | 是否写 uncertainty |
|-|-|-|
| 色板为空 | 用 `#4c78a8/#f58518` 仅作结构占位 | 是 |
| 色板少于对象数 | 按发现顺序轮换，并在 `render_rule` 写明形状差异 | 是 |
| 字体未指定 | `Arial` | 是 |
| 线宽未指定 | `1.2 / 2.0` | 否（排版默认值，不影响科学内容） |

## 2. `asset_mapping.json`

```json
{
  "mapping_version": "1.0",
  "asset_mapping": {
    "cell": {
      "object": "cell",
      "asset_id": "cell_glyph",
      "asset_path": "<真实素材路径或内联条目>",
      "target_figures": ["figures/fig1.svg", "figures/fig2.svg"],
      "render_rule": "style_rules:S1-S4; asset=cell_glyph; token=primary; 形状=圆形",
      "locator": "series_fig1.svg#text:cell",
      "status": "reviewed"
    }
  },
  "objects": ["cell"],
  "assets": "<素材路径>",
  "unused_assets": [],
  "source": "/input/case.json"
}
```

字段约定：

- `asset_mapping` 以对象名为键，一个对象一条记录；`object` 字段与键一致，且必须与 case 的 `objects` 逐字一致（大小写也要一致）。
- `locator` 格式：`<图稿>#text:<标签>` 或 `<图稿>#shape:<序号>`；必须能指到具体位置。
- `status`：`scaffold_needs_review` 表示脚本骨架未经核对；交付前必须为 `reviewed`。
- `unused_assets`：素材多于对象时解释未用原因，不能默默丢弃。

## 3. `values.json`（喂给 contract_adapter）

键名尽量与 `output_contract` 一致；至少提供：

```json
{
  "figures": ["figures/fig1.svg", "figures/fig2.svg"],
  "asset_mapping": "<asset_mapping.json 的对象本体>",
  "style_config": "<style_config.json 的对象本体>",
  "preserved_content": ["逐条保留项，带 locator"],
  "generation_record": {"image_model": "not_called", "reason": "本地无生图通道"},
  "sources": [{"locator": "case.json#objects", "used_for": "对象清单"}],
  "uncertainty": [],
  "changes": [],
  "status": "success"
}
```

`contract_adapter.py` 会动态补齐 `case_id` 与契约字段；`_contract_report.json` 中的
`defaulted_by_type` 必须被真实值替换，`missing` 非空时 `status` 不得为 `success`。

## 4. `task_analysis.json`（任务理解与分析证据）

由 `scripts/analyze_task.py` 生成，同时写入 `work/` 与 `output/audit/`：

```json
{
  "analyzer_version": "1.0",
  "case_id": "<case.json 的 case_id>",
  "inputs": {"case_json": "...", "task_md": {"found": true, "requirements": []}, "resources_yaml": {"found": true}},
  "task_understanding": {"goal": "...", "objects": [], "must_preserve": [], "expected_figures": 2,
                         "figure_files": [], "asset_files": [], "output_contract": {"source": "...", "fields": {}},
                         "unknowns": []},
  "figure_analysis": [{"figure": "...", "valid": true, "texts": [], "colors": [], "fonts": [], "orientation": "landscape"}],
  "consistency_diagnosis": {"before": {}, "differences": [], "strategy": "..."},
  "asset_analysis": {"count": 0, "asset_ids": [], "palette": {}, "font": null, "notes": []},
  "requirement_checklist": [{"id": "R1", "requirement": "...", "source": "...", "verified_by": "...", "target": []}],
  "uncertainty": []
}
```

字段约定：`requirement_checklist` 逐条给出「要求 → 来源 → 验证产物」，是"理解任务"的可核验证据；
`unknowns` 与 `uncertainty` 必须如实列出缺失信息，不允许静默假设。

## 5. `delivery_check.json`（交付自检）

由 `scripts/run_all.py` 生成于 `output/audit/`：包含 `checks`（契约无缺失/无默认占位、
SVG 可编辑、逐图文本零改动、守门全过、artifacts 存在）、`failed`、`all_pass`、`status` 与
`steps`（11 步执行日志）。任一 `checks.pass=false` 时 `status` 必须为 `partial`。
