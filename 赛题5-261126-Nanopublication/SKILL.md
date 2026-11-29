---
name: nanopub-assertion-extractor
description: "Extract atomic, verifiable scientific assertions from a paper's conclusion section, bind each to a verbatim minimal-sufficient evidence quote at a real location with direct/indirect evidence mode, attach only header-provided source metadata, split causal chains and stacked modal claims, deduplicate by explicit identity key, keep structured confidence and raw relation wording, and export machine-readable result.json with stable content-derived assertion ids. Use for nanopublication assertion decomposition, evidence binding, source metadata capture, or structured assertion export tasks."
---

# Nanopublication Assertion Extractor (v6)

把论文结论段拆成**单一可验证**的科研断言，每条绑定最短充分原文证据与真实位置，来源元数据只取输入 header 给出的值，导出可被下游直接解析的 JSON。核心质量点：拆得细、对得上、追得回、读得懂。

> **v6 变更（证据可机械核验）**：新增 `scripts/assertion_bind.py`。拆断言仍是判断工作，但"引文是否逐字出现在材料里""位置是不是引文真正所在的那一段""每个位置是否都被覆盖"是机械工作——v3 靠模型自查，v6 交给脚本枚举、定位、回填并报告覆盖率。断言的拆分粒度、受控词表、置信结构不变。

## Hard rules (never violate)

1. **One assertion = one verifiable claim.** 每条断言只含一个谓词；并列句拆两条；因果链按规则2拆；情态叠加按规则3拆。主体与客体保持原文用词，关系方向不得颠倒。
2. **Causal chains split atomically.** `supply → anchor → causes` 三环节各一条；`causes` 断言的 `relation` 只能是 `causes`，主体可写完整因果短语，**不得**把机制塞进客体。
3. **Stacked modality split.** `may ... suggesting ...` 拆两条，`modality=may` 与 `modality=suggests` 各一；禁止升级为 `asserted/demonstrates`。
4. **Verbatim minimal-SUFFICIENT evidence.** 引文必须是该 location 的逐字连续子串，足以独立定位该断言且不含第二谓词。合格例：`Subgraph retrieval improves answer accuracy`；过短：`improves answer accuracy`；过宽：整句复合。位置填真实 ID，禁止编 PDF 页码。
5. **Direct vs indirect evidence.** `evidence_mode`: `direct`（引文直接支持主体+谓词）/ `indirect`（如 caption 数值直接但主体来自上下文）。间接证据必须在 `confidence_basis.why` 说明推断链，不得静默当成直接事实。
6. **Source metadata from header only.** 六字段逐字等于 `source_header`；缺失写 `not reported` 并进 `uncertain`，绝不从领域标签/常识补全。
7. **Preserve polarity.** `does not / no / fails to` → `polarity=negative`，谓词写肯定形式；禁止丢否定词。
8. **Stable ids, not array indices.** `assertion_id` 由内容派生（`asrt-<12hex>`），`identity_key` 由 `source_id + subject|relation|object|condition|modality|polarity` 组成，由脚本计算写入。
9. **Dedup by identity key.** 相同 identity_key 只留一条；同主体不同客体不合并。
10. **Structural confidence + raw relation.** `confidence_basis` 必须是对象 `{"kind":"direct|inferred|modal","why":"..."}`；关系用受控词，若原文字用词不同则填 `relation_raw` 保留原词。
11. **Honest uncertainty.** 推断、证据不足、冲突、材料缺失进 `uncertain`；确认的 `not reported` 是事实。`status` 不因 uncertain 低估：应抽断言齐全且校验通过 → `ok`。弱主张（`may/suggests`）除 modality 外，在 `uncertain` 加一条下游提醒。
12. **Budget discipline.** 只处理结论相关位置，先落盘再改进。64 请求 / 900 秒 / 16384 token。

## Workflow

### Step 0 — Read the contract
读 `/input/case.json`、`task.md`，记录 `case_id`、全部 `material` 位置、`source_header`。

### Step 0.5 — 先枚举真实位置（脚本，不靠记忆）
```bash
python "$SKILL_DIR/scripts/assertion_bind.py" scan --case /input/case.json --out /app/work/locations.json
```
输出每个位置的 id、字符数与句数。**这份清单就是覆盖面分母**：后面每条位置要么有断言，要么在 `uncertain` 里说明为什么不抽（重复、纯背景、非结论）。不要凭印象漏掉 caption 或段末。

### Step 1 — Scan EVERY location
遍历 Step 0.5 列出的全部位置（正文 + 图表 caption）。caption 含数值/结论时必须抽取；与正文重复的复述句可只保留证据更强的一条，但要在 `uncertain` 写明被合并到哪一条。

