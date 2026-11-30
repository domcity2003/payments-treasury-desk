# Control matrix: Payments Ledger and Treasury Desk

Fictional company, synthetic data. Each row is a control the pipeline either enforces or tests. The "Test" column names the
dbt test, SQL model or Python test that proves it. Results for the latest run are in `results/headline.json` and on the
dashboard (`dashboard/index.html`, table "Control tests").

| Control ID | Risk it addresses | Type | Frequency | Owner role | Evidence produced | Test |
|---|---|---|---|---|---|---|
| PTD-C01 | An unbalanced or one-sided journal entry misstates the books | Preventive (posting rules always write both sides) and detective (test) | Every posting; tested every build | Accounting Systems Lead | `ledger.fct_journal_entries`; dbt run results | dbt `assert_journal_balanced` (per entry), `assert_trial_balance_zero` (whole ledger); `mart_control_tests` row C01 |
| PTD-C02 | Daily reconciliation is skipped, so breaks go unseen | Detective | Daily | Treasury Operations Manager (reviewer) | `recon_signoffs` log; `recon.rec_daily_summary` | `mart_control_exceptions` type `MISSING_SIGNOFF` (reviewer is null); `mart_control_tests` row C02 |
| PTD-C03 | Reconciliation review is signed too late to act on breaks | Detective | Daily | Controller | `recon_signoffs` log (reviewed date) | `mart_control_exceptions` type `LATE_SIGNOFF` (review more than 5 calendar days after recon date) |
| PTD-C04 | Segregation of duties: the person who prepares the reconciliation also approves it | Preventive in the workflow tool, detective here | Daily | Controller | `recon_signoffs` log (preparer, reviewer) | `mart_control_exceptions` type `SOD_RECON` (preparer = reviewer) |
| PTD-C05 | Segregation of duties: a manual journal (suspense posting or clearing) is created and approved by the same user | Preventive in the workflow tool, detective here | Every manual journal; reviewed monthly | Financial Controller | `ledger_events` (`created_by`, `approved_by`) | `mart_control_exceptions` type `SOD_MANUAL_JE` |
| PTD-C06 | Suspense account (1900) hides unresolved items for too long | Detective | Daily ageing; monthly review | Financial Controller | `marts.mart_suspense_aging` | `mart_control_exceptions` type `SUSPENSE_OVER_LIMIT` (age above 30 days, whether still open or cleared late) |
| PTD-C07 | Internal transfers between bank accounts leave cash "in transit" | Detective | Daily | Treasury Analyst | `ledger.gl_daily` for account 1015 | dbt `assert_transfers_clear_daily`; `mart_control_tests` row C07 |
| PTD-C08 | Duplicate payments (our ledger posts twice, or the bank pays twice) | Detective | Daily | Treasury Operations Manager | `recon.rec_exceptions` reasons `DUPLICATE_LEDGER`, `DUPLICATE_BANK` | `ptd.score`: injected duplicates found vs answer key (`tests/test_pipeline_outputs.py`) |
| PTD-C09 | Cutoff: a settlement received in one month is booked in the next | Detective | Daily detection; month-end review | Controller | `recon.rec_exceptions` reason `CUTOFF` | `ptd.score` (injected cutoff errors found); dbt `assert_every_bank_item_reconciled` |
| PTD-C10 | Processor or bank fees differ from the contract or fee schedule | Detective | Daily | Finance Operations Analyst | `recon.rec_exceptions` reason `FEE_MISMATCH` | `ptd.score` (injected fee mismatches found); dbt `assert_processor_trailer_ties` |
| PTD-C11 | Returns and chargebacks that never reach the ledger | Detective | Daily | Payments Operations Lead | `recon.rec_exceptions` reasons `MISSING_RETURN`, `UNRECORDED_CHARGEBACK`; suspense postings | `ptd.score` (injected missing returns and unrecorded chargebacks found) |
| PTD-C12 | A corrupted or tampered bank or ACH file is loaded | Preventive | Every file, on load | Payments Operations Lead | NACHA control totals and BAI2 trailer totals checked at load | `tests/test_nacha.py` (tamper test), BAI2 integrity check in `ptd.bai2io`; dbt `assert_bank_roll_forward` |
| PTD-C13 | Book cash differs from bank cash without explanation | Detective | Daily | Treasury Analyst | `marts.mart_cash_position_daily` (`book_minus_bank`) | dbt `not_null` on both balances; difference explained by open exceptions in `rec_exceptions` |
| PTD-C14 | Exceptions are left open and age without escalation | Detective | Daily ageing; weekly review | Treasury Operations Manager | `recon.rec_exceptions` (`age_days`, `aging_bucket`) | dbt `accepted_values` on `aging_bucket`; open items 31 days and older are listed on the dashboard |

## How a break moves through the controls

1. A file lands (processor, NACHA, BAI2). **C12** checks its control totals on load.
2. The three-way reconciliation compares ledger, network file and bank statement and writes an exception with a reason code. **C08 to C11** are the reason codes.
3. Open exceptions age into buckets (**C14**). Unidentified bank items are parked in suspense and aged against the limit (**C06**).
4. A preparer and a different reviewer sign off each day (**C02, C03, C04**). Manual journals need a second person (**C05**).
5. Journals balance (**C01**) and transfers clear (**C07**); the cash position ties to the bank (**C13**).
