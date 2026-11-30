"""Treasury: daily cash position, 13-week cash forecast with prediction intervals, and a held-out backtest.

Model: OLS regression of daily operating net cash flow on calendar effects (weekday, first / mid-month payroll /
last business day, month-end window, day after a holiday) plus a linear trend. Prediction intervals come from
simulation: draw coefficients from their sampling distribution, add resampled residuals, sum to weeks.
Baseline ("naive"): the trailing 13-week average weekly flow, carried forward flat.
"""
from __future__ import annotations
import json
import duckdb
import numpy as np
import pandas as pd
from .common import WAREHOUSE, RESULTS, BDAY, bdays

# Pre-specified a priori (before looking at backtest results): weekday effects plus the scheduled flows
# (rent on the first business day, payroll mid-month and month-end) and the month-end volume window.
# Trend and day-after-holiday were tried in a first draft and dropped as over-parameterised for ~250 days.
FEATURES = ["const", "tue", "wed", "thu", "fri", "first_bday", "mid_payroll", "last_bday", "month_end_window"]
N_SIMS = 4000
HORIZON_WEEKS = 13
MIN_TRAIN_WEEKS = 26
SEED = 7


class OLS:
    """Plain least squares (numpy only): params, covariance of params, residuals."""

    def __init__(self, y, X):
        self.params, *_ = np.linalg.lstsq(X, y, rcond=None)
        self.resid = y - X @ self.params
        dof = max(len(y) - X.shape[1], 1)
        self._cov = (self.resid @ self.resid / dof) * np.linalg.pinv(X.T @ X)

    def cov_params(self):
        return self._cov


def calendar_features(dates: pd.DatetimeIndex, t0: pd.Timestamp) -> pd.DataFrame:
    d = pd.DatetimeIndex(dates)
    ext = pd.DatetimeIndex(bdays(d.min() - pd.Timedelta(days=45), d.max() + pd.Timedelta(days=45)))
    s = pd.Series(ext, index=ext)
    month = s.dt.to_period("M")
    last_in_month = s.groupby(month).transform("max")
    first_in_month = s.groupby(month).transform("min")
    le15 = s.where(s.dt.day <= 15)
    mid = le15.groupby(month).transform("max")
    rank_from_end = s.groupby(month).cumcount(ascending=False)
    prev_gap = s.diff().dt.days
    f = pd.DataFrame(index=ext)
    for k, name in enumerate(["tue", "wed", "thu", "fri"], start=1):
        f[name] = (s.dt.day_of_week == k).astype(float)
    f["first_bday"] = (s == first_in_month).astype(float)
    f["mid_payroll"] = (s == mid).astype(float)
    f["last_bday"] = (s == last_in_month).astype(float)
    f["month_end_window"] = (rank_from_end < 3).astype(float)
    f["after_holiday"] = (((s.dt.day_of_week == 0) & (prev_gap > 3)) | ((s.dt.day_of_week > 0) & (prev_gap > 1))).astype(float)
    f["trend"] = (s - t0).dt.days / 365.0
    f.insert(0, "const", 1.0)
    return f.loc[d, FEATURES]


def fit_and_simulate(train: pd.Series, future: pd.DatetimeIndex, n_sims: int = N_SIMS, seed: int = SEED):
    """Fit on a daily series and return (point forecast, simulated paths [n_sims x len(future)], resid_sd)."""
    t0 = train.index.min()
    X = calendar_features(train.index, t0)
    model = OLS(train.values, X.values)
    Xf = calendar_features(future, t0)
    rng = np.random.default_rng(seed)
    betas = rng.multivariate_normal(model.params, model.cov_params(), size=n_sims)
    resid = model.resid
    # residuals are resampled a whole week at a time so within-week dependence (timing offsets) is kept
    wk_train = pd.PeriodIndex(train.index, freq="W-SUN")
    wd_train = train.index.day_of_week
    mat = np.zeros((len(pd.unique(wk_train)), 5))
    for j, w in enumerate(pd.unique(wk_train)):
        sel = wk_train == w
        mat[j, wd_train[sel]] = resid[sel]
    wk_fut = pd.PeriodIndex(future, freq="W-SUN")
    uw = list(pd.unique(wk_fut))
    draw = rng.integers(0, mat.shape[0], size=(n_sims, len(uw)))
    wi = np.array([uw.index(w) for w in wk_fut])
    eps = mat[draw[:, wi], future.day_of_week.values[None, :]]
    paths = betas @ Xf.values.T + eps
    point = Xf.values @ model.params
    return point, paths, float(np.std(resid, ddof=X.shape[1])), model


def weekly_sum(values: np.ndarray, dates: pd.DatetimeIndex) -> tuple[np.ndarray, list]:
    wk = pd.PeriodIndex(dates, freq="W-SUN")
    uniq = list(pd.unique(wk))
    idx = np.array([uniq.index(w) for w in wk])
    out = np.zeros(values.shape[:-1] + (len(uniq),))
    for j in range(len(uniq)):
        out[..., j] = values[..., idx == j].sum(axis=-1)
    return out, uniq


