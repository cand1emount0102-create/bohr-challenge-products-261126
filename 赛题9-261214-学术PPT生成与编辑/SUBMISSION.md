# Q9｜学术 PPT 生成与编辑 v4：从“放文字的学术页面”到“主编设计的证据叙事”

## 好任务

科研人员需要的不是一份能打开的幻灯片，而是一场能讲清楚、经得起追问、可继续编辑的学术汇报：每页只承担一个论证职责，标题直接说出该页的主张，关键读数有图示和证据定位，结构、性能、机制与边界形成一条因果链，而不是把论文句子缩短后逐条贴到模板上。

## 好作品：v4 把编辑判断变成模型可填写、程序可验证的故事结构

**入口。** 根目录 `SKILL.md`、`scripts/`、`assets/`、`references/` 是纯文本 Skill；脚本只依赖 Python 标准库与 `python-pptx`，真实导出依赖运行时 PowerPoint 或 LibreOffice。提交不含预制的 pptx、pdf、png、论文页缓存或固定案例的成稿答案。

**唯一主路径。** `python scripts/run_pipeline.py --case <case.json> --work <work> --outdir <out> --phase auto`。`auto` 有新输入就准备；没有经核验的故事停在作者门，不做自动摘要兜底。`finish` 只对合法的 `story.json` 编译，任何质量或渲染门失败都保留已写证据并以非零退出，不拿旧稿冒充新结果。

1. **证据归运行时所有。** `prepare` 用 `inspect_inputs.py` / `analyze_paper.py` / `extract_figures.py` 从真实论文提取页面文字、数值、题注、原图；生成 `authoring_brief.json/md` 和 `evidence_bank.json`。它不替模型写故事。
2. **编辑决策由执行 Agent 主笔。** Agent 读证据 brief 与 `references/story_schema.md`，写 `story.json`。开头用一个主张定调；问题页用三卡推矛盾；研究设计用原生四步流程；方法对照用四样本卡；结构/光学/性能/机理/稳定性各自采用不同的信息结构，而不是套同一个 bullet 模板。性能页把主读数、倍数、单原子/氧空位三个贡献拆开；机理页区分吸附、中间体、加氢能垒与脱附；限制页明说外推边界。
3. **模板只是原材料，新版式由原生对象构建。** `build_editorial.py` 按 `kind` 编译为可编辑的文本框、圆角卡片、流程箭头、条形指标、原生柱图/折线图（可提取工作簿数据），只把必须保真的论文图嵌入并注明 Fig.；不声称原图重绘，也不把示意动画推成实验数据。`build_report.json` 记录每个形状、字号和图表系列，透明可查。
4. **验证的是真实产物。** `check_editorial.py` 检测故事→导出稿一致性、版式/几何/页边界、字号下限、原生图表数据、原图字节、全套讲稿。`render_preview.py` 真调 PowerPoint 导出 11 张 PNG；作者必须实际查看这些 PNG，修正拥挤、错位、断行与孤字后再定版。审计的 PNG 视觉披露是“实际已目检”的记录，不是机器自动理解画面。
5. **合同交付。** `finalize_editorial.py` 动态对齐 case 的 `output_contract`，写出 `result.json`（状态、摘要、产物、证据、讲稿、局限）、`slide_gold.json`、`evidence_map.json`、`slide_plan.json`、`chart_policy.json`、`speaker_notes.md`、逐页预览、`usage_notes.md`。版本/失败日志留在 work，不塞进最终交付。

**本轮更新（相对 v3）。** v3 已有证据 brief、作者门和版本化编辑，但成稿仍主要是单栏文字+贴图，字号大、样式同质，换论文时容易回到“摘要换皮”。v4 保留证据提取、数值校验与诚实边界，重建原生编辑编译器：11 页对应 10 种不同叙事版式，固定字号层级保证可读且不再 16pt 文字只占三行；代码库从旧 20+ fallback 脚本收敛为 12 个有职责的模块，旧文档、示例 JSON、无用配置一并移除；主路径不再自动拼句，质量门直接针对最终 pptx。

## 好效果：可复查的本地实测，不冒充官方分数

- **已发生**：提交本轮的 v3 平台记录为 **69.6667**（attempt 178512，2026-12-23）。v4 在本地全新案例上生成的成稿为 11 页、11 页逐页讲稿；实调 PowerPoint COM 导出 11 页 PDF/PNG；`check_editorial` **25/25 通过**；结构交付成功，contract 字段无缺失。最终本地稿保存在工作区运行输出，作为实测证据，不提交到 Skill 仓库。
- **实际案例的编辑质量**：以固定 Q9 论文为例，最终 v4 将原来的模板式三/四条要点改写成：封面钩子；三瓶颈问题卡；四步合成流程；四组对照与三类证据仪表；结构四指标+原始 EXAFS/XPS 图；光学四个变化量+原始图；原生重绘的产率/选择性图与 4.2× 对照；吸附→中间体→能垒→脱附的机理链；20 h 稳定性轨迹+同位素证据；四类应用边界。数字 18.6、78.5%、92%、0.62 eV 等有事实库与讲稿溯源；原生图数据可从 pptx 工作簿抽查。以上是编辑与工程实测，不是平台审美/使用效果打分。
- **复用与负向检查**：新临时目录/新案例从 `prepare` 重建出简报和成稿，不借用主运行的故事或图片；缺 `--case` 返回非零；把 story 的问题卡删空会被 schema 门拒绝（exit 2）；人为删去含讲稿会触发审计 critical 失败（exit 4）。没有重新测 v1/v2 旧格式的演示或宣称跨模板/跨语言实验室全验证。
- **未证明**：尚无 v4 官方分数；不保证超过基线的多少分，也不把“更高级的设计”说成平台一定给分。已知边界是原生重绘仅适合有明确数值的简单柱图/折线/条形；复杂谱图、显微图保留原图；图质量受输入清晰度限制；PowerPoint COM 需要本机安装，Linux/无渲染器环境只能输出 partial 而非伪装成功。

## 复跑与结构

```bash
python scripts/run_pipeline.py --case /input/case.json --work /app/work --outdir /app/output --phase auto
# 无 story：读 work/authoring_brief.md 与 references/story_schema.md，写 work/story.json 后：
python scripts/run_pipeline.py --phase finish --work /app/work --outdir /app/output
```

源码注释、`references/story_schema.md` 与 `references/quality_and_troubleshooting.md` 说明每个 kind 所需字段、数据口径、模板/渲染探测和校验。`assets/deck_config.json` 只放显式设计令牌/阈值，`slide_roles.json` 是角色元数据；两者都不含案例故事或结果。最终价值由真实运行时 Agent 能否在该架构下继续写出好叙事和适应新论文来检验。
