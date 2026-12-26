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
- `style_rules`：可被人和脚本共同引用的规则 ID；`build_series.py` 按 S1–S5 实现。
- `uncertainty`：色板不足、字体未指定、素材冲突等，必须写明，不允许静默补齐后当作真值。

### 降级规则

| 缺失项 | 降级 | 是否写 uncertainty |
|-|-|-|
| 色板为空 | 用 `#4c78a8/#f58518` 仅作结构占位 | 是 |
| 色板少于对象数 | 同对象锚定同色；未锚定图元按原色哈希稳定映射，并在 `render_rule` 写明形状差异 | 是 |
| 字体未指定 | `Arial` | 是 |
| 线宽未指定 | `1.2 / 2.0` | 否（排版默认值，不影响科学内容） |

## 2. `asset_mapping.json`

```json
{
  "mapping_version": "2.0-anchored",
  "asset_mapping": {
    "cell": {
      "object": "cell",
      "asset_id": "<真实资产键，如 palette.primary 或素材条目 id；无独立素材时为 null>",
      "asset_path": "<真实素材路径>",
      "token": "primary",
      "color": "#4c78a8",
      "target_figures": ["figures/fig1.svg", "figures/fig2.svg"],
      "locators": {
        "fig1.svg": ["#shape:circle:0"],
        "fig2.svg": ["#shape:circle:0"]
      },
      "locator": "#shape:circle:0",
      "anchor_status": "anchored",
      "render_rule": "style_rules:S1-S5; token=primary; color=#4c78a8; asset=<真实资产ID>",
      "status": "reviewed"
    }
  },
  "objects": ["cell"],
  "assets": "<素材路径>",
  "asset_library_sources": [{"raw": "<素材路径>", "resolved": "<绝对路径>"}],
  "unused_assets": [],
  "source": "/input/case.json"
}
```

字段约定：

- `asset_mapping` 以对象名为键，一个对象一条记录；`object` 字段与键一致，且必须与 case 的 `objects` 逐字一致（大小写也要一致）。
- `asset_id` 必须来自 `asset_library.json` 的真实资产键（或 `palette.<色板键>`），**不得造 `asset_01` 占位 ID**；无独立素材时写 `null` 并在 `render_rule` 说明只按令牌统一。
- `color` 是该对象在所有图稿中统一使用的令牌色，由 `build_series.py` 按 `locators` 锚定写入；`token` 是其在 `style_config.tokens.palette` 中的键名。
- `locators` 按图名分组，值为真实定位器 `#shape:<tag>:<idx>`（同 tag 出现序号，0 起）或 `#text:<exact>`（文本逐字）；`locator` 为首个定位器（兼容旧字段）。**禁止 `<图稿>#object:<对象名>` 形式的假定位器。**
- `anchor_status`：`anchored` 表示至少一张图找到真实锚点；`unlocated` 表示无可靠锚点，Agent 按 `task.md` 核对补充，不得猜位置。
- `status`：`scaffold_needs_review` 表示脚本骨架未经核对；交付前必须为 `reviewed`。
- `unused_assets`：素材多于对象时解释未用原因，不能默默丢弃。
- 运行时另产出 `audit/object_color_report.json`：逐对象逐图记录实际写入 SVG 的颜色，供 `style_guard.py` 核对「对象着色跨图一致」。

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
