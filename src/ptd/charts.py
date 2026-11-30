"""Draw the README charts (docs/*.png) from results/headline.json and the powerbi/ exports.
Every value plotted is read from the run; nothing is typed by hand."""
from __future__ import annotations
import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.dates as mdates  # noqa: E402
import pandas as pd  # noqa: E402

from .common import ROOT, RESULTS  # noqa: E402

OUT = ROOT / "docs"
PBI = ROOT / "powerbi"
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
BAND_OUT, BAND_IN = "#cde2fb", "#86b6ef"  # sequential blue steps for the 90% and 80% bands

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "axes.edgecolor": GRID,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "text.parse_math": False,  # dollar signs are money, not math mode
})


def _title(ax, title, sub):
    ax.set_title(title, loc="left", fontsize=12.5, fontweight="bold", color=INK, pad=22)
    ax.text(0, 1.02, sub, transform=ax.transAxes, fontsize=9.5, color=INK2, va="bottom")


def _save(fig, name):
    OUT.mkdir(exist_ok=True)
    fig.tight_layout()
    fig.savefig(OUT / name, dpi=160)
    plt.close(fig)


def _money_axis(ax, scale=1e6, unit="M"):
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"${v / scale:,.1f}{unit}"))


def recon_chart(h):
    r = h["recon"]
    rows = sorted(r["by_type"], key=lambda x: x["injected"])
    nice = lambda s: s.replace("_", " ").title().replace("Ledger", "ledger").replace("Bank", "bank")  # noqa: E731
    fig, ax = plt.subplots(figsize=(9, 0.5 * len(rows) + 1.6))
    y = range(len(rows))
    ax.barh(y, [x["found"] for x in rows], color=BLUE, height=0.6)
    for i, x in enumerate(rows):
        ax.text(x["found"], i, f"  {x['found']} of {x['injected']} found", va="center", fontsize=9)
    ax.set_yticks(list(y), [nice(x["break_type"]) for x in rows])
    ax.set_xlim(0, max(x["injected"] for x in rows) * 1.4)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Breaks")
    _title(ax, f"Daily three-way reconciliation: {r['found_breaks']} of {r['injected_breaks']} planted breaks found",
           f"{r['false_alarms']} false alarms; {r['benign_flagged']} of {r['benign_injected']} cent-level rounding decoys flagged (synthetic data)")
    _save(fig, "recon.png")


def cash_chart():
    c = pd.read_csv(PBI / "cash_position_daily.csv", parse_dates=["statement_date"])
    fig, ax = plt.subplots(figsize=(9, 3.8))
    for name, col in (("OPERATING", BLUE), ("SETTLEMENT", ORANGE)):
        g = c[c.account_name == name].sort_values("statement_date")
        ax.plot(g.statement_date, g.bank_closing, color=col, linewidth=2)
        ax.text(g.statement_date.iloc[-1], g.bank_closing.iloc[-1], f"  {name.title()}", va="center", fontsize=9, color=INK)
    _money_axis(ax)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax.set_xlim(c.statement_date.min(), c.statement_date.max() + pd.Timedelta(days=45))
    fl = pd.read_csv(PBI / "daily_net_flow.csv", parse_dates=["flow_date"])
    for _, r in fl[fl.financing_flow > 0].iterrows():
        op = c[(c.account_name == "OPERATING") & (c.statement_date >= r.flow_date)].bank_closing.iloc[0]
        ax.annotate(f"+${r.financing_flow / 1e6:,.1f}M funding", (r.flow_date, op), textcoords="offset points",
                    xytext=(6, 6), fontsize=8.5, color=INK2)
    gap = c.book_minus_bank.abs().max()
    _title(ax, "Daily bank cash by account (synthetic)",
           f"Bank closing balance from the BAI2 statements; largest book-vs-bank gap on any day: ${gap:,.0f}")
    _save(fig, "cash.png")


def forecast_chart(h):
    f = pd.read_csv(PBI / "forecast_13w.csv", parse_dates=["week_start"])
    cr = h["treasury_synthetic"]["cash_ranges"]
    fig, ax = plt.subplots(figsize=(9, 4))
    x = f.week_start
    ax.fill_between(x, f.balance_p05, f.balance_p95, color=BAND_OUT, linewidth=0, label="90% range")
    ax.fill_between(x, f.balance_p10, f.balance_p90, color=BAND_IN, linewidth=0, label="80% range")
    ax.plot(x, f.balance_p50, color="#104281", linewidth=2, label="Median")
    ax.axhline(cr["start_cash"], color=INK2, linestyle="--", linewidth=1.1)
    ax.text(x.iloc[0], cr["start_cash"], f"start ${cr['start_cash'] / 1e6:,.2f}M", va="bottom", fontsize=8.5, color=INK2)
    ax.annotate(f"median ${cr['end_balance_p50'] / 1e6:,.2f}M", (x.iloc[-1], cr["end_balance_p50"]),
                textcoords="offset points", xytext=(-4, 10), ha="right", fontsize=8.5)
    _money_axis(ax, unit="M")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.legend(frameon=False, fontsize=8.5, loc="lower left", ncol=3)
    _title(ax, "13-week cash forecast, end-of-week balance (synthetic)",
           f"5% chance cash dips below ${cr['lowest_balance_p05'] / 1e6:,.2f}M at some point; "
           f"one-day 95% VaR on operating flow ${cr['daily_flow_var95']:,.0f}")
    _save(fig, "forecast.png")


def tga_chart(h):
    hz = h["treasury_dts"]["horizons"]
    keys = list(hz)
    fig, ax = plt.subplots(figsize=(9, 3.8))
    w = 0.36
    xs = range(len(keys))
    ax.bar([i - w / 2 for i in xs], [hz[k]["mae_model"] / 1e3 for k in keys], width=w, color=BLUE, edgecolor=SURFACE, linewidth=1.5, label="Model")
    ax.bar([i + w / 2 for i in xs], [hz[k]["mae_naive"] / 1e3 for k in keys], width=w, color=ORANGE, edgecolor=SURFACE, linewidth=1.5, label="Naive (no change)")
    for i, k in enumerate(keys):
        sig = hz[k]["mae_diff_ci95"][0] > 0  # 95% CI of (naive minus model) excludes zero
        ax.text(i, max(hz[k]["mae_model"], hz[k]["mae_naive"]) / 1e3,
                f"{hz[k]['improvement_vs_naive_pct']}% better" + ("" if sig else "\n(not significant)"),
                ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax.set_xticks(list(xs), [f"{k} business day{'s' if k != '1' else ''} ahead" for k in keys])
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"${v:,.0f}B"))
    ax.set_ylabel("Mean absolute error")
    ax.set_ylim(0, max(hz[k]["mae_naive"] for k in keys) / 1e3 * 1.3)
    ax.grid(axis="x", visible=False)
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    s = h["treasury_dts"]["series"]
    _title(ax, "Real data: forecasting the U.S. Treasury's cash balance (TGA)",
           f"Out of sample from {hz[keys[0]]['test_from']}; {s['n']:,} business days of Daily Treasury Statement data")
    _save(fig, "tga.png")


def build(h: dict | None = None) -> None:
    h = h or json.loads((RESULTS / "headline.json").read_text())
    recon_chart(h)
    cash_chart()
    forecast_chart(h)
    tga_chart(h)


if __name__ == "__main__":
    build()
    print("wrote docs/recon.png, cash.png, forecast.png, tga.png")
