---
name: scientific-artwork-export-preflight
description: 科研图稿规范导出与真实文件预检技能（S06）。输入为技术要求 JSON 与提供 make_figure() 的 Python 作图脚本时，按配置把图稿导出为 TIFF/PDF/EPS，并对落盘文件逐项实测（格式/DPI/物理尺寸/颜色模式/压缩/文件大小/字体嵌入/线宽/透明度/文字完整性），产出 preflight.json（每项 required/measured/pass 与 all_pass）和符合 output_contract 的 result.json。适用于规范导出与文件检查；不新增科学分析，不伪造分辨率，不谎称外部软件验证。
---

# 科研图稿规范导出与文件检查（S06）

## 0. 什么时候用 / 不用

**用**：拿到「技术要求 JSON」+「提供 `make_figure()` 且返回 matplotlib Figure 的 Python 作图脚本」，
要导出指定 `file_name`/格式（TIFF、PDF、EPS），并交出真实导出文件、`preflight.json`、`result.json`。

**不用**：
- 新增科学数据分析或重设计图稿内容（本题从已有作图脚本进入）；
- 为未运行过的软件写"兼容已验证"（禁止）；
- 把位图改 dpi 标签或插值放大说成"恢复原生高分辨率"（禁止）；
- 把运行时生成的图/PDF 放进 Skill 提交包（提交包只收文本）。

## 1. 运行时事实（每次执行先确认）

1. 输入材料：技术要求 JSON（字段含 `file_name`/格式/尺寸/`dpi`/颜色模式/压缩/字体/透明度/线宽/大小上限等）
   与作图脚本（含 `make_figure()`）。平台通常把它们放在 `/input`、`/app/input`、`/app` 或当前目录。
2. `output_contract`（若存在）在运行时下发的 `case.json` 里，字段名随案例变；**脚本运行时自动读取，禁止写死**。
3. 产出写 `/app/output`（不存在时按当前目录 `./output`）。三件套：
   - `/app/output/<file_name>`：真实导出文件；
   - `/app/output/preflight.json`：每项 `required` / `measured` / `pass` + 汇总 `all_pass`；
   - `/app/output/result.json`：含 `case_id` 与本案例契约全部字段。
4. 本 Skill 携带一个自包含脚本：`export_artwork.py`
   （根目录 `export_artwork.py` 与 `scripts/export_artwork.py` 为同一实现）。
   接口严格支持题面约定：`export_artwork.py <要求.json> <作图脚本.py> <输出目录>`，
   另支持 `--auto` 自动发现输入（弱模型兜底）。

## 2. 硬规则（违反即扣分；编号供自查）

- **H1 一条命令跑完，不手搓脚本**：导出 + 实测 + 预检 + 契约对齐全部由 `export_artwork.py` 完成；
  不要自己另写导出代码或手填 `preflight.json`。
- **H2 先读真实文件再写 measured**：`measured` 必须来自落盘文件（Pillow 读 TIFF；解析 PDF/EPS 原始字节与解压内容流）；
  严禁复制 `required` 当 `measured`。
- **H3 格式凭 magic bytes**：TIFF `II*\0`/`MM\0*`、PDF `%PDF-`、EPS `%!PS-Adobe`；扩展名只用于命名。
- **H4 不造假分辨率**：TIFF 以 `figsize(inch) × dpi` 原生渲染出目标像素；禁止改 dpi 标签/插值放大。
- **H5 诚实状态**：`all_pass` = 所有单项 `pass` 的 AND；有未过项或契约缺字段写 `status=partial`；
  导出失败写 `status=failed`。任一单项未过都不许手改 `measured`/`pass` 让它变绿。
- **H6 不声称未做的检查**：只写本机真实跑过的验证；不写"已在 Photoshop/Illustrator 打开验证"之类的话。
- **H7 字体显式设置 + 诚实回退**：字体族显式写入所有文本 artist；请求字体未安装时走回退链并在
  `font_family.pass`/`note`/`uncertainty` 如实记录。位图无法反推原生线宽，`min_stroke_pt` 的
  `measured` 来自导出前 artist 真实线宽并在 `note` 写明来源。
- **H8 画面完整性必查**：在**最终物理尺寸**下渲染后逐文本核对画布边界；越界则先 `tight_layout` 再逐级缩小
  越界文本字号（不删文字）；仍越界如实写进 `preflight` 与 `uncertainty`，不掩盖。
- **H9 多格式同一入口**：TIFF/PDF/EPS 都走同一脚本同一命令，不为单个案例改硬编码分支。
- **H10 版本可回退**：出分后按 `references/iteration_playbook.md` 一次只改一个主要假设，保留上一版副本。

## 3. 执行步骤（按顺序，不要跳）

### Step 1 看一眼环境，确认输入与输出位置（10 秒）

```bash
ls -la /input /app /app/output 2>/dev/null; echo "--- cwd:"; pwd; ls -la
```

记下技术要求 JSON 与作图脚本的实际路径（常见名：`requirements.json`、`export_requirements.json`、`要求.json`、
`make_figure.py`）。若平台把要求内嵌在 `case.json` 里也不用怕，`--auto` 会识别。

### Step 2 执行导出与预检（一条命令产出全部，首选 `--auto`）

```bash
# 方式 A（首选，自动发现 要求.json / 作图脚本 / case.json / 输出目录）
EXPORT_PY="$(find / -maxdepth 7 -name 'export_artwork.py' 2>/dev/null | grep -v __pycache__ | head -1)"
python "$EXPORT_PY" --auto

# 方式 B（已知路径，严格符合题面接口）
python "$EXPORT_PY" /input/requirements.json /input/make_figure.py /app/output --case /input/case.json
# 若 /input/case.json 不存在，去掉 --case，脚本会自动搜索 case.json/task.md 中的 output_contract
```

