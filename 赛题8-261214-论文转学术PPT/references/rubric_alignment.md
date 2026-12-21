# 评分维度对齐与迭代记录

## 1. 维度 → Skill 机制 → 可核验证据

| 维度（分值） | 评分关注 | 本 Skill 的机制 | 留下什么证据 |
|-|-|-|-|
| 实际效果·任务完成度 15 | 主线成立、页序可讲、可编辑、可在模板中交付 | 九要素主线（`narrative_arc.md`）+ 模板包生成 + 占位符/备注页 + 图片等比 | `verification.json`（页数/模板继承/占位符）、`preview.pdf/png` |
| 实际效果·结果正确性 15 | 数字/单位/方法名/结论一致；图表编号对得上；不把示意图当数据 | 论文原文抽取（`analyze_paper`/`extract_figures`）+ `check_deck` 关键数值/可疑数值/引用/示意图检查 | `paper_analysis.json`、`figures_map.json`、`verification.json` checks |
| 实际效果·完整性 5 | 六类要素（主线/页结构/图表引用/讲解逻辑/模板约束/导出渲染） | 交付物 8 项 + 六类要素分别落到文件与字段 | `result.json` 契约字段、`slide_plan.json`、`evidence_map.json`、`speaker_notes.md` |
| 实际效果·可核验性 5 | 每页回溯到图/表/章节/页码；源文件+导出件 | 每页 claim+evidence 三段式；`sources` 全量列出；deck sha256 | `evidence_map.json`、`result.json.sources`、`verification.deck_sha256` |
| 使用增益·质量 15 | 相同输入下比裸模型更准、更稳 | 脚本接管契约/模板/数值/图号/自检；`narrative.json` 把 Agent 的判断集中在"结论化主张+讲法"，`language_style` critical 保证改写真的发生 | 本地对照报告 `reports/q8_v*.md`（同输入基线 vs 实验组）、`narrative_report.json` |
| 使用增益·效率 5 | 端到端耗时、人工返工 | 一条 `run_pipeline.py` 跑通；改写只改 `narrative.json` 的 4 个字段（不编辑大 spec）；`usage_notes.md` + `reproduce.py` | 运行日志、`render_log.duration_sec`、`narrative_report.json` |
| 使用增益·可验证 5 | 同输入同模板同版本的对照 | 基线与实验组共用同一 `cases/case_Q8.json` 与同一模板；本地评测器配对算分 | `evaluation/roundN/`、`reports/q8_*.md` |
| 创新增益 15 | 图表定位、模板占位符约束、备注与页面分离、方法链 | `pdfimages` 页序对齐、动态契约对齐、备注分离校验、可调配置、按评语迭代表 | `figures_map.method`、`verification.notes_separation`、`report/阶段报告-Q8.md` |
| 可靠体验 10 | 触发、稳定、异常处理 | frontmatter name/description；23 项自检（含通用主线与 zh 语言把关）；`failure_modes.md` 覆盖缺图/模板/溢出/字体/导出 | `usage_notes.md`、`verification.json`、`render_log.warnings` |
| 生态贡献 10 | 文档、可复用资源、示例 | `SKILL.md`+`references/`+`assets/*.json`+`scripts/`；输出目录带 `usage_notes.md`/`reproduce.py`/`scripts`/`assets` | `/app/output` 文件清单、`_contract_report.json` |
| GitHub 5 | 公开可访问链接 | 提交包根 `GITHUB_URL.txt`（上传后校验） | 提交凭证（不在运行产物里伪造） |

## 2. 本地验证的边界（如实写进报告/SUBMISSION）

- 本地复刻案例（`261214_Q8/evaluation/case_local`：合成论文 PDF + 模板 pptx）**不是平台正式案例**；
  本地分只用于防退步、找缺陷、做 A/B，不能预测平台分。
- 本地评测器不评价"讲得好不好/版式美不美"；需要人工看 `preview.pdf/png`。
- 平台隐藏 rubric 可能关注本地未覆盖的点（叙事流畅度、讲解精彩度、真实平台案例的论文/模板差异），
  网站出分后按评语用 §4 的映射表定位改动点。

## 3. 每轮迭代记录模板（写进 `report/阶段报告-Q8.md`）

| 轮次 | 版本 | 改动假设（只改一个主假设） | 本地实际效果 /40 | 增益 /25 | 总分 /105 | 观察与结论 |
|-|-|-|-:|-:|-:|-|
| 1 | v1 | … | … | … | … | … |
| 2 | v2 | … | … | … | … | … |
| 3 | v3 | … | … | … | … | … |

决策表（为网站评语修订预留）：

| 日期 | 触发（评语/自检失败项） | 改动文件/参数 | 预期影响 | 复测结果 | 是否保留 |
|-|-|-|-|-|-|
| … | … | … | … | … | … |

## 4. 网站侧评语 → 快速修订映射

