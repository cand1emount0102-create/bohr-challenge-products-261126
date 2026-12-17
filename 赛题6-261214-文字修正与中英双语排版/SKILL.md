---
name: scientific-figure-label-bilingual-fix
description: 科研图文字修正与中英双语排版技能。给定原图、准确替换文本或中英对照表以及目标语言版本时，按对照表修正错字/科学符号/单位，安排长标签换行、字号与避让，核验图上文字与非目标图形，产出更新图稿、标签核对结果和符合 output_contract 的 result.json。不自行翻译术语，不改动非目标图形与指示关系。
---

# 科研图文字修正与中英双语排版

> 适用范围：题目已给定**准确文本 / 中英对照表 / 目标语言版本**的科研图标签修正。
> 不适用：自行决定科学术语翻译、重画整张图、修改数据点或箭头含义、把英文图擅自改成中文。

## 0. 运行时事实（每次先看，不靠记忆）

1. 输入在 `/input/case.json`，任务说明 `task.md`，资源清单 `environment/resources.yaml`；工作目录 `/app/work`，交付目录 `/app/output`。
2. **`output_contract` 只在案例的 `case.json` 里，字段名随案例变化**：Step 1 必须先读它，不能写死 `figures` / `label_check` 等字段名。
3. 提交包只收文本；运行时生成的图片、PDF 等只放 `/app/output`，不进 Skill 包。
4. 预算：64 次模型请求 / 900 秒 / 单次响应 16384 tokens；`SKILL.md` 保持精简，细节放 `references/`。

## 1. 硬规则（违反即扣分；编号用于自查）

- **H1 契约先行**：先读 `output_contract` 并列出字段清单，再决定产出结构；`result.json` 必须含 `case_id` 及契约全部字段。
- **H2 文本以输入为准**：错字、科学符号（大小写、上下标、希腊字母）、单位写法一律用输入给定的**准确文本**；不得自行翻译、改写或删掉科学限定语来缩短长度。
- **H3 语言版本严格**：`en` 图不出现中文，`zh` 图必须有中文，`bilingual` 必须中英同时出现且只按给定对照表配对；语言由案例字段决定，**不因提问是中文就把英文图改成中文**。
- **H4 保真优先**：除目标标签的文字层外，图形、颜色、线宽、箭头方向与数据点位保持不变；能用文字层替换就不重画。
- **H5 实际值才写进核对结果**：每条标签的 `actual` 必须来自**最终图稿上真实读到的文字**，不能写"打算写什么"；`match` 由比对结果计算，不能手填 `true`。
- **H6 长标签处理顺序**：原位容纳 → 词边界自动换行 → 字号在 `[0.8×, 1.0×]` 内缩小 → 在标签附近空白处避让移动。每次降级都要记入 `layout_plan`；不得删除限定语或把标签移出图外。
- **H7 字体显式且可回退**：记录 `font-family` / `font-size` / 行距；缺中文字体时按 `references/layout_rules.md` 的候选顺序回退并记录 `font_missing`，绝不输出方块字却声称排版成功。
- **H8 不捏造检查**：没跑过的渲染、OCR、软件兼容性检查一律不写；检查脚本失败就写失败原因。
- **H9 产物真实**：`result.json` 引用的每个路径都要在 `/app/output` 真实存在；缺项写 `status=partial` 并在 `uncertainty` 说明。
- **H10 生图模型受约束**：位图输入走生图/图像编辑通道时，提示词必须写"只改目标文字，其余像素/颜色/位置/箭头保持"，且生成后必须按 Step 4 复核；复核不过就重试一次，仍不过则退化到可编辑 SVG 重建并在 `uncertainty` 说明。
- **H11 可复跑**：把输入、标签表、布局决策、校验结果留在 `/app/work`；边做边记真实执行日志，便于平台 trace 与网站侧评语回来后定位到具体规则。

## 2. 步骤

### Step 1 读取契约与材料（先做）

- 读 `case.json`：取 `case_id`、`output_contract`（逐字段列清单）、目标语言版本字段（如 `language_version` / `target_language` / 中文键名）。
- 读 `task.md` 与资源清单：找原图路径、标签表路径、字体要求；确认原图是**矢量（SVG）**还是**位图（PNG/JPG/TIFF）**。
- 跑 `scripts/prepare_case.py`，产出 `/app/work/labels.json`（统一 `id/wrong/correct/zh/locator`）和 `/app/work/case_brief.json`。
- 若标签含中文，跑 `scripts/detect_fonts.py --require-cjk` 留字体探测证据；状态 `font_missing` 时按 H7 处置。
- 若对照表缺 `zh` 但要求双语：不要自己翻译，写 `unresolved` 并把 `status` 留待 Step 5 判 `partial`。

### Step 2 按来源修正文字

- **矢量 / SVG 原图**：跑 `scripts/fix_svg_labels.py`。它在原 DOM 上只改目标 `<text>`（用 `<tspan>` 承载换行），不重画任何非文字图元；输出 `/app/output/figure1.svg`。
- **位图原图**：按 `references/layout_rules.md` 的提示词模板调用生图/图像编辑模型，一次只提交一个目标语言版本；生成图落 `/app/output/`。若字形模糊、文字缺失或图形被改动，按 H10 退化到可编辑 SVG 重建。
- 多个标签挤在同一段文字里时，按标签顺序在同一 `<text>` 内分行，不要拆散或覆盖其他图元。

### Step 3 排版决策（按 H6 顺序执行）

