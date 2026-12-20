# 评分维度对齐与迭代记录

## 1. 维度 → Skill 机制 → 可核验证据

| 维度（分值） | 评分关注 | 本 Skill 的机制 | 留下什么证据 |
|-|-|-|-|
| 实际效果·任务完成度 15 | 主线成立、页序可讲、可编辑、可在模板中交付 | 九要素主线（`narrative_arc.md`）+ 模板包生成 + 占位符/备注页 + 图片等比 | `verification.json`（页数/模板继承/占位符）、`preview.pdf/png` |
| 实际效果·结果正确性 15 | 数字/单位/方法名/结论一致；图表编号对得上；不把示意图当数据 | 论文原文抽取（`analyze_paper`/`extract_figures`）+ `check_deck` 关键数值/可疑数值/引用/示意图检查 | `paper_analysis.json`、`figures_map.json`、`verification.json` checks |
| 实际效果·完整性 5 | 六类要素（主线/页结构/图表引用/讲解逻辑/模板约束/导出渲染） | 交付物 8 项 + 六类要素分别落到文件与字段；**原生表格页 + 双图并列**覆盖"大表格/多图并列" | `result.json` 契约字段、`slide_plan.json`、`evidence_map.json`、`speaker_notes.md`、`native_table` 自检 |
| 实际效果·可核验性 5 | 每页回溯到图/表/章节/页码；源文件+导出件 | 每页 claim+evidence 三段式；`sources` 全量列出；deck sha256 | `evidence_map.json`、`result.json.sources`、`verification.deck_sha256` |
| 使用增益·质量 15 | 相同输入下比裸模型更准、更稳 | 脚本接管契约/模板/数值/图号/自检；草稿保证最低结构质量；Agent 只做语言与判断 | 本地对照报告 `reports/q8_v*_vs_base.md`（同输入基线 vs 实验组） |
| 使用增益·效率 5 | 端到端耗时、人工返工 | 一条 `run_pipeline.py` 跑通；`use_notes.md` + `reproduce.py` | 运行日志、`render_log.duration_sec` |
| 使用增益·可验证 5 | 同输入同模板同版本的对照 | 基线与实验组共用同一 `cases/case_Q8.json` 与同一模板；本地评测器配对算分 | `evaluation/roundN/`、`reports/q8_*.md` |
| 创新增益 15 | 图表定位、模板占位符约束、备注与页面分离、方法链 | `pdfimages` 页序对齐、动态契约对齐、备注分离校验、可调配置、按评语迭代表 | `figures_map.method`、`verification.notes_separation`、`report/阶段报告-Q8.md` |
| 可靠体验 10 | 触发、稳定、异常处理 | frontmatter name/description；**无具体论文依赖的通用自检**；`failure_modes.md` 覆盖矢量图裁切/无模板兜底/OCR/字体回退/溢出/导出 | `usage_notes.md`、`verification.json`、`render_log.warnings`、`build_report.font_fallback` |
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
| 主线/页序/像段落搬运 | `slide_plan.role`、九要素覆盖 | 改 `deck_spec.json` role/title/bullets；必要时 `assets/slide_patterns.json` 文案 |
| 数字不对/单位错 | `verification.key_numbers`、`no_suspicious_numbers` | 以论文 PDF 为准改 bullets；修 `analyze_paper.py` 抽取规则 |
| 图号错/张冠李戴 | `figures_map.json` 的 `page/method` | 核对题注与页序；不可靠则只留文字引用 |
| 示意图当数据 | `schematic_qualified` | 标题/要点加"示意图（非实验数据）" |
| 模板/版式/字体被改 | `verification.template_inherit` | 不改 theme/master；修正 layout 名或构建逻辑 |
| 备注复述/缺失 | `notes_separation`/`notes_complete` | 改 notes 为讲法；阈值在 `deck_config.notes_jaccard_max` |
| 字号太小/溢出/页数超 | `font_body/font_title/no_overflow/slide_count` | 删字拆页；`deck_config.body_pt_candidates`（不低于下限） |
| 预览/可编辑问题 | `render_log`、`preview_pages` | 换渲染后端或修 notesMaster/主题独立 part 问题 |
| 契约字段/状态问题 | `_contract_report.json` | 用 `contract_adapter` 动态对齐；补真实值；status 诚实 |
| 文档/可复用不足 | `usage_notes.md`、`assets/` | 补使用说明/配置/示例，而非堆字数 |

## 5. 网站侧实测与改动→得分对应（第二轮起点）

| 次数 | attempt | 版本 | 平台分 | 状态/评语 | 关键观察 |
|-:|-:|-:|-:|-|-|
| 1 | 172145 | v3 | 未计分 | 平台格式预检：`assets/notes_master.xml` 不支持的 Skill resource（未扣次数） | 本地 preflight 白名单含 `.xml`，平台更严 → 改为 `notes_master.json` |
| 2 | 172146 | v3（修正后） | **75/100** | `scored`，Harbor 重放成功，`outcome=partial`，评语 "Received and graded in full. Solid — refine for a more complete and rigorous solution."（仅通用句，无分项明细） | 低于题面公开中位（约 78-79），差距集中在完整性/严谨性与隐藏案例泛化 |

### v4 改动假设 → 检验（本地/平台）
| 改动（假设） | 对应评分点 | 本地验证 | 平台检验 |
|-|-|-|-|
| 去掉 `check_deck` 里写死化学论文关键词的主线判据，改通用 role/证据/数值结构 | 实际效果（正确性/可核验性）+ 可靠体验：隐藏案例不会被误判 critical 导致 `status=partial` | 4:3 中文版式 + 矢量图/无模板等用例全部 `critical_failed=[]`；主案例 24/24 | 待提交 |
| 关键数值阈值 1.0→0.85 可配；引用覆盖与编造拆开 | 严谨性/可核验性：不因格式/阈值过严误降级 | 主案例仍 100% 覆盖；新用例 critical 不误报 | 待提交 |
| 论文表格渲染为原生 PPT 表格 + 双图上下/并排 | 实际效果（完整性/模板约束/大表格多图） | `native_table` 24/24；COM 打开并导出 12 页/633KB | 待提交 |
| 矢量图 `pdftotext -bbox + pdftoppm` 图区裁切 | 实际效果（完整性）+ 图表证据 | 矢量图 PDF 抽图 1/1，裁切结果经目检无正文混入 | 待提交 |
| 无模板兜底、OCR、Linux 字体回退 | 可靠体验（异常处理/稳定性） | 无模板用例 7 页成功渲染（内置模板）；字体回退逻辑在 Linux 走 `fc-list` | 待提交 |
| SKILL 两步走 + `polish_spec.py` | 使用增益（质量）/任务完成度 | auto 草稿 23/24，提示 `language_style` 未过 → 引导 Agent 必做 Step 4 改写 | 待提交 |
| 文档最小示例与迭代记录 | 生态贡献（文档/可复用/示例） | `references/quickstart_example.md` 标明示例；`SUBMISSION.md` 更新平台实测与限制 | 待提交 |
