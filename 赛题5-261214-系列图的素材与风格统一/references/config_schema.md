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
    {"id": "S1", "rule": "同一对象跨图使用 asset_library 中同一素材形状与同一令牌色"},
    {"id": "S2", "rule": "字体只用 tokens.font.family，字号两档"},
    {"id": "S3", "rule": "线宽两档"},
    {"id": "S4", "rule": "结构色不参与语义配色"},
    {"id": "S5", "rule": "对象→素材→图元 locator 逐条登记；无矢量素材时只按令牌统一样式并写 uncertainty"}
  ],
  "asset_library_ref": "work/asset_library.json",
  "asset_library_summary": {"count": 3, "asset_ids": ["alpha_triangle", "beta_diamond", "gamma_star"]},
  "apply_to_new_figure": "读取本配置版本、tokens 与 asset_library；不得新建色板",
  "source": {"assets": "<case 给的素材路径>", "discovery": {}},
  "changes": [],
  "uncertainty": []
}
```

字段约定：

- `config_version`：新增/替换图稿时复用同一版本；规则变更必须递增。
- `tokens.palette`：案例真值或 task.md 明示值；`tokens.color` 与它同源，供不同命名读取。
- `tokens.structure`：背景/墨色/框线，属于排版结构色，**不算**科学语义配色。
- `style_rules`：可被人和脚本共同引用的规则 ID；`build_series.py` 与 `object_placer.py` 按 S1–S5 实现。
- `asset_library_ref`：指向 `work/asset_library.json`；运行时另以文本 JSON 复制到 `/app/output/assets/asset_library.json`（不复制素材 SVG/PNG 到 output，避免被误认作图稿）。
- `uncertainty`：色板不足、字体未指定、素材冲突、对象无矢量素材等，必须写明，不允许静默补齐后当作真值。

### `asset_library.json`（真实资产库）

```json
{
  "library_version": "1.0",
  "sources": [{"raw": "<case 给的素材路径>", "resolved": "/input/assets.json"}],
  "palette": {"teal": "#1b7f79", "plum": "#8e3b46"},
  "font": "Garamond",
  "assets": {
    "alpha_triangle": {
      "asset_id": "alpha_triangle",
      "asset_path": "<素材路径或内联条目>",
      "kind": "vector",
      "shape_family": "triangle",
      "vector_spec": {"tag": "polygon", "shape_family": "triangle", "viewBox": [0, 0, 100, 100]},
      "color_token": "#1b7f79",
      "matched_objects": ["alpha_node"]
    }
  },
  "discovery_notes": []
}
```

`asset_id` 必须是素材条目的真实 ID/键名或文件名；`kind` 为 `vector` / `raster` / `token_only`；没有矢量素材时不得伪造 `asset_01`。

### `object_style`（对象级样式表）

```json
{
  "alpha_node": {
    "asset_id": "alpha_triangle",
    "shape_family": "triangle",
    "token": "#1b7f79",
    "token_name": "teal",
    "shape_rule": "asset:alpha_triangle shape_family=triangle",
    "font_role": "title",
    "stroke_role": "stroke.width",
    "locator_rule": "<figure>#shape:polygon[0]"
  }
}
```

对象级样式表与 `asset_mapping` 的键必须一致；新增图稿时按对象名查这张表，
不必重新推断颜色/形状。它与 `style_rules` 的关系：全局规则管"怎么统一"，对象表管"每个对象用什么"。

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
      "asset_path": "<真实素材路径>",
      "shape_family": "circle",
      "target_figures": ["figures/fig1.svg", "figures/fig2.svg"],
      "render_rule": "style_rules:S1-S5; asset=cell_glyph; shape=circle; token=#3366cc",
      "locator": "series_fig1.svg#shape:circle[0]",
      "locators": {"series_fig1.svg": "shape:circle[0]", "series_fig2.svg": "shape:rect[0]"},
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
- `locator` 格式：`<图稿>#text:<标签>` 或 `<图稿>#shape:<tag>[i]`；`locators` 可按图覆盖不同位置/形状；语义对象名无法可靠定位时留 `<图稿>#object:<obj>` 并记 `unlocated`，由 Agent 按 `task.md` 核对，不猜位置。
- `status`：`scaffold_needs_review` 表示脚本骨架未经核对；交付前必须为 `reviewed`。
- `unused_assets`：素材多于对象时解释未用原因，不能默默丢弃。

## 3. `values.json`（喂给 contract_adapter）

键名尽量与 `output_contract` 一致；至少提供：

```json
{
  "figures": ["figures/fig1.svg", "figures/fig2.svg"],
  "asset_mapping": "<asset_mapping.json 的对象本体>",
  "style_config": "<style_config.json 的对象本体>",
  "asset_library": "<asset_library.json 的对象本体>",
  "asset_placement": {"total": 12, "vector_placed": 9, "report_path": "audit/placement_report.json"},
  "preserved_content": ["逐条保留项，带 locator"],
  "generation_record": {"image_model": "not_called", "reason": "本地无生图通道"},
  "sources": [{"locator": "case.json#objects", "used_for": "对象清单"}],
  "uncertainty": [],
  "changes": [],
  "status": "success"
}
```

`contract_adapter.py` 会动态补齐 `case_id` 与契约字段，匹配顺序为：精确名 → 别名 →
语义关键词（figure/image/svg、asset/material/mapping、style/token/theme/visual、
preserv/retain/content 等）。`_contract_report.json` 中的 `defaulted_by_type` 必须被
真实值替换，`missing` 非空时 `status` 不得为 `success`。
