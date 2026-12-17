# Q7 · 规范导出与文件检查 · 提交说明

## 好任务

本 Skill 面向「给定技术要求 + 已有 matplotlib 作图脚本」的科研图稿交付场景：输入是一份技术要求配置 JSON（文件名、目标格式、物理尺寸、分辨率、颜色模式、压缩、字体、字体嵌入、最小线宽、文件大小上限等）和一个提供 `make_figure()` 的 Python 脚本；期望产出是落盘的 TIFF/PDF/EPS 文件、逐项基于真实文件实测的 `preflight.json`，以及满足本案例 `output_contract` 的 `result.json`。

它解决的是科研绘图里最容易失分的一类问题：预览正常但导出后边缘文字被裁、特殊符号缺失、dpi/颜色模式/压缩与要求不符，或预检报告只是把 `required` 抄成 `measured`。把这件事做成可复用 Skill 的价值在于，判据是机器可核验的文件属性，而不是主观观感；一旦机制化，换样例、换格式仍然成立。

明确不处理：新增科学数据分析、重新设计图稿内容、在外部软件中做兼容性认证、把位图插值放大冒充高分辨率、把运行时二进制图件放进提交包。

## 好作品

提交包是可复用的文本 Skill，入口 `SKILL.md` 带有效 `name`/`description` frontmatter，并把硬规则编号（H1–H10）与运行时步骤绑定：先读 `case.json` 的 `output_contract`，再执行脚本，最后核对产物；失败、缺字体、超体积、文字裁切都有明确处置，不允许手改 `measured` 让检查"通过"。

脚本分工：

- `scripts/export_artwork.py`：唯一入口，接口固定为 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`。用别名归一读取配置，调用 `make_figure()`，显式设置字体族与最小线宽，渲染后逐文本核对画布边界，按格式导出，随后**重新打开落盘文件**实测 dpi、像素尺寸、颜色模式、压缩、体积（PDF 查 MediaBox/字体段/解压后的文本流，EPS 查 BoundingBox 与 PS-TrueTypeFont 段），生成 `preflight.json`、`result.json`、`_contract_report.json` 与 `usage_report.md`。
- `scripts/contract_adapter.py`：运行时发现 `output_contract`，把真实结果按字段类型对齐；未知字段触发 `defaulted_by_type` 时把状态降为 `partial`，不用空壳字段冒充成功。
- `references/requirements_schema.md`：字段别名、单位、容差与测量边界；`references/iteration_playbook.md`：平台评语回来后的定点修改手册（每轮只改一个主要假设、保留上一版）；`references/usage.md`：依赖、限制与调用说明。

复用方式：换案例时只换技术要求 JSON 与作图脚本，命令不变；`SKILL.md` Step 2 给出完整命令，`usage_report.md` 记录本次实际调用的复跑命令、版本和文件哈希。

## 好效果

实际做过的验证（本地复刻，不声称平台分数）：

1. 用本地复刻的 TIFF/CMYK/LZW/300dpi/3.5×2.6in 案例跑通端到端；独立用 Pillow 读回为 `CMYK 1050×780, 300dpi, tiff_lzw`，与预检一致；生成的预览图经人工查看，中文标签正常、边缘文字无裁切。
2. 用无 Skill 基线做同输入配对，本地评测器显示实际效果与增益均显著提升，全部 critical 项通过；本地完整分数只用于防退步，不作为平台分预测。
3. 自建五例压力矩阵：TIFF RGB+ZIP、TIFF 灰度+LZW、PDF 字体嵌入、EPS 字体嵌入、TIFF RGBA 透明。矩阵先后暴露三个真实缺陷（ZIP 别名、PDF 文本流被 Flate 压缩、EPS 字体段写法），修复后五例均达到 `all_pass=true`，且评测器无致命缺口。
4. 额外用字符串型 `preflight` 契约与未知契约字段测试：前者正确写路径，后者如实标 `partial`，没有伪造通过。
5. 执行轨迹按真实过程生成，通过 CLI 的 trace 校验（23 条事件、8/8 工具调用配对）；未编造 cost 或 token 用量。

仍会失败或有限制的情况：系统未安装请求字体时按候选字体回退，记录在 `font_family.note`；PDF/EPS 只做原始字节级结构与字体段检查，不做像素级渲染比对；位图无法反推原生细节和线宽，线宽以导出前 artist 实测并在报告中写明；外部软件兼容性未在平台环境实测，因此不作此类声称。
