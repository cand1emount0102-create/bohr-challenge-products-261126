---
name: q9-academic-deck-edit
description: Q9 v4 编辑叙事学术汇报。给定论文 PDF/TeX/文本（及可选模板、起始稿与受众/时长约束），先抽取原文证据和图源，再由执行 Agent 只写紧凑的 story.json；确定性编译器生成 11 种原生可编辑版式、逐页讲稿、证据映射、原生数据图和真实渲染预览，并通过 25 项成品审计、输出动态对齐契约的 result.json。无自动摘句兜底、无编造数字。
---

# Q9 v4 · 从证据到编辑叙事（Editorial Studio）

## 0. 何时使用

适用于把**一篇学术论文**改写成可放映、可编辑、可讲述的中文组会/会议汇报，交付：

- `deck.pptx`：全部版式由 PowerPoint 原生对象构成，可直接改字、改色、改图、改数据；不是把论文截图堆到白底 bullet 上。
- `result.json`：依运行时 `output_contract` 对齐；含 `slide_plan / evidence_map / speaker_notes / rendered_previews / render_log / verification / slide_gold / chart_policy / edit_log / version_history / run_log` 等。
- `preview.pdf` + 逐页 PNG：实际 PowerPoint 或可用后端渲染，供人眼复核。
- 本 Skill 的提交包只放**文本与代码**；生成的 pptx/pdf/png 留在运行目录，不打包上传 GitHub。

不适用：只要论文摘要、只要科研绘图、或只做模板母版美化。v4 是独立编辑设计系统，**不继承**旧模板的白底/占位符外观；可选模板会被读取为元数据与约束，但成品采用 v4 的封面—证据—边界—结论视觉语言。

## 1. 三条设计原则

1. **证据先于排版**：论文里的数值、实验条件、样本名、图号/表号/章节必须可追溯到抽取文本或原图；脚本不补写、不猜数。缺证据就写清不确定性。
2. **页面是论证，不是句子仓库**：每页有行动标题（一句话结论）、一个主要视觉关系（流程、矩阵、数字看板、柱子、能垒条、轨迹），解释放 notes。目标 10–13 页，≤14（硬保护上限 16）。
3. **成品必须以实际文件为准**：审计器打开 `.pptx` 读文本框、notes、原生 chart series 和内嵌图片哈希；预览必须实际渲染再目视复核。只通过规划 JSON 不算完成。

## 2. 输入与运行时

- 论文：PDF / TeX / txt 等；`inspect_inputs.py` 自动发现 `/input`、给定 `--case` 或显式 `--paper`。
- 可选：`template.pptx`、`starting_deck.pptx`、`figures/`、`case.json` 中的 `output_contract` 与约束（语言、受众、时长、页数、字号下限）。
- 运行时事实：**不要凭记忆写字段名**。`inspect_inputs.py` 把契约写到 `work/00_contract.json`，`finalize_editorial.py` 通过 `contract_adapter.py` 动态对齐。常见字段见 `result.json` 自身。
- 网络/API Key：构建、自检、渲染、打包均不需要。只有准备独立讲述的模型作者需要读论文并写 story；确定性流水线不调用外部服务。
- 跨平台：Windows 优先 PowerPoint COM 渲染；无 PowerPoint 时用 LibreOffice `soffice`（若可用）。无可用渲染后端时应如实失败/partial，不伪造预览。字体 Latin=Arial、East Asian=Microsoft YaHei，缺失时由渲染环境回退并在 `uncertainty` 说明。

## 3. 唯一常用入口

在 Skill 根目录（有 `scripts/ assets/ references/ SKILL.md` 的那一级）执行；使用当前任务的 Python（Windows 常为 `python.exe`，Linux 为 `python3`）。

```bash
# 第一遍：抽证据 + 给出可编辑 story 任务单（不会伪造成品）
python scripts/run_pipeline.py --phase prepare \
  --case /input/case.json --work work --outdir output

# 模型作者：读 work/editorial_brief.md、work/authoring_brief.json、work/paper_analysis.json、work/figures/
#           写 work/story.json（只写小 storyboard，不写 XML/pptx）

# 第二遍：校验 story -> 原生 deck -> 渲染 -> 25项审计 -> result.json
python scripts/run_pipeline.py --phase finish --work work --outdir output
```

