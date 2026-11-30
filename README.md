# Payments Ledger and Treasury Desk

A small fintech back office, built end to end: payments flow into a double-entry ledger, the ledger is reconciled every day against processor and bank files, every break gets a reason code and an age, and treasury gets a daily cash position and a 13-week forecast with confidence ranges. Company data is **synthetic** (a fictional card and payments company, "Larkspur Pay"). One module uses **real public data** (the U.S. Treasury's daily cash balance).

## Headline results (every number below is produced by `run_all.py`)

- **Reconciliation:** the daily three-way match (ledger vs processor/network file vs bank) found **73 of 73 injected breaks** with **0 false alarms**. 12 cent-level rounding differences were planted as decoys and 0 were flagged. At a tolerance of half a cent the same decoys become 12 false alarms, so the tolerance setting matters.
- **Controls:** 17 of 17 injected control failures (same person preparing and approving, missing or late sign-offs, manual journals without a second approver) were found by SQL tests. 3 suspense items breached the 30-day limit.
- **Synthetic cash forecast (13 weeks, 14 held-out origins):** the calendar regression beat the naive baseline on daily flow by **8.8%** (mean absolute error $55,021 vs $60,319) and on the 13-week cumulative balance change by **7.0%** ($91,055 vs $97,952). It did **not** beat naive on single-week flow ($32,635 vs $26,190, a trailing 13-week average). The 80% intervals covered 94.5% of held-out weeks, so they are too wide.
- **Cash ranges (forward 13 weeks, 2026-11-02 to 2027-01-29):** starting bank cash $4,092,533; end balance $2,854,390 (5th percentile) to $4,352,624 (95th), median $3,598,743. There is a 5% chance that cash dips below $2,705,045 at some point in the quarter. One-day 95% value at risk on operating cash flow: $114,393.
- **Real data, U.S. Treasury General Account (TGA), out of sample from 2024-10-01:** model vs naive mean absolute error is $24.1B vs $27.4B one business day ahead (**12.0% better**), $52.9B vs $57.5B five days ahead (**7.9%**) and $112.4B vs $115.2B twenty days ahead (**2.5%**, and that last gap is not statistically distinguishable from zero).
- **Warehouse:** 372,162 journal entries, 1,105,072 lines, 0 unbalanced. 48 of 48 dbt tests pass, including the debits-equal-credits tests.

![dashboard preview](docs/dashboard-preview.png)

## How to run it

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 (uv fetches it). One command builds everything from scratch (about a minute):

```
uv sync
uv run python run_all.py
```

It generates the data, loads it into DuckDB, runs dbt (models and tests), scores the reconciliation, runs the forecasts, writes the dashboard and rewrites this README's numbers from `results/headline.json`. Use `--refresh-dts` to re-download the Treasury data instead of using the cached copy in `data/dts/`. Tests: `uv run pytest`.

Outputs: `dashboard/index.html` (open in a browser), `powerbi/*.csv` (load into Power BI Desktop), `results/headline.json`, `warehouse/ptd.duckdb`.

## What is in the data (synthetic)

Twelve months of business days (181,163 card sales, 9,950 merchant payouts, 634 chargebacks, 11,030 bank lines), in the formats a real back office receives:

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
|---|---|---|
| CUTOFF | 2 | 2 |
| DUPLICATE_BANK | 4 | 4 |
| DUPLICATE_LEDGER | 4 | 4 |
| FEE_MISMATCH | 19 | 19 |
| MISSING_RETURN | 8 | 8 |
| TIMING | 28 | 28 |
| UNRECORDED_CHARGEBACK | 8 | 8 |

Also planted: 12 benign cent-level rounding decoys, and 4% of bank ACH lines arrive **without a trace number** (422 lines). A second-pass match (same merchant, same amount, bank date 0 to 4 days after the NACHA effective date, exactly one candidate) recovered 422 of them.

## Method

1. **Warehouse (DuckDB + dbt-core).** Staging views, a seeded chart of accounts and posting rules, a double-entry journal (`fct_journal_lines`: every event expands into balanced debit and credit lines), reconciliation models and marts. 23 models and seeds, 48 tests.
2. **Daily three-way reconciliation.** Each item has a stream and a key (processor batch, ACH trace, wire reference, return trace, fee reference). Ledger, network and bank amounts are joined on that key. Each break is written to `recon.rec_exceptions` with a reason code, an amount, a first-seen date, a resolved date if it cleared, an age and an aging bucket. Card batches are decomposed so that a fee difference and an unrecorded chargeback are reported as what they are, not as one lump difference. Items not yet due at the as-of date are in flight, not exceptions.
3. **Scoring.** `ptd.score` compares exceptions to the answer key on (stream, key, reason code). Anything flagged that is not in the key is a false alarm.
4. **Controls.** `CONTROLS.md` lists 7 tested controls in the build plus the process controls around them (control ID, risk, type, frequency, owner role, evidence, test). Reconciliation sign-off, segregation of duties and the suspense aging limit are tested in SQL (`mart_control_tests`).
5. **Treasury.** Daily cash position by account compares bank closing balance with ledger cash. The forecast is a regression of daily operating cash flow on weekday, rent day, mid-month and month-end payroll days and the month-end window (a first draft that also had trend and day-after-holiday terms scored worse on this same backtest and was dropped, so the backtest is not entirely free of tuning). Prediction intervals come from simulation: coefficients are drawn from their sampling distribution and residuals are resampled a whole week at a time. Backtest: 14 rolling origins, each trained only on earlier weeks and scored on the next 13 weeks (182 week-forecasts). The 95% interval on the mean error difference uses a block bootstrap.
6. **Real data.** `ptd.dts` pulls the Daily Treasury Statement (Table I, operating cash balance) from the free fiscaldata.treasury.gov API and forecasts the TGA closing balance 1, 5 and 20 business days ahead. Regression on the h-day change using target-date calendar effects, gap to the 250-day mean and the last 5-day change, refit every 20 business days, expanding window. Baselines: naive and drift.

### Treasury DTS result (real data, $ millions unless shown, test period 2024-10-01 to 2026-11-24)

| Horizon (business days) | Test origins | MAE model | MAE naive | MAE drift | Improvement vs naive | 95% CI of (naive MAE minus model MAE) | 80% interval coverage |
|---|---|---|---|---|---|---|---|
| 1 | 537 | 24,133 | 27,425 | 27,434 | 12.0% | 2,153 to 4,515 | 74.9% |
| 5 | 533 | 52,936 | 57,462 | 57,696 | 7.9% | 1,304 to 8,490 | 74.5% |
| 20 | 518 | 112,392 | 115,238 | 116,175 | 2.5% | -3,820 to 9,339 | 79.9% |

Series: 1,290 business days from 2021-10-01 to 2026-11-25 (latest balance $923.6B). The test window includes the 2025 debt-limit episode, when the balance was drawn down and then rebuilt, which is hard for any calendar model.

### Reconciliation exceptions by reason and age (as of the last bank date)

| Reason code | Count |
|---|---|
| TIMING | 28 |
| FEE_MISMATCH | 19 |
| MISSING_RETURN | 8 |
| UNRECORDED_CHARGEBACK | 8 |
| DUPLICATE_BANK | 4 |
| DUPLICATE_LEDGER | 4 |
| CUTOFF | 2 |

11,660 items were reconciled; 11,587 matched cleanly. 45 exceptions are still open (nothing in this synthetic company resolves duplicates or fee disputes, so those stay open and age). Largest daily gap between book cash and bank cash: $372,189.

## Tests

- **dbt (48 tests):** unique, not-null, accepted-values and relationship tests on every layer, plus singular tests: `assert_journal_balanced` and `assert_trial_balance_zero` (debits equal credits), `assert_transfers_clear_daily`, `assert_processor_trailer_ties`, `assert_bank_roll_forward`, `assert_every_bank_item_reconciled`, `assert_ledger_every_event_journaled`.
- **pytest:** NACHA write/parse and tamper detection, BAI2 round trip through the `bai2` package, OLS and bootstrap checks, and checks on the finished build (debits equal credits, every injected break type found, README numbers match `results/headline.json`).

## Limits (read these)

- **The company data is synthetic and the breaks are clean by design.** Finding 73 of 73 here shows the logic works on well-formed files, not that it would score the same on a real bank's messy data. Real statements have partial references, merged items and unexplained lines.
- The generator and the detector were written by the same person, so the detector knows the shape of the breaks. The decoys and missing trace numbers were added to make that less of a free pass, but it is still a self-test.
- Synthetic cash flows are simple: business days only, one processor, one sponsor bank, two accounts, a weekly sweep rule. The forecast backtest has about 12 months of data, so only 14 overlapping origins exist and results are noisy. Training windows are short and the first 26 weeks are never scored.
- The synthetic forecast **loses to a trailing 13-week average on single-week flow**. The gains are on daily flow and on the 13-week cumulative change. Intervals are conservative (80% intervals covered 94.5%).
- Total cash here includes merchant settlement funds held in the settlement account. A real treasury would treat those as restricted.
- Treasury DTS: a 20-day-ahead gain of 2.5% is within noise; the one- and five-day gains have confidence intervals that exclude zero. The model does not know about debt-limit events or Treasury auction calendars.
- Bank type codes follow the BAI2 layout but use a small subset; book transfers use wire codes. Offsetting ODFI entries are omitted from the NACHA files.

## Prior art and credits

Surveyed before building. Reused or referenced:

- [`bai2`](https://github.com/ministryofjustice/bai2) (UK Ministry of Justice, MIT): used to parse every BAI2 statement, with its integrity checks on.
- NACHA file layout, cross-checked against [moov-io/ach](https://github.com/moov-io/ach) (Go) and [carta/python-ach](https://github.com/carta/python-ach). The NACHA writer and parser here are written from the public layout, not copied.
- [dbt-duckdb](https://github.com/duckdb/dbt-duckdb) and dbt-core for the warehouse. The dbt double-entry modelling idea follows the header/line pattern in Fivetran's [dbt_quickbooks](https://github.com/fivetran/dbt_quickbooks) and dbt Labs' [financial modeling and accounting principles](https://docs.getdbt.com/blog/financial-modeling-accounting-principles) post.
- Data: U.S. Department of the Treasury, [Daily Treasury Statement](https://fiscaldata.treasury.gov/datasets/daily-treasury-statement/) via the Fiscal Data API. U.S. government work, public domain. No key needed.

Also in the repo: [`CONTROLS.md`](CONTROLS.md) (control matrix) and [`docs/cftc-dco-core-principles-note.md`](docs/cftc-dco-core-principles-note.md) (one-page mapping of the controls to CFTC clearing-organization Core Principles).

Seed `20261129`. Everything is regenerated on each run; nothing is hand-edited.