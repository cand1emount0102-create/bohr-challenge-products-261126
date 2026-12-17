---
name: scientific-artwork-export-preflight
description: 科研图稿规范导出与真实文件预检技能。当给定技术要求 JSON 和提供 make_figure() 的 Python 作图脚本，需要导出 TIFF/PDF/EPS 并产出 preflight.json、result.json 时使用。按配置驱动导出，导出后重新读取真实文件逐项实测，不伪造分辨率、不谎称外部软件验证。
---

# 规范导出与文件检查（S06）

## 0. 适用场景与边界

**用**：输入是「技术要求配置 JSON」+「提供 `make_figure()` 且返回 matplotlib Figure 的 Python 脚本」，
要求把图稿导出为指定 `file_name` / 格式（TIFF、PDF 或 EPS），并交出：
1. 真实导出文件（运行时放在 `/app/output`）；
2. `preflight.json`：每项含 `required` / `measured` / `pass`，并有汇总 `all_pass`；
3. `result.json`：满足本案例 `output_contract`。

**不用**：
- 新增科学分析或重新设计图稿内容（本题从已有作图脚本进入）；
- 为未运行过的软件写"兼容已验证"（题面明令禁止）；
- 把位图改个 dpi 标签或插值放大说成"恢复原生分辨率"（题面明令禁止）；
- 把运行时二进制图件放进 Skill 提交包（提交包只收文本）。

## 1. 运行时事实（每次执行先确认）

1. 平台的案例契约只在运行时下发：`/input/case.json` 中的 `output_contract` 决定 `result.json` 的字段名。
   **每次都重新读取，不能套用上次字段名。** 脚本已自动读取；若脚本未找到 `case.json`，须自己传入 `--case`。
2. 本 Skill 自带：
   - `scripts/export_artwork.py`：调用作图脚本、按配置导出、落盘后实测、生成 `preflight.json` 和 `result.json`；
   - `scripts/contract_adapter.py`：把真实结果对齐到 `output_contract`；
   - `references/requirements_schema.md`：配置字段、别名、单位与容差；
   - `references/iteration_playbook.md`：平台评语回来后如何定点修改。
3. 用 `<skill_dir>` 表示本 `SKILL.md` 所在目录；所有命令里的路径用环境变量/相对路径拼出，不写死 Windows 盘符。
4. 输出目录固定为 `/app/output`（本地演练可用任意空目录）。

## 2. 硬规则（违反即扣分，编号供自查引用）

- **H1 先读契约**：Step 1 必须先定位 `case.json` 与 `output_contract`；字段名运行时决定，禁止写死。
- **H2 真实实测**：`measured` 必须来自落盘文件（PIL 读 TIFF 的 dpi/像素/模式/压缩，读 PDF/EPS 原始字节的页面/字体/BoundingBox），不能复制 `required` 冒充实测。
- **H3 格式凭文件头**：用 magic bytes 判真实格式，扩展名只用于命名，不作为证据。
- **H4 不造假分辨率**：只通过 `figsize(inch) × dpi` 生成目标像素；禁止改 TIFF 的 dpi 标签或简单插值放大后宣称细节恢复。
- **H5 诚实状态**：`all_pass` = 所有单项 `pass` 的 AND；有未通过项时 `status=partial`，导出失败时 `status=failed`，不写 `success`。
- **H6 不声称未做的检查**：只写本机真实跑过的验证；不写"Photoshop/Illustrator 已验证"之类的话。
- **H7 字体与线宽写清方法**：字体族显式设到文本 artist；无法从位图反推的指标在 `note` 里写清测量来源/边界，不假装从文件读到了它。
- **H8 图面完整性必查**：渲染后逐个文本核对画布边界；仍被裁切就如实写进 `uncertainty`，不删字掩盖。
- **H9 多格式同一入口**：TIFF/PDF/EPS 都走同一个脚本，不为单个案例改硬编码分支。
- **H10 版本可回退**：每次平台出分后只改一个主要假设，保留上一版副本，便于按评语回滚。

## 3. 执行步骤

### Step 1 定位输入并读契约（必须先做）

```bash
# 平台环境通常为 /input/case.json；本地演练可用 --case 指定
python -c "import json;c=json.load(open('/input/case.json',encoding='utf-8'));print(list(c.get('output_contract',{})))"
```

- 记下 `case_id` 和契约字段清单。
- 找到技术要求 JSON（常见名：`requirements.json` / `export_requirements.json` / `要求.json`）与作图脚本（含 `make_figure()`）。
- 若要求文件字段写法不同，见 `references/requirements_schema.md` 的别名表；脚本已做归一，不需要改代码。

### Step 2 执行导出与预检（一条命令产出全部）

```bash
python <skill_dir>/scripts/export_artwork.py \
  <要求.json> <作图脚本.py> /app/output \
  --case /input/case.json
```

脚本内部顺序：
1. 载入作图脚本并调用 `make_figure()`；
2. 按配置设置字体族、最小线宽、物理尺寸与透明度；
3. 渲染后逐文本做画布边界检查，必要时 `tight_layout`，仍未解决就记录；
4. 按格式导出：TIFF 经 RGBA 画布转目标颜色模式并用 `figsize × dpi` 得像素；PDF/EPS 保留矢量图元与文字；
5. **重新打开落盘文件**实测 dpi、尺寸、模式、压缩、体积（PDF 查 MediaBox/字体嵌入/文本流，EPS 查 BoundingBox）；
6. 生成 `preflight.json`、`result.json`、`_contract_report.json`。