- 估算文本宽度（ASCII 约 `0.55×字号`，CJK 约 `1.0×字号`），与原文本框/画布可用宽度比较；超长才换行。
- 换行优先在空格、斜杠、括号处；中英对照按 `English (中文)` 同行，放不下时中文另起一行并缩进。
- 仍溢出则缩小字号（下限 `0.8×`），再仍冲突则在标签周围空白区避让；用 `references/layout_rules.md` 的碰撞判据检查是否压到图形。
- 全部决策写入 `/app/work/layout_plan.json`（含字号、行数、行距、是否缩字、是否移位、原因）。

### Step 4 核验与标签核对结果（必做）

- 矢量产物跑 `scripts/verify_figure.py --input <原SVG> --output /app/output/figure1.svg --labels /app/work/labels.json`：
  它逐条比对**输出图上真实文字层**，检查错字残留、正确文本、中文/英文命中、图元与配色变化，并生成 `/app/output/label_check.json` 与 `/app/work/verification.json`。
- 位图产物没有文字层时：把生图返回的结构化文字清单（若有）与模型输出一起交给核验脚本；**无法从图上直接读到的文字不得自报为已确认**，在 `label_check.json` 标 `verified_by=model_report` 并在 `uncertainty` 写明。
- 核验不通过 → 回到 Step 2/3 修一次；仍不过 → 保持真实结果，`status=partial`，不掩盖失败。

### Step 5 result.json 与交付

- 用核验后的真实值组装 `/app/work/values.json`（图稿路径、label_check、language_version、layout_plan、verification 等）。
- 跑 `scripts/contract_adapter.py --case /input/case.json --values /app/work/values.json --out /app/output/result.json --artifacts <真实产物...>`。
- 检查生成的 `_contract_report.json`：`defaulted_by_type` 里的占位字段必须换成真实值；`missing` 非空时 `status` 不能是 `success`。
- 跑 `scripts/write_usage_notes.py`，把本次真实的排版参数、字体探测与限制写入 `/app/output/usage_notes.md`，并留 `reproduce.py` 复跑记录。
- 交付清单：`/app/output/` 内的更新图稿（**只交案例要求的语言版本**）、`label_check.json`、校验报告、`usage_notes.md`、`reproduce.py`、`result.json`、`_contract_report.json`；可选预览图按资源清单要求生成。

## 3. 脚本与参考

| 文件 | 职责 | 失败时 |
|-|-|-|
| `scripts/prepare_case.py` | 读契约/标签表/语言版本，统一成 labels.json | 字段缺失 → 写 `unresolved`，不猜译 |
| `scripts/detect_fonts.py` | 探测 CJK 字体并留证 | 未找到 → `font_missing` + H7 处置 |
| `scripts/fix_svg_labels.py` | SVG 文字层原位替换 + 自动换行/字号 | SVG 解析失败 → 退出码非 0，转位图/重建路径 |
| `scripts/verify_figure.py` | 图上文字与图元/配色实测核验，写 label_check | 读不到文字层 → 如实标 `unverified` |
| `scripts/render_preview.py` | 有渲染库时出预览位图 | 缺库 → 记 `tool_missing`，不声称已渲染 |
| `scripts/write_usage_notes.py` | 写真实运行说明与复跑记录 | 读取失败 → 相关字段写 `not_run` |
| `scripts/contract_adapter.py` | 动态对齐 output_contract 写 result.json | 缺字段 → `_contract_report.json` 标记 |
| `references/layout_rules.md` | 换行/字号/碰撞判据、字体回退、生图提示词模板 | — |
| `references/revision_protocol.md` | 网站侧评语回来后如何局部修订、避免过拟合本地检查 | — |
| `references/minimal_example.md` | 最小调用示例（示意，非真实案例结果） | — |

## 4. 异常处理

| 情况 | 处置 |
|-|-|
| 错字残留在输出图上 | 回到 Step 2 重新替换；核验不过不得交付 `success` |
| 长标签溢出/遮挡关键图形 | 按 H6 逐级降级；记录每一步参数，不删科学限定语 |
| 中文字体缺失 / 方块字 | 按 H7 回退候选字体；仍缺则标 `font_missing` + `partial` |
| 双语要求但对照表无中文 | 不自行翻译；标 `unresolved` + `partial` |
| 生图模型改动了非目标图形 | 重试一次（提示词加强保真）；再失败按 H10 退化 SVG 重建 |
| 案例要求英文但图上出现中文 | 去掉中文对照，只保留给定英文正确文本 |
| `output_contract` 字段未知 | 按类型补默认只是占位，必须在交付前换成真实值 |
| 原图无文字层（纯位图） | 不谎称可编辑；用生图通道并如实标 `verified_by=model_report` |

## 5. 交付前自查

- [ ] `output_contract` 每个字段都在 `result.json` 中，且不是占位默认值
- [ ] 错字/错误符号在最终图稿上已消失，正确文本和单位写法逐条可见
- [ ] 语言版本与案例要求一致，没有多交未要求的语言版本
- [ ] `label_check.json` 的 `actual` 来自最终图稿实测，核对结果覆盖率 100%
- [ ] 非目标图形、颜色、箭头方向未被改动（核验报告有实测数字）
- [ ] 换行/字号/字体参数有记录，遮挡/溢出已处置或如实标出
- [ ] `status` 诚实；所有引用路径真实存在；提交包里没有二进制文件

最小调用示例见 `references/minimal_example.md`（示意，非真实案例结果）。
