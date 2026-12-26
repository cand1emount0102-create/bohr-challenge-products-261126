# SUBMISSION · G01 系列图的素材与风格统一

## 好任务

本 Skill 面向"同一研究主题的系列科研插图"：输入是一组已有或待增补的图稿、对象说明、可用素材、参考图或明确的样式要求，由 `/input/case.json` 与 `task.md` 组织。典型诉求是：两张以上图的同类对象画法不同、图标/配色/字体不统一，新增或替换一张图时又要重新调细节。

期望产出是**一整套可继续沿用的东西**，而不是一句"统一风格"的建议：可编辑 SVG 系列图（含真实文字层）、PNG 预览、真实资产库、对象→素材→图稿的映射、带版本号的样式配置、结构化的任务理解与跨图差异分析、守门与交付自检、生成记录，以及满足本案 `output_contract` 的 `result.json`。

明确不处理：单张图的错字修正与双语排版、导出格式/DPI/色彩模式检查、从原始数据重新统计作图、替案例创造科学内容或补全缺失语义。

为什么值得做：系列图的一致性是可被核验的工程问题（文本逐字、元素总数、方向、令牌色/字体/线宽），而"规则复用"与"任务理解"决定了新增一张图时是否要重做一遍。把这两点制度化，比追求某一张图的观感更能迁移到平台给出的不同案例。

## 好作品

- `SKILL.md`：入口，包含 `name`/`description` frontmatter、H1–H10 硬规则、单命令主流程、任务理解核对、轻量生图辅助、增量复用路径、异常处置表与自查清单。明确规定 Skill 挂载于 `/skills/weekly-skill`（或 `/app/submission`）而工作目录为 `/app/work`，**所有脚本一律用绝对路径调用**，避免相对路径导致的执行失败。正文不含案例专属颜色/字体/对象名。
- `scripts/run_all.py`：**一键执行入口**，自动探测 Skill 根目录，用绝对路径串联 11 步（输入指纹 → 真实资产解析 → 任务理解与分析 → 令牌与映射骨架 → 映射核对 → 权威图稿 → 一致性守门 → 预览 → 生成记录 → 契约对齐 → 交付自检），写 `work/run_log.json` 与 `output/audit/delivery_check.json`。执行模型无需记忆 9 个子脚本的参数与顺序，在任意工作目录均可跑通。
- `scripts/analyze_task.py`：**任务理解与分析证据**。结构化解析 `case.json`/`task.md`/`resources.yaml`，产出 `task_analysis.json`（同时写入 `audit/`）：`task_understanding`（对象、素材、保留项、契约字段及来源）、`figure_analysis`（逐图指纹）、`consistency_diagnosis`（跨图配色/字体/线宽/方向差异）、`requirement_checklist`（R1–R7 要求→来源→验证产物）、`unknowns`。信息缺失如实保留，不静默假设。
- `scripts/asset_resolver.py`：从 case 全部素材源（JSON 清单、内联 SVG、独立 SVG/位图）解析出带**真实 `asset_id`、形状族、矢量规范与色板**的 `asset_library.json`，取代占位 ID。
- `scripts/derive_style.py`：基于资产库生成令牌化 `style_config.json`（含对象级 `object_style` 与 `apply_to_new_figure`）与以对象名为键的 `asset_mapping.json` 骨架；`task.md` 明示规则由 `--override` 覆写并留 `changes`。
- `scripts/build_series.py`：权威图稿生成器。复用输入 SVG 的几何与文本，按令牌统一颜色/字体/线宽，**默认不改对象形状**以保护科研语义；仅当显式传 `--place-assets` 且具备精确 `locators` 时才调用 `object_placer.py` 做 1:1 资产矢量落地。文本、元素总数或画布方向变化时拒绝写出。
- `scripts/style_guard.py`：主流程 Step 7 的 12 项守门（内容保真 / 样式统一 / 资产证据 / 形状保护或落地留痕），失败回 Step 2 修配置或映射而不是旁路叠一层审查。
- `scripts/make_preview.py` / `scripts/contract_adapter.py`：本地 PNG 预览（如实标注非生图模型输出）；运行时读取 `output_contract`，按精确名 → 别名 → 语义关键词动态对齐 `result.json`，输出 `_contract_report.json` 标明填充/默认/缺失。
- `USAGE.md` 与 `references/`：30 秒上手命令、证据文件索引、增量复用命令、配置 schema（含 `task_analysis.json` 与 `delivery_check.json`）、失败模式、平台评语驱动的修订入口与详细工作流（含轻量生图 prompt 模板）。