判断成功：终端最后出现
`[export_artwork] DONE exported=<file_name> all_pass=True status=success outputs=/app/output`。
若方式 A 报"未找到要求文件/作图脚本"，说明输入不在默认搜索范围：用 Step 1 看到的真实路径改跑方式 B
（`--case` 可省略）。

脚本内部顺序：先设最终物理尺寸 → 显式字体族 → 最小线宽 → 边界检查/布局修复 → 按格式导出（TIFF 原生像素 × dpi、
CMYK/RGBA/L 转换、指定压缩；PDF/EPS 保留矢量与字体嵌入）→ **重新打开落盘文件实测** → 写
`preflight.json`、`result.json`、`_contract_report.json`、`usage_report.md`。

### Step 3 核对三件产物（不要跳过）

```bash
ls -la /app/output
python - <<'PY'
import json, pathlib
o = pathlib.Path('/app/output')
pf = json.loads((o/'preflight.json').read_text(encoding='utf-8'))
r  = json.loads((o/'result.json').read_text(encoding='utf-8'))
print('all_pass =', pf['all_pass'], '| status =', r.get('status'))
print('failed   =', [k for k, v in pf['checks'].items() if not v['pass']])
print('contract =', json.loads((o/'_contract_report.json').read_text(encoding='utf-8')))
PY
```

- 导出文件、`preflight.json`、`result.json` 三件都存在，且 `_contract_report.json` 的 `missing` 为空；
- `all_pass=true` 且无 `defaulted_by_type` 空壳 → 可交付；
- 任一项未过：**保留真实结果**，不要手改 JSON 让它"通过"。查看 `preflight.json` 对应项的 `note` 与
  `usage_report.md` 的异常处置表；只有确实能通过改配置/重跑修复时才修（例如把缺字体情况如实保留）。

### Step 4 交付前最后一眼

- 不把导出文件（.tiff/.pdf/.eps 等二进制）放入 Skill 提交包；
- `result.json` 的 `case_id` 与案例一致、`status` 诚实、`artifacts` 指向的文件真实存在；
- 终端 `DONE` 行已出现。

## 4. 失败处理表（逐条给处置，不许沉默）

| 现象 | 处置 |
|-|-|
| 找不到 `make_figure()` | 脚本兼容 `get_figure`/`build_figure`/`create_figure`；仍失败写 `status=failed` 并在终端说明，不造假文件 |
| 要求字体未安装 | `font_family.pass=false` 并记录回退链与 `uncertainty`；不声称外部软件已验证 |
| CJK 文本 | 自动把候选中文字体加入回退链（YaHei/SimHei/Noto Sans CJK 等），记录 `cjk_needed` |
| TIFF 指定压缩不支持 | 脚本报错并停止，不静默换压缩方式；未指定压缩时按体积自动择优 LZW→Deflate→PackBits→Raw |
| 文件超过 `max_file_size_mb` | 指定压缩不可改；未指定压缩时自动换更高压缩候选；仍超限如实 `pass=false` + `partial` |
| PDF 要求字体嵌入但未嵌入 | 已设 `pdf.fonttype=42`；实测未嵌入则 `pass=false`，不写"兼容已验证" |
| 边缘文字被裁 | 先 `tight_layout(pad=1.08→2.6)`，再逐级缩小越界文本字号（最小 5.5pt）；仍越界写 `uncertainty` |
| 找不到 `case.json` | 自动搜索 /input /app /workspace 及输入同目录；仍无则 `result.json` 写通用真实字段并注明，或让调用方补 `--case` |
| 输出目录不存在/无权限 | 脚本自动 `mkdir -p`；不可写则报错退出，不写假产物 |
| 契约出现未知字段 | `_contract_report.json` 的 `defaulted_by_type` 列出；`status` 降为 `partial`，不得用空壳冒充成功 |

## 5. 最小调用示例（示意，非平台案例结果）

```json
// requirements.json（字段写法以运行时真实文件为准；脚本兼容别名/嵌套/单位换算）
{"file_name":"figure1.tiff","format":"TIFF","physical_size_inch":[3.5,2.6],
 "dpi":300,"color_mode":"CMYK","compression":"LZW","font_family":"Arial",
 "line_width_min_pt":0.5,"max_file_size_mb":20}
```

```bash
python export_artwork.py requirements.json make_figure.py /app/output
```

输出（示意；实际数值来自落盘文件实测）：
```json
{"exported_file":"figure1.tiff","all_pass":true,
 "checks":{"format":{"required":"TIFF","measured":"TIFF","pass":true},
           "dpi":{"required":300.0,"measured":300.0,"pass":true},
           "physical_size_inch":{"required":[3.5,2.6],"measured":[3.5,2.6],"pass":true}}}
```

## 6. 自查清单（交付前逐条打勾）

- [ ] 三件产物都在 `/app/output`：`<file_name>`、`preflight.json`、`result.json`
- [ ] `preflight.json` 每项有 `required`/`measured`/`pass`，`all_pass` 与单项 AND 一致
- [ ] `measured` 来自脚本对落盘文件的真实读取，没有手填/复制 required
- [ ] `result.json` 含 `case_id` 与契约全部字段；`_contract_report.json` 无 `missing`
- [ ] `status` 诚实（有未过项或未知契约字段写 `partial`，导出失败写 `failed`）
- [ ] `artifacts` 中每个路径真实存在；`uncertainty` 写明字体回退/线宽来源/矢量检查边界等
- [ ] 没有外部软件验证声称；没有改 dpi 标签或插值放大
- [ ] 提交包里没有 tiff/pdf/eps/png 等二进制
- [ ] 出分后改版流程见 `references/iteration_playbook.md` 与 `references/design_decisions.md`
