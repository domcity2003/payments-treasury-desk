"""Score the reconciliation against the answer key of injected breaks (including false alarms)."""
from __future__ import annotations
import duckdb
import pandas as pd
from .common import WAREHOUSE


def run(verbose: bool = True, db=WAREHOUSE) -> dict:
    con = duckdb.connect(str(db), read_only=True)
    ak = con.execute("select * from raw.answer_key").df()
    ex = con.execute("select stream, key, reason_code, amount, status from recon.rec_exceptions").df()
    cx = con.execute("select control_id, exception_type, key from marts.mart_control_exceptions").df()
    con.close()

    brk = ak[ak.category == "break"].copy()
    brk["hit"] = [((ex.stream == r.stream) & (ex.key == r.key) & (ex.reason_code == r.break_type)).any()
                  for r in brk.itertuples()]
    ex["injected"] = [((brk.stream == r.stream) & (brk.key == r.key) & (brk.break_type == r.reason_code)).any()
                      for r in ex.itertuples()]
    found, injected = int(brk.hit.sum()), len(brk)
    false_alarms = ex[~ex.injected]
    by_type = brk.groupby("break_type").agg(injected=("hit", "size"), found=("hit", "sum")).reset_index()
    by_type["found"] = by_type.found.astype(int)

    ctl = ak[ak.category == "control"].copy()
    ctl["hit"] = [((cx.exception_type == r.break_type) & (cx.key == r.key)).any() for r in ctl.itertuples()]
    cx["injected"] = [((ctl.break_type == r.exception_type) & (ctl.key == r.key)).any() for r in cx.itertuples()]
    # suspense over-limit is a derived control finding, not an injected one: report it separately
    cx_scored = cx[cx.exception_type != "SUSPENSE_OVER_LIMIT"]
    ben = ak[ak.category == "benign"]
    benign_flagged = int(sum(((ex.stream == r.stream) & (ex.key == r.key)).any() for r in ben.itertuples()))

    out = dict(
        injected_breaks=injected, found_breaks=found, missed_breaks=injected - found,
        recall_pct=round(100 * found / injected, 1),
        exceptions_total=len(ex), false_alarms=len(false_alarms),
        precision_pct=round(100 * (len(ex) - len(false_alarms)) / max(len(ex), 1), 1),
        benign_injected=len(ben), benign_flagged=benign_flagged,
        control_injected=len(ctl), control_found=int(ctl.hit.sum()),
        control_false_alarms=int((~cx_scored.injected).sum()),
        suspense_over_limit=int((cx.exception_type == "SUSPENSE_OVER_LIMIT").sum()),
        by_type=by_type.to_dict("records"),
        false_alarm_detail=false_alarms.groupby("reason_code").size().to_dict(),
    )
    if verbose:
        print({k: v for k, v in out.items() if k != "by_type"})
        print(by_type.to_string(index=False))
        print(false_alarms.head(20).to_string(index=False))
        print("missed:\n", brk[~brk.hit][["break_type", "stream", "key"]].to_string(index=False))
    return out


if __name__ == "__main__":
    run()
