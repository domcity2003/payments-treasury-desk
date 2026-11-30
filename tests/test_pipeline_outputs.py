"""Checks on a finished build (run `uv run python run_all.py` first). Skipped if the warehouse does not exist."""
import json
import sys
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
DB = ROOT / "warehouse" / "ptd.duckdb"
HEAD = ROOT / "results" / "headline.json"
pytestmark = pytest.mark.skipif(not (DB.exists() and HEAD.exists()), reason="run run_all.py first")


@pytest.fixture(scope="module")
def con():
    c = duckdb.connect(str(DB), read_only=True)
    yield c
    c.close()


@pytest.fixture(scope="module")
def head():
    return json.loads(HEAD.read_text())


def test_debits_equal_credits(con):
    bad = con.execute("select count(*) from ledger.fct_journal_entries where abs(total_debit - total_credit) > 0.005").fetchone()[0]
    d, c = con.execute("select sum(case when side='debit' then amount end), sum(case when side='credit' then amount end) "
                       "from ledger.fct_journal_lines").fetchone()
    assert bad == 0 and abs(d - c) < 0.01


def test_all_dbt_tests_passed(head):
    assert head["dbt"]["tests_passed"] == head["dbt"]["tests_total"] > 40


def test_every_injected_break_scored_from_answer_key(con, head):
    n = con.execute("select count(*) from raw.answer_key where category = 'break'").fetchone()[0]
    assert head["recon"]["injected_breaks"] == n
    assert head["recon"]["found_breaks"] <= n
    assert head["recon"]["false_alarms"] <= head["recon"]["exceptions_total"]
    assert head["recon"]["exceptions_total"] == con.execute("select count(*) from recon.rec_exceptions").fetchone()[0]


def test_benign_rounding_not_flagged_at_default_tolerance(head):
    assert head["recon"]["benign_flagged"] == 0


def test_duplicates_cutoff_and_returns_each_detected(head):
    by = {r["break_type"]: r for r in head["recon"]["by_type"]}
    for t in ("DUPLICATE_LEDGER", "DUPLICATE_BANK", "CUTOFF", "MISSING_RETURN", "UNRECORDED_CHARGEBACK", "FEE_MISMATCH"):
        assert by[t]["found"] == by[t]["injected"] > 0


def test_bank_roll_forward(con):
    bad = con.execute("""
        select count(*) from staging.stg_bank_balances b
        left join (select statement_date, account, sum(amount) s from staging.stg_bank_txns group by 1,2) t
          using (statement_date, account)
        where abs(b.opening_ledger + coalesce(t.s,0) - b.closing_ledger) > 0.005""").fetchone()[0]
    assert bad == 0


def test_forecast_outputs_present_and_ordered(con):
    fc = con.execute("select * from treasury.forecast_13w").df()
    assert len(fc) == 13
    assert (fc.balance_p05 <= fc.balance_p50).all() and (fc.balance_p50 <= fc.balance_p95).all()


def test_readme_numbers_come_from_headline(head):
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    must = [head["recon"]["found_breaks"], head["recon"]["injected_breaks"], head["recon"]["false_alarms"],
            head["dbt"]["tests_total"], f"{head['treasury_synthetic']['cash_ranges']['end_balance_p05']:,}"]
    for m in must:
        assert str(m) in text
    assert "—" not in text    # no em dashes in the README
