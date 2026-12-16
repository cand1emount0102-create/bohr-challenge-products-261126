---
name: scientific-figure-series-stylist
description: 系列科研插图的素材复用与风格统一技能。当案例给出多张图稿、对象说明、可用素材和参考样式，要求统一对象画法/图标/配色/字体、保留原科学内容并支持新增或替换图稿时使用。产出可编辑 SVG、素材映射、样式配置、核对记录与 result.json。
---

# 系列科研插图的素材复用与风格统一

> 适用：同一研究主题的 2 张及以上图稿，需要跨图保持视觉规则一致，并且这套规则要能被下一张新图继续沿用。
> 不适用：单张图的文字校对（属 Q6）、导出格式/分辨率检查（属 Q7）、从数据重新生成图表（属 Q3）。
> 每次执行都从 `/input/case.json` 与 `task.md` 重新读取事实；本文件不保存任何案例专属结论。

## 0. 运行时事实（每次确认，不要凭记忆）

- 输入：`/input/case.json`、`task.md`；资源以 `environment/resources.yaml` 和 case 的 `files` 为准。
- 中间产物：`/app/work/`；最终产物：`/app/output/`；结果元数据：`/app/output/result.json`。
- `case.json` 的 `output_contract` 定义 `result.json` 的必备字段，**字段名随案例变化**，每次重新读取。
- 提交包只收文本；运行时生成的 SVG/PNG/PDF 留在 `/app/output`，不进提交包。
- 参考执行预算 64 次模型请求 / 900 秒 / 单次响应 16384 tokens；细节放 `references/`，主流程保持精简。

## 1. 硬规则（编号供自查引用）

- **H1 契约先行**：Step 1 必须读出 `output_contract` 字段清单，交付前逐字段落位；写死字段名视为错误。
- **H2 科学内容零改动**：原有文本、数值、单位、图例、节点数、连接关系、画布方向一律不改；只改视觉属性（颜色/字体/线宽/画法）。
- **H3 样式只从令牌出发**：所有颜色/字体/线宽/图标规则先写进 `style_config.json`，再由脚本统一写入图稿；禁止逐图临时目测调色。
- **H4 映射可定位可复用**：`asset_mapping.json` 必须覆盖案例给出的每个对象，并写明对象 → 素材 → 目标图稿 → 定位（文件#图元或标签）。
- **H5 可编辑优先**：权威图稿是 SVG 且保留真实 `<text>`；整图转曲/只交位图不算可编辑交付。
- **H6 生成留痕**：记录实际使用的工具/模型名、prompt、seed、版本号与参数；未调用生图模型就如实写 `not_called`，不得编造。
- **H7 诚实状态**：有未解决项写 `status=partial` 并列出 `uncertainty`；失败写 `failed`，不把建议当成已完成的图稿。
- **H8 增量沿用**：新增或替换图稿时读取同一份配置与映射，只改该图内容，不重新发明样式规则。
- **H9 不创造科学内容**：素材缺失、对象语义不明、参考样式冲突时标注并停下确认，不猜一个"看起来合理"的值。
- **H10 验证嵌在主流程**：一致性守门是 Step 5 的一部分，不是在交付旁边再加一层独立审查；失败就回 Step 4 修复。
- **H11 生图必试且留痕**：只要环境提供生图工具就至少调用一次；不可用时要记下工具缺失原因，不能把"没试"写成"试过"。

## 2. 步骤

### Step 1 读契约与盘点输入（必做第一步）
- 用 `scripts/contract_adapter.py` 的发现逻辑或直接读取 `case.json`，列出 `output_contract` 全部字段名到 `work/00_contract.json`。
- 列出输入图稿、素材、参考图/样式要求、对象清单、需要保留的内容、图稿数量与方向要求 → `work/00_input.json`。
- 逐图记录"改动前指纹"：文本清单、图元计数、颜色/字体/线宽、画布宽高与方向。用 `scripts/inventory_figures.py` 生成 `work/inventory_before.json`。
- 输入不是 SVG（位图/PDF/仅生图候选）时：按对象清单和既定文本，用矢量方式重建可编辑 SVG，位图只作视觉参考；不得只交位图。重建内容仅限案例给出的对象与文字，不新增科学结论。
- 只有 1 张图时仍走完整流程，但跨图一致性不可验证，最终 `status=partial` 并在 `uncertainty` 写明。
- 信息缺失写入 `work/00_input.json` 的 `unknowns`，不要静默假设。