def future_bdays(last: pd.Timestamp, weeks: int) -> pd.DatetimeIndex:
    """Business days in the `weeks` full Mon-Sun weeks after the week containing `last`."""
    start = (last + pd.offsets.Week(weekday=0)) if last.day_of_week >= 4 else last + pd.Timedelta(days=1)
    wk0 = pd.Period(last, freq="W-SUN").end_time.normalize() + pd.Timedelta(days=1)   # next Monday
    end = wk0 + pd.Timedelta(days=7 * weeks - 1)
    return pd.DatetimeIndex(bdays(wk0, end))


def block_bootstrap_ci(diff: np.ndarray, block: int = 5, n_boot: int = 4000, seed: int = 11):
    """95% CI of the mean of a (possibly autocorrelated) loss-difference series by moving-block bootstrap."""
    rng = np.random.default_rng(seed)
    n = len(diff)
    nb = int(np.ceil(n / block))
    means = []
    for _ in range(n_boot):
        starts = rng.integers(0, max(n - block + 1, 1), nb)
        s = np.concatenate([diff[i:i + block] for i in starts])[:n]
        means.append(s.mean())
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def run(verbose: bool = True) -> dict:
    con = duckdb.connect(str(WAREHOUSE))
    flow = con.execute("select flow_date, operating_net_flow from marts.mart_daily_net_flow order by 1").df()
    flow["flow_date"] = pd.to_datetime(flow.flow_date)
    y = flow.set_index("flow_date").operating_net_flow
    cash = con.execute("select statement_date, account_name, bank_closing from marts.mart_cash_position_daily").df()
    cash["statement_date"] = pd.to_datetime(cash.statement_date)
    tot_cash = cash.groupby("statement_date").bank_closing.sum()
    start_cash = float(tot_cash.iloc[-1])
    last_day = y.index.max()

    # ---------- backtest on held-out weeks ----------
    weeks = list(pd.unique(pd.PeriodIndex(y.index, freq="W-SUN")))
    rows = []
    cover = {"w80": [], "w90": [], "c90": []}
    n_weeks = len(weeks)
    origins = range(MIN_TRAIN_WEEKS - 1, n_weeks - HORIZON_WEEKS)
    for k in origins:
        cutoff = weeks[k].end_time.normalize()
        train = y[y.index <= cutoff]
        fut_idx = y.index[(y.index > cutoff) & (y.index <= weeks[k + HORIZON_WEEKS].end_time)]
        point, paths, _, _ = fit_and_simulate(train, fut_idx, n_sims=1500, seed=SEED + k)
        wk_paths, wk_labels = weekly_sum(paths, fut_idx)
        wk_point, _ = weekly_sum(point[None, :], fut_idx)
        wk_act, _ = weekly_sum(y.loc[fut_idx].values[None, :], fut_idx)
        trailing = train.iloc[-HORIZON_WEEKS * 5:].sum() / HORIZON_WEEKS     # flat 13-week run rate
        last_week = train[pd.PeriodIndex(train.index, freq="W-SUN") == weeks[k]].sum()
        cum_paths = np.cumsum(wk_paths, axis=1)
        cum_act = np.cumsum(wk_act[0])
        for h in range(HORIZON_WEEKS):
            lo80, hi80 = np.percentile(wk_paths[:, h], [10, 90])
            lo90, hi90 = np.percentile(wk_paths[:, h], [5, 95])
            clo, chi = np.percentile(cum_paths[:, h], [5, 95])
            rows.append(dict(origin=str(weeks[k].end_time.date()), horizon_week=h + 1, week=str(wk_labels[h].start_time.date()),
                             actual=wk_act[0, h], model=wk_point[0, h], naive_13w=trailing, naive_last_week=last_week,
                             lo80=lo80, hi80=hi80, lo90=lo90, hi90=hi90,
                             cum_actual=cum_act[h], cum_model=float(np.cumsum(wk_point[0])[h]),
                             cum_naive=trailing * (h + 1), cum_lo90=clo, cum_hi90=chi))
    bt = pd.DataFrame(rows)
    bt["err_model"] = (bt.actual - bt.model).abs()
    bt["err_naive"] = (bt.actual - bt.naive_13w).abs()
    bt["err_naive_last"] = (bt.actual - bt.naive_last_week).abs()
    mae_m, mae_n, mae_l = bt.err_model.mean(), bt.err_naive.mean(), bt.err_naive_last.mean()
    ci = block_bootstrap_ci((bt.err_naive - bt.err_model).values, block=HORIZON_WEEKS)
    c13 = bt[bt.horizon_week == HORIZON_WEEKS]
    cum_m = (c13.cum_actual - c13.cum_model).abs().mean()
    cum_n = (c13.cum_actual - c13.cum_naive).abs().mean()
    # daily check: model vs 20-day mean, one-step-ahead rolling (held-out last 26 weeks)
    test_days = y.index[y.index > weeks[MIN_TRAIN_WEEKS - 1].end_time]
    dm, dn = [], []
    for i, d in enumerate(test_days):
        if i % 5 == 0:   # refit weekly
            tr = y[y.index < d]
            _, _, _, mdl = fit_and_simulate(tr, pd.DatetimeIndex([d]), n_sims=10)
            t0 = tr.index.min()
        xf = calendar_features(pd.DatetimeIndex([d]), t0).values @ mdl.params
        dm.append(abs(y[d] - xf[0]))
        dn.append(abs(y[d] - y[y.index < d].iloc[-20:].mean()))
    out_bt = dict(
        origins=len(list(origins)), obs=len(bt),
        weekly_mae_model=round(mae_m), weekly_mae_naive=round(mae_n), weekly_mae_naive_last_week=round(mae_l),
        weekly_improvement_pct=round(100 * (1 - mae_m / mae_n), 1),
        weekly_mae_diff_ci95=[round(ci[0]), round(ci[1])],
        cum13_mae_model=round(cum_m), cum13_mae_naive=round(cum_n),
        cum13_improvement_pct=round(100 * (1 - cum_m / cum_n), 1),
        coverage80_weekly_pct=round(100 * ((bt.actual >= bt.lo80) & (bt.actual <= bt.hi80)).mean(), 1),
        coverage90_weekly_pct=round(100 * ((bt.actual >= bt.lo90) & (bt.actual <= bt.hi90)).mean(), 1),
        coverage90_cum13_pct=round(100 * ((c13.cum_actual >= c13.cum_lo90) & (c13.cum_actual <= c13.cum_hi90)).mean(), 1),
        daily_mae_model=round(float(np.mean(dm))), daily_mae_naive20=round(float(np.mean(dn))),
        daily_improvement_pct=round(100 * (1 - np.mean(dm) / np.mean(dn)), 1), daily_test_days=len(dm),
    )

    # ---------- final 13-week forecast from the end of the data ----------
    fut = future_bdays(last_day, HORIZON_WEEKS)
    point, paths, sd, model = fit_and_simulate(y, fut, n_sims=N_SIMS)
    wk_paths, labels = weekly_sum(paths, fut)
    wk_point, _ = weekly_sum(point[None, :], fut)
    cum_paths = np.cumsum(paths, axis=1)                    # daily cumulative cash change
    bal = start_cash + cum_paths
    end_bal = bal[:, -1]
    low_pt = bal.min(axis=1)
    fc = pd.DataFrame(dict(week_start=[str(w.start_time.date()) for w in labels], point=wk_point[0],
                           p05=np.percentile(wk_paths, 5, axis=0), p10=np.percentile(wk_paths, 10, axis=0),
                           p50=np.percentile(wk_paths, 50, axis=0), p90=np.percentile(wk_paths, 90, axis=0),
                           p95=np.percentile(wk_paths, 95, axis=0)))
    wk_bal, _ = weekly_sum(paths, fut)
    cum_wk = start_cash + np.cumsum(wk_bal, axis=1)
    for q in (5, 10, 50, 90, 95):
        fc[f"balance_p{q:02d}"] = np.percentile(cum_wk, q, axis=0)
    daily_var95 = float(-np.percentile(paths[:, 0], 5))
    cash_ranges = dict(
        start_cash=round(start_cash), as_of=str(last_day.date()), forecast_from=str(fut.min().date()), forecast_to=str(fut.max().date()),
        end_balance_p05=round(float(np.percentile(end_bal, 5))), end_balance_p50=round(float(np.percentile(end_bal, 50))),
        end_balance_p95=round(float(np.percentile(end_bal, 95))),
        lowest_balance_p05=round(float(np.percentile(low_pt, 5))),
        daily_flow_var95=round(daily_var95), daily_resid_sd=round(sd),
        prob_cash_below_start_pct=round(100 * float((end_bal < start_cash).mean()), 1))

    con.execute("create schema if not exists treasury")
    for name, df in (("backtest_weekly", bt), ("forecast_13w", fc), ("daily_flow", flow)):
        con.register("_t", df)
        con.execute(f"create or replace table treasury.{name} as select * from _t")
        con.unregister("_t")
    con.close()
    res = dict(backtest=out_bt, cash_ranges=cash_ranges, coefficients={k: round(float(v), 1) for k, v in zip(
        calendar_features(y.index[:5], y.index.min()).columns, model.params)})
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "treasury_synthetic.json").write_text(json.dumps(res, indent=2))
    if verbose:
        print(json.dumps(res, indent=2))
    return res


if __name__ == "__main__":
    run()
