# 使用说明

## 适用
给定技术要求 JSON + 提供 `make_figure()`（返回 matplotlib Figure）的作图脚本，要求按配置导出 TIFF/PDF/EPS，
并交付真实导出文件、`preflight.json`（required/measured/pass + all_pass）与 `result.json` 的场景。
不适用：新增科学数据分析、重新设计图稿、外部软件兼容性认证、用改 dpi 标签/插值放大伪造高分辨率。

## 依赖
- Python 3（3.9+）
- matplotlib（Agg 后端）与 Pillow（PIL 实测 TIFF）
- 无网络调用；不需要 Office、ImageMagick 或任何外部图像软件
- 中文字体：若图稿含 CJK 文本，脚本自动在回退链中加入系统已安装的候选（Microsoft YaHei / SimHei /
  Noto Sans CJK SC / PingFang SC / WenQuanYi Zen Hei 等），并把 `cjk_needed` 与回退情况写入报告

## 调用方式
```bash
# 方式 A：自动发现输入（/input /app/input /app /workspace 当前目录），输出到 /app/output
python export_artwork.py --auto

# 方式 B：题面约定接口
python export_artwork.py <要求.json> <作图脚本.py> <输出目录> [--case case.json]
```

## 输入输出
- 输入：技术要求 JSON（字段见 `requirements_schema.md`，支持别名/嵌套/单位换算/JSON 内嵌 requirements）；
  作图脚本（`make_figure()` / `get_figure()` / `build_figure()` / `create_figure()`）；
  可选 `case.json`（含 `output_contract`，自动发现）。
- 输出目录：
  - `<file_name>`：真实导出文件（TIFF/PDF/EPS）；
  - `preflight.json`：`checks`（逐项 required/measured/pass/note）+ `items`/`results`（同内容列表形态）+ `all_pass`；
  - `result.json`：`case_id` + 契约字段 + 通用真实字段（`status`/`summary`/`artifacts`/`uncertainty`/...）；
  - `_contract_report.json`：契约字段来源、已填/默认/缺失清单；
  - `usage_report.md`：本次真实执行记录（命令、版本、SHA-256、实测表、限制边界、异常处置、未解决项）。

## 最小示例
```json
// requirements.json（示意）
{"file_name":"figure1.tiff","format":"TIFF","physical_size_inch":[3.5,2.6],
 "dpi":300,"color_mode":"CMYK","compression":"LZW","font_family":"Arial",
 "line_width_min_pt":0.5,"max_file_size_mb":20}
```
```bash
python export_artwork.py requirements.json make_figure.py /app/output
```

## 限制与边界
- PDF/EPS 只做原始字节级结构、字体段与解压内容流检查，不做像素级渲染比对；
- 位图无法反推原生线宽/字体名：`min_stroke_pt` 的 measured 来自导出前 artist 真实值并注明来源；
- 字体族按配置写入文本 artist，系统缺失时按候选字体回退并在 `font_family.pass=false` 与 `uncertainty` 如实记录；
- 文件超过大小上限且已指定压缩时，不静默替换压缩方式、不改 dpi 标签，如实标注未通过；
- 所有 `measured` 来自落盘文件真实读取（TIFF 用 Pillow，PDF/EPS 解析原始字节），未做的检查不写、不声称；
- 未在任何外部软件（Photoshop/Illustrator 等）中打开验证，报告不会声称此类验证。
