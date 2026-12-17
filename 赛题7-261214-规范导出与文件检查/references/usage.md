# 使用说明

## 适用
给定技术要求 JSON + 提供 `make_figure()` 的作图脚本，导出 TIFF/PDF/EPS 并生成真实预检报告。
典型输入见 `requirements_schema.md`；调用方式见 `SKILL.md` Step 2。

## 调用
```bash
python <skill_dir>/scripts/export_artwork.py <要求.json> <作图脚本.py> /app/output --case /input/case.json
```
导出后检查 `/app/output/preflight.json`、`result.json`、`_contract_report.json`。

## 依赖
Python 3、matplotlib（Agg 后端）、Pillow；无网络调用；不需要 Office 或外部图像软件。

## 限制与边界
- EPS/PDF 只做原始字节级结构与字体段检查，不做像素级渲染比对；
- 位图不能反推原生细节，脚本不会用插值放大冒充高分辨率；
- 字体族按配置写入文本 artist，系统缺字时按候选字体回退并在报告中记录；
- 字体嵌入只针对矢量格式实测，TIFF 为栅格化产物不适用；
- 所有 `measured` 来自落盘文件；未做的检查不写、不声称。