| 评语关键词 | 优先检查 | 最小改动 |
|-|-|-|
| 主线/页序/像段落搬运 | `slide_plan.role`、九要素覆盖 | 改 `narrative.json` 的 claim/title/bullets；必要时 `assets/slide_patterns.json` 文案 |
| 数字不对/单位错 | `verification.key_numbers`、`no_suspicious_numbers` | 以论文 PDF 为准改 bullets；修 `analyze_paper.py` 抽取规则 |
| 图号错/张冠李戴 | `figures_map.json` 的 `page/method` | 核对题注与页序；不可靠则只留文字引用 |
| 示意图当数据 | `schematic_qualified` | 标题/要点加"示意图（非实验数据）" |
| 模板/版式/字体被改 | `verification.template_inherit` | 不改 theme/master；修正 layout 名或构建逻辑 |
| 备注复述/缺失 | `notes_separation`/`notes_complete` | 改 notes 为讲法；阈值在 `deck_config.notes_jaccard_max` |
| 字号太小/溢出/页数超 | `font_body/font_title/no_overflow/slide_count` | 删字拆页；`deck_config.body_pt_candidates`（不低于下限） |
| 预览/可编辑问题 | `render_log`、`preview_pages` | 换渲染后端或修 notesMaster/主题独立 part 问题 |
| 契约字段/状态问题 | `_contract_report.json` | 用 `contract_adapter` 动态对齐；补真实值；status 诚实 |
| 文档/可复用不足 | `usage_notes.md`、`assets/` | 补使用说明/配置/示例，而非堆字数 |


## 5. 网站侧实测与方向选择（平台分是最终标准）

> 平台评语只有一句通用语（"Received and graded in full. Solid — refine for a more complete and rigorous solution."），
> 无分项明细；只能靠"同一版本的改动假设 → 分数变化"判断方向。平台公开基线：Q8 中位 78.0、p90 80.3、最高 83.0（n=100）。

| 版本 | 提交 attempt | 平台分 | 相对 v3 | 主要改动假设 | 结论 |
|-|-|-:|-:|-|-|
| v3 | 172146 | 75.0 | — | 全链路确定性脚本 + 严格自检（关键数值 100%、引用 0 编造且覆盖≥0.8、化学论文关键词主线判据） | 基线 |
| v4 | 172214 | 68.67 | **-6.33** | 扩交付面：原生表格页(9pt)、同页双图、矢量图裁切、无模板默认模板、OCR、放宽阈值(关键数值 0.85/引用 0.6)、自动 polish、两步改写 | **失败方向**：规模变大、自动产物变多、自检放宽，分反而降 |
| v6 | 本版 | 待出分 | — | 回退 v3 代码基座，换方向：**Agent 优先的轻量改写协议**（`narrative.json` 工作表）+ 去掉领域硬编码主线判据 + zh 任务 `language_style` critical 把关 + 严格阈值保留 | 见 `report/网站侧迭代记录.md` |

v6 的改动清单（全部从 v3 出发，不含 v4 的表格/矢量图/默认模板/polish）：

1. **新增 `scripts/apply_narrative.py`** + `run_pipeline.py` 4b 步：`--init` 生成 `work/narrative.json`（每页
   title/claim/bullets/notes 四个可写字段 + evidence/figures/keep_numbers/draft 只读提示）；填写后自动合并回
   `deck_spec.json`（备份 `deck_spec.pre_narrative.json`）并写 `narrative_report.json`（缺数值/丢数/中文占比/
   备注复述/示意图限定词/evidence 对齐/过长要点）。空字段沿用草稿，`narrative.json` 全空时完全不改 spec（兼容旧路径）。
2. **`check_deck.py`**：
   - `mainline` 去掉写死的化学论文关键词，改为"角色 + 证据 + 数值"通用结构判据（隐藏案例换论文不再误杀 critical）；
   - 新增 `title_match`（首屏与论文标题一致，非 critical）；
   - `refs` 拆为 `refs_valid`（0 编造，critical）与 `refs_coverage`（≥0.8，非 critical）；
   - `schematic_qualified` 仅当页面引用示意图编号时要求同页限定词；
   - 新增 `language_style`（zh 任务标题+要点中文占比 ≥0.35，**critical**）——把"页面还是英文草稿"变成显式失败，
     驱动 Agent 完成 narrative 改写后再交付。关键数值覆盖率仍为 1.0（critical）不放宽。
3. **精简并重写 `SKILL.md`**（253 行 → 约 200 行但重点前移）：§1 给出"2 次命令 + 1 次改写"最短路径、
   好/差改写对照、预期第 1 遍自检 22/23（只有 language_style）；§4/§5/§6/§7 保留流程、脚本表、异常处理、自查清单。
4. **新增 `references/narrative_writing.md`**（逐字段写法、三页好/差对照、notes 三句法、常见错误对照表）与
   `references/quickstart_example.md`（虚构输入 + narrative.json 写法 + 示例输出）。
5. `assets/deck_config.json`：新增 `refs_coverage_min=0.8`、`zh_min_ratio=0.35`、`bullet_warn_chars=95`、`narrative_hint`。
6. 版本号 `q8-paper-to-deck-v6`；`usage_notes.md`/`finalize_result.py` 文本同步。

**验证**（本地复刻案例，非平台案例）：v6 首遍（未改写）`check_deck` 22/23、`critical_failed=['language_style']`、
`status=partial`；填写 `narrative.json` 后重跑 `check_deck` **23/23**、`status=success`、本地配对 **99.96/105**
（实际效果 40/40、使用增益 24.96/25、创新 15/15、可靠 10/10、生态 10/10；GitHub 5 分不计入运行产物）。
4:3 中文版式压力案例同样首遍 22/23（仅 language_style），构建/渲染/自检正常。
