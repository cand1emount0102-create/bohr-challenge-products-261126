# Q9 使用说明（usage）

## 适用
- 输入：论文（PDF / TeX / txt / docx）＋（可选）学术汇报模板 `.pptx` ＋（可选）既有 `starting_deck.pptx`；
  约束：`slide_limit`、`duration_minutes`、`language`、`audience`、`min_body_pt`、`footer_text`、`required_elements`。
- 交付：可编辑 `deck.pptx`、页级叙事 `slide_plan`（含叙事角色与 `time_sec` 时间分配）、`evidence_map`、逐页 `speaker_notes`、
  `rendered_previews`（PDF/PNG）、`render_log`、`template_used`、`verification`（含 `per_slide` 逐页核对），以及 Q9 专有的
  `version_history`（版本 what/why/rollback）、`edit_log`（逐页 before/after/change/reason）、`edit_summary`（不变量）、
  `slide_gold`（页级金标准）、`chart_policy`（图表插入策略）、`run_log`（流水线步骤日志）。
- 支持语言：`constraints.language` 为 `zh-*` 用中文（保留英文术语/单位），`en-*` 全英文；学科无关（不写死某学科关键词）。
- 支持既无模板又无既有 deck 的极端输入：合成内置默认 16:9 模板兜底并如实降级（`template_used.synthetic=true`、`status=partial`）。
- 场景：组会/答辩/会议汇报的「论文 → 幻灯片」；也支持对已有 deck 做内容压缩/扩写/换受众/换语言/换页序/插图后留版本记录。

## 限制与边界
- 不写论文精读结论、不重绘论文插图、不做论文写作润色；只做「论文 → 可讲页级 deck + 证据映射 + 可回溯编辑」。
- 不杜撰数值/引用：页面数字、单位与 `Fig./Table` 编号来自论文 PDF 原文；缺图时保留文字引用并记 `uncertainty`。
- 草稿是规则生成，受众语言改写可交 Agent；改写**不得**改数字、单位、图表编号与定位（`edit_deck.py` 的 `invariants` 核对）。
- 不改模板母版/主题/配色；版面观感、动画与转场不在范围内。
- 本地复刻与平台正式案例/模板可能不同，换模板后需重核 `available_layouts` 与版位几何。

## 依赖
- Python 3（脚本仅用标准库，无第三方 pip 依赖）。
- 可选系统工具：`pdftotext`（抽文本，缺失时回退 PyMuPDF/pypdf 或 `paper.txt`）、
  `pdfimages`（按页抽原始位图）、`pdftoppm`（PDF 页栅格化）。
- 渲染预览：LibreOffice（`soffice`）→ PowerPoint COM（Windows）→ 内置轻量 PDF 兜底；都没有时 `render_log.status=partial`。
- 字体：拉丁用模板主题字体；东亚字体优先模板主题 `ea`，缺失时 Windows 用 Microsoft YaHei、其他平台按 `fc-list` 在
  `ea_fallbacks_cross_platform` 中选首个可用字体（不声称已嵌入字体）。
- `notes_master.json`（assets）提供备注母版 XML，模板缺 notesMaster 时自动注入。

## 流程（9 步）
1. `inspect_inputs.py`：读 `case.json` 的 `output_contract` 与约束，探测模板/论文/`starting_deck`（兼容多套键名）；
   无可用模板时合成默认模板兜底。产出 `00_contract.json`、`01_inputs.json`、`02_template.json`、`paper_pages.json`。
2. `analyze_paper.py`：抽章节树、图/表题注、数值事实、研究问题/局限/结论句 → `paper_analysis.json`。
3. `extract_figures.py`：按 PDF 页序 + 题注顺序对齐并抽图 → `work/figures/`、`figures_map.json`。
4. `draft_spec.py`（无 `starting_deck`）或 `import_deck.py`（有 `starting_deck`）：生成 `work/deck_spec.json`（v1）；
   `draft_spec.py` 按 `language` 输出中/英文案，未被引用的 Fig/Table 以"另见/See also"挂到方法或背景页。
   Agent 打开审阅改写要点与讲稿（不改数字/单位/引用/定位）。