- 已有合法 `work/story.json` 时，`--phase auto`（默认）直接走 finish。若文件不存在，auto 只做 prepare 并提示需要作者，不会把模板/旧稿当成品。
- `--refresh` 可强制重跑 inspect/analyze/extract；`--paper`、`--template` 显式指定资源；`--no-bundle` 不复制脚本进输出。
- 可单独重跑：`editorial_studio.py materialize|prepare`、`build_editorial.py`、`render_preview.py`、`check_editorial.py`、`finalize_editorial.py`；参数均支持 `--help`。

### 3.1 两阶段为什么拆开

| 阶段 | 脚本行为 | 负责者 |
|---|---|---|
| prepare | 抽取逐页文本、图表与元数据；生成 `paper_analysis.json / figures_map.json / editorial_brief.md/json / story_template.json / content_seed.json`；`story.json` 留给作者 | 规则脚本 |
| author | 基于证据选版式、写 claim/action title、视觉字段、逐页 notes；把推算值来源写 `derived_numbers` | 模型作者（本 Skill 的使用者） |
| finish | materialize 校验；编译 pptx；渲染；审计；打包 | 确定性脚本，不需要模型 |

`editorial_gate.required=true` 表示**必须有人写 story**；不是自动失败。prepare 会保留已存在的 `story.json`，不会主动覆盖。

## 4. story.json 速览（完整见 `references/story_schema.md`）

顶层 `schema="q9-editorial-story/v4"`、`meta`、`story`、`slides[]`。每页必有 `archetype/title/claim/evidence/notes`；按版式加字段。11 种版式：

| archetype | 作用 | 关键字段 |
|---|---|---|
| `cover` | 深墨绿开场，两行主张 | `title_lines`, `eyebrow`, `authors`, `affiliation`, `venue`, `hero` |
| `problem_cards` | 3–4 个并列瓶颈/问题卡 | `cards:[{tag,title,detail}]`, `lens` |
| `process_route` | 3–5 步原生流程路线 | `steps:[{tag,title,detail}]`, `principle` |
| `experiment_design` | 样本对照矩阵 + 方法支柱 + 条件 | `samples`, `methods`, `conditions` |
| `evidence_bento` | 原始结构/谱图 + 4 张数字证据卡 + 脚注 | `figure_path`, `figure_ref`, `figure_caption`, `metrics[]`, `footnote` |
| `signal_dashboard` | 原始光物理图 + 4 信号仪表 + so-what 条 | `figure_path`, `metrics[]`, `takeaway` |
| `performance_bar` | **原生可编辑簇状柱图** + hero 数字 + 对照脚注 | `series`, `groups[{label,values,selectivity}]`, `unit`, `hero[]`, `footnote`, `figure_ref` |
| `mechanism_board` | 数字卡 + 中间体链 + 原生能垒条 | `metrics`, `chain`, `bars`, `takeaway`, `footnote`, `figure_ref` |
| `stability_cycle` | 原生循环折线 + 核查清单 + 同位素深卡 | `hero`, `cycles`, `checks`, `isotope`, `footnote`, `figure_ref` |
| `boundary_cards` | 2×2 验证门槛/局限 | `cards:[{tag,title,evidence,detail}]`（设计为4张）, `lens` |
| `closing` | 深色收束：结构—性能—机理 + 下一步 | `title_lines`, `pillars[3]`, `next`, `eyebrow` |

写法：标题直接承诺本页结论（中文 ≤30 字）；正文只放数字/对照/因果骨架；每页 notes 约120–220中文字符，真正讲“为什么、证据如何支持、边界、过渡”，不逐字复读页面大数字。原图用相对 `work` 的 `figures/figNN_data.png`（来自 `figures_map.json`）。

## 5. 版式与可追溯交付

