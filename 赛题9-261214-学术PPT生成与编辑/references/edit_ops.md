# 编辑操作契约（edit_ops）—— 版本记录 / 逐页 diff / 回退

`edit_deck.py` 是 Q9 的版本化编辑引擎。它接受 `work/edit_plan.json`（或 `--edits <path>`），
在 v1 快照上逐条执行 `ops`，写出 v2 交付 spec 与三份证据文件。

## 1. 命令

```bash
python scripts/edit_deck.py --work work --config assets/deck_config.json --auto        # 确定性结构编辑
python scripts/edit_deck.py --work work --edits work/edit_plan.json                     # Agent 编辑计划
python scripts/edit_deck.py --work work --rollback v1 --reason "编辑导致…，回退"        # 回退
```
- 首次运行：若 `versions/v1/deck_spec.json` 不存在或当前 spec 为 v1，先保存 v1 快照并初始化
  `version_history.json`（v1 条目：`what/why/rollback/snapshot/slide_count`）。
- 无 `--edits` 且无 `edit_plan.json` 时执行 `default_auto_ops(cfg)`：
  `merge_figure(schematic→methods)` → `drop_slide(data_summary → conclusion)` → `compress(methods → 4 条)`。
- 每条 op 若缺 `reason`，自动补默认原因（`edit_playbook.reasons_required=true` 表示必须带）。

## 2. 编辑计划格式

```json
{"ops": [
  {"op": "merge_figure", "from_role": "schematic", "to_role": "methods", "reason": "…"},
  {"op": "drop_slide", "role": "data_summary", "fold_to": "conclusion", "reason": "…"},
  {"op": "compress", "role": "methods", "max_bullets": 4, "reason": "…"},
  {"op": "rewrite", "slide": 2, "title": "…", "claim": "…", "bullets": ["…"], "notes": "…",
   "evidence": "Section 1, p.1", "reason": "换受众/压缩，不改数字与引用"},
  {"op": "set_title", "role": "background", "title": "…", "reason": "…"},
  {"op": "add_figure", "role": "results_performance",
   "figure": {"ref": "Fig. 4", "path": "work/figures/fig04_data.png", "caption": "…", "type": "data"},
   "reason": "…"}
]}
```
也接受裸数组 `[{...}, ...]`。完整示例见 `assets/example_edit_plan.json`（示意，非真实案例结果）。

| op | 必填 | 作用 | 日志 `action` |
|-|-|-|-|
| `merge_figure` | `from_role`/`to_role`（默认 schematic/methods） | 把来源页图片并入目标页、保留示意图限定词与 `Fig.` 绑定，删除来源页 | `merge_figure` + `drop_slide` |
| `drop_slide` | `role`/`fold_to`（默认 data_summary/conclusion） | 删页前把本页独有数值补进目标页 | `drop_slide` |
| `compress` | `role` 或 `slide`、`max_bullets` | 压到上限条数，合并句保留数字与单位 | `compress` |
| `rewrite` | `slide` 或 `role` + 要改字段 | 改 `title/claim/subtitle/notes/bullets/evidence` | `rewrite` |
| `replace_bullets` | 同 `rewrite` + `bullets` | 替换要点（等价 rewrite） | `rewrite` |
| `set_title` | `slide`/`role` + `title` | 只改标题 | `rewrite` |
| `add_figure` | `role`/`slide` + `figure{ref,path,caption,type}` | 追加图片并写进 `evidence` | `add_figure` |

未知 op 记为 `unknown_op`（不中断，但会在日志里留痕；`check_deck` 的 `edit_diff` 只认可真实改动条目）。

## 3. 每次编辑产出（必须交付）
- `work/versions/v1/deck_spec.json`、`work/versions/v2/deck_spec.json`（回退再加 `rollback-vN`）。
- `work/edit_log.json`：`[{slide, role, action, before, after, change, reason, version}]`（逐页 before/after/change/reason）。
- `work/version_history.json`：`[{version, timestamp, what, why, rollback, slide_count, snapshot, edit_count, editor}]`。
  - `what`：自动汇总（如"按 20 分钟汇报与目标受众编辑为 10 页：第3页并入示意图、第4页删除/并入…"）。
  - `why`：编辑目标（节奏/页数/受众/一页一主张）+ 不变量说明。
  - `rollback`：回退命令 `python scripts/edit_deck.py --work work --rollback v1` + 快照路径。
- `work/edit_summary.json`：`slides_before/after`、`edit_entries`、`valid_edit_entries`、`plan_source`、
  `invariants{numbers_before, numbers_after, decimal_or_percent_lost, refs_before, refs_after, refs_lost}`。
- `work/deck_spec.json`（v2 交付版，`meta.version="v2"`、`meta.edited_by`、`meta.slides_before_edit`）。

## 4. 不变量（硬约束）
- `invariants()` 用论文数值 token（小数/百分数）与图表引用（`Fig. N`/`Table N`）对比编辑前后：
  - `decimal_or_percent_lost` 必须为空；`refs_lost` 必须为空。
- `check_deck.py` 五项 Q9 检查：`narrative_roles`、`version_history`、`edit_diff`、`edit_invariants`、`chart_binding`。
- 回退：`--rollback vN` 用 `versions/vN/deck_spec.json` 覆盖当前 spec（`meta.version="rollback-vN"`），
  并在 `version_history.json` 追加带 `what/why/rollback` 的回退记录（回退本身也是一次可追溯动作）。

## 5. 常见编辑模式（按评语/受众挑）
- **换受众**：`rewrite` 背景/结果页标题与要点（少术语、多"所以呢"），保留数字与引用。
- **压缩时长**：先 `merge_figure` + `drop_slide`，再对方法页/背景页 `compress`。
- **扩写**：拆页（在 spec 添加新 slide 项并设 role），比加长单个要点更安全（避免溢出）。
- **换语言**：`rewrite` 全部页的 title/claim/bullets/notes（英文或中文），单位/化合物名/图注保留原文。
- **补图**：`add_figure` 只加 `figures_map.json` 中已对齐的论文原图；示意图须 `type="schematic"` 并在文案写"示意"。
- **换页序**：直接调整 `work/deck_spec.json` 的 `slides` 数组顺序后重跑 build/render/check/finalize
  （若要在版本记录中体现，可先在 v1 上做 `rewrite` 再重排并记入 `report` 决策表）。
