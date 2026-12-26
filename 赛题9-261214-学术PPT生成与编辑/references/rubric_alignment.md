# 评分对齐与迭代记录（rubric_alignment）

> 本地测评器（`evaluators/run_eval.py Q9`）按平台题面的 40/25/15/10/10+5 口径做结构复刻，**只用于防退步与找缺口**，
> 不等于平台分（平台由隐藏 rubric 判"讲得好不好/每页叙事角色是否合理"）。不要为本地分改判据或写死字段。
> 本地 Q9 对照：平台公开最高 83.0 / 中位约 75.3（100 分制参考，仅作对照，不参与打分；v1 平台 69.33）。

## 一、分项 → 交付证据映射（自查用）

| 分项（满分） | Q9 交付证据 | 自查 |
|-|-|-|
| 任务完成度 15 | 契约 `output_contract` 9 字段全覆盖 + `case_id` + `status` + deck 有效/页数 ≤ 上限 | `_contract_report.json`、`check_deck` |
| 结果正确性 15 | 关键数值上屏且与论文一致（覆盖率阈值 `key_number_coverage_min=0.85`）；`Fig./Table` 引用命中且无不存在的编号（覆盖率 `refs_coverage_min=0.70`） | `q9.c.numbers`、`q9.c.refs` |
| 结果完整性 5 | 六类要素：论文主线、页结构、图表引用、讲解逻辑、模板约束、导出渲染 | `q9.c.six` |
| 结果可核验性 5 | 预览 PDF 页数 ≈ 幻灯片数；`render_log` 有 backend/files/fonts；`verification` 非空 | `q9.v.renderlog`、`q9.v.verify` |
| 质量增益 15 | 与无 Skill 基线（`runs/q9_baseline`）配对：实际效果提升 25pp 为满 | `--baseline` |
| 效率增益 5 | 产物/步骤不膨胀（脚本化 9 步一次跑通，返工少） | `gain.e` |
| 增益可验证性 5 | 同输入配对、可复跑（`reproduce.py` + `versions/` 快照） | `gain.v` |
| 新增能力 5 | 版本化编辑：`version_history` 质量 0.4 + `edit_log` 逐页 diff 质量 0.3 + 真实嵌图（≥3 张）0.3 | `q9.i.capability` |
| 方法改进 5 | 可复用方法与流程关键词（版本/回退/diff/受众/模板继承/证据定位等） | `q9.i.method` |
| 创新证据 5 | 基线对照存在（`--baseline` 配对） | `q9.i.evidence` |
| 调用与易用性 3 | `SKILL.md` 合法（name/description）+ 使用说明文件 | `q9.r.usability` |
| 运行稳定性 4 | 脚本可复跑 + 确定性/复跑说明 | `q9.r.stability` |
| 异常处理 3 | 覆盖缺图/位图、模板/占位符、溢出/页数、字体、导出失败 5 类处置 | `q9.r.errors` |
| 文档完整性 3 | usage 含 适用/限制/边界/依赖/示例/维护/版本 | `q9.e.docs` |
| 资源可复用性 4 | 脚本 + 结构化资源（json）+ 使用说明 + 示例 | `q9.e.reusable` |
| 分享推广价值 3 | 说明与示例完整可复用（非仅本次结果） | `q9.e.share` |
| GitHub 5 | `submission/GITHUB_URL.txt` 第一行链接（**先上传仓库再写**，本地评测不伪造） | `q9.g.link` |

## 二、Q9 独有的高危失分点（优先保）
1. `version_history` 为空 / 只有 1 条 / 缺 `what`/`why`/`rollback` → `q9.c.edit`、`q9.t.deliver`、`q9.i.capability` 同时掉。
2. `edit_log` 无 `before/after/change` 或 `<2` 条带 `reason` 的逐页 diff。
3. `slide_plan[].role` 缺失或没写叙事角色（不是只写机器角色名）。
4. 引用图号与论文题注不符 / 引用了不存在的图（尤其示意图页编号）。
5. 嵌图是占位框（媒体 <1KB）或图源未绑定 `Fig./Table`。
6. 编辑时把关键数值/引用删掉（`invariants` 非空）。
7. `result.json` 字段写死而非按 `output_contract` 动态对齐（契约一变即缺字段）。

## 三、迭代记录模板（每轮填，写入 `report/阶段报告-Q9.md`）
| 轮次 | 触发（评语/本地缺口） | 改动项（文件/参数） | 预期 | 复测分（实际/增益/创新/可靠/生态） | 采纳? |
|-|-|-|-|-|-|
| v1 | — | 初版 9 步流水线 + 版本化编辑 | 实际 40 / 版本记录满 | 本地 100/105；平台 attempt 172192 = 69.33（partial，通用评语） | 基线 |
| v2（激进轮 1） | 平台 69.33 远低于本地 100 → 判定 v1 过拟合本地化学论文/Office 环境/固定阈值 | ①语言与学科无关（`T()/pick_lang`、`slide_patterns.*_en`、`plan_role_en`、`mainline` 角色+通用词）；②跨平台渲染与字体（LibreOffice→COM→兜底、`ea_fallbacks_cross_platform`、`fc-list`）；③鲁棒流水线（不中止、`fallback_spec`、总是 finalize）；④阈值放宽（0.85/0.70、`chart_binding` 按 `n_fig_files`）；⑤新增交付证据（`slide_gold`、`chart_policy`、`run_log`、`verification.per_slide`、`time_sec`）；⑥可见图注；⑦缺模板合成默认模板（`mini_template.py`）；⑧`attach_uncited_refs` 挂载未引用图表 | 隐藏案例异领域/异语言/无 Office/缺模板时不崩、不误杀、不混排；证据面更全 | 本地 100.0/105 无退步；回归 en/limit8/minimal/startdeck/notpl/nopaper 全部 `status` 符合预期（无 Office 真实渲染 26/26） | 待平台出分 |
| v3 | 回到作者主笔/证据校验主干 | 内容工作台、证据 brief、版本化编辑 | 稳定可追溯 | 平台 69.6667（attempt 178512） | 保留为 v5 稳定主干 |
| v4 | 平台反馈 + 尝试自创 editorial 视觉 | 强制 story schema、原生图表重构 | 提升审美与叙事 | 平台 59.0 / partial（attempt 182114） | 不纳入 v5，保留复盘 |
| v5 | 最后机会，降低结构风险 | 以 v3 为主干；增加只读模板保真审计与版本说明 | 非回退，模板状态可核验 | 本地 26/26、preserved；平台待出分 | 当前提交 |

**v2 明确假设（对应平台检验）**：平台分低主要来自（a）隐藏案例与本地化学论文不同 → 写死的化学关键词/中文文案/100% 覆盖率/≥3 张实图判定造成 critical 失败或内容混排；（b）平台沙箱无 Office → 兜底 PDF 劣质 + `render_log.status=partial` → `status=partial`；（c）平台看"可核验证据"（页级金标准/图表策略/运行日志/时间分配/可见图注），v1 缺这些支撑 → 使用增益与创新分偏低。若 v2 得分上升则保留，若某维度无变化则下一轮收敛到精细化。

**原则**：每轮只动 1–2 个明确假设；改动前留 `version_history` 或目录备份；跌分回滚。
修改"内容/编辑"优先进 `work/edit_plan.json` 与 `assets/*.json`，不写死进脚本；不修改 `evaluators/`。