关键判断规则：任务理解先行（先读 `task_analysis.json` 再决定是否 override）；科学内容零改动优先于视觉统一；样式只从令牌出发、对象只从真实素材出发；权威图稿为含 `<text>` 的可编辑 SVG，生图模型至多 1–2 次轻量调用（对象图标校准 / 整图视觉候选），逐对象 prompt 写明「对象→真实素材→令牌色→画法」，未过内容守门者不得覆盖权威图；未调用就写 `not_called`；任何真实未解决项写 `status=partial`。

复用到新案例：一条 `run_all.py` 命令 → 核对 `task_analysis.json` → 必要时 `--override` 重跑 → 检查 `delivery_check.json`。新增或替换图稿时读取同一份配置版本，只追加 `generation_record.increment`。

## 好效果

验证均在本机用**本地复刻案例**完成（非平台正式案例），平台生图通道在本地不可用：

1. 工具与检查器自检：环境 CLI 0.1.61、令牌载入正常；`evaluators/selftest.py all` 七题全通过。
2. v7 一键执行路径验证：刻意将工作目录设为 `round7/work`（模拟平台的 `cwd=/app/work`），以绝对路径调用 `run_all.py`，11 步全部成功，产出的 `work/run_log.json` 与 `audit/delivery_check.json` 7/7 通过；同时验证了 case 相对路径在 `cwd≠案例根目录` 时的多级根解析（已在 `svg_utils.py` 与 `asset_resolver.py` 加固）。
3. 基础用例（配对同一弱模型基线）：实际效果 40/40、使用增益 25/25、创新增益 15/15、可靠体验 10/10、生态贡献 10/10，本地总分 **100/105**（仅缺提交包才有的 GitHub 链接项，未在运行产物中伪造）；守门 12/12、契约 4/4 无默认、逐图文本零改动。
4. 泛化压力用例（换色板/字体 Georgia/3 图含竖版/`output_contract` 字段名全换）：3/3 图内容保留、守门 12/12、契约 4/4 填充、交付自检 7/7；本地评测 68.19/105 与上一版完全持平，其中"沿用参考样式"项得 0 是检查器固定读取本地示意色板、而压力用例故意换色板所致，属夹具边界，未改评测器也未迎合夹具配色。
5. 资产落地压力用例（自制：3 个真实内联 SVG 图标素材、3 图含竖版、全新色板/字体/契约）：3/3 内容保留、守门 12/12、契约 4/4、交付自检 7/7，本地评测 68.19/105 与上一版持平；默认只统一令牌、不改语义形状。
6. `--override` 覆写路径验证：按 `task.md` 明示规则把字体改为 Georgia、色板替换为新色板后重跑，守门 12/12、契约 4/4、交付自检 7/7，覆写留痕写入 `style_config.json#changes`。
7. 反例与降级：v1 首次构建因 SVG 默认命名空间写成 `<ns0:svg>` 导致文字层判废，已修为保留默认命名空间；生图模型、PIL 或字体缺失时按 `references/failure_modes.md` 降级并如实记录，不编造工具输出。

仍有限制：本地无法覆盖平台生图模型的美术质量与风格观感；不做像素级重叠检测；`output_contract` 的真实字段只在平台容器下发，本 Skill 只保证运行时读取与对齐；对象与图元的语义对应在 `task.md` 未明示时只保留 `#object` 语义定位，不猜位置。平台出分后的修改入口见 `references/feedback_adaptation.md`。本文件未填写任何平台分数、账号或令牌。