### Step 3 核对产物（不要跳过）

```bash
python - <<'PY'
import json, pathlib
o = pathlib.Path('/app/output')
p = json.loads((o/'preflight.json').read_text(encoding='utf-8'))
r = json.loads((o/'result.json').read_text(encoding='utf-8'))
print('all_pass =', p['all_pass'])
print('status   =', r.get('status'))
print('未通过   =', [k for k,v in p['checks'].items() if not v['pass']])
print('契约报告 =', json.loads((o/'_contract_report.json').read_text(encoding='utf-8')))
PY
```

- `all_pass=true` 且契约报告无 `missing` / 无 `defaulted_by_type` 空壳 → 可交付。
- 任一单项未过 → 保留文件、写 `status=partial`，按 Step 4 处置；**不要手改 `measured` 让它"过"**。

### Step 4 失败处理表

| 现象 | 处置 |
|-|-|
| 找不到 `make_figure()` | 检查脚本路径与函数名；脚本也支持 `get_figure` / `build_figure`；仍失败则 `status=failed`，如实说明 |
| 要求字体未安装 | 配置字体族仍写入文本 artist，CJK 字形按候选字体回退；`note` 写明回退，不声称外部软件验证 |
| TIFF 指定压缩 Pillow 不支持 | 脚本会报错并停止；只允许在配置未指定压缩时自动挑选可写压缩，指定值不可静默替换 |
| 文件超过 `max_file_size_mb` | 配置未指定压缩时脚本会依次尝试 LZW/Deflate/PackBits/Raw；仍超限则 `pass=false` + `status=partial`，不靠改 dpi 标签蒙混 |
| PDF 要求字体嵌入但实测未嵌入 | 确认 `pdf.fonttype=42` 已生效；若字形仍以 Type3 输出，`pass=false`，不写"兼容已验证" |
| 边缘文字被裁 | 脚本自动 `tight_layout`；仍裁切就记入 `uncertainty`，不删标签；下一版按 `references/iteration_playbook.md` 调布局 |
| `case.json` 找不到 | 用 `--case` 指向真实路径；仍找不到则 `result.json` 仅含真实通用字段，`status=partial` |
| 契约出现未知字段 | `contract_adapter` 会按类型补默认值并写入 `_contract_report.json` 的 `defaulted_by_type`；这些是空壳，必须补真实值后再交付 |

### Step 5 交付清单

- `/app/output/<file_name>`：真实导出文件；
- `/app/output/preflight.json`：逐项 `required/measured/pass` + `all_pass`；
- `/app/output/result.json`：含 `case_id` 与全部契约字段；
- `/app/output/_contract_report.json`：契约对齐证据；
- `/app/output/usage_report.md`：本次真实执行记录（命令、版本、SHA-256、实测表、异常处置、未解决项）；
- 提交包**只含** `SKILL.md`、`SUBMISSION.md`、`GITHUB_URL.txt`、`scripts/`、`references/`（纯文本）。

## 4. 平台出分后的修改流程（评语驱动）

1. 保留当前版本目录（如 `v1/`），复制为下一版再改；不要原地覆盖唯一副本。
2. 打开 `references/iteration_playbook.md`，按评语关键词找到"改动位置 → 具体改法 → 验证命令"。
3. 每轮只改一个主要假设，先跑本地测评器确认无退步，再决定是否用正式额度。
4. 若评语指出"预检不真实/数值对不上"，先查 `preflight.json` 的 `measurement_methods` 和 `measured` 来源，
   禁止用手填数值绕过；修的应是测量代码或导出代码。

## 5. 最小调用示例（示意，非真实案例结果）

```json
// requirements.json（示意）
{"file_name":"figure1.tiff","format":"TIFF","physical_size_inch":[3.5,2.6],
 "dpi":300,"color_mode":"CMYK","compression":"LZW","font_family":"Arial",
 "line_width_min_pt":0.5,"max_file_size_mb":20}
```

```bash
python <skill_dir>/scripts/export_artwork.py requirements.json make_figure.py /app/output --case /input/case.json
```

输出（示意字段，数值以真实实测为准）：
```json
{"dpi":{"required":300,"measured":300.0,"pass":true},
 "physical_size_inch":{"required":[3.5,2.6],"measured":[3.5,2.6],"pass":true},
 "color_mode":{"required":"CMYK","measured":"CMYK","pass":true},
 "all_pass":true}
```

## 6. 自查清单

- [ ] Step 1 读过 `output_contract`，`result.json` 字段与之逐项对应；
- [ ] 导出文件存在，magic bytes 与 `file_name` 扩展名、要求格式一致；
- [ ] 每个 `measured` 都能指向 `measurement_methods` 中的真实读取动作；
- [ ] `all_pass` 与所有单项一致；`status` 诚实；
- [ ] `uncertainty` 写明未解决项（字体回退、仍裁切文字等）；
- [ ] 没有外部软件验证声称；没有伪造 dpi/插值细节；
- [ ] 提交包内没有 png/pdf/tiff 等二进制产物。
