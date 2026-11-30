"""One command builds everything from scratch:  uv run python -m ptd.build

generate synthetic data -> load into DuckDB -> dbt build (staging, ledger, recon, marts + tests) -> score the
reconciliation against the answer key -> tolerance sensitivity -> treasury forecast -> Treasury DTS module ->
dashboard + Power BI export -> headline numbers + README.
"""
from __future__ import annotations
import argparse
import json
import os
import shutil
import sys
import warnings
from . import generate, load, score, treasury, dts, dashboard
from .common import ROOT, RESULTS, WAREHOUSE

warnings.filterwarnings("ignore")


def dbt_invoke(args: list[str], db: str | None = None) -> bool:
    """Run dbt in its own process (so its DuckDB connection is closed before Python reads the file)."""
    import subprocess
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    if db:
        env["PTD_DB"] = db
    cmd = [sys.executable, "-c",
           "import sys; from dbt.cli.main import dbtRunner; "
           "sys.exit(0 if dbtRunner().invoke(sys.argv[1:] + ['--profiles-dir', '.']).success else 1)"] + args
    return subprocess.run(cmd, cwd=ROOT / "dbt", env=env).returncode == 0


def dbt_counts() -> dict:
    rr = json.loads((ROOT / "dbt" / "target" / "run_results.json").read_text())
    res = rr["results"]
    tests = [r for r in res if r["unique_id"].startswith("test.")]
    models = [r for r in res if r["unique_id"].startswith(("model.", "seed."))]
    return dict(tests_total=len(tests), tests_passed=sum(r["status"] == "pass" for r in tests),
                models_total=len(models), models_ok=sum(r["status"] in ("success", "pass") for r in models))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh-dts", action="store_true", help="re-download the Daily Treasury Statement")
    a = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    print("== 1/8 generate synthetic data")
    info = generate.run(verbose=False)
    print("== 2/8 load raw files (NACHA, BAI2 parsed) into DuckDB")
    loaded = load.run(verbose=False)
    print("== 3/8 dbt build (models + tests)")
    if not dbt_invoke(["build"]):
        print("dbt build FAILED")
        return 1
    counts = dbt_counts()
    print("== 4/8 score reconciliation vs answer key")
    sc = score.run(verbose=False)
    print("== 5/8 tolerance sensitivity (tolerance = half a cent)")
    tmp = str(RESULTS / "_sens.duckdb")
    shutil.copy(WAREHOUSE, tmp)
    ok = dbt_invoke(["run", "--select", "int_recon_items", "rec_exceptions", "rec_items", "rec_daily_summary",
                     "--vars", "{recon_tolerance: 0.005}"], db=tmp)
    sens = score.run(verbose=False, db=tmp) if ok else {}
    os.remove(tmp)
    # rebuild the dbt artifacts for the real run so run_results.json reflects the default build
    print("== 6/8 treasury forecast and backtest")
    tr = treasury.run(verbose=False)
    print("== 7/8 Treasury DTS real-data module")
    dt = dts.run(verbose=False, refresh=a.refresh_dts)
    print("== 8/8 dashboard, Power BI export, headline numbers, README")
    dashboard.build()
    import duckdb
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    q = lambda s: con.execute(s).fetchall()
    extra = dict(
        journal_entries=q("select count(*) from ledger.fct_journal_entries")[0][0],
        journal_lines=q("select count(*) from ledger.fct_journal_lines")[0][0],
        unbalanced_entries=q("select count(*) from ledger.fct_journal_entries where abs(total_debit-total_credit)>0.005")[0][0],
        recon_items=q("select count(*) from recon.rec_items")[0][0],
        recon_items_matched=q("select count(*) from recon.rec_items where is_matched")[0][0],
        bank_lines=q("select count(*) from staging.stg_bank_txns")[0][0],
        bank_lines_missing_key=q("select count(*) from staging.stg_bank_txns where key_missing")[0][0],
        bank_lines_key_inferred=q("select count(*) from staging.stg_bank_txns where key_inferred")[0][0],
        open_exceptions=q("select count(*) from recon.rec_exceptions where status='OPEN'")[0][0],
        max_book_minus_bank=q("select max(abs(book_minus_bank)) from marts.mart_cash_position_daily")[0][0],
        controls=[dict(zip(["control_id", "test", "population", "exceptions"], r))
                  for r in q("select * from marts.mart_control_tests order by 1")],
        aging=dict(q("select aging_bucket, count(*) from recon.rec_exceptions group by 1 order by 1")),
        reasons=dict(q("select reason_code, count(*) from recon.rec_exceptions group by 1 order by 2 desc, 1")),
    )
    con.close()
    headline = dict(data=info, loaded=loaded, dbt=counts, recon=sc, recon_half_cent=sens, warehouse=extra,
                    treasury_synthetic=tr, treasury_dts=dt)
    (RESULTS / "headline.json").write_text(json.dumps(headline, indent=2, default=str))
    from . import charts, report
    charts.build(json.loads(json.dumps(headline, default=str)))
    report.render(json.loads(json.dumps(headline, default=str)))
    print("done. headline numbers: results/headline.json ; README.md rendered ; dashboard/index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