5. `edit_deck.py`：按 `work/edit_plan.json`（或 `--auto`）执行编辑 → `versions/v1|v2/deck_spec.json`、
   `work/edit_log.json`、`work/version_history.json`、`work/edit_summary.json`；`--rollback vN` 可回退。
6. `build_deck.py`：在模板包上生成 `outdir/deck.pptx`（占位符、等比图片、**可见图注**、notesSlide、自动字号、跨平台字体）。
7. `render_preview.py`：真实渲染 `preview.pdf` + `preview_slideNN.png` → `work/render_log.json`。
8. `check_deck.py`：26 项自检（`mainline` 为角色+通用双语关键词；阈值可调）→ `work/verification.json`（含 `per_slide`）。
9. `finalize_result.py`：按契约动态对齐 `outdir/result.json`，产出 `slide_gold.json`、`chart_policy.json`、`run_log.json`，
   打包 `usage_notes.md`、`reproduce.py`、`scripts/`、`assets/`、`versions/`、`edit_log.json`、`version_history.json` 等。

`run_pipeline.py`（鲁棒版）按顺序执行上述 9 步：任一步失败不中止，记录 rc/耗时/日志到 `work/pipeline_log.json`
（→ `run_log.json`）；spec 无效时 `fallback_spec` 生成 8 页诚实占位骨架；**最后总是执行 finalize**，缺 deck/verification
时写 `critical_failed` 并标 `status=partial`。

## 最小示例
```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
# 审阅改写 /app/work/deck_spec.json 要点/讲稿（不改数字/引用/定位）
# 需要自定义编辑时写 /app/work/edit_plan.json（见 assets/edit_playbook.json），重跑：
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output --redraft
# 只重跑编辑+构建+渲染+自检+交付（已有 v2 会被保留；要重做编辑先 --redraft 或删除 work/deck_spec.json）
```
分步等价命令（调试用）：
```bash
python scripts/inspect_inputs.py --case /input/case.json --work /app/work
python scripts/analyze_paper.py --work /app/work
python scripts/extract_figures.py --work /app/work
python scripts/draft_spec.py --work /app/work
python scripts/edit_deck.py --work /app/work --edits /app/work/edit_plan.json
python scripts/build_deck.py --spec /app/work/deck_spec.json --template input/template.pptx --out /app/output/deck.pptx
python scripts/render_preview.py --deck /app/output/deck.pptx --spec /app/work/deck_spec.json --outdir /app/output
python scripts/check_deck.py --deck /app/output/deck.pptx --spec /app/work/deck_spec.json --work /app/work
python scripts/finalize_result.py --work /app/work --outdir /app/output
```

## 复跑与确定性
- 全流程无随机采样、无时间相关分支（时间戳仅写入日志，不参与内容生成）；同一输入重复运行 deck 内容一致
  （zip 条目时间戳除外，`verification.json` 记 `deck_sha256` 便于比对）。
- `reproduce.py` 是 `run_pipeline.py` 的同义入口；`work/versions/` 保存编辑前/后 spec 快照，可逐版重现。

## 维护与版本
- 当前 `skill_version = q9-academic-deck-edit-v2`（`assets/deck_config.json`）。
- `assets/deck_config.json`：版面几何（含 `figure_caption`）、字号档、`key_number_coverage_min` / `refs_coverage_min`、
  `show_figure_caption` / `caption_pt`、`fonts.ea_fallbacks_cross_platform`、阈值与 `edit_rules`。
- `assets/slide_roles.json`：`role → plan_role`（中）/`plan_role_en`（英）叙事角色映射；
  `assets/slide_patterns.json`：默认标题（`default_title*/notes*_en`）/词表/术语对照。
- `assets/edit_playbook.json`：可用编辑操作（op）说明与默认自动序列。
- `scripts/mini_template.py`：无模板时合成默认模板（单独可运行：`python mini_template.py out.pptx`）。
- v2 回归案例：`runs/q9v2_reg/{en,limit8,minimal,startdeck,notpl,nopaper}`（本地验证用，不进提交包）。
- 变更时同步更新 `skill_version` 与本文件"维护与版本"段，并在 `report/阶段报告-Q9.md` 记"改动→得分"。