### Step 2 抽取样式令牌
- 运行 `python scripts/derive_style.py --case /input/case.json --out work/style_config.json`。
- 脚本从素材 JSON 中递归提取色板与字体，生成 `tokens.palette / tokens.font / tokens.stroke / tokens.icon`、`theme`、`style_rules`，并生成以对象名为键的 `object_style`（对象→令牌/形状规则/字体角色/定位规则）。
- 人工按 `task.md` 覆核：对象画法、图标形态、线宽、优先级、禁用色。用 `--override work/style_override.json` 覆盖，覆盖项写进 `sources` 与 `changes`。
- 色板不足时按 `references/config_schema.md` 的降级规则补齐结构色（背景/墨色/框线），并在 `uncertainty` 说明。

### Step 3 编写素材映射
- 运行 `python scripts/derive_style.py --mapping-only ...` 生成 `work/asset_mapping.json` 骨架。
- 映射以**对象名为键**（`asset_mapping: { "<对象>": {...} }`），一个对象一条记录，便于新图直接按对象查表。
- 逐对象补齐 `object / asset_id / asset_path / target_figures / render_rule / locator`；对象名须与 case 的 `objects` 逐字一致，且能在输入图稿里指到具体标签或图元。
- 对象比素材多时：允许一个素材服务多个对象，但要在 `render_rule` 写清差异（形状/大小/方向），不能把不同对象画成同一形态而丢失区分度。

### Step 4 生成/重绘系列图
- 若运行环境提供生图模型：**至少调用一次**（H11）；按 `references/workflow.md` 的 prompt 模板组装"样式令牌 + 对象映射 + 保留清单"，把返回图保存到 `work/generated/`，并在 `work/generation_record.json` 记录模型名/prompt/seed/时间与是否采纳。
- **权威图稿仍由 `scripts/build_series.py` 产出**：它复用输入 SVG 的几何与文本，只把令牌写进每个图元，保证内容零改动、文字可编辑、跨图样式严格一致。
- 生图结果仅作视觉参考或 PNG 预览；若它改了文字、节点数或方向，不得作为权威图稿，记入 `work/generation_record.json` 的 `rejected` 并回退到矢量路径。
- 命令：`python scripts/build_series.py --case /input/case.json --style work/style_config.json --mapping work/asset_mapping.json --work /app/work --out /app/output`。

### Step 5 一致性守门（主流程内，失败即回修）
- `python scripts/style_guard.py --work /app/work --out /app/output --report /app/output/audit/style_audit.json`
- 检查：文本逐字一致、图元计数一致、画布方向一致、所有颜色/字体/线宽来自令牌、系列图之间无游离样式。
- 任一项失败 → 回到 Step 2/3 修配置或映射，重跑 Step 4；两轮仍失败 → `status=partial`，在 `uncertainty` 写清是哪张图、哪个图元。

### Step 6 预览、契约对齐与交付
- `python scripts/make_preview.py --out /app/output --dpi 150` 生成 PNG 预览（本地栅格化，只作预览，不冒充生图模型输出）。
- `python scripts/contract_adapter.py --case /input/case.json --values work/values.json --out /app/output/result.json --artifacts <实际存在的文件...>`
- `values.json` 至少含：`figures`、`asset_mapping`、`style_config`、`preserved_content`、`preservation_check`（来自 `audit/style_audit.json` 的核对摘要）、`generation_record`、`sources`、`uncertainty`、`changes`、`status`。
- 契约字段名可能与本地不同：`contract_adapter.py` 依次用精确名、别名、语义关键词匹配；若仍出现 `defaulted_by_type`，按该字段语义把真实结果补进 `values.json` 再重跑，**不要改契约字段名**。
- 检查 `_contract_report.json`：`defaulted_by_type` 有值必须换成真实结果；`missing` 非空不得写 `success`。
- 复制本次实际使用的脚本/配置到 `/app/output/provenance/`，便于复跑与评审核查。

