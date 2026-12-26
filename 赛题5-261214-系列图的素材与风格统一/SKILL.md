---
name: scientific-figure-series-stylist
description: 系列科研插图的素材复用与风格统一技能。当案例给出多张图稿、对象说明、可用素材和参考样式，要求统一对象画法/图标/配色/字体、保留原科学内容并支持新增或替换图稿时使用。一条命令完成 Task Analysis、真实资产解析、令牌统一、守门与 result.json 对齐，产出可编辑 SVG、素材映射、样式配置与核对记录。
---

# 系列科研插图的素材复用与风格统一

> 适用：同一研究主题的 2 张及以上图稿，需要跨图保持视觉规则一致，并且这套规则要能被下一张新图继续沿用。
> 不适用：单张图的文字校对（属 Q6）、导出格式/分辨率检查（属 Q7）、从数据重新生成图表（属 Q3）。
> 每次执行都从 `/input/case.json`、`task.md` 与 `environment/resources.yaml` 重新读取事实；本文件不保存任何案例专属结论。

## 0. 运行时事实（每次确认，不要凭记忆）

- 输入：`/input/case.json`、`task.md`；资源以 `environment/resources.yaml` 和 case 的 `files` 为准。
- 工作目录 `/app/work`；结果目录 `/app/output`；结果元数据 `/app/output/result.json`。
- **Skill 挂载位置 `/skills/weekly-skill`（或 `/app/submission`），工作目录未必是 Skill 目录；所有脚本一律用绝对路径调用，禁止 `python scripts/xxx.py` 这类相对路径。**
- `case.json` 的 `output_contract` 定义 `result.json` 必备字段，**字段名随案例变化**，每次重新读取并由 `run_all.py` 动态对齐。
- 提交包只收文本；运行时生成的 SVG/PNG/PDF 留在 `/app/output`，不进提交包。
- 参考执行预算 64 次模型请求 / 900 秒 / 单次响应 16384 tokens；主流程只需 1 条命令，细节放 `references/`。

## 1. 硬规则（编号供自查引用）

- **H1 契约先行**：Step 1 读出 `output_contract` 字段清单，`result.json` 逐字段落位；写死字段名视为错误。
- **H2 科学内容零改动**：原有文本、数值、单位、图例、节点数、连接关系、画布方向一律不改；默认连对象形状也不改（保护科研语义），只统一视觉属性（颜色/字体/线宽）。
- **H3 样式只从令牌出发**：所有颜色/字体/线宽/图标规则先写进 `style_config.json`，再由脚本统一写入图稿；禁止逐图临时目测调色。
- **H4 映射真实可定位可复用**：`asset_mapping.json` 覆盖案例给出的每个对象，写明对象 → **真实**素材 ID/路径 → 目标图稿 → 定位（`#shape:<tag>[i]` / `#text:<标签>`，无可靠锚点时如实留 `#object:<对象>` 并记 warning，不猜位置、不造 `asset_01` 占位 ID）。
- **H5 可编辑优先**：权威图稿是 SVG 且保留真实 `<text>`；整图转曲/只交位图不算可编辑交付。
- **H6 生成留痕**：如实记录实际使用的工具/模型名、prompt、seed、版本号与参数；未调用生图模型就写 `not_called`，不得编造。
- **H7 诚实状态**：有未解决项写 `status=partial` 并列出 `uncertainty`；失败写 `failed`，不把建议当成已完成的图稿。
- **H8 增量沿用**：新增或替换图稿时读取同一份配置与映射，只改该图内容，不重新发明样式规则。
- **H9 不创造科学内容**：素材缺失、对象语义不明、参考样式冲突时标注并停下确认，不猜一个"看起来合理"的值。
- **H10 验证嵌在主流程**：任务理解核对与一致性守门是 Step 1–2 的一部分，不是在交付旁边再加一层独立审查；失败就回修配置或映射。

## 2. 步骤（主流程只需 1 条命令）

### Step 1 一键运行全流程（必做第一步）

在**任意工作目录**执行：

```bash
SKILL_DIR=/skills/weekly-skill; [ -f "$SKILL_DIR/scripts/run_all.py" ] || SKILL_DIR=/app/submission
python "$SKILL_DIR/scripts/run_all.py" --case /input/case.json --work /app/work --out /app/output
```

`run_all.py` 按顺序完成 11 步并写 `work/run_log.json`：输入指纹 → 真实资产解析（`asset_library.json`）→ **任务理解与分析证据**（`task_analysis.json`）→ 令牌与映射骨架 → 映射核对（真实 `asset_id` + 精确 `locators`）→ 权威可编辑 SVG → 一致性守门 → PNG 预览 → 生成记录 → `result.json` 契约对齐 → 交付自检（`audit/delivery_check.json`）。

可选参数：`--override work/style_override.json`（按 `task.md` 明示规则覆写令牌）；`--place-assets`（仅在 `task.md` 给出精确对象定位且需要统一图标形状时启用 1:1 资产矢量落地，默认关闭以保护对象语义）；`--task-md <path>`。

### Step 2 理解任务与复核分析证据（必做，决定是否需要 override）

读 `work/task_analysis.json`，逐项核对：

1. `task_understanding`：对象清单、素材清单、必须保留项、图稿数量/方向、`output_contract` 字段清单；与 `task.md` 冲突时**以 `task.md` 明示要求为准**并把冲突写入 `uncertainty`。
2. `figure_analysis` 与 `consistency_diagnosis`：逐图指纹与跨图配色/字体/线宽/方向差异，这是本次令牌统一的依据。
3. `requirement_checklist`（R1–R7）：逐条确认"要求 → 来源 → 验证产物"；若 `task.md` 明示了色板、字体、禁用色或对象画法，写 `work/style_override.json` 后重跑 Step 1 并保留 `changes`。
4. `unknowns` / `uncertainty`：信息缺失如实保留，不静默假设；`assets/asset_library.json` 只登记真实素材，没有独立矢量资产时按真实色板键记录，不虚构 `asset_id`。

