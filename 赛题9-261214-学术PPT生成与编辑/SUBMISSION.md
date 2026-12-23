# Q9｜学术 PPT 生成与编辑 v3：先理解证据，再成为作者

## 好任务：论文不是素材桶，学术汇报需要一条可追溯的论证

科研人员需要把一篇论文变成一版能讲、能改、能复核的学术演示稿。难点不是把句子放进文本框，而是判断每页承担什么论证角色、哪些结果值得单独成页、哪些原图不能重绘、图表编号和关键数字怎样不被改错，以及修改后如何说清 before/after 并回退。

Q9 的固定案例同时约束论文、模板、受众、时长、页数与输出契约。作品不能只对示例论文有效，也不能用预制答案代替运行时生成；它必须由加载 Skill 的 Agent 实际完成从输入到结果的流程。

## 好作品：v3 是一条“规则脚本负责证据与约束，模型负责讲述”的工作流

**入口。** `SKILL.md` + `scripts/` + `assets/` + `references/` 构成纯文本 Skill。脚本只依赖 Python 与仓库自带模块；论文抽取优先使用本机 `pdftotext`/PyMuPDF，模板继承与渲染按运行时能力探测。没有 PowerPoint/LibreOffice 时不会假装成功，而是记录降级并标 partial。不得提交预制 pptx/pdf/png 或固定案例答案。

**主路径。**

1. **读契约、读论文**：`inspect_inputs.py` 读取 `case.json` 的 `output_contract`、约束和真实输入；`analyze_paper.py` 与 `extract_figures.py` 抽取逐页原文、数值事实、图表题注与真实图号，生成证据库。
2. **让执行 Agent 主笔**：`run_pipeline.py --phase prepare` 产出 `authoring_brief.md/json`，其中包含证据句库、角色候选、图注与高优先级数字。没有模型撰写的 `authored_deck.json` 时停在作者门，不静默退回自动摘句。作者须写出连贯标题、1–4 条要点、页级证据定位、逐字原文 `source_quotes`、口头讲稿和可见图注。
3. **先校验再做成稿**：`content_studio.py validate` 检查角色、条数/篇幅、占位符、原文逐字溯源、数字可核对、图号真实、示意图声明、笔记复述等；不合规的稿不进入构建。通过后由 `assemble` 生成真正可编辑的 v1，再由 `edit_deck.py` 记录逐页 diff、构造带快照/原因/回退的 v2。
4. **构建、真实渲染、再目检**：`build_deck.py` 继承模板版式与占位符，真实嵌入论文图片并写可见图注和备注。`render_preview.py` 的 PowerPoint/LibreOffice 后端实际导出 PDF/PNG；作者再打开图片收敛标题孤行、公式断行和过密要点。`check_deck.py` 对最终 pptx/spec 做 26 项检查，覆盖数字/图号证据链、模板、字号、溢出、备注、版本记录与编辑不变量。
5. **结构化交付与迭代**：`finalize_result.py` 动态对齐契约字段，写 `result.json`、`slide_gold.json`、`chart_policy.json`、逐页预览、版本与运行日志。后续换受众、换语言、压缩、插图或改写，经 `edit_deck.py` 的 `rewrite/compress/set_caption/...` 计划或 `--rollback` 回退，不直接手改成稿而丢失版本证据。

**适用与边界。** 适用于含论文 PDF/TeX/文本的学术汇报生成，以及已有 `starting_deck` 的版本化编辑。不是论文综述、科研绘图算法、纯文字润色或 PPT 软件本身。缺图、扫描件无法抽字、模板缺失、渲染器缺失或契约不支持时，应保留可核验降级并在 `uncertainty` 说明。官方运行环境将 Skill 安装到 `/skills/weekly-skill`，在 `/input` 读案例、`/app/work` 中间产物、`/app/output` 结果；安装/调用、边界、失败处置和最小示例见 `SKILL.md` 与 `references/usage.md`。

**本轮相对 v2 的关键改动。** v2 证明了流程能在本地过检查，却仍由自动摘句/模板句主导页面文案，v3 不再把“结构通过”当成“内容会讲”。新增证据 brief、模型主写稿、作者校验门；同时把观察真实渲染后的文字修订做成有原因、有 before/after、有快照的版本化编辑，而不是绕过检查手修成稿。对 v3 本地稿做了多轮真实 PNG 目检：标题缩至单行、要点去断尾/删虚词、图注缩至一行、密度较高的结构/光学/机理页重新分句但保留关键数字、图表引用及其定位。

## 好效果：平台暴露了质量上限；本轮先解决主因，结果待平台复评

- **已发生的事实**：v1 平台 69.33，v2 最终约 69.0，平台基础对照约 69.0；同期平台公开最高约 83，中位约 75.3（v1 阶段记录）。也就是说 v2 的通用化/鲁棒性修复没有带来平台分跃升，不能把本地满分当作平台效果。约束和稳定性是本轮要守住的底线，主要增量转向学术讲解质量和真实排版。
- **本地可复跑验证**：v3 示例（固定论文、20 分钟中文汇报）最终 `deck.pptx` 11 页、11 页备注；PowerPoint COM 真实导出 11 页 PNG；`check_deck` 26/26；`finalize_result` 成功、契约字段全部就绪。`evaluators/run_eval.py` 本地报告为实际效果 40/40、使用增益 25/25、创新 15/15、可靠 10/10、生态 10/10，总计 100/105（不含 GitHub 5 分）；这是本地结构/证据/完整性评测，不是官方预测。
- **回归与复用**：对旧 `starting_deck` 路径做了独立运行（10 页、真实渲染、26/26、success）；对英文 `--legacy-auto` 兼容路径做了独立运行（10 页、真实渲染、26/26、success）；fresh 中文路径验证了“无 authored 即停、无伪成交付”。按效率授权没有重复跑所有历史压力用例；上游处理仍保留缺图/缺模板/无渲染器的诚实降级，但不把它们包装成 v3 已验证的新增平台表现。
- **能与不能下的结论**：当前有证据表明交付物完整、真实可打开可编辑、数字/引用可追溯，且 v3 的工作流确实把文案主笔交还给 Agent；没有 v3 官方分数，不能声称分数增加。公开 GitHub 提交、平台复评和任何后续方向由用户根据出分决定；本包不预填、不伪造平台分数，不附二进制示例答案。

## 复跑入口（示例是接口说明，不是官方结果）

```bash
# 在装好本 Skill 的 Agent 环境中，以实际输入/输出目录替换
python scripts/run_pipeline.py --case /input/case.json --work /app/work --outdir /app/output --phase prepare
# 作者读 /app/work/authoring_brief.md 与 .json，写 /app/work/authored_deck.json 后：
python scripts/content_studio.py validate --work /app/work
python scripts/run_pipeline.py --case /input/case.json --work /app/work --outdir /app/output --phase finish
```

有既有 deck 时使用 `--starting-deck` 走导入/版本化编辑；无模型时仅兼容 `--legacy-auto`，不应把它当作 v3 质量主路径。完整方法与失败处理见 `references/usage.md`、`references/authoring_quality.md`、`references/edit_ops.md`。