### Step 7 新增或替换图稿（复用路径）
1. 重读 `work/style_config.json` 与 `work/asset_mapping.json`，确认版本号，不新建一套样式。
2. 新图先按 Step 1 存指纹；替换图只在原画布内替换指定对象，其他图元与文本不动。
3. 按 Step 4 → Step 5 重跑；守门通过后只更新受影响的图稿与映射的 `target_figures`，其余图稿哈希应保持不变。
4. 在 `work/generation_record.json` 追加一条 `increment` 记录：新增/替换了哪张图、沿用了哪个配置版本。

## 3. 脚本

| 脚本 | 作用 | 失败时 |
|-|-|-|
| `scripts/inventory_figures.py` | 抽取 SVG 文本/图元/样式/方向指纹 | 解析失败记 `invalid`，不猜内容 |
| `scripts/derive_style.py` | 从素材生成样式令牌与映射骨架 | 素材缺色板 → 用结构色降级并写 `uncertainty` |
| `scripts/build_series.py` | 按令牌重绘系列图，保留几何与文本 | 图元计数变化 → 拒绝写出并报错 |
| `scripts/style_guard.py` | 跨图一致性与内容保留核对 | 任一项失败 → `status=partial` |
| `scripts/make_preview.py` | 生成 PNG 预览 | 无 PIL → 跳过预览并在 `uncertainty` 说明 |
| `scripts/contract_adapter.py` | 动态对齐 `output_contract` 写 `result.json` | 契约缺失 → 只写通用字段并标注 |

## 4. 异常处理

| 情况 | 处置 |
|-|-|
| 素材缺失 / 参考图缺失 | 不猜素材；用已有令牌完成其余图，缺失对象写 `unresolved` 并 `status=partial` |
| 生图模型不可用 / 生成失败 | 走矢量回退路径；在 `generation_record` 写 `not_called` 或失败原因，不宣称已生图 |
| 字体缺失 | 保留令牌中的字体族名，预览退化到系统字体；在 `uncertainty` 记录实际替换 |
| 尺寸不符 / 画布方向冲突 | 以输入画布为准，不缩放内容；冲突写入 `style_audit` 并 `status=partial` |
| 对象数量 > 素材数量 | 复用素材 + `render_rule` 区分，不合并对象 |
| 参考样式互相冲突 | 以 `task.md` 明示要求优先；其次素材色板；冲突写入 `uncertainty` |
| 输入图含整图转曲 | 无法保证可编辑：保留原图并注明 `text_layer_missing`，不得声称可编辑 |

## 5. 交付前自查

- [ ] `output_contract` 每个字段都有真实值，无占位默认值
- [ ] 每张图都有真实 `<text>`，文本与输入逐字一致，图元计数一致
- [ ] 系列图之间颜色/字体/线宽来自同一份 `style_config.json`
- [ ] `asset_mapping.json` 覆盖全部指定对象且能定位到图稿
- [ ] `style_audit.json` 全部通过；有失败项则 `status=partial`
- [ ] `generation_record.json` 如实记录是否调用生图模型
- [ ] `result.json` 的 `case_id` 正确、`artifacts` 里每个路径真实存在
- [ ] 提交包（若另行打包）只含文本文件

## 6. 平台出分后的修订

拿到平台评语后，先读 `references/feedback_adaptation.md`，按评语主题定位到最小改动点；
每次只改一个维度对应的文件并留 `changes` 记录。本地分只用于防退步，不与平台评语争辩。

## 7. 最小示例（示意，非真实案例结果）

见 `references/workflow.md` §7 与 `references/config_schema.md`；示例中的颜色/字体仅用于演示结构，不得复制到真实案例。