### Step 3 生图模型（轻量辅助，可选，不阻塞交付）

环境提供生图工具时按 `references/workflow.md` 的 prompt 模板做**至多 1–2 次**轻量调用：用途 A 生成/校准统一对象图标参考，用途 B 生成整图视觉候选；每条 prompt 逐对象写明「对象 → 真实素材 ID → 令牌色 → 画法」。把模型名、prompt、seed、返回路径及 `accepted`/`rejected` 判定追加到 `work/generation_record.json`。

**权威图稿判定**：生图候选不得覆盖 `run_all.py` 产出的可编辑 SVG；只有文本逐字、元素总数、方向、节点数全部通过内容守门者才可作为权威图，否则记 `rejected` 并留作 `style_reference`。生图不可用时保持 `not_called`，不编造调用。

### Step 4 新增或替换图稿（复用路径）

1. 重读 `work/style_config.json` 与 `work/asset_mapping.json` 的版本号，不新建一套样式。
2. 只把新增/替换后的 `case.json` 交给同一条 `run_all.py` 命令；其余图的文本内容与配置版本不变。
3. 在 `work/generation_record.json` 追加一条 `increment` 记录：新增/替换了哪张图、沿用了哪个配置版本。

## 3. 脚本（均由 run_all.py 用绝对路径调用）

| 脚本 | 作用 | 失败时 |
|-|-|-|
| `scripts/run_all.py` | 一键入口，自动探测 Skill_DIR，串联 11 步与交付自检 | 写 `audit/delivery_check.json`，失败项如实标 `partial` |
| `scripts/analyze_task.py` | 结构化解析 case/task.md/resources.yaml，产出任务理解、跨图差异与需求清单 | 缺失信息进 `unknowns`，不猜内容 |
| `scripts/inventory_figures.py` | 抽取 SVG 文本/图元/样式/方向指纹 | 解析失败记 `invalid` |
| `scripts/asset_resolver.py` | 从全部素材源解析真实 `asset_id`、矢量规范与色板 | 无独立素材 → 只登记真实色板键，写 `uncertainty` |
| `scripts/derive_style.py` | 生成令牌化 `style_config.json` 与对象键控映射骨架 | 素材缺色板 → 用结构色降级并写 `uncertainty` |
| `scripts/object_placer.py` | 可选：按精确 locators 做 1:1 资产矢量落地 | 无锚点记 `unlocated`，不猜位置 |
| `scripts/build_series.py` | 按令牌统一颜色/字体/线宽，保留几何、文本与形状 | 文本/元素总数/方向变化 → 拒绝写出 |
| `scripts/style_guard.py` | 内容保真 / 样式统一 / 资产证据 / 形状保护守门 | 任一项失败 → `status=partial` |
| `scripts/make_preview.py` | 生成 PNG 预览（本地栅格化，非生图模型输出） | 无 PIL → 跳过并在 `uncertainty` 说明 |
| `scripts/contract_adapter.py` | 动态对齐 `output_contract` 写 `result.json` | 精确名 → 别名 → 语义关键词匹配；输出 `_contract_report.json` |

## 4. 异常处理

| 情况 | 处置 |
|-|-|
| 素材缺失 / 参考图缺失 | 不猜素材；用已有令牌完成其余图，缺失对象写 `unresolved` 并 `status=partial` |
| 对象在输入 SVG 中无明确锚点 | 映射保留 `#object:<对象>` 并给 warning，不改形、不猜位置 |
| 生图模型不可用 / 生成失败 | 走 `run_all.py` 矢量路径；`generation_record` 写 `not_called` 或失败原因 |
| 字体缺失 | 保留令牌中的字体族名，预览退化到系统字体；在 `uncertainty` 记录实际替换 |
| 尺寸不符 / 画布方向冲突 | 以输入画布为准，不缩放内容；冲突写入 `style_audit` 并 `status=partial` |
| 对象数量 > 素材数量 | 复用素材 + `render_rule` 区分，不合并对象 |
| 参考样式互相冲突 | 以 `task.md` 明示要求优先；其次素材色板；冲突写入 `uncertainty` |
| 输入图含整图转曲 | 无法保证可编辑：保留原图并注明 `text_layer_missing`，不得声称可编辑 |
| 契约字段出现默认占位 | 按 `_contract_report.json` 的 `defaulted_by_type` 补真实值，不改契约 |

## 5. 交付前自查（`audit/delivery_check.json` 已自动核对）

- [ ] `output_contract` 每个字段都有真实值，无 `defaulted_by_type` / `missing`
- [ ] 每张图有真实 `<text>`，文本与输入逐字一致、形状未改（除非显式启用资产落地）
- [ ] 颜色/字体/线宽来自同一份 `style_config.json`
- [ ] `asset_mapping.json` 覆盖全部指定对象，`asset_id` 在 `asset_library.json` 真实存在
- [ ] `style_audit.json` 与 `delivery_check.json` 全部通过；有失败项则 `status=partial`
- [ ] `generation_record.json` 如实记录是否调用生图模型；`result.json` 的 `artifacts` 均真实存在

## 6. 平台出分后的修订

拿到平台评语后，先读 `references/feedback_adaptation.md`，按评语主题定位到最小改动点；每次只改一个维度对应的文件并留 `changes` 记录。本地分只用于防退步，不与平台评语争辩。

## 7. 最小示例（示意，非真实案例结果）

见 `references/workflow.md` §7 与 `references/config_schema.md`；示例中的颜色/字体仅用于演示结构，不得复制到真实案例。
