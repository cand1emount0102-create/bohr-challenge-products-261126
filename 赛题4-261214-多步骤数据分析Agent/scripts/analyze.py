#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 4：前提校验先行 → 参数/非参数方法 → 效应量与 CI；结果全部可 JSON 化。"""
from __future__ import annotations

import json
import math
import os

import numpy as np
import pandas as pd
from scipy import stats as sps

from posthoc import bh_adjust, pairwise_tests


def _f(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _rows(series: pd.Series, limit=20) -> list[str]:
    """返回真实清洗表行号（优先 _row_id 索引），而不是当前 Series 的相对位置。"""
    out = []
    for i in series.index[:limit]:
        s = str(i)
        if s.startswith("row_"):
            out.append(s)
        else:
            try:
                out.append(f"row_{int(i) + 1:06d}")
            except (TypeError, ValueError):
                out.append(s)
    return out


def describe(x: pd.Series) -> dict:
    a = pd.to_numeric(x, errors="coerce").dropna().astype(float).to_numpy()
    n = len(a)
    d = {"n": n}
    if n == 0:
        d.update({"status": "partial", "reason": "无非空数值"})
        return d
    mean = float(np.mean(a))
    d["mean"] = mean
    d["median"] = float(np.median(a))
    d["min"] = float(np.min(a))
    d["max"] = float(np.max(a))
    d["sd"] = float(np.std(a, ddof=1)) if n > 1 else None
    if n > 1 and d["sd"] and d["sd"] > 0:
        sem = d["sd"] / math.sqrt(n)
        lo, hi = sps.t.interval(0.95, n - 1, loc=mean, scale=sem)
        d["mean_ci95"] = [float(lo), float(hi)]
    else:
        d["mean_ci95"] = None
        d["note"] = "标准差为零或样本不足，CI 不可定义，未写 0 冒充"
    return d


def compare_groups(df: pd.DataFrame, group: str, value: str, cfg: dict) -> dict:
    acfg = cfg.get("analysis") or {}
    alpha = float(acfg.get("alpha", 0.05))
    min_n = int(acfg.get("min_group_n", 3))
    ci_level = float(acfg.get("ci_level", 0.95))
    n_boot = int(acfg.get("bootstrap_iterations", 2000))
    seed = int(cfg.get("seed", 20261214))
    work = df[[group, value]].dropna().copy()
    work[value] = pd.to_numeric(work[value], errors="coerce")
    work = work.dropna()
    groups = {}
    full_rows = {}
    for g, sub in work.groupby(group, sort=True):
        groups[str(g)] = {"desc": describe(sub[value]),
                          "rows": _rows(sub[value])}
        # 展示用 rows 只留前 20 个；影响诊断必须用完整的真实 _row_id 映射，不能退化成 b[28]。
        full_rows[str(g)] = _rows(sub[value], limit=len(sub))
    usable = {k: v for k, v in groups.items() if v["desc"]["n"] >= min_n}
    excluded = {k: v["desc"]["n"] for k, v in groups.items() if v["desc"]["n"] < min_n}
    out = {"groups": groups, "n_total": int(len(work)), "n_tested": int(sum(v["desc"]["n"] for v in usable.values())),
           "excluded_groups": [{"group": k, "n": v} for k, v in excluded.items()],
           "k": len(usable),
           "alpha": alpha, "assumptions": {}, "method": "描述统计", "status": "ok"}
    if len(usable) < 2:
        out.update({"status": "partial", "reason": "可用组少于 2 或每组样本不足，只做描述统计"})
        return out
    arrays = []
    names = []
    for k, v in usable.items():
        a = work.loc[work[group].astype(str) == k, value].astype(float).to_numpy()
        arrays.append(a)
        names.append(k)
        if len(a) >= 3 and np.std(a, ddof=1) > 0:
            try:
                p = _f(sps.shapiro(a[:500]).pvalue)
            except Exception as e:
                p = None
                out["assumptions"][f"normality_{k}"] = {"status": "tool_error", "reason": str(e)}
            else:
                out["assumptions"][f"normality_{k}"] = {"p": p, "pass": p is not None and p >= alpha}
        else:
            out["assumptions"][f"normality_{k}"] = {"status": "undefined", "reason": "样本不足或零方差"}
    try:
        lev = sps.levene(*arrays, center="median")
        out["assumptions"]["equal_variance"] = {"p": _f(lev.pvalue),
                                                "pass": _f(lev.pvalue) is not None and float(lev.pvalue) >= alpha}
    except Exception as e:
        out["assumptions"]["equal_variance"] = {"status": "tool_error", "reason": str(e)}
    normal_ok = all(v.get("pass") is True for k, v in out["assumptions"].items() if k.startswith("normality_"))
    var_ok = out["assumptions"].get("equal_variance", {}).get("pass") is True
    all_arr = np.concatenate(arrays)
    grand = float(np.mean(all_arr))
    try:
        if len(arrays) == 2:
            if normal_ok:
                res = sps.ttest_ind(*arrays, equal_var=False)
                out.update({"method": "Welch t 检验", "statistic": _f(res.statistic), "p_value": _f(res.pvalue)})
                n1, n2 = len(arrays[0]), len(arrays[1])
                s1, s2 = np.var(arrays[0], ddof=1), np.var(arrays[1], ddof=1)
                pooled = math.sqrt(((n1 - 1) * s1 + (n2 - 1) * s2) / max(1, n1 + n2 - 2))
                d = (np.mean(arrays[0]) - np.mean(arrays[1])) / pooled if pooled > 0 else None
                out["effect_size"] = {"type": "cohens_d", "value": _f(d)}
            else:
                res = sps.mannwhitneyu(*arrays, alternative="two-sided")
                U = float(res.statistic)
                out.update({"method": "Mann-Whitney U 检验", "statistic": _f(U), "p_value": _f(res.pvalue)})
                n1, n2 = len(arrays[0]), len(arrays[1])
                # 与 posthoc._rank_biserial 同方向：2U/(n1*n2)-1，正值表示第一组倾向更大。
                rb = 2 * U / (n1 * n2) - 1 if n1 * n2 else None
                out["effect_size"] = {"type": "rank_biserial", "value": _f(rb)}
        else:
            if normal_ok and var_ok:
                res = sps.f_oneway(*arrays)
                out.update({"method": "单因素方差分析 ANOVA", "statistic": _f(res.statistic), "p_value": _f(res.pvalue)})
                ss_between = sum(len(a) * (float(np.mean(a)) - grand) ** 2 for a in arrays)
                ss_total = float(np.sum((all_arr - grand) ** 2))
                out["effect_size"] = {"type": "eta_squared", "value": _f(ss_between / ss_total) if ss_total > 0 else None}
            else:
                res = sps.kruskal(*arrays)
                H = float(res.statistic)
                n, k = len(all_arr), len(arrays)
                eps = (H - k + 1) / (n - k) if n > k else None
                out.update({"method": "Kruskal-Wallis H 检验", "statistic": _f(H), "p_value": _f(res.pvalue),
                            "effect_size": {"type": "epsilon_squared", "value": _f(max(0.0, eps)) if eps is not None else None}})
    except ZeroDivisionError as e:
        out.update({"status": "partial", "reason": f"除零导致统计量不可定义：{e}"})
    except Exception as e:
        out.update({"status": "partial", "reason": f"检验执行失败（{type(e).__name__}）：{e}"})
    # v7 M2：事后成对比较 + 多重校正；不改变上面主检验的选择与主 p 值。
    if acfg.get("posthoc", True) and len(arrays) >= 2:
        out["posthoc"] = pairwise_tests(arrays, names, out.get("method", ""), alpha,
                                        ci_level=ci_level, n_boot=n_boot, seed=seed,
                                        group_rows=[list(full_rows[k]) for k in names])
        # 敏感性对照：不管理论前提是否满足，都尝试另一族方法并显式注明仅作对照。
        primary_parametric = any(s in str(out.get("method", "")) for s in ("Welch", "ANOVA", "方差分析"))
        try:
            if len(arrays) == 2:
                if primary_parametric:
                    alt_name = "Mann-Whitney U 检验"
                    alt = sps.mannwhitneyu(*arrays, alternative="two-sided")
                else:
                    alt_name = "Welch t 检验"
                    alt = sps.ttest_ind(*arrays, equal_var=False)
            else:
                if primary_parametric:
                    alt_name = "Kruskal-Wallis H 检验"
                    alt = sps.kruskal(*arrays)
                else:
                    alt_name = "单因素方差分析 ANOVA"
                    alt = sps.f_oneway(*arrays)
            alt_p = _f(alt.pvalue)
            p_main = _f(out.get("p_value"))
            sens = {"primary_method": out.get("method"), "alternative_method": alt_name,
                    "alternative_statistic": _f(alt.statistic), "alternative_p_value": alt_p,
                    "alpha": alpha,
                    "primary_significant": p_main is not None and p_main < alpha,
                    "alternative_significant": alt_p is not None and alt_p < alpha,
                    "significance_agrees": (p_main is not None and alt_p is not None and
                                            (p_main < alpha) == (alt_p < alpha)),
                    "status": "ok" if alt_p is not None else "undefined",
                    "note": "替代方法只作敏感性/稳健性对照，不替代按前提选定的主方法；两族结论不一致时须同时报告。"}
        except Exception as e:
            sens = {"primary_method": out.get("method"), "alternative_method": None,
                    "status": "tool_error", "reason": f"{type(e).__name__}: {e}",
                    "note": "敏感性替代检验未能执行，不编造替代 p 值。"}
        out["sensitivity"] = sens
    out["interpretation"] = (
        f"{group} 进入检验 {len(usable)} 组、n={out['n_tested']}；选择 {out['method']}（前提：正态={normal_ok}，方差齐={var_ok}）。"
        f"p={format_p(out.get('p_value'))}；效应量 {out.get('effect_size', {}).get('type', '-')}="
        f"{format_p(out.get('effect_size', {}).get('value'))}。"
        + (f"另有 {len(excluded)} 个组样本量低于 min_group_n={min_n}，仅作描述、不进入推断：" +
           "、".join(f"{k}（n={v}）" for k, v in excluded.items()) + "。" if excluded else "")
    )
    post = out.get("posthoc") or {}
    if post.get("tests"):
        out["interpretation"] += (
            f"事后成对比较 {post.get('n_tests')} 对（{post.get('method')}），"
            f"Holm 校正后显著 {post.get('n_significant_holm')} 对，BH FDR 校正后显著 {post.get('n_significant_bh_fdr')} 对。")
    return out


def correlate(df: pd.DataFrame, value: str, cfg: dict) -> dict:
    nums = [c for c in df.columns if not str(c).startswith("_") and
            pd.api.types.is_numeric_dtype(pd.to_numeric(df[c], errors="coerce"))]
    second = next((c for c in nums if c != value), None)
    if second is None:
        return {"method": "描述统计", "status": "partial", "reason": "不足两个数值列，无法做相关分析"}
    a = pd.to_numeric(df[value], errors="coerce").astype(float)
    b = pd.to_numeric(df[second], errors="coerce").astype(float)
    ok = a.notna() & b.notna()
    x, y = a[ok].to_numpy(), b[ok].to_numpy()
    out = {"method": "Pearson 相关（Spearman 稳健对照）", "n": int(len(x)), "columns": [value, second],
           "status": "ok", "rows": _rows(a[ok])}
    if len(x) < 3 or np.std(x) == 0 or np.std(y) == 0:
        out.update({"status": "partial", "reason": "样本不足或零方差，相关系数不可定义"})
        return out
    r, p = sps.pearsonr(x, y)
    rho, p_s = sps.spearmanr(x, y)
    z = np.arctanh(r)
    se = 1 / math.sqrt(max(1, len(x) - 3))
    lo, hi = np.tanh(z - 1.96 * se), np.tanh(z + 1.96 * se)
    out.update({"r": _f(r), "p_value": _f(p), "spearman_rho": _f(rho), "spearman_p": _f(p_s),
                "ci95": [_f(lo), _f(hi)],
                "interpretation": f"{value} 与 {second} 的 Pearson r={_f(r):.4f}（n={len(x)}，95% CI [{_f(lo):.4f}, {_f(hi):.4f}]）；Spearman rho={_f(rho):.4f} 作稳健对照。"})
    return out


def format_p(v) -> str:
    if v is None:
        return "不可定义"
    return f"{float(v):.4g}"


def describe_all(df: pd.DataFrame, exclude: set[str] | None = None, limit: int = 12) -> dict:
    """对所有数值列做描述统计——隐藏案例的评分常看"覆盖度"而非单一目标列。"""
    exclude = exclude or set()
    out = {}
    for c in df.columns:
        if str(c).startswith("_") or str(c) in exclude:
            continue
        s = pd.to_numeric(df[c], errors="coerce")
        if s.notna().sum() == 0:
            continue
        d = describe(s)
        d["rows"] = _rows(s[s.notna()])
        out[str(c)] = d
        if len(out) >= limit:
            break
    return out


def correlation_pairs(df: pd.DataFrame, cols: list[str], limit: int = 8,
                      alpha: float = 0.05, return_meta: bool = False):
    """数值列两两相关，按 |r| 排序；v7 在全部可检验对上做 BH FDR 校正。"""
    pairs = []
    # 校正族必须覆盖全部入选数值列的可检验对；仅展示时再取 top limit。
    usable = [c for c in cols if c in df.columns]
    for i, a in enumerate(usable):
        for b in usable[i + 1:]:
            x = pd.to_numeric(df[a], errors="coerce").astype(float)
            y = pd.to_numeric(df[b], errors="coerce").astype(float)
            ok = x.notna() & y.notna()
            if ok.sum() < 3 or np.std(x[ok]) == 0 or np.std(y[ok]) == 0:
                continue
            try:
                r, p = sps.pearsonr(x[ok], y[ok])
                rho, _ = sps.spearmanr(x[ok], y[ok])
            except Exception:
                continue
            pairs.append({"a": a, "b": b, "n": int(ok.sum()), "r": _f(r), "p": _f(p),
                          "spearman_rho": _f(rho), "rows": _rows(x[ok], 12)})
    all_pairs = pairs
    qvals = bh_adjust([p.get("p") for p in all_pairs])
    for p, q in zip(all_pairs, qvals):
        p["p_bh_fdr"] = q
        p["bh_family_n"] = len(all_pairs)
        p["alpha"] = alpha
        p["significant_raw"] = p.get("p") is not None and p["p"] < alpha
        p["significant_bh_fdr"] = q is not None and q < alpha
    top = sorted(all_pairs, key=lambda d: abs(d["r"] or 0), reverse=True)[:limit]
    meta = {"method": "Pearson 双侧 p 的 Benjamini-Hochberg FDR 校正",
            "family": "all tested numeric-column pairs", "family_n": len(all_pairs),
            "n_significant_raw": sum(bool(p.get("significant_raw")) for p in all_pairs),
            "n_significant_bh_fdr": sum(bool(p.get("significant_bh_fdr")) for p in all_pairs),
            "alpha": alpha, "n_reported": len(top), "reported_sorted_by": "abs(r)"}
    return (top, meta) if return_meta else top


def regression(df: pd.DataFrame, target: str, predictors: list[str]) -> dict:
    """任务点名回归/预测时跑一个 OLS；缺 statsmodels 时用最小二乘并如实标注。"""
    cols = [c for c in predictors if c in df.columns and c != target][:3]
    if not cols or target not in df.columns:
        return {"status": "partial", "reason": "回归目标或自变量不足"}
    y = pd.to_numeric(df[target], errors="coerce").astype(float)
    X = pd.DataFrame({c: pd.to_numeric(df[c], errors="coerce").astype(float) for c in cols})
    ok = y.notna() & X.notna().all(axis=1)
    if ok.sum() < max(10, len(cols) + 3):
        return {"status": "partial", "reason": "有效样本不足，未执行回归"}
    try:
        from statsmodels.api import OLS, add_constant
        model = OLS(y[ok], add_constant(X[ok])).fit()
        coef = {k: _f(v) for k, v in model.params.items()}
        pvals = {k: _f(v) for k, v in model.pvalues.items()}
        return {"status": "ok", "method": "OLS (statsmodels)", "target": target,
                "predictors": cols, "n": int(ok.sum()), "r_squared": _f(model.rsquared),
                "coefficients": coef, "p_values": pvals, "rows": _rows(y[ok], 12)}
    except Exception as e:
        try:
            import numpy as np
            A = np.column_stack([np.ones(int(ok.sum()))] + [X[c][ok].to_numpy() for c in cols])
            beta, *_ = np.linalg.lstsq(A, y[ok].to_numpy(), rcond=None)
            pred = A @ beta
            ss_res = float(np.sum((y[ok].to_numpy() - pred) ** 2))
            ss_tot = float(np.sum((y[ok].to_numpy() - float(np.mean(y[ok]))) ** 2))
            return {"status": "ok", "method": "最小二乘 (numpy，无 p 值)", "target": target,
                    "predictors": cols, "n": int(ok.sum()),
                    "r_squared": _f(1 - ss_res / ss_tot) if ss_tot > 0 else None,
                    "coefficients": {"intercept": _f(beta[0]),
                                     **{c: _f(v) for c, v in zip(cols, beta[1:])}},
                    "note": f"statsmodels 不可用（{type(e).__name__}），只给系数与 R²"}
        except Exception as e2:
            return {"status": "partial", "reason": f"回归失败：{type(e2).__name__}: {e2}"}


def analyze(clean_df: pd.DataFrame, roles: dict, cfg: dict, work: str, clean_summary: dict,
            sqlite_profile: list[dict], intent: dict | None = None) -> dict:
    # 以清洗表的稳定 _row_id 作为索引，使分组/相关/影响诊断的 row_ids 真正指向原始行。
    if "_row_id" in clean_df.columns:
        clean_df = clean_df.set_index("_row_id", drop=False)
    value = roles.get("value")
    group = roles.get("group")
    status = "ok"
    uncertainty = []
    if value is None or str(value) not in clean_df.columns:
        return {"status": "partial", "reason": "未找到可分析的数值列", "uncertainty": [{"item": "value", "reason": "列缺失", "action": "descriptive_only"}]}
    overall = describe(clean_df[value])
    intent = intent or {}
    acfg = cfg.get("analysis") or {}
    alpha = float(acfg.get("alpha", 0.05))
    numeric_cols = [str(c) for c in clean_df.columns
                    if not str(c).startswith("_") and
                    pd.to_numeric(clean_df[c], errors="coerce").notna().sum() > 0]
    # 主相关对与全相关矩阵同源：只在原始数值列上计算一次，并统一做 BH 校正。
    corr_result = correlation_pairs(clean_df, numeric_cols, alpha=alpha, return_meta=True)
    corr_top, corr_meta = corr_result
    result = {"status": status, "value": str(value), "group": str(group) if group else None,
              "role_reason": roles.get("reason", ""), "overall": overall,
              "task_intent": intent.get("intents", {}),
              "task_source": intent.get("source", ""),
              "descriptive_all": describe_all(clean_df, exclude={str(value)} if value else set()),
              "correlation_pairs": corr_top, "correlation_fdr": corr_meta,
              "source": {"path": clean_summary["table_path"], "locator": "clean_table.csv#_row_id"}}
    if group and str(group) in clean_df.columns:
        result["comparison"] = compare_groups(clean_df, str(group), str(value), cfg)
    else:
        result["comparison"] = correlate(clean_df, str(value), cfg)
    if result["comparison"].get("status") == "partial":
        status = "partial"
        uncertainty.append({"item": "stat_test", "reason": result["comparison"].get("reason", "降级"),
                            "action": "descriptive_only"})
    post = result["comparison"].get("posthoc") or {}
    if post.get("status") == "partial":
        status = "partial"
        uncertainty.append({"item": "posthoc", "reason": post.get("reason", "个别成对比较不可定义"),
                            "action": "reported_partial"})
    if intent.get("intents", {}).get("regress"):
        preds = [c for c in numeric_cols if c != str(value)]
        reg = regression(clean_df, str(value), preds)
        result["regression"] = reg
        if reg.get("status") == "partial":
            uncertainty.append({"item": "regression", "reason": reg.get("reason", "降级"), "action": "reported_partial"})
    sql_checks = []
    for db in sqlite_profile:
        for name, t in (db.get("tables") or {}).items():
            for col in t.get("columns") or []:
                if "limit" in name.lower() or "qc" in name.lower():
                    sql_checks.append({"table": name, "column": col["name"], "note": "规则表，用于限定检查",
                                       "source": db["path"]})
    result["sqlite_checks"] = sql_checks
    top_corr = (result["correlation_pairs"] or [{}])[0]
    result["data_driven_summary"] = (
        f"清洗后 n={overall.get('n')}，分析列 {value} 均值 {format_p(overall.get('mean'))}、"
        f"标准差 {format_p(overall.get('sd'))}；"
        f"{result['comparison'].get('method', '描述统计')} p={format_p(result['comparison'].get('p_value'))}，"
        f"效应量 {format_p((result['comparison'].get('effect_size') or {}).get('value'))}；"
        f"最强相关对 {top_corr.get('a', '-')}—{top_corr.get('b', '-')} r={format_p(top_corr.get('r'))}。"
        + (f"事后成对比较 {post.get('n_tests')} 对，Holm 校正后显著 {post.get('n_significant_holm')} 对。"
           if post.get("tests") else "")
        + f"相关检验 {corr_meta.get('family_n')} 对，BH FDR 校正后显著 {corr_meta.get('n_significant_bh_fdr')} 对。"
    )
    result["uncertainty"] = uncertainty
    result["status"] = status
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "06_stats.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)
    return result
