# 评分对齐与迭代记录（rubric_alignment）

> 本地评测器（`evaluators/run_eval.py`，复刻案例）只用于**防退步、找缺陷、做 A/B**，不预测平台分。
> 平台分来自 `harbor-lbg` 重放 + LLM 评审，单次有 ±4 左右抖动；五次提交取最高分。

## 1. 六个维度的落点（v7）

| 维度 | 评审关心 | 本作品落点 | 可核验证据（在哪看） |
|-|-|-|-|
| 实际效果 40 | 产物是否真的可打开、可编辑、可放映、按模板 | 模板占位符/母版/主题/尺寸真继承；notesSlide；表格/图按原位；pptx 与预览一致 | `verification.checks`、`template_fit`、`deck.pptx` |
| 使用增益·质量 15 | 同输入下比裸模型更准更稳 | 脚本接管契约/模板/数值/图号；**逐字引文闸门**把"证据是否真实"机器化；改写工作表降低漏数 | `gates`、`deliverable.slides[].evidence`、`gain_evidence`、本地对照 `reports/q8_v7.md` |
| 使用增益·效率 5 | 端到端耗时、人工返工 | 2 次命令 + 1 次改写；`narrative.json` 只暴露 4 个可写字段；`manual_recheck_pages` 从 77 项代理工作量降到 0 | `gain_evidence.reduction`、`narrative_report.json` |
| 创新 15 | 解题思路有想法、不是模板套话 | 证据包自包含（`result.json` 单文件逐页可核对）：逐字 quote + 数值回证 + 四态显式 + 模板继承对账 + 降级链 | `deliverable`、`gates`、`template_fit`、`degrade_chain` |
| 可靠体验 10 | 触发、稳定、异常处理 | 10 步确定性流水线；三档抽图/文本输入；无渲染器诚实 `no_renderer`；预算熔断写在 SKILL §0 | `SKILL.md §0/§5`、`failure_modes.md`、`degrade_chain` |
| 生态贡献 10 | 可复用、文档齐全 | 参数集中 `assets/`；脚本全标准库；`references/` 9 份覆盖用法/写法/闸门/失败/评分 | `usage_notes.md`、`reproduce.py`、`scripts/`、`assets/` |

GitHub URL 单独放在提交包根 `GITHUB_URL.txt`；**不在运行产物伪造该文件**。

## 2. 本地验证口径（每次提交前跑）

- 主案例：`run_eval.py Q8 --outputs runs/q8_v7/output --skill 261214_Q8/v7 --baseline runs/q8_baseline/output`
  → 目标 ≥ 99.96/105（不退步）；`check_deck` 24/24；`gates.quote_gate.fails=0`、`numeric_gate.unbacked={}`。
- 压力案例（4:3 + 中文版式名 + 纯文本无图）：构建/渲染/自检不误杀；无模板/无图如实降级。
- 无渲染器模拟：`render.status=no_renderer`、无 preview.pdf、`status=success`（其余产物完整）+ uncertainty。
- `--paper-text`：`paper_extract.backend=provided_text`，页数一致。

## 3. 平台轨迹（网站侧实测；详细复盘见 `report/网站侧迭代记录.md`）

| 版本 | attempt | 平台分 | 相对 v3 | 方向 | 结论 |
|-|-|-:|-:|-|-|
| v3 | 172146 | **75.0** | — | 全链路确定性脚本 + 严格自检 | 当前最高 |
| v4 | 172214 | 68.67 | -6.33 | 扩功能（原生表格/矢量图裁切/默认模板/OCR/放宽阈值/polish） | 方向失败 |
| v6 | 174616 | 70.0 | -5.00 | narrative 工作表 + 通用主线 + language critical | 方向未奏效 |
| v7 | 待提交 | — | — | **证据包自包含 + 逐字引文/数值闸门 + 执行协议 + 诚实 no_renderer** | 见下 |

公开同题（n=2475）前 100：最高 83、中位 79.33；同 harness 有 81+。三轮复盘结论：
前几轮都在改"怎么生成 deck"（builder 侧），没有改"评审能直接核对什么证据"（artifact 侧）。

## 4. v7 改动 → 预期补上的失分点

1. **证据不在主文件** → `deliverable.slides[]` 逐页内嵌 `quotes[]`（type/locator/quote/page）与 `numeric_backed`；
   评审不开附件即可核对。
2. **无法证明数字有据** → `gates.numeric_gate` 把每个小数/百分数/带单位数对回本页逐字引文；`quote_gate` 保证引文逐字。
3. **模板继承只有一句话** → `template_fit.per_slide` 逐页 layout match + 5 项继承布尔 + 样例页移除数。
4. **增益只有文字** → `gain_evidence` 机器统计（quote_verified_rate / numeric_backed_rate / slides_with_evidence /
   manual_recheck_pages / reduction），明确标注 `internal_proxy`，不冒充平台分。
5. **执行协议不抗预算** → SKILL §0 七条（抄契约 → 骨架先行 → 每步落盘 → 广度优先 → 48 请求/700 秒熔断 →
   JSON 自检 → 不装包不编造）；`init_result.py` 让骨架先行一键可做。
6. **假预览** → 无渲染器时 `render.status=no_renderer`、删除旧预览、不写占位 PDF；`degrade_chain` 逐级登记。
7. **自检自伤** → 保留通用主线、`refs_valid` 0 编造 critical、`key_numbers` 1.0 critical；`language_style` 降回非 critical
   （记提示与 uncertainty），`refs_coverage` 非 critical，示意图只判被引用页。

## 5. 明确没做的（避免重蹈 v4）
原生表格页、矢量图裁切、默认模板兜底、OCR、自动 polish、放宽关键数值阈值——均不带入 v7。
