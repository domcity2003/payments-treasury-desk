# Payments Ledger and Treasury Desk

![Python](https://img.shields.io/badge/Python-3.12-2a78d6) ![DuckDB](https://img.shields.io/badge/DuckDB-SQL-2a78d6) ![dbt](https://img.shields.io/badge/dbt--core-{{ dbt.tests_passed }}%2F{{ dbt.tests_total }}%20tests%20pass-0ca30c) ![Formats](https://img.shields.io/badge/files-NACHA%20%C2%B7%20BAI2-2a78d6) ![Data](https://img.shields.io/badge/company%20data-synthetic-52514e) ![Treasury](https://img.shields.io/badge/Treasury%20DTS-real%20data-1baf7a)

> A small fintech back office, built end to end. Payments flow into a double-entry ledger, the ledger is reconciled every day against processor and bank files, every break gets a reason code and an age, and treasury gets a daily cash position and a 13-week forecast with confidence ranges. Company data is **synthetic** (a fictional card and payments company, "Larkspur Pay"). One module uses **real public data**: the U.S. Treasury's daily cash balance.

| Planted breaks found | False alarms | Control failures caught | Debits = credits | Real-data forecast vs naive (1 day) |
|:---:|:---:|:---:|:---:|:---:|
| **{{ recon.found_breaks }} / {{ recon.injected_breaks }}** | **{{ recon.false_alarms }}** | **{{ recon.control_found }} / {{ recon.control_injected }}** | **{{ warehouse.unbalanced_entries }}** unbalanced of {{ warehouse.journal_entries | n }} entries | **{{ treasury_dts.horizons["1"].improvement_vs_naive_pct }}% better** |

**Also in the repo:** [control matrix](CONTROLS.md) &nbsp;|&nbsp; [CFTC clearing-organization note](docs/cftc-dco-core-principles-note.md) &nbsp;|&nbsp; [interactive dashboard](dashboard/index.html) (download and open) &nbsp;|&nbsp; [all results](results/headline.json)

Every number on this page is written by `run_all.py` from `results/headline.json`; none is typed by hand.

## 1. Daily three-way reconciliation

![Reconciliation: planted breaks found by type](docs/recon.png)

Ledger vs processor/network file vs bank, every day. {{ recon.benign_injected }} cent-level rounding differences were planted as decoys and {{ recon.benign_flagged }} were flagged. At a tolerance of half a cent the same decoys become {{ recon_half_cent.false_alarms }} false alarms, so the tolerance setting matters. 4% of bank ACH lines arrive **without a trace number** ({{ warehouse.bank_lines_missing_key }} lines); a second-pass match (same merchant, same amount, bank date 0 to 4 days after the NACHA effective date, exactly one candidate) recovered {{ warehouse.bank_lines_key_inferred }} of them.

**Controls:** {{ recon.control_found }} of {{ recon.control_injected }} injected control failures (same person preparing and approving, missing or late sign-offs, manual journals without a second approver) were found by SQL tests, and {{ recon.suspense_over_limit }} suspense items breached the 30-day limit.

<details>
<summary><b>Open exceptions by reason code</b></summary>

| Reason code | Count |
|---|---:|
{% for k, v in warehouse.reasons.items() %}
| {{ k }} | {{ v }} |
{% endfor %}

{{ warehouse.recon_items | n }} items were reconciled; {{ warehouse.recon_items_matched | n }} matched cleanly. {{ warehouse.open_exceptions }} exceptions are still open (nothing in this synthetic company resolves duplicates or fee disputes, so those stay open and age). Largest daily gap between book cash and bank cash: {{ warehouse.max_book_minus_bank | money }}.

</details>

## 2. Treasury: cash position and 13-week forecast

![Daily bank cash by account](docs/cash.png)

![13-week cash forecast with 80% and 90% ranges](docs/forecast.png)

| Forward 13 weeks ({{ treasury_synthetic.cash_ranges.forecast_from }} to {{ treasury_synthetic.cash_ranges.forecast_to }}) | Value |
|---|---:|
| Starting bank cash | {{ treasury_synthetic.cash_ranges.start_cash | money }} |
| End balance, 5th percentile | {{ treasury_synthetic.cash_ranges.end_balance_p05 | money }} |
| End balance, median | {{ treasury_synthetic.cash_ranges.end_balance_p50 | money }} |
| End balance, 95th percentile | {{ treasury_synthetic.cash_ranges.end_balance_p95 | money }} |
| 5% chance cash dips below (at any point) | {{ treasury_synthetic.cash_ranges.lowest_balance_p05 | money }} |
| One-day 95% value at risk, operating cash flow | {{ treasury_synthetic.cash_ranges.daily_flow_var95 | money }} |

**Backtest ({{ treasury_synthetic.backtest.origins }} held-out origins):** the calendar regression beat the naive baseline on daily flow by **{{ treasury_synthetic.backtest.daily_improvement_pct }}%** (mean absolute error {{ treasury_synthetic.backtest.daily_mae_model | money }} vs {{ treasury_synthetic.backtest.daily_mae_naive20 | money }}) and on the 13-week cumulative balance change by **{{ treasury_synthetic.backtest.cum13_improvement_pct }}%** ({{ treasury_synthetic.backtest.cum13_mae_model | money }} vs {{ treasury_synthetic.backtest.cum13_mae_naive | money }}). It did **not** beat naive on single-week flow ({{ treasury_synthetic.backtest.weekly_mae_model | money }} vs {{ treasury_synthetic.backtest.weekly_mae_naive | money }}, a trailing 13-week average). The 80% intervals covered {{ treasury_synthetic.backtest.coverage80_weekly_pct }}% of held-out weeks, so they are too wide.

## 3. Real data: the U.S. Treasury's cash balance

![Treasury TGA forecast error, model vs naive](docs/tga.png)

Forecasting the Treasury General Account (TGA) closing balance from the free Daily Treasury Statement API, out of sample from {{ treasury_dts.horizons["1"].test_from }} to {{ treasury_dts.horizons["1"].test_to }}. Values in $ millions unless shown.

| Horizon (business days) | Test origins | MAE model | MAE naive | MAE drift | Improvement vs naive | 95% CI of (naive MAE minus model MAE) | 80% interval coverage |
|---|---:|---:|---:|---:|---:|---:|---:|
{% for hz, r in treasury_dts.horizons.items() %}
| {{ hz }} | {{ r.test_origins }} | {{ r.mae_model | n }} | {{ r.mae_naive | n }} | {{ r.mae_drift | n }} | {{ r.improvement_vs_naive_pct }}% | {{ r.mae_diff_ci95[0] | n }} to {{ r.mae_diff_ci95[1] | n }} | {{ r.coverage80_pct }}% |
{% endfor %}

Series: {{ treasury_dts.series.n | n }} business days from {{ treasury_dts.series.first }} to {{ treasury_dts.series.last }} (latest balance {{ treasury_dts.series.last_value_musd | b }}). The test window includes the 2025 debt-limit episode, when the balance was drawn down and then rebuilt, which is hard for any calendar model.

## How it works

```mermaid
flowchart LR
    G["Seeded generator<br/>card, NACHA, wires,<br/>returns, BAI2"] --> L[("DuckDB<br/>raw")]
    K["Answer key<br/>(kept apart)"] -.-> S
    L --> D["dbt: staging,<br/>double-entry ledger,<br/>recon, marts + tests"]
    D --> R["3-way recon<br/>exceptions + aging"]
    R --> S["Score vs<br/>answer key"]
    D --> T["Cash position +<br/>13-week forecast"]
    API["Treasury DTS API<br/>(real data)"] --> F["TGA forecast<br/>backtest"]
    S & T & F --> H["headline.json"]
    H --> O["README, charts,<br/>dashboard, Power BI"]
```

### Run it

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 (uv fetches it). One command builds everything from scratch in about a minute:

```
uv sync
uv run python run_all.py
```

It generates the data, loads it into DuckDB, runs dbt (models and tests), scores the reconciliation, runs the forecasts, draws the charts, writes the dashboard and rewrites this README from `results/headline.json`. Use `--refresh-dts` to re-download the Treasury data instead of using the cached copy in `data/dts/`. Tests: `uv run pytest`.

Outputs: `dashboard/index.html` (open in a browser), `powerbi/*.csv` (load into Power BI Desktop), `results/headline.json`, `warehouse/ptd.duckdb`.

## What is in the data (synthetic)

Twelve months of business days ({{ data.sales | n }} card sales, {{ data.payouts | n }} merchant payouts, {{ data.chargebacks }} chargebacks, {{ warehouse.bank_lines | n }} bank lines), in the formats a real back office receives:

| Source | Format | Role in the three-way match |
|---|---|---|
| Card processor settlement files | CSV with batch trailer | network leg for card batches and chargebacks |
| ACH origination files | real **NACHA** fixed-width (94 characters, control totals validated on load) | network leg for payouts and fee collections |
| ACH return notices | CSV | network leg for returns |
| Wire confirmations | CSV | network leg for wires |
| Sponsor-bank statements | **BAI2** (two accounts, daily, parsed with the open-source `bai2` package) | bank leg |
| Company ledger events | CSV from the payments system | ledger leg (turned into debits and credits by dbt) |

Breaks injected on purpose, with an answer key kept outside the pipeline (`data/answer_key.csv`, loaded to `raw.answer_key` only for scoring):

| Break | Injected | Found |
|---|---:|---:|
{% for r in recon.by_type %}
| {{ r.break_type }} | {{ r.injected }} | {{ r.found }} |
{% endfor %}

## Limits

- **The company data is synthetic and the breaks are clean by design.** Finding {{ recon.found_breaks }} of {{ recon.injected_breaks }} here shows the logic works on well-formed files, not that it would score the same on a real bank's messy data. Real statements have partial references, merged items and unexplained lines.
- The generator and the detector were written by the same person, so the detector knows the shape of the breaks. The decoys and missing trace numbers were added to make that less of a free pass, but it is still a self-test.
- Synthetic cash flows are simple: business days only, one processor, one sponsor bank, two accounts, a weekly sweep rule. The forecast backtest has about 12 months of data, so only {{ treasury_synthetic.backtest.origins }} overlapping origins exist and results are noisy. Training windows are short and the first 26 weeks are never scored.
- The synthetic forecast **loses to a trailing 13-week average on single-week flow**. The gains are on daily flow and on the 13-week cumulative change. Intervals are conservative (80% intervals covered {{ treasury_synthetic.backtest.coverage80_weekly_pct }}%).
- Total cash here includes merchant settlement funds held in the settlement account. A real treasury would treat those as restricted.
- Treasury DTS: a 20-day-ahead gain of {{ treasury_dts.horizons["20"].improvement_vs_naive_pct }}% is within noise; the one- and five-day gains have confidence intervals that exclude zero. The model does not know about debt-limit events or Treasury auction calendars.
- Bank type codes follow the BAI2 layout but use a small subset; book transfers use wire codes. Offsetting ODFI entries are omitted from the NACHA files.

<details>
<summary><b>Method details</b></summary>

1. **Warehouse (DuckDB + dbt-core).** Staging views, a seeded chart of accounts and posting rules, a double-entry journal (`fct_journal_lines`: every event expands into balanced debit and credit lines), reconciliation models and marts. {{ dbt.models_total }} models and seeds, {{ dbt.tests_total }} tests. {{ warehouse.journal_entries | n }} journal entries, {{ warehouse.journal_lines | n }} lines, {{ warehouse.unbalanced_entries }} unbalanced.
2. **Daily three-way reconciliation.** Each item has a stream and a key (processor batch, ACH trace, wire reference, return trace, fee reference). Ledger, network and bank amounts are joined on that key. Each break is written to `recon.rec_exceptions` with a reason code, an amount, a first-seen date, a resolved date if it cleared, an age and an aging bucket. Card batches are decomposed so that a fee difference and an unrecorded chargeback are reported as what they are, not as one lump difference. Items not yet due at the as-of date are in flight, not exceptions.
3. **Scoring.** `ptd.score` compares exceptions to the answer key on (stream, key, reason code). Anything flagged that is not in the key is a false alarm.
4. **Controls.** `CONTROLS.md` lists {{ warehouse.controls | length }} tested controls in the build plus the process controls around them (control ID, risk, type, frequency, owner role, evidence, test). Reconciliation sign-off, segregation of duties and the suspense aging limit are tested in SQL (`mart_control_tests`).
5. **Treasury.** Daily cash position by account compares bank closing balance with ledger cash. The forecast is a regression of daily operating cash flow on weekday, rent day, mid-month and month-end payroll days and the month-end window (a first draft that also had trend and day-after-holiday terms scored worse on this same backtest and was dropped, so the backtest is not entirely free of tuning). Prediction intervals come from simulation: coefficients are drawn from their sampling distribution and residuals are resampled a whole week at a time. Backtest: {{ treasury_synthetic.backtest.origins }} rolling origins, each trained only on earlier weeks and scored on the next 13 weeks ({{ treasury_synthetic.backtest.obs }} week-forecasts). The 95% interval on the mean error difference uses a block bootstrap.
6. **Real data.** `ptd.dts` pulls the Daily Treasury Statement (Table I, operating cash balance) from the free fiscaldata.treasury.gov API and forecasts the TGA closing balance 1, 5 and 20 business days ahead. Regression on the h-day change using target-date calendar effects, gap to the 250-day mean and the last 5-day change, refit every 20 business days, expanding window. Baselines: naive and drift.

</details>

<details>
<summary><b>Tests</b></summary>

- **dbt ({{ dbt.tests_total }} tests):** unique, not-null, accepted-values and relationship tests on every layer, plus singular tests: `assert_journal_balanced` and `assert_trial_balance_zero` (debits equal credits), `assert_transfers_clear_daily`, `assert_processor_trailer_ties`, `assert_bank_roll_forward`, `assert_every_bank_item_reconciled`, `assert_ledger_every_event_journaled`.
- **pytest:** NACHA write/parse and tamper detection, BAI2 round trip through the `bai2` package, OLS and bootstrap checks, and checks on the finished build (debits equal credits, every injected break type found, README numbers match `results/headline.json`).

</details>

<details>
<summary><b>Prior art and credits</b></summary>

Surveyed before building. Reused or referenced:

- [`bai2`](https://github.com/ministryofjustice/bai2) (UK Ministry of Justice, MIT): used to parse every BAI2 statement, with its integrity checks on.
- NACHA file layout, cross-checked against [moov-io/ach](https://github.com/moov-io/ach) (Go) and [carta/python-ach](https://github.com/carta/python-ach). The NACHA writer and parser here are written from the public layout, not copied.
- [dbt-duckdb](https://github.com/duckdb/dbt-duckdb) and dbt-core for the warehouse. The dbt double-entry modelling idea follows the header/line pattern in Fivetran's [dbt_quickbooks](https://github.com/fivetran/dbt_quickbooks) and dbt Labs' [financial modeling and accounting principles](https://docs.getdbt.com/blog/financial-modeling-accounting-principles) post.
- Data: U.S. Department of the Treasury, [Daily Treasury Statement](https://fiscaldata.treasury.gov/datasets/daily-treasury-statement/) via the Fiscal Data API. U.S. government work, public domain. No key needed.

</details>

Seed `20261129`. Everything is regenerated on each run; nothing is hand-edited.
