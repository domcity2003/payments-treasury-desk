"""Real-data module: forecast the U.S. Treasury General Account (TGA) closing balance from the free
Daily Treasury Statement (DTS) API, fiscaldata.treasury.gov (U.S. government work, public domain).

Table I "Operating Cash Balance". Until early 2022 the file reports the TGA closing balance in `close_today_bal`;
afterwards it reports a "Treasury General Account (TGA) Closing Balance" row in `open_today_bal`. We splice both.
Units: millions of dollars.

Forecast target: closing balance h business days ahead (h = 1, 5, 20).
Model: OLS on the h-day change using what is known on the origin date: calendar features of the target date
(weekday, business-day-of-month bucket, days to month end, mid-month and quarter tax-date windows), gap to the trailing
250-day mean (mean reversion), and the last 5-day change. Baselines: naive (last value) and drift.
Evaluation: rolling origin, expanding window, refit every 20 business days, held-out period = the last ~2 years.
"""
from __future__ import annotations
import json
import time
import numpy as np
import pandas as pd
import requests
from .common import DTS_DIR, RESULTS, BDAY, bdays
from .treasury import OLS, block_bootstrap_ci

API = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"
CACHE = DTS_DIR / "tga_closing_balance.csv"
HORIZONS = (1, 5, 20)
TEST_START = "2024-10-01"


def fetch(start="2021-01-01") -> pd.DataFrame:
    """Download TGA rows from the API (free, no key)."""
    rows, page = [], 1
    flt = f"record_date:gte:{start}"
    while True:
        r = requests.get(API, params={"filter": flt, "page[size]": 5000, "page[number]": page, "sort": "record_date",
                                      "fields": "record_date,account_type,close_today_bal,open_today_bal"}, timeout=60)
        r.raise_for_status()
        js = r.json()
        rows += js["data"]
        if page >= js["meta"]["total-pages"]:
            break
        page += 1
        time.sleep(0.3)
    df = pd.DataFrame(rows)
    old = df[df.account_type == "Treasury General Account (TGA)"].copy()
    old["balance"] = pd.to_numeric(old.close_today_bal, errors="coerce")
    new = df[df.account_type == "Treasury General Account (TGA) Closing Balance"].copy()
    new["balance"] = pd.to_numeric(new.open_today_bal, errors="coerce")
    out = pd.concat([old[["record_date", "balance"]], new[["record_date", "balance"]]]).dropna()
    out = out.drop_duplicates("record_date", keep="last").sort_values("record_date")
    return out.rename(columns={"balance": "tga_close_musd"})


def load(refresh: bool = False) -> pd.DataFrame:
    DTS_DIR.mkdir(parents=True, exist_ok=True)
    if refresh or not CACHE.exists():
        fetch().to_csv(CACHE, index=False)
    df = pd.read_csv(CACHE, parse_dates=["record_date"])
    return df.set_index("record_date").tga_close_musd


def features_for(target_dates: pd.DatetimeIndex) -> pd.DataFrame:
    d = pd.DatetimeIndex(target_dates)
    ext = pd.DatetimeIndex(bdays(d.min() - pd.Timedelta(days=45), d.max() + pd.Timedelta(days=45)))
    s = pd.Series(ext, index=ext)
    m = s.dt.to_period("M")
    from_end = s.groupby(m).cumcount(ascending=False)
    from_start = s.groupby(m).cumcount()
    f = pd.DataFrame(index=ext)
    for k, name in enumerate(["tue", "wed", "thu", "fri"], start=1):
        f[name] = (s.dt.day_of_week == k).astype(float)
    f["first_3"] = (from_start < 3).astype(float)
    f["last_3"] = (from_end < 3).astype(float)
    f["mid_15"] = ((s.dt.day >= 14) & (s.dt.day <= 16)).astype(float)
    f["qtr_tax"] = (s.dt.month.isin([1, 4, 6, 9, 12]) & (s.dt.day >= 14) & (s.dt.day <= 18)).astype(float)
    f["mid_30_hit"] = ((s.dt.day >= 28) | (s.dt.day <= 2)).astype(float)
    return f.loc[d]


