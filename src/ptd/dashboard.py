"""Dashboard: a self-contained HTML page (cash position, open breaks, 13-week forecast, Treasury DTS backtest)
plus CSV exports ready to load into Power BI Desktop (Get Data > Folder / Text/CSV)."""
from __future__ import annotations
import base64
import io
import duckdb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from .common import WAREHOUSE, ROOT, RESULTS

PBI = ROOT / "powerbi"
OUT = ROOT / "dashboard"
BLUE, ORANGE, GREY, RED = "#2a6fb0", "#d9822b", "#8a8a8a", "#b23a3a"


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def export_powerbi(con) -> list[str]:
    PBI.mkdir(exist_ok=True)
    tables = {
        "cash_position_daily": "select * from marts.mart_cash_position_daily",
        "exceptions": "select * from recon.rec_exceptions",
        "recon_daily_summary": "select * from recon.rec_daily_summary",
        "control_tests": "select * from marts.mart_control_tests",
        "control_exceptions": "select * from marts.mart_control_exceptions",
        "suspense_aging": "select * from marts.mart_suspense_aging",
        "daily_net_flow": "select * from marts.mart_daily_net_flow",
        "forecast_13w": "select * from treasury.forecast_13w",
        "backtest_weekly": "select * from treasury.backtest_weekly",
    }
    for name, q in tables.items():
        df = con.execute(q).df()
        df = df.sort_values(list(df.columns), kind="mergesort")  # fixed row order: identical CSVs on every rebuild
        df.to_csv(PBI / f"{name}.csv", index=False)
    (PBI / "README.md").write_text(
        "# Power BI export\n\nCSV tables from the warehouse. In Power BI Desktop: Get Data > Folder, point at this "
        "folder, then relate `exceptions[key]`, `suspense_aging[key]` and `cash_position_daily[statement_date]` "
        "to a date table. Suggested pages: Cash position (cash_position_daily), Open breaks (exceptions by "
        "reason_code and aging_bucket), Forecast (forecast_13w balance_p05..p95).\n\nAll data is synthetic.\n")
    return list(tables)


