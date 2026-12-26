# 提交说明 · Q10 学术 PPT 模板与格式适配

- 作品名：`academic-ppt-template-adapt`（学术 PPT 模板与格式适配 Skill）
- 版本：v5.0（2026-12-26，平台首轮 72 / 次轮 71.33 后的激进路线改造）
- 提交目录：`261214_Q10/submission/`（内容与 `261214_Q10/v5/` 一致，纯文本文件）
- GitHub：见 `GITHUB_URL.txt`（仓库 `bohr-challenge-products-261126` → `赛题10-261214-学术PPT模板与格式适配`）
- 运行入口（三阶段）：`bash run.sh`（阶段 A 证据就绪）→ Agent 主笔 `work/authored_deck.json` 并 `python scripts/authoring_gate.py validate --work /app/work` → `Q10_PHASE=finish bash run.sh`（阶段 C 套版渲染交付）。支持 `Q10_CASE / Q10_INPUT / Q10_OUT / Q10_WORK / Q10_PHASE` 覆盖。

---

## 一、好任务

真实科研组的组会/答辩/会议汇报几乎都在**给定模板**里完成：校院模板、会议模板、课题组模板规定了母版页脚、版式、主题字体配色、页面尺寸与字号下限。裸模型或通用 PPT 工具最常见的交付问题是：论文原文整段粘进默认模板、母版与版式没有真正继承、文本框溢出后靠把字号压到不可读来硬塞、图片被拉伸变形、图号与正文引用错位、只改前三页后面还是旧模板、导出后字体替换或图片丢失。

更隐蔽的问题是：即便版式完全合规，若由脚本一键把英文长句塞进占位符，页面仍然"读不成一场学术汇报"。本题要求做一个可被 Agent 调用的 Skill：读论文与模板 → **由 Agent 理解后主笔每页主张、要点、证据与讲稿** → 硬校验数值与图号 → 真正套用模板 → 受约束排版 → 交付可编辑 pptx、真实渲染预览、页级证据映射、模板套用与逐页偏差记录、覆盖运行时契约的 `result.json`。评测看三件事能否被他人复跑核对：模板是否真实套用、页内内容与源论文/图表是否对得上、整册版式与导出是否一致。

## 二、好作品

**方案**：纯 Python 3.10+ 标准库实现的 OOXML 适配层（不依赖 python-pptx）+ **三阶段作者稿门**，以"模板包只读 + 重建 slide/notesSlide"保证继承关系真实发生。

| 阶段 | 脚本 | 做什么 |
|-|-|-|
| A 契约与证据 | `run_pipeline.py --phase prepare` / `inspect_template.py` / `extract_paper.py` | 先读 `/input/case.json` 的 `output_contract` 与 `constraints`；解析模板版式/占位符/主题/页脚/尺寸；多工具回退抽论文（章节、图/表题注 `:` `.` `|`、页码、数值）；产出 `work/evidence_brief.json` 与空白骨架 `author_template.json`（明确示例，非正式答案） |
| B Agent 主笔 + 硬门 | `authoring_gate.py validate` | Agent 亲笔写 `work/authored_deck.json`；硬校验页数、必备页型、标题/要点长度、带单位数值命中 `paper.txt`、`figure_ref` 与 `evidence.locator` 图号一致且文件存在、讲稿 ≥8 字且与页面 Jaccard <0.62；任一硬错误即 exit 5，`--phase finish` 拒绝生成正式 deck |
| C 套版与渲染 | `build_deck.py` / `render_preview.py` / `stdlib_preview.py` | 复制模板包并删样例页，按占位符结构选版式（竖排版式扣分、中文版式名可识别）；标题/正文写 `<p:ph>`；版心按页面宽高比例（4:3/16:9 通用）；标题 28pt、正文 18pt（≥下限 16pt）；图片 contain 等比；写真实备注页（独立 theme2 的 notesMaster）；按容器估算裁剪要点**不缩字号**；原生渲染 LibreOffice → PowerPoint COM，均不可用时启用 `stdlib_preview.py` 同源轻量 PDF/PNG（如实标 `native_render=false`、`tool_missing=true`、`status=partial`） |
| D 双审计与契约 | `audit_deck.py` / `authoring_gate.quality_checks` / `contract_adapter.py` | 独立解析产物 OOXML 核对页脚/版式/主题/占位符/字号/越界/备注分离/图片等比；内容质量审计（证据定位/原文引用/图号/长度）并入 `verification.content_quality`；动态读 `output_contract`（精确/别名/语义词根加权匹配），缺值按类型留空并标 partial；输出 `result.json` 与 `_contract_report.json` |

**输入输出**：输入为 `case.json`、`paper.pdf`/`paper.txt`、`template.pptx`、`figures/`；输出在 `/app/output`：`deck.pptx`、`preview.pdf`、`preview_slideNN.png`、`result.json`、`_contract_report.json`，并打包 Skill 自身文本材料形成自包含复核包。

**适用条件与边界**：适用于给定论文 + 必须套用模板的学术汇报/模板迁移/换模板重排；不重绘图表、不生成科学数据、不改模板母版主题；示意图与实验数据严格区分；所有数值照录原文。`--phase auto --allow-auto-draft` 仅作应急降级，必然 `partial`，不得冒充正式交付。

