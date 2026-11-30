"""Load the raw files into DuckDB schema `raw` (parsing NACHA and BAI2 with real parsers)."""
from __future__ import annotations
import duckdb
import pandas as pd
from . import nacha, bai2io
from .common import RAW, WAREHOUSE, DATA


def run(verbose: bool = True) -> dict:
    WAREHOUSE.parent.mkdir(exist_ok=True)
    if WAREHOUSE.exists():
        WAREHOUSE.unlink()
    con = duckdb.connect(str(WAREHOUSE))
    con.execute("create schema raw")
    n = {}

    def put(name, df):
        con.register("_t", df)
        con.execute(f"create table raw.{name} as select * from _t")
        con.unregister("_t")
        n[name] = len(df)

    put("ledger_events", pd.read_csv(RAW / "ledger_events.csv", dtype={"key": str, "ref_id": str}))
    proc = pd.concat([pd.read_csv(f, dtype=str, keep_default_na=False) for f in sorted((RAW / "processor").glob("*.csv"))])
    for c in ("gross", "fee", "net"):
        proc[c] = proc[c].astype(float)
    put("processor_rows", proc)
    put("nacha_entries", pd.concat([nacha.parse_file(f) for f in sorted((RAW / "nacha").glob("*.ach"))], ignore_index=True))
    put("ach_returns", pd.read_csv(RAW / "ach_returns.csv", dtype={"trace": str}))
    put("wire_confirmations", pd.read_csv(RAW / "wires" / "wire_confirmations.csv"))
    bal, txn = [], []
    for f in sorted((RAW / "bank").glob("*.bai")):
        b, t = bai2io.parse_bai2(f)
        bal += b
        txn += t
    put("bai2_balances", pd.DataFrame(bal))
    put("bai2_txns", pd.DataFrame(txn))
    put("recon_signoffs", pd.read_csv(RAW / "recon_signoffs.csv", keep_default_na=False))
    put("answer_key", pd.read_csv(DATA / "answer_key.csv", dtype={"key": str}))
    con.close()
    if verbose:
        print("loaded", n)
    return n


if __name__ == "__main__":
    run()
