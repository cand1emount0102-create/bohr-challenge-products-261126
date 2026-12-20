# 提交说明 · Q4 多步骤数据分析 Agent

## 好任务

科研人员给来的常常是一批原始表格、一个 SQLite 库和一句需求，而不是干净的编程题。裸 Agent 容易在链条中途走偏：只读一半材料、把哨兵值当真实值、静默删行、报告数字与结果表不同源，失败后也不知道断在哪一步。本题要求把"导入 → 清洗 → 统计 → 作图 → 报告"做成真实可跑、逐步留痕、数字能回到数据行的工作流。

本 Skill 聚焦一个明确切口：**证据先行的五段编排与数字账本**。它不试图覆盖所有科研领域，而是保证同一批材料在同一次运行里串通，并且每个交回的结论都能被复核。

## 好作品

- **零参数一键入口**：`scripts/auto_run.py` 是首选调用方式——Agent 只需运行 `python scripts/auto_run.py`，它自动定位 `case.json`（优先 `/input/case.json`，再环境变量、当前目录）、从 case 的文件路径推断材料根目录、选 `/app/output` 与 `/app/work`（不可写则回退），跑完五段后落盘 `result.json` 并打印一行 `DONE` 摘要；任何失败都写 `status=failed` 的 result 与可读诊断，不静默退出。这消除了"参数顺序记错、路径写死、跑一半中断"这类高频失败。
- **确定性图表引擎**：`scripts/chart_engine.py` 用纯标准库（zlib+struct 手写 PNG 编码器）把统计结果同时渲染成 SVG 主图与**真 PNG 位图**，不依赖 matplotlib——本机实测无 matplotlib 也能产出合法 PNG。同一组几何量双格式输出、同源可复算，满足题面"可编辑产物要有真实 PNG 预览供检查"的要求；`plot_figure.py` 仅保留为可选 matplotlib 美化后端，主链不依赖它。
- **入口与分工**：`SKILL.md` 定义触发条件、硬规则 H1–H8、六步主流程和失败处理表；`scripts/pipeline.py` 负责编排，`profile_inputs.py` 做材料盘点、任务意图抽取与角色推断，`clean_table.py` 执行外置规则并留变更日志，`analyze.py` 做前提校验、全数值列描述、相关矩阵与按需回归，`chart_engine.py` 出 SVG+真 PNG 并把绘图代码存为 `figure_code.py`，`build_report.py` 数字回填并生成账本，`contract_adapter.py` 动态对齐当次 `output_contract` 并按字段名+描述做语义槽位填充，`verify.py` 做五项交付前自检，`feedback.py` 把平台评语转成修订清单。
- **主流程**：先读 case.json 的 `output_contract` 和 task.md 的任务意图 → 盘点表格/SQLite 与编码 → 执行外置清洗规则（哨兵/空串标缺失、真值 0 保留、重复行可回查）→ 前提校验后选参数/非参数方法并给效应量与 CI，同时做全数值列描述与相关分析 → 由统计结果确定性生成图 → 用同一计算结果回填报告与 `traceability.json` → 契约对齐 + 五项自检。
- **判断规则**：分析角色优先取任务说明点名的目标变量/分组列，其次用 `configs/defaults.yaml` 的 hints，再按基数/dtype 推断；宽表（默认 ≥4 列）的完全重复行保留首行，窄表只标记；正态性与方差齐性通过才用参数检验；样本不足、除零、零方差一律写 `partial` 或 `null`，不补 0。
- **怎么复用**：换一份同结构材料只需改 case.json 的材料路径与 `configs/defaults.yaml` 的阈值；一键入口零参数，需要精确控制时 `--case/--out/--work/--data-root/--seed` 全部可传，没有写死盘符。
- **边界**：不推断缺失值、不补造科学数据、不做因果推断；SQLite 不可用时跳过库段并写明；需要出版级排版或外部知识补数的任务不适用。

## 好效果

- **验证环境**：本机 Python 3.13、pandas/numpy/scipy/pyyaml（**无 matplotlib**）；数据为按题面口径本地复刻的 Wine(178 注入故障版)、Iris(150 bezdek 注入故障版)、Concrete(1030) 与真实 SQLite 库，不是平台正式案例。
- **对照方式**：同一输入分别产出"无 Skill 基线"与"加载 Skill"的产物；基线只有结论性报告与最简 result.json，加载后产出 6 条步骤记录（每段含输入/规则/结果/状态/证据）、逐格变更日志、147 条数字出处账本、SVG+真 PNG 图与绘图代码、五项自检报告。
- **可核对的观察**：Wine 本地复刻中，原始 180 行经规则处理后保留 178 行、删除 2 行完全重复，行守恒 180=178+2；组间比较先给出前提校验结果，再选单因素方差分析并同时给出 eta² 与 95% CI；报告里 `n=178`、`mean=13.0006`、`p=3.32e-36` 等数字都能在 `traceability.json` 中回到 `04_stats` 与清洗表行号；对所有数值列做了描述统计并给出按 |r| 排序的相关对。
- **稳定性观察**：Wine、Iris（标签变体归一到 3 组）、Concrete（大宽表）三种形态、语义契约压力案例、task.md 点名目标变量案例，共 6 次运行全部 `status=success`、五项自检 all_pass；**每次都在无 matplotlib 环境下产出合法真 PNG**（Wine 4122 B / Iris 3377 B / Concrete 8129 B，PNG 签名与 IHDR 校验通过）；零参数 `auto_run.py` 实测自动发现 case 并跑通同一套产物。
- **已知限制**：本地数据与本地测评器只是规则化代理，不等于网站侧评分（本地 100/105 仅用于防退化）；GitHub 目录已上传并匿名回读验证；平台评语回来后按 `references/feedback_playbook.md` 在新版本副本上定点修改，不把分数写进提交文件。
