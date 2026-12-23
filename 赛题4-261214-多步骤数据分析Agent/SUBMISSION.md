# 提交说明 · Q4 多步骤数据分析 Agent

## 好任务

科研人员给来的常常是一批原始表格、一个 SQLite 库和一句需求，而不是干净的编程题。裸 Agent 容易在链条中途走偏：只读一半材料、把哨兵值当真实值、静默删行、报告数字与结果表不同源，失败后也不知道断在哪一步。本题要求把“导入 → 清洗 → 统计 → 作图 → 报告”做成真实可跑、逐步留痕、数字能回到数据行的工作流。

本 Skill 聚焦一个明确切口：**证据先行的多段编排与数字账本**。它不试图覆盖所有科研领域，而是保证同一批材料在同一次运行里串通，并且每个交回的结论都能被复核。

## 好作品

- **零参数一键入口**：`scripts/auto_run.py` 是首选调用方式——Agent 只需运行 `python scripts/auto_run.py`，它自动定位 `case.json`（优先 `/input/case.json`，再环境变量、当前目录）、从 case 的文件路径推断材料根目录、选 `/app/output` 与 `/app/work`（不可写则回退），跑完后落盘 `result.json` 并打印一行 `DONE` 摘要；任何失败都写 `status=failed` 的 result 与可读诊断，不静默退出。
- **首选真实标注图**：`scripts/plot_figure.py` 使用 matplotlib Agg 后端，从统计结果与清洗表直接出图：箱体（IQR）、中位线、均值菱形、确定性抖动散点、所绘观测的均值参考线/图例、标题、轴标目、分组 n、方法/p 值/效应量副标题；无分组时为带均值/中位数标线的直方图。一次产出可编辑 SVG 与默认 180 dpi 的高分辨率 PNG，`figure_manifest.json` 记录实际后端、版本、字节数和 n，`figure_code.py` 保存实际生效的绘图代码。
- **图只画进入检验的组**：分组图按 `comparison.groups` 与 `min_group_n` 取真正进入推断检验的组，数值型组名按数值升序；缺失分组的行只参与有定义的总体描述，不画成假类别；少样本组只留描述统计，不混入箱线图或检验 n。图上参考线改用所绘观测的均值并标 `plotted mean`，与副标题 n、散点数和箱体口径一致；全清洗表的 overall 均值仍只在统计结果与报告中另报。组多时加宽画布并旋转 42° 刻度、长组名旋转 15°、增高画布和底部留白，避免标签重叠；直方图、降级后端采用同一分组范围。
- **降级不冒充**：matplotlib 缺失或绘图失败时，pipeline 才调用纯标准库 `scripts/chart_engine.py` 生成确定性的简化 SVG+真 PNG，并在 `uncertainty` 与 manifest 中如实记录 `stdlib_chart_engine` 和降级原因；降级图只是简化形状预览，不宣称具备标注图的阅读质量。
- **入口与分工**：`SKILL.md` 定义触发条件、硬规则 H1–H8、六步主流程和失败处理表；`scripts/pipeline.py` 负责编排与最终状态收口，`profile_inputs.py` 做材料盘点、任务意图抽取与角色推断，`clean_table.py` 执行外置规则并留变更日志，`analyze.py` 做前提校验、全数值列描述、相关矩阵与按需回归，`build_report.py` 数字回填并生成账本，`contract_adapter.py` 动态对齐当次 `output_contract` 并按字段名+描述做语义槽位填充，`verify.py` 做五项交付前自检，`feedback.py` 把平台评语转成修订清单。
- **主流程**：先读 case.json 的 `output_contract` 和 task.md 的任务意图 → 盘点表格/SQLite 与编码 → 执行外置清洗规则（哨兵/空串标缺失、真值 0 保留、重复行可回查）→ 前提校验后选参数/非参数方法并给效应量与 CI，同时做全数值列描述与相关分析 → 由统计结果绘图并保存真实 PNG 预览与绘图代码 → 用同一计算结果回填报告与 `traceability.json` → 契约对齐 + 五项自检 → 最终重建 result 时保持自检得到的真实状态。
- **判断规则**：分析角色优先取任务说明点名的目标变量/分组列，其次用 `configs/defaults.yaml` 的 hints，再按基数/dtype 推断；宽表（默认 ≥4 列）的完全重复行保留首行，窄表只标记；正态性与方差齐性通过才用参数检验；样本不足、除零、零方差一律写 `partial` 或 `null`，不补 0。
- **契约可变、自检不写死字段名**：适配器按 `output_contract` 的真实字段名输出，例如契约写 `figure_paths / stage_results / evidence_ledger` 时不再额外把同一大对象换成 `figures / steps / traceability` 等别名重复塞入；`verify.py` 的 `collect_figures` 按图表文件后缀从契约结果里收集图路径并核对文件真实存在，`auto_run` 摘要同样读取实际图路径与步骤列表。最终状态由各步与自检共同决定：自检不过时即使随后重建契约字段，`status` 仍为 `partial`。
- **怎么复用**：换一份同结构材料只需改 case.json 的材料路径与 `configs/defaults.yaml` 的阈值；一键入口零参数，需要精确控制时 `--case/--out/--work/--data-root/--seed` 全部可传，没有写死盘符。
- **边界**：不推断缺失值、不补造科学数据、不做因果推断；SQLite 不可用时跳过库段并写明；需要出版级排版或外部知识补数的任务不适用。

## 好效果