def build() -> None:
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    cash = con.execute("select * from marts.mart_cash_position_daily").df()
    exc = con.execute("select * from recon.rec_exceptions").df()
    fc = con.execute("select * from treasury.forecast_13w").df()
    flow = con.execute("select * from treasury.daily_flow").df()
    ctl = con.execute("select * from marts.mart_control_tests").df()
    susp = con.execute("select * from marts.mart_suspense_aging").df()
    start_cash = float(cash[cash.statement_date == cash.statement_date.max()].bank_closing.sum())
    figs = {}

    fig, ax = plt.subplots(figsize=(8, 3.4))
    for (name, g), c in zip(cash.groupby("account_name"), (BLUE, ORANGE)):
        ax.plot(pd.to_datetime(g.statement_date), g.bank_closing / 1e6, color=c, label=f"{name.title()} (bank)")
        ax.plot(pd.to_datetime(g.statement_date), g.ledger_balance / 1e6, color=c, ls=":", lw=1, label=f"{name.title()} (ledger)")
    ax.set_ylabel("$ millions")
    ax.set_title("Daily cash position by account: bank vs ledger (synthetic)", fontsize=10)
    ax.legend(fontsize=7, ncol=2, frameon=False)
    ax.grid(alpha=.2)
    figs["cash"] = _png(fig)

    piv = exc.pivot_table(index="reason_code", columns="aging_bucket", values="key", aggfunc="count", fill_value=0)
    order = [b for b in ["0-1d", "2-3d", "4-7d", "8-30d", "31d+"] if b in piv.columns]
    piv = piv[order]
    fig, ax = plt.subplots(figsize=(8, 3.4))
    left = pd.Series(0, index=piv.index)
    cols = ["#9bc1e3", "#6aa3d5", "#3f84c4", "#d9822b", "#b23a3a"]
    for b, c in zip(order, cols):
        ax.barh(piv.index, piv[b], left=left, color=c, label=b)
        left += piv[b]
    ax.set_title("Exceptions by reason code and aging bucket", fontsize=10)
    ax.legend(fontsize=7, frameon=False)
    ax.set_xlabel("count")
    figs["exc"] = _png(fig)

    fig, ax = plt.subplots(figsize=(8, 3.4))
    x = pd.to_datetime(fc.week_start)
    ax.fill_between(x, fc.balance_p05 / 1e6, fc.balance_p95 / 1e6, color=BLUE, alpha=.18, label="90% interval")
    ax.fill_between(x, fc.balance_p10 / 1e6, fc.balance_p90 / 1e6, color=BLUE, alpha=.30, label="80% interval")
    ax.plot(x, fc.balance_p50 / 1e6, color=BLUE, label="median")
    ax.axhline(start_cash / 1e6, color=GREY, ls="--", lw=1, label="starting cash")
    ax.set_ylabel("$ millions")
    ax.set_title("13-week cash forecast, end-of-week balance, both bank accounts (synthetic)", fontsize=10)
    ax.legend(fontsize=7, frameon=False)
    ax.grid(alpha=.2)
    figs["fc"] = _png(fig)

    bt = pd.read_csv(RESULTS / "dts_backtest.csv", parse_dates=["origin"])
    fig, axs = plt.subplots(1, 3, figsize=(10, 3.0))
    for ax, h in zip(axs, (1, 5, 20)):
        g = bt[bt.horizon == h]
        ax.plot(g.origin, g.target_value / 1e3, color="black", lw=.8, label="actual")
        ax.plot(g.origin, g.model / 1e3, color=BLUE, lw=.8, label="model")
        ax.plot(g.origin, g.naive / 1e3, color=GREY, lw=.8, label="naive")
        ax.set_title(f"{h}-business-day-ahead", fontsize=9)
        ax.tick_params(labelsize=7)
    axs[0].set_ylabel("TGA close, $ billions")
    axs[0].legend(fontsize=7, frameon=False)
    fig.suptitle("U.S. Treasury General Account: out-of-sample forecast (real DTS data)", fontsize=10)
    figs["dts"] = _png(fig)

    open_ex = exc[exc.status == "OPEN"]
    kpi = [("Bank cash (both accounts)", f"${start_cash / 1e6:,.2f}M"), ("Open exceptions", f"{len(open_ex)}"),
           ("Exceptions total", f"{len(exc)}"), ("Suspense items over 30d", f"{int(susp.over_limit.sum())}"),
           ("Control tests failing", f"{int((ctl.exceptions > 0).sum())} of {len(ctl)}")]
    tiles = "".join(f"<div class=t><b>{v}</b><span>{k}</span></div>" for k, v in kpi)
    ctl_html = ctl.to_html(index=False, border=0, classes="tbl")
    html = f"""<!doctype html><html><head><meta charset=utf-8><title>Payments Ledger and Treasury Desk</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;max-width:980px;margin:24px auto;color:#222;padding:0 12px}}
.k{{display:flex;gap:10px;flex-wrap:wrap}}.t{{border:1px solid #ddd;border-radius:6px;padding:10px 14px;min-width:140px}}
.t b{{display:block;font-size:20px}}.t span{{font-size:12px;color:#666}}img{{max-width:100%;margin:14px 0}}
.tbl td,.tbl th{{padding:3px 10px;text-align:left;font-size:13px}}small{{color:#777}}</style></head><body>
<h2>Payments Ledger and Treasury Desk</h2><small>All company data on this page is SYNTHETIC. The Treasury chart uses real public data.</small>
<div class=k>{tiles}</div>
<img src="data:image/png;base64,{figs['cash']}"><img src="data:image/png;base64,{figs['exc']}">
<img src="data:image/png;base64,{figs['fc']}"><img src="data:image/png;base64,{figs['dts']}">
<h3>Control tests</h3>{ctl_html}</body></html>"""
    OUT.mkdir(exist_ok=True)
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "dashboard-preview.png").write_bytes(base64.b64decode(figs["fc"]))
    (OUT / "index.html").write_text(html, encoding="utf-8")
    con.close()
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    export_powerbi(con)
    con.close()


if __name__ == "__main__":
    build()