### Step 2 — Split into ATOMIC assertions
并列谓词拆两条；因果链按规则2拆三环节；情态叠加按规则3拆两条；条件写 `condition`；关系取受控词表。词表外：最接近的受控词 + `relation_raw` 原词。

### Step 3 — Bind evidence (minimal sufficient) + mode
按规则4摘录引文；按规则5判定 `evidence_mode`，间接证据写明推断链。自问：逐字？含主体？单一谓词？位置真实？

### Step 4 — Structured metadata + confidence
复制 header 六字段；`confidence_basis` 写成 `{"kind":...,"why":...}`。

### Step 5 — Compute ids and validate
```bash
python "$SKILL_DIR/scripts/assertion_validate.py" --result /app/output/result.json --case /input/case.json --fill-ids
python "$SKILL_DIR/scripts/assertion_validate.py" --result /app/output/result.json --case /input/case.json
```
`fail` → 按 `errors` 修正重跑。结果早落盘。

### Step 5.5 — 逐字定位与覆盖率（脚本）
```bash
python "$SKILL_DIR/scripts/assertion_bind.py" bind --case /input/case.json --result /app/output/result.json --fix
```
- `fixed` 里有条目 = 你写的位置和引文实际所在位置不一致，脚本已按材料改正；**不要改回**。
- `errors` 里 `quote not found` = 这条引文在材料里根本不存在（多半是转述或润色过的），必须回到该位置的原文重摘；**不要**把引文改成"意思相近"的句子。
- `warnings` 里的 `locations without any assertion` = 覆盖面缺口，按 Step 1 的规则补断言或在 `uncertain` 说明。
- `coverage` 数字可直接作为 `gain_evidence` 的一项（脚本算的，不是自述）。

### Step 6 — Honest status + uncertainty notice
应抽断言齐全且校验通过 → `ok`；`uncertain` 记录去重、弱主张提醒、推断链；`sources` 记录实际读取位置。
Fill `gain_evidence` with 3–5 counts derived strictly from fields already in this result (assertion count, verbatim-quote count, whitelisted-location count, complete source_metadata count, structured confidence count). Keep it short and re-checkable inside `result.json`; do not add files or long self-descriptions.

## result.json shape (示意，非真实案例)

```json
{
  "case_id": "<from case.json>",
  "status": "ok",
  "assertions": [
    {
      "subject": "Subgraph retrieval", "relation": "improves", "object": "answer accuracy",
      "condition": "on low-resource QA benchmarks", "modality": "asserted", "polarity": "positive",
      "evidence": {"quote": "Subgraph retrieval improves answer accuracy", "location": "body/sec[4]/p[1]", "mode": "direct"},
      "source_metadata": {"source_id": "paper-A", "paper_title": "<header>", "authors": "<header>", "year": 2023, "version": "v2", "doi": "<header>"},
      "confidence_basis": {"kind": "direct", "why": "verbatim author claim in conclusion paragraph"}
    }
  ],
  "uncertain": [], "sources": ["body/sec[4]/p[1]"], "change_records": [],
  "gain_evidence": {"assertions":"<len(assertions)>","verbatim_quotes":"<count of evidence.quote that are verbatim substrings>","locations_in_case":"<count of evidence.location in case whitelist>","source_meta_complete":"<count with all six source_metadata fields>","confidence_rationales":"<count with confidence_basis.why>"}
}
```
（`assertion_id` / `identity_key` 由 `--fill-ids` 填入。）

## Failure handling

| 情况 | 处置 |
|-|-|
| 关系不在词表 | 最接近受控词 + `relation_raw` 原词，进 `uncertain` 说明 |
| caption 主体靠上下文 | `evidence.mode=indirect`，`confidence_basis.kind=inferred`，写明推断链 |
| 弱主张 | `modality=may/suggests` + `uncertain` 下游提醒 |
| 引文过短/过宽 | 按规则4 重写 |
| binder 报 quote not found | 引文不是原文逐字子串（被转述/润色/跨句拼接）；回到该位置原文重摘，不要改词凑合 |
| binder 报 location → location | 位置写错了，脚本已按材料修正；不要改回 |
| 某位置无断言 | 补一条，或在 `uncertain` 说明是重复复述/非结论背景 |
| header 缺元数据 | `not reported` + `uncertain`，不猜 |
| 扫描版无文本层 | `status=tool_missing`/`unreadable`，说明原因 |

## Resources
- `scripts/assertion_bind.py` — 枚举真实位置、逐字定位/回填证据位置、报告覆盖率与引文复用（`scan` / `bind --fix`）。
- `scripts/assertion_validate.py` — 确定性校验 + `--fill-ids`（含引文过短、位置覆盖、结构化置信/证据模式检查）。
- `references/interface.md` — 受控词表、字段字典、最小充分证据正反例。
- `references/assertion_examples.md` — **20 条断言样例**（示意非真实），供下游直接复用。