**可调结构与二次迭代空间**：阈值与策略集中在 `assets/template_rules.json`，作者稿结构与硬门阈值在 `assets/outline_schema.json` 与 `authoring_gate.py`；内容唯一入口是 `work/authored_deck.json`，Agent 修订后只需重跑 `validate` + `--phase finish`；每次运行都在 `result.json.changes` 记录"改了什么、为什么"，`uncertainty` 记录降级事实，便于按平台评语单点调整并回滚（v3/v4 目录完整保留）。

**使用说明**：`SKILL.md`（触发条件、硬规则 H1–H8、三阶段流程、脚本清单、异常处理、自检复跑、最小示例、版本维护）；`references/usage.md`（适用/限制/边界/依赖/示例/维护/版本、异常处置表、复跑与确定性）。

## 三、好效果

**平台结果**：v3（attempt 172223）**72.00**，v4（attempt 174609）**71.33**（评语均为通用的 “Solid — refine for a more complete and rigorous solution.”，分项仅挑战所有者可读）。跨题对照发现：本地复刻分与平台分弱相关，通用性/一键自动化加固常负增益（Q10 v4 -0.67、Q8 v4 -6.33、Q5 v4 -1.75），而"证据 brief → 模型主笔 → 硬校验 → 渲染目检"的作者稿门带来正增益（Q9 v3 +0.67、Q8 v6 +1.33）。因此 v5 更换内容生产范式，而非继续堆通用性参数。

**本地对照（同一案例输入，同一本地评测器口径 40/25/15/10/10+5，仅用于防退步与找缺陷，不代表平台分）**：

| 产物 | 实际效果 40 | 使用增益 25 | 创新 15 | 可靠 10 | 生态 10 | GitHub 5 | 合计 /105 |
|-|-:|-:|-:|-:|-:|-:|-:|
| 无 Skill 基线（默认空白稿、普通文本框 11pt、5 页、无备注/无图/无渲染、result 仅 4 字段） | 12.18 | — | 2.38 | 1.0 | 0 | 0 | 15.56（单独） / 17.36（配对） |
| v3（模板继承 + 占位符排版 + 渲染 + 审计 + 契约；平台 72.00） | 40.0 | 25.0 | 15.0 | 10.0 | 10.0 | 5.0 | 105.0 |
| v4（4:3/中文版式、英文语言包、图号兜底、契约模糊槽、run.sh；平台 71.33） | 40.0 | 25.0 | 15.0 | 10.0 | 10.0 | 5.0 | 105.0 |
| **v5（本轮；作者稿门 + 内容质量审计 + 同源轻量渲染兜底 + 机械语言切换隔离）** | **40.0** | **25.0** | **15.0** | **10.0** | **10.0** | **5.0** | **105.0（Δ +87.64）** |

**本轮 v5 修改（假设 → 改动 → 验证）**：

| # | 假设（为何失分） | 改动 | 本地验证 |
|-|-|-|-|
| H1 | 一键自动成稿把英文长句直接塞进占位符，Agent 未参与内容主笔，主线与讲述质量弱 | `prepare` 产出证据 brief，强制 Agent 主笔 `authored_deck.json`，`authoring_gate.validate` 硬校验后才允许 `finish` | 主笔 12 页中文汇报稿：105/105、status=success、quality_pass=True；目检封面/图表页中文清晰无截断 |
| H2 | 机械检查通过但内容可能伪数字、错图号、讲稿复述页面 | 数值命中原文、`figure_ref` 与 `locator` 一致、讲稿 Jaccard 双阈值、内容质量并入 `verification` | 9 个负例（空稿/超长/伪数值/错图号/讲稿复述/缺定位/缺页型/页数超限）全部被硬门拦下，finish 拒绝生成 deck |
| H3 | 题面要求真实 PDF/PNG 预览；容器若无 soffice/PowerPoint，v4 直接留空整块丢分 | 原生渲染优先，缺失时 `stdlib_preview.py` 从同一 outline + 图片生成同源 PDF/PNG（Pillow 优先，纯标准库降级） | 模拟无原生渲染器：12 页 PDF + 12 页 PNG 生成，`backend=stdlib-layout-preview`、`native_render=false`、`tool_missing=true`、status=partial |
| H4 | v4 的 `language=en` 机械切换与模糊槽短词根可能误伤隐藏案例 | 语言以 case 约束为准，否则按模板/论文主体语言；模糊槽改词根加权得分与覆盖比例阈值 | 4:3 中文版式英文案例选中正确语言 `en`、10 页 0 越界；9 个未知契约字段 9/9 填充无默认 |

**局限（如实说明）**：平台隐藏 rubric 未公开分项，72/71.33 的扣分点无法逐项对应；上述为基于题面、跨题分数对照与运行方式的假设性改造。本地评测是结构/规则核验，不判断审美与讲述深度；原生渲染在本机为 PowerPoint COM，Linux 容器下依赖 LibreOffice（已提供同源轻量兜底并诚实标注）。
