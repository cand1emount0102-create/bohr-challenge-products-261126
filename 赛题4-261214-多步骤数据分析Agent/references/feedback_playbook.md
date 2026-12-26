# 平台出分后的修订手册

网站侧评分与评语回来后，按下面的顺序处理。**目标是根据评语改进 Skill 的真实能力，不是迎合本地测评器，也不是猜平台分数。**

## 1. 留档（工作区，不进提交包）
1. 把评语原文复制到 `261214_Q4/report/platform_feedback.md`，保留原话。
2. 若评语含分数，只在工作区记录；`SUBMISSION.md`、`SKILL.md`、任何提交文件都不写平台分数。
3. 记录对应 attempt / 版本目录，方便对照。

## 2. 生成修订清单
```bash
python scripts/feedback.py --feedback ../../report/platform_feedback.md --out ../../work/feedback_plan.md
```
脚本按关键词给出"复查项 + 主要改动位置"，只是待办，不代表自动修复。未命中关键词时，人工按 `SKILL.md` 的 H1–H10 判断。

## 3. 常见评语 → 定点改动
| 评语方向 | 先查什么 | 改哪里 |
|-|-|-|
| 数值不对 / 结果错误 | 抽样 3 个数字从源行重算；看哨兵、重复、类型不符是否被静默处理 | `scripts/clean_table.py`、`scripts/analyze.py`、`configs/defaults.yaml` |
| 步骤缺失 / 不可回溯 | 导入、有库时的 SQLite 审计、清洗、统计、作图、报告是否都有 input/rule/result/status/evidence；账本是否指向真实 step_id 与行号 | `SKILL.md` H2-H3、`scripts/build_report.py`、`scripts/db_audit.py` |
| 报告数字与结果不一致 | 报告是否全部由 `build_report.py` 回填；有没有手工改数字 | `scripts/build_report.py` |
| 方法选择依据不足 | 前提校验是否列出、主效应量与显著性是否绑定；事后比较是否有 Holm/BH、敏感性替代方法是否同报、相关是否做全族 FDR；不要拿事后显著代替主检验结论 | `scripts/analyze.py`、`scripts/posthoc.py`、`scripts/build_report.py` |
| 图注/图与数据不符 | n、单位、误差定义、p 是否来自 stats.json | `scripts/plot_figure.py` |
| 稳定性/异常处置 | 空表、列缺失、类型不符、编码错误、连接失败、权限不足、除零是否都显式降级；SQLite 审计无规则/坏库是否区分 not_applicable 与 failed；首选绘图失败是否真实降级并标 backend | `SKILL.md` §5、`scripts/pipeline.py`、`scripts/db_audit.py`、`scripts/chart_engine.py` |
| 契约字段不全 | 当次 `output_contract` 是否全部落位；`_contract_report.json` 是否还有 missing/defaulted | `scripts/contract_adapter.py` |
| 文档/复用不足 | 适用、依赖、示例、边界、维护是否齐全；示例是否标注示意 | `references/usage.md` |

## 4. 改后验证（防止越改越差）
1. 复制当前版本为 `v(n+1)`，只在新副本上改，保留回滚点。
2. 用同一批本地复刻数据跑无 Skill 基线与新版本，记录两个指标：**实际效果**与**使用增益**。任一退步就回滚该改动。
3. 跑 `python scripts/verify.py --output <输出目录> --work <工作目录>`，确认五项完整性自检；同时人工看 `result.status` 与步骤状态：如实声明 partial 的单组结果可能五项全过，但绝不能宣称主检验完成。
4. 篡改数据（`*_faulty.csv`）复跑：脚本不能崩、不能静默改数、状态必须诚实。
5. 同时回归首选 matplotlib 与 `PYTHONPATH` 指向无 matplotlib shadow 的降级路径，以及缺文件/空表/仅一组三种诚实失败/降级案例；更新 `SUBMISSION.md` 的"好效果"：写真实对照与已知边界，不写平台分数。

## 5. 一条纪律
本地测评器只是规则化代理，它的关键词检查不等于网站侧评审。若某条评语与本地检查冲突，以评语和题面为准，改进真实产物；不要为了让本地分上升而往产物里堆词、改阈值或伪造运行证据。