- **视觉系统**：暖纸底 `#F7F4EC` + 墨绿 `#102A2E/#0B2529` + 青绿 `#0E7C74` + 薄荷强调 `#62D6C3` + 琥珀 `#D98E2B`；Arial + Microsoft YaHei；16:9（13.333×7.5in）。用编号、短横线、大数字、色块让读者扫读论证，而不是只换一套颜色。
- **原生可编辑**：文本框、圆角卡、箭头/步骤、流程图标、原生条形、原生折线、簇状柱图都可在 PowerPoint 中直接编辑；中文上下标经 OOXML baseline 处理。
- **原图策略**：有原始图时直接嵌入（`embedded_original_source`）；柱图/稳定性曲线等仅当有精确数值时用原生图重绘并在 `chart_policy` 标注；流程图、机理条是**编辑性示意**，不冒充实测谱图。每个 Fig/Table 的用途逐项记录。
- **证据链**：`evidence_map.json` 页级 claim→定位；`slide_gold.json` 必保数字、引文、notes 在场；`speaker_notes.md` 可直接作讲稿；`version_history.json/edit_log.json` 记录重构。

## 6. 自检：不是“能生成”而是“可交付”

`run_pipeline --phase finish` 任一步失败即停，不会用旧版兜底。最终必须同时满足：

- `editorial_validation.json.ok == true`：schema、字段、图源路径、数字/引文、notes 非模板空话；
- `build_report.json.status == success` 且可解包：11页示例为 `slides=11 notes=11 native_charts=[7] pictures=[5,6]`（以实际论文决定页数与图源）；每页 notes 真实写入 notesSlide；
- `render_log.json.status == success`，PDF 页数=pptx 页数，逐页 PNG 存在且 mtime≥deck；
- `verification.json.all_pass == true`（本稿 25/25）：直接审计实际 pptx，检查未越界、标题字号≥22、notes 长度≥80 字符且与可见文案 bigram Jaccard≤0.62、空 placeholder=0、原生 chart 数据与故事绑定、原图字节 hash、模板/图表策略、渲染产物等；
- `result.json.status == success`、`_contract_report.json.missing == []`；
- 人工/多模态目视实际 PNG：标题不折孤行、正文不溢框、单位与数值不拆、色彩对比正常。**程序通过不等于视觉通过**。本 Skill 的开发稿即靠渲染后目检修掉了数处孤字/单位换行。

可单查审计：`python scripts/check_editorial.py --deck output/deck.pptx --spec work/editorial_spec.json --work work`。
质量细则与常见失败见 `references/quality_and_troubleshooting.md`。

## 7. 目录

```
v4/
  SKILL.md
  assets/deck_config.json     # 约束/字体提示（不是旧模板配置）
  assets/slide_roles.json    # plan role 命名
  references/story_schema.md
  references/quality_and_troubleshooting.md
  scripts/
    run_pipeline.py          # 唯一入口：prepare / finish / auto
    editorial_studio.py      # story 契约 validate + materialize（prepare 模式）
    inspect_inputs.py / analyze_paper.py / extract_figures.py
    build_editorial.py       # 原生编辑式编译器（11 archetypes）
    render_preview.py        # PowerPoint COM / LibreOffice
    check_editorial.py       # 25项实际成品审计
    finalize_editorial.py    # 动态 contract + 打包
    pptx_lite.py / contract_adapter.py / mini_template.py  # 底层
```

## 8. 失败时怎么修

- story 校验错误：按信息修 `work/story.json`（缺字段、数组长度、单位/引文不在证据、notes 太短/复述多）；**不要改原文或审计器来消除错误**。
- 渲染不可用：检查 `render_log.json` 与 PowerPoint/LibreOffice；没有成功渲染则不交付“预览”。在受支持环境重跑。
- 溢字/孤字：先改短该字段/换行文案或换更合适的 archetype，再重渲染；不要低于字号下限或把正文压成图。
- 只改文稿：编辑 `work/story.json` → `--phase finish`；每次 materialize 写 `work/versions/v4/` 快照与版本记录。
- 没有 story 或两次校验失败：保留 prepared/partial 状态并报告缺什么；不得伪造成功或把旧 bullet 草稿冒充 v4。