def build_xy(y: pd.Series, h: int):
    idx = y.index
    tgt = pd.Series(idx, index=idx).shift(-h)             # date h business days ahead
    valid = tgt.notna()
    origin = idx[valid]
    target = pd.DatetimeIndex(tgt[valid].values)
    F = features_for(target).values
    gap = (y - y.rolling(250, min_periods=120).mean()).values[valid]
    mom = (y - y.shift(5)).values[valid]
    X = np.column_stack([np.ones(len(origin)), F, gap, mom])
    dy = (y.shift(-h) - y).values[valid]
    return origin, X, dy, y.values[valid]


def run(verbose: bool = True, refresh: bool = False) -> dict:
    y = load(refresh)
    y = y[y.index.isin(pd.DatetimeIndex(bdays(y.index.min(), y.index.max())))]
    res = {"series": dict(first=str(y.index.min().date()), last=str(y.index.max().date()), n=len(y),
                          last_value_musd=float(y.iloc[-1]), min_musd=float(y.min()), max_musd=float(y.max())), "horizons": {}}
    rows_out = []
    for h in HORIZONS:
        origin, X, dy, lvl = build_xy(y, h)
        ok = ~np.isnan(X).any(axis=1)
        origin, X, dy, lvl = origin[ok], X[ok], dy[ok], lvl[ok]
        test_idx = np.where(origin >= pd.Timestamp(TEST_START))[0]
        # an h-step label at origin t is only known at t+h: use labels fully observed before the origin
        preds, naive, drift, lo, hi = [], [], [], [], []
        mdl, res_q = None, None
        for n_i, i in enumerate(test_idx):
            if mdl is None or n_i % 20 == 0:
                tr = np.where(np.arange(len(origin)) <= i - h)[0]
                mdl = OLS(dy[tr], X[tr])
                res_q = np.percentile(mdl.resid, [10, 90])
                mu = dy[tr].mean()
            p = float(X[i] @ mdl.params)
            preds.append(lvl[i] + p)
            naive.append(lvl[i])
            drift.append(lvl[i] + mu)
            lo.append(lvl[i] + p + res_q[0])
            hi.append(lvl[i] + p + res_q[1])
        actual = lvl[test_idx] + dy[test_idx]
        preds, naive, drift, lo, hi = map(np.array, (preds, naive, drift, lo, hi))
        e_m, e_n, e_d = np.abs(actual - preds), np.abs(actual - naive), np.abs(actual - drift)
        ci = block_bootstrap_ci(e_n - e_m, block=max(h, 10))
        res["horizons"][h] = dict(
            test_origins=len(test_idx), test_from=str(origin[test_idx[0]].date()), test_to=str(origin[test_idx[-1]].date()),
            mae_model=round(float(e_m.mean())), mae_naive=round(float(e_n.mean())), mae_drift=round(float(e_d.mean())),
            rmse_model=round(float(np.sqrt((e_m ** 2).mean()))), rmse_naive=round(float(np.sqrt((e_n ** 2).mean()))),
            mape_model_pct=round(float(100 * (e_m / actual).mean()), 2), mape_naive_pct=round(float(100 * (e_n / actual).mean()), 2),
            improvement_vs_naive_pct=round(float(100 * (1 - e_m.mean() / e_n.mean())), 1),
            mae_diff_ci95=[round(ci[0]), round(ci[1])],
            coverage80_pct=round(float(100 * ((actual >= lo) & (actual <= hi)).mean()), 1))
        rows_out.append(pd.DataFrame(dict(horizon=h, origin=origin[test_idx], target_value=actual, model=preds, naive=naive,
                                          lo80=lo, hi80=hi)))
    RESULTS.mkdir(exist_ok=True)
    pd.concat(rows_out).to_csv(RESULTS / "dts_backtest.csv", index=False)
    (RESULTS / "treasury_dts.json").write_text(json.dumps(res, indent=2))
    if verbose:
        print(json.dumps(res, indent=2))
    return res


if __name__ == "__main__":
    run()
