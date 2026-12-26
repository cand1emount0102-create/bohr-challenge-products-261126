# Q9｜学术 PPT 生成与编辑 v5：稳定证据主笔主干 + 只读模板保真审计

## 好任务

学术汇报的难点不是把论文句子塞进幻灯片，而是把论文变成一条可讲、可追问、可追溯的证据链：每页有明确叙事角色与主张，关键数字、图表引用与原文定位相符，演讲备注与页面文字分离，多轮编辑有快照、逐页 diff、原因和回退记录。最终还应真实套用输入模板、能编辑、能放映，并诚实交代渲染与证据边界。

## 好作品：v5 延续已经验证的 v3 主路径，只补一项轻量、只读的交付证据

**入口与依赖。** 根目录 `SKILL.md`、`scripts/`、`assets/`、`references/` 是纯文本 Skill。运行脚本只依赖 Python 标准库与 `python-pptx`（可选 `lxml` 用于 XML 规范化；缺失时使用标准库回退）；真实导出依赖运行时的 PowerPoint 或 LibreOffice。提交不含预制 pptx/pdf/png 或固定案例成稿答案。

**唯一主路径。** `python scripts/run_pipeline.py --case <case.json> --work <work> --outdir <out> --phase auto`。无 `starting_deck` 时，新输入先由 `content_studio.py prepare` 抽出逐篇证据 brief；执行 Agent 阅读后写 `work/authored_deck.json`，再 `--phase finish`。没有通过证据/数值/角色/篇幅校验的主笔稿会停在明确的作者门，不用自动摘句冒充成稿。

1. **证据归运行时所有。** `inspect_inputs.py` / `analyze_paper.py` / `extract_figures.py` 从真实论文抽取页面文字、数值、题注与原图；`content_studio.py prepare` 生成证据 brief，校验模型是否逐字引用并覆盖关键数值、图表引用、叙事角色和篇幅。规则脚本只抽取与校验，不替模型写作。
2. **内容由执行 Agent 负责。** `authored_deck.json` 中每页有可讲述的 claim、标题、页上要点、讲稿和原文证据。`validate` 做硬门检查后 `assemble` 组装 v1 spec。此路径不绑定论文主题、语言或固定页数；作者门是可恢复的正常停顿，不是崩溃。
3. **编辑可追溯。** `work/edit_plan.json` 的每次 rewrite/merge/drop/set_caption 都写原因，`edit_deck.py` 生成 v1/v2 等快照、`edit_log.json`、逐页 before/after diff 与 `version_history.json`（what/why/rollback）。`invariants` 防止压缩时丢失关键数字、图号或证据定位；可按版本回退。
4. **真渲染、真自检。** `render_preview.py` 依次尝试 LibreOffice → PowerPoint COM → 内置兜底，并如实记录 backend、页数、字体与时间；作者查看真实 PNG，发现拥挤、断行或孤字后写小粒度编辑并复跑。`check_deck.py` 的 26 项检查覆盖模板继承、占位符/字号/越界、备注分离、主线、数值、图表绑定、证据映射、版本记录、逐页 diff、回退与嵌图。
5. **v5 新增：只读模板保真审计。** `scripts/template_fidelity.py` 比较输入模板与成品中的 theme、slideMaster、slideLayout 及对应 rels：记录原始字节、SHA-256 与 XML C14N 结果，区分 `preserved`、`preserved_with_serialization_only_changes`、`rewritten`、`not_applicable`、`unverifiable`。它只写 `output/template_fidelity.json` 并汇总进 `result.json` 的 `template_used` / `verification`；不修改 deck、模板或构建算法，也不阻断交付。报告仅覆盖这些结构部件及其 XML 语义，不夸大为逐像素不变。
6. **诚实交付。** `finalize_result.py` 按运行时 `output_contract` 动态对齐 `result.json`，写出 slide_plan、evidence_map、speaker_notes.md、slide_gold、chart_policy、run_log、template_fidelity 等。若某步骤失败，记录真实 rc 与日志，不把 fallback 或未执行的检查写成成功；渲染降级、缺字段等进入 uncertainty/status。

## 好效果：可复查的本地证据，不冒充平台分数

- **版本取舍。** v4 的 editor 自创视觉路线有一轮正式平台结果 **59.0 / partial**（attempt 182114）；此前 v3 为 **69.6667**（attempt 178512），v1 为 69.3333、v2 为 69.0。正式结果未见可读分项，不能据此断言平台的具体扣分原因。因此最后机会选择回到稳定主干，v5 是 v3 + 只读审计的轻量版本，不把视觉重构当成已经验证的增益。v5 官方结果尚待平台。
- **本地实测（2026-12-26，固定 Q9 化学论文案例）。** 在全新 `runs/q9v5` 运行 `run_pipeline.py --phase finish`：11 页、11 页 notes，PowerPoint COM 真实渲染 PDF + 11 PNG，`check_deck.py` **26/26**，模板审计 `preserved`（25 个原始部件逐字节一致，其中 13 个 XML）。动态合同 9/9 字段有真实值，`status=success`，无缺失/默认字段。
- **相对 v3 的回归。** v5 成品与 v3 成品的 89 个包内条目名称一致；所有 XML/rels 的 C14N 规范化结果一致；11 张真实渲染 PNG 逐张 SHA-256 相同。差异仅在构建/打包元数据与新增的审计文件/版本标签，证明这轮低风险收敛未改变既有文稿、备注与视觉交付。
- **审计负向测试。** 单元夹具验证了 6 种情形：原样=`preserved`；改写主题色/删除原始主题=`rewritten`；仅序列化字节变化=`preserved_with_serialization_only_changes`；无模板=`not_applicable`；坏 zip=`unverifiable`。坏档不被误报通过，审计脚本不修复也不捏造 preserved。
- **已知边界。** 审计不覆盖占位符布局、图片/字体嵌入变化、纯文本编辑或逐像素差异；渲染后端依赖运行环境，没有 Office/LibreOffice 时如实标记 partial；证据/数值自动抽取有领域语言差异，模型主笔与关键事实仍应人工复核。平台真实使用效果与审美不由本地结果替代。

## 目录与维护

- `SKILL.md`：使用条件、运行时顺序、硬规则（H1–H11）、故障处置和资源索引。
- `scripts/`：内容工作台、输入/论文/图抽取、编辑与版本、模板构建、渲染、26 项自检、只读保真审计、最终合同对齐等。
- `assets/`：版式/角色/模式/编辑策略/默认模板参数等显式结构化资源；`deck_config.json` 的 `skill_version` 为 `q9-academic-deck-edit-v5`。
- `references/`：作者质量门、spec/ops 说明、失败模式、常见复跑和 `version_notes.md`（v5 范围、审计读法、回退）。`reports/` 保存本地回归与发布回执，不属于运行时依赖。

## 复跑

```bash
python scripts/run_pipeline.py --case /input/case.json --work /app/work --outdir /app/output --phase auto
# 无 authored_deck：读 work/authoring_brief.md，写 work/authored_deck.json 后：
python scripts/run_pipeline.py --case /input/case.json --work /app/work --outdir /app/output --phase finish
# 查看 outdir/preview_slideNN.png 后如需改标题/要点/图注：写 work/edit_plan.json，再执行同一条 finish
```

回退：v5 不改变 v3 的运行时输入/输出契约，可恢复已保留的 v3 文件并重跑同一命令；更多说明见 `references/version_notes.md`。