- **验证环境**：本机 Python 3.13，pandas/numpy/scipy/pyyaml 可用，绘图实测 matplotlib 3.11.2（Agg、DejaVu Sans）；数据为按题面口径本地复刻的 Wine（180 行注入故障版，附 `lab.sqlite`）、Iris（153 行注入标签变体/重复/哨兵）、Concrete（1034 行大宽表）与 SQLite 库，**不是平台正式案例**。
- **本地对照口径**：只把本地复刻案例与自己的 v5 输出、固定规则验证器作防退化对照，不把本地自检当作网站评分；提交文件不写平台分数。
- **Wine 可核对观察**：原始 180 行，规则处理保留 178 行、删除 2 行完全重复（另标 3 个缺失哨兵单元格，不插补），行数守恒 `180 = 178 + 2`；5 条逐格变更日志（`flag_missing` 3、`dedup_keep_first` 2）。清洗后 `n=178`，alcohol 均值 `13.0006179775`、中位数 `13.05`、标准差 `0.8118265380`、均值 95% CI `[12.8805351363, 13.1207008188]`；前提校验后采用单因素方差分析，`p=3.3195037956e-36`、`eta²=0.6068787224`。报告含 106 个数字、账本 148 条，`未登记 []`、`坏链接 []`。
- **真实标注图观察**：Wine 的确定性固定输出为 SVG 48,827 B + PNG 95,269 B（180 dpi，三组 n=59/71/48，178 个观测点，matplotlib+saved_code）；Iris SVG 42,631 B + PNG 94,500 B（149 点，方法 Kruskal-Wallis H，`p=7.4490889934e-29`，`epsilon²=0.8735188487`）；Concrete SVG 211,330 B + PNG 260,820 B（数值升序的 13 个检验组、995 个观测点，Kruskal-Wallis H，`p=1.3692097781e-78`，`epsilon²=0.3972353376`；剔除的 1.0 岁组 n=2 与整体描述 n=1005 分别报告）。本地目视核查了 Wine、Iris、Concrete 的最终 PNG：长组名与多组刻度不重叠，标题、图例、脚注与副标题完整可读。PNG 是运行时辅助预览，不进入提交源码包。
- **稳定性观察（6 次实际运行）**：Wine 标准契约、Iris 故障表、Concrete 宽表、语义契约压力案例、task.md 点名目标变量案例，以及强制无 matplotlib 的降级回归，全部 `status=success`、五项自检 `all_pass=true`。其中前 5 次 matplotlib 成功，`fallback_reason` 为空；Wine/Iris/Concrete/Intent 的最终步骤为 5 或 6 条（无库者不含 02_sqlite），语义契约 6 条。语义契约压力案例实际走 `figure_paths/stage_results/evidence_ledger/quality_checks` 等自定义字段，四项语义填充与三项精确填充均无 missing/defaulted，自检仍能核到 SVG+PNG 并对齐状态。
- **降级回归**：用本地 shadow 模块强制 `import matplotlib` 抛 ImportError 后重跑 Wine，pipeline 如实落到 `stdlib_chart_engine / deterministic_svg_png`，产出 SVG 14,553 B + PNG 4,122 B（合法 PNG，4122 B 与 v5 降级图一致），`fallback_reason` 记录 ImportError，自检仍全过。这只证明降级链路与诚实标注可用，不把它当作标注图质量证据。
- **精简结果的可核对变化**：Wine `result.json` 从 v5 的 258,302 B 降到 81,392 B，顶层键由多别名展开收为 14 个：四个契约字段 `steps/report/figures/traceability` 仍由真实产物精确填充，另保留 `summary/data_driven_summary/sources/uncertainty/changes/quality_checks/limitations/case_id/status/artifacts` 等少量元数据；完整 stats、逐步记录和账本仍各自独立落盘。语义契约输出改为精确对齐其 7 个字段加通用元数据，不再为兼容旧检查而重复大对象；压力测试后修复了两个真实缺陷：自检只认 `figures` 而漏认 `figure_paths`，以及首轮自检失败后重建 result 会把 `partial` 错写回 `success`。
- **检验样本口径修正**：Concrete 宽表原有 15 个清洗后取值（含 8 行分组为空）与 1 个 n=2 的 1.0 岁组。v5 报告写"13 组、n=997"，但实际检验数组只含 n≥`min_group_n=3` 的组，共 995 行。v6 在 `analyze.py` 把 `comparison.n_total` 改为实际进入检验的观测数 995，新增 `n_input=997`、`min_group_n=3`、`excluded_groups=["1.0"]` 供审计；对坏组仅保留描述统计和行定位，并对检验数组长度作断言。报告、图副标题、箱线图点数现在同为 995，整体描述仍为 1005 行，不再混用口径。Concrete 的 p 值与效应量由同一实际检验数组计算，数值未变。
- **零参数与跨平台修正**：子进程输出统一按 UTF-8 解码（`encoding="utf-8", errors="replace"`），修复了在本地 GBK 默认代码页下读取中文步骤输出触发的 `UnicodeDecodeError: 'gbk' codec can't decode byte 0xac`；零参数入口与带参数入口在本机自动发现 case、选输出目录、跑通同一套产物。
- **已知限制**：本地数据与本地规则验证器只是防退化代理，不等于网站侧评分；默认字体 DejaVu Sans 不含中文字形时标题优先使用英文字段名/方法名；matplotlib 仅作为运行时首选依赖，不可用时自动降级并如实记录。GitHub 上传后以匿名只读回读确认远端内容；平台评分与评语只在收到后用于后续修订，不写入提交文件。
