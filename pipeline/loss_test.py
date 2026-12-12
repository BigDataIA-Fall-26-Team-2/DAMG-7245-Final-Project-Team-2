"""Deal-level test: does a trust's month-6 report predict its cumulative net loss (CNL) at a FIXED later month?

Why a fixed month (24 and 36) and not "the last report": trusts stop reporting at different ages, often when the
servicer buys back the remaining loans (clean-up call), so "last report" means a different horizon for every trust
and is not the loans' ultimate loss. Month numbers are calendar months since the first reporting period
(discover.monthly_reports), so a missing month never shifts month 6 or month 36.

Data: servicer certificates of finished public car-loan trusts at months 6, 12, 24, 36 (and last, for reference).
Split: leave-one-parent-lender-out, so neither a lender nor its sister brand helps predict it.
Models (simple, interpretable):
  B0 mean of training trusts' target CNL                      (naive baseline)
  B1 target CNL = a * CNL6                                     (one-number scaling)
  M1 log(target CNL) ~ log(CNL6) + log(DQ60_6)                 (adds early 60+ day delinquency)
Quality flags never delete data: unusual values are counted and reported, and results are shown with and without
flagged trusts. Rows are dropped only when a needed value is missing (or zero where a log is taken).
"""
import re

import numpy as np
import pandas as pd

from . import config

FAMILY_RE = r"(?i)\s*\d{4}-[\w-]+.*$"
TARGETS = (24, 36)

# Brands that share a parent company are one group, so a lender's sister brand never helps predict it.
PARENTS = [(r"americredit|gm financial", "GM Financial"), (r"santander drive|^drive auto", "Santander Consumer"),
           (r"world omni", "World Omni"), (r"carmax", "CarMax"), (r"exeter", "Exeter")]


def family(name):
    base = re.sub(FAMILY_RE, "", name).strip()
    for pat, parent in PARENTS:
        if re.search(pat, base, re.I):
            return parent
    return base.title()


def build_table():
    m = pd.read_parquet(config.CURATED / "months.parquet")
    m["cik"] = m.cik.astype(str)
    m = m[m.cert_found.fillna(False)]
    loss_ciks = {p.stem.split("_")[-1] for p in config.STATE.glob("plan_loss_*.json")}
    m = m[m.cik.isin(loss_ciks)]
    base = m.groupby("cik").agg(trust=("trust", "first"), n_reports=("n_reports", "max")).reset_index()
    t = base
    for s in (6, 12) + TARGETS:
        x = m[m.seq == s][["cik", "cnl_pct", "dq60_pct", "period"]].rename(
            columns={"cnl_pct": f"cnl{s}", "dq60_pct": f"dq{s}", "period": f"period{s}"})
        t = t.merge(x, on="cik", how="left")
    last = m[m.seq == m.n_reports][["cik", "cnl_pct"]].rename(columns={"cnl_pct": "cnl_last"})
    t = t.merge(last, on="cik", how="left")
    t["family"] = t.trust.map(family)
    for s in TARGETS:
        t[f"flag_fell_{s}"] = t[f"cnl{s}"] < t.cnl6 - 0.05      # possible with recoveries, but unusual: review
        t[f"flag_zero_{s}"] = t[f"cnl{s}"] == 0
    t["flag_over_40"] = t[[f"cnl{s}" for s in TARGETS]].max(axis=1) > 40
    return t


def evaluate(t, target, exclude_flagged=False):
    y = f"cnl{target}"
    d = t[t.cnl6.notna() & t[y].notna() & (t.cnl6 > 0)].copy()
    if exclude_flagged:
        d = d[~(d[f"flag_fell_{target}"] | d[f"flag_zero_{target}"] | d.flag_over_40)]
    has_dq = d.dq6.notna() & (d.dq6 > 0) & (d[y] > 0)
    preds = {k: np.full(len(d), np.nan) for k in ("B0", "B1", "M1")}
    for fam in d.family.unique():
        tr, te = d.family != fam, d.family == fam
        if tr.sum() < 10:
            continue
        preds["B0"][te.values] = d.loc[tr, y].mean()
        a = (d.loc[tr, y] * d.loc[tr, "cnl6"]).sum() / (d.loc[tr, "cnl6"] ** 2).sum()
        preds["B1"][te.values] = a * d.loc[te, "cnl6"]
        trm, tem = (tr & has_dq).values, (te & has_dq).values
        if trm.sum() >= 10 and tem.any():
            X = np.log(d[["cnl6", "dq6"]].where(has_dq, 1).values)
            A = np.column_stack([np.ones(trm.sum()), X[trm]])
            coef, *_ = np.linalg.lstsq(A, np.log(d.loc[trm, y].values), rcond=None)
            preds["M1"][tem] = np.exp(np.column_stack([np.ones(tem.sum()), X[tem]]) @ coef)
    for k, v in preds.items():
        d[k] = v
    res = []
    for k in preds:
        e = d.dropna(subset=[k])
        within = [g[k].corr(g[y], method="spearman") for _, g in e.groupby("family") if len(g) >= 10]
        res.append({"target": f"CNL at month {target}", "flagged_excluded": exclude_flagged, "model": k,
                    "n_trusts": len(e), "lenders": e.family.nunique(),
                    "MAE_pp": (e[k] - e[y]).abs().mean(), "median_abs_err_pp": (e[k] - e[y]).abs().median(),
                    "spearman_all": e[k].corr(e[y], method="spearman") if k != "B0" else np.nan,
                    "spearman_within_lender_median": np.median(within) if within and k != "B0" else np.nan})
    d["target_month"] = target
    return d, pd.DataFrame(res)


def run():
    t = build_table()
    t.to_parquet(config.CURATED / "loss_table.parquet", index=False)
    preds, results = [], []
    for target in TARGETS:
        for excl in (False, True):
            d, res = evaluate(t, target, excl)
            results.append(res)
            if not excl:
                preds.append(d)
    pd.concat(preds).to_parquet(config.CURATED / "loss_predictions.parquet", index=False)
    res = pd.concat(results, ignore_index=True)
    res["rules_version"], res["run_id"] = config.RULES_VERSION, config.RUN_ID
    res.to_csv(config.REPORTS / "loss_test_results.csv", index=False)
    return t, pd.concat(preds), res


if __name__ == "__main__":
    t, d, res = run()
    print(res.to_string(index=False))
