# deck_spec.json 字段与改写规则

`work/deck_spec.json` 是唯一的内容源（v1 初稿与 v2 交付版都是同一结构，`meta.version` 区分）。
`build_deck.py`、`check_deck.py`、`finalize_result.py` 都从它读取；**改内容改这里，不要直接改 pptx**。

## 顶层

| 字段 | 说明 | 可改 |
|-|-|-|
| `meta.case_id` | 案例 id（来自 `case.json`） | 否 |
| `meta.language` / `audience` / `duration_minutes` / `slide_limit` | 约束（来自契约）；`language` 决定页面/讲稿/图注语言（zh-* → 中文，en-* → 英文） | 否（约束变了由 inspect 覆盖） |
| `meta.title` | 论文标题（封面标题） | 可润色，不改事实 |
| `meta.paper` / `template` | 输入路径 | 否 |
| `meta.skill_version` | Skill 版本 | 由资产决定 |
| `meta.version` | `v1`（初稿）/`v2`（交付版）/`rollback-vN`（回退后） | 由 edit_deck 写 |
| `meta.edited_by` / `slides_before_edit` | 编辑者/编辑前页数 | 由 edit_deck 写 |
| `meta.warnings` | 降级/裁剪记录 | 追加 |
| `slides[]` | 页列表，顺序即页序（1 起连续编号） | 是 |

## slides[] 每项

| 字段 | 说明 | 改写规则 |
|-|-|-|
| `slide` | 页号（`edit_deck.py` 自动重排） | 不手改 |
| `role` | 机器角色名：`title/background/question/methods/schematic/results_structure/results_optical/results_performance/results_mechanism/results_stability/results_other/data_summary/limitations/conclusion`（结果类角色按主题归并，不绑定学科；无对应章节时可省略该页） | 只从上面取值；`slide_plan.role` 用 `assets/slide_roles.json` 的 `plan_role`（中）/`plan_role_en`（英）映射后的叙事角色名，并带 `time_sec` 时间分配 |
| `title` | 页标题（一句主张，非"结果 1"） | 可改写；≤ ~56 中文字；不改数字/图表编号 |
| `subtitle` | 仅封面副标题 | 可改写 |
| `claim` | 这页要让听众记住的一句话 | 可改写，须与要点一致 |
| `bullets[]` | 要点，每页 ≤ `max_bullets_per_slide`（默认 4；方法页编辑前可 5） | 可改写/压缩；**数字、单位、`Fig./Table/Section/p.N` 不得改** |
| `notes` | 讲稿备注（怎么讲，不是念页面） | 必须重写为讲法；≥8 字且与页面文本 Jaccard < 0.55 |
| `evidence` | 本页证据定位字符串（`Fig. N, Table N, Section X, p.N`） | 可补强，不得指向不存在的编号 |
| `figures[]` | 图片绑定 `{ref,path,caption,type}` | `path` 用 `work/figures/` 真实文件；`type=schematic` 时标题/要点须写"示意" |
| `layout` | 版式名（可选） | 必须是模板 `available_layouts` 之一；默认由 role 映射 |

## 编辑约束（`check_deck.py` 强制）
1. 关键数值全量不丢：`edit_summary.invariants.decimal_or_percent_lost` 为空。
2. 图表引用不丢：`edit_summary.invariants.refs_lost` 为空。
3. `slide_plan` 每页 role 有叙事关键词（封面/背景/问题/方法/结果/机制/局限/结论…），覆盖所有页。
4. 至少 2 个版本（`version_history` 中 v1、v2 各一条，均含 `what` 与 `why`，且有 `rollback` 说明）。
5. `edit_log` ≥2 条，每条含 `slide` 与 `before/after/change` 之一，且带 `reason`。

## 最小示例（示意）
```json
{
  "meta": {"case_id": "demo", "language": "zh-CN", "version": "v1", "slide_limit": 14},
  "slides": [
    {"slide": 1, "role": "title", "title": "论文标题", "subtitle": "组会汇报 · 20 分钟",
     "bullets": [], "notes": "开场一句话说清问题与结论，不要念标题。", "claim": "…",
     "evidence": "Title, Abstract, p.1", "figures": []},
    {"slide": 2, "role": "background", "title": "背景与科学问题", "bullets": ["…"],
     "notes": "先给听众一个参照系…", "claim": "…", "evidence": "Section 1, p.1", "figures": []}
  ]
}
```
