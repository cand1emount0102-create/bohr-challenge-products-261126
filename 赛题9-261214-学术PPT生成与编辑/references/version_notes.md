# v5 版本说明与回退

## 1. 变更目的与范围

v5 是一次**低风险收敛**：保留 v3 的稳定主干，不回植 v4 的强制 story/editorial 构建器，也不把 v4 的
自创视觉带入 v5。各轮正式分数与复盘见工作区 `reports/`，不出现在 Skill 的运行依赖中。

- 继承 v3：内容工作台（证据 brief、模型主笔、硬门校验、数值/原文/角色/篇幅检查）、v1→v2 版本化编辑、
  原生可编辑文本、真实渲染、26 项 `check_deck.py`、动态 `output_contract` 对齐与诚实降级。
- 唯一的新增功能：`scripts/template_fidelity.py` 的只读审计，以及随 v5 的版本标签、流水线接入、
  `template_fidelity.json` 输出与文档说明。
- 未改：主题/母版/版式的生成方式、主笔和编辑算法、证据/数值阈值、图表标题/引用规则、平台提交契约。

## 2. 模板保真审计怎么读

`result.json → verification.template_fidelity` 与 `output/template_fidelity.json` 是同一份事实报告：

- `status = preserved`：模板中已有的 theme、slideMaster、slideLayout 及对应 rels 原始字节全部一致。
- `preserved_with_serialization_only_changes`：XML 经解析/C14N 后语义一致，仅序列化字节不同（例如命名空间顺序）。
  应披露为“未见主题/母版/版式语义改写”，不要称为字节级完全一致。
- `rewritten`：原有 XML 部件缺失、解析后不等，或成品新增母版/版式部件；须人工查看 `items` 中
  `status=modified/missing` 的条目及 `extra_structural_parts`，如实说明。此状态不会被审计脚本自动修复。
- `not_applicable`：没有模板可比；`unverifiable`：文件或部件无法解析/读取，**不等于保真通过**。
- 成品多出的 `ppt/theme/themeN.xml` 列在 `output_extras`（常见于配套 notesMaster 的主题），不自动判坏；
  新增的母版/版式列在 `extra_structural_parts`，会判为 `rewritten`。

报告只覆盖上述结构部件。版式重命名、仅新增或删除页面、占位符位置/文本变化、图片和字体嵌入变化等不在
此审计的结论范围内；“审计 preserved”不等于每一个可见像素都未变。需要人工对照时，直接打开成品与模板，
并结合 `check_deck.py` 的模板继承、字号、越界、备注分离和逐页审计。

## 3. 怎么复跑、怎么回退

- 全流程：`run_pipeline.py --phase finish` 在 `check_deck` 后执行只读审计，再进入 `finalize_result.py`。
  分步命令见 `references/usage.md`。审计只读取输入，不修改 `deck.pptx` 或模板；其失败不会把已成功的 deck
  改成失败。`finalize_result.py` 会把缺失报告记为 `not_run`，把脚本失败/解析失败记为 `unverifiable` 或
  `not_applicable`；不要把未审计读成通过。
- 回退：v3 的原始 Skill 文件仍保存在项目的 `261214_Q9/v3/`；发布物按文本快照保留，上一版的 GitHub 提交可在
  仓库历史中找到。v5 不改变运行时输入/输出契约，因此回退只需重新部署 v3 文件并重跑同一命令。
- v5 的本地回归证据与发布回执放在工作区 `reports/`，不塞进 Skill 资源目录。
