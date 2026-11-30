"""BAI2 bank statement writer (prior-day reporting) and a thin parser wrapper.

Parsing uses the open-source `bai2` package (UK Ministry of Justice,
github.com/ministryofjustice/bai2, MIT). The writer is ours, built from the
public BAI2 record layout: 01 file header, 02 group header, 03 account
identifier with summary balances, 16 transaction detail, 49 account trailer,
98 group trailer, 99 file trailer. Amounts are in cents.
"""
from __future__ import annotations
import pandas as pd

TYPE_TEXT = {142: "ACH CREDIT RECEIVED", 451: "ACH DEBIT RECEIVED", 195: "INCOMING MONEY TRANSFER",
             495: "OUTGOING MONEY TRANSFER", 698: "MISC FEE"}


def write_bai2(path, day: pd.Timestamp, accounts: list[dict]) -> None:
    """accounts: [{acct, open_c, close_c, items: [{type, amount_c, bankref, custref, text}]}]"""
    d = day.strftime("%y%m%d")
    out = [f"01,SPONSORBK,LARKSPUR,{d},2359,1,80,1,2/"]
    out.append(f"02,LARKSPUR,SPONSORBK,1,{d},2359,USD,2/")
    n_rec = 0
    grp_total = 0
    for a in accounts:
        recs = [f"03,{a['acct']},USD,010,{a['open_c']},,,015,{a['close_c']},,/"]
        total = a["open_c"] + a["close_c"]
        for it in a["items"]:
            recs.append(f"16,{it['type']},{it['amount_c']},0,{it['bankref']},{it['custref']},{it['text']}/")
            total += it["amount_c"]
        recs.append("49,{},{}/".format(total, len(recs) + 1))
        out += recs
        n_rec += len(recs)
        grp_total += total
    out.append(f"98,{grp_total},{len(accounts)},{n_rec + 2}/")
    out.append(f"99,{grp_total},1,{len(out) + 1}/")
    path.write_text("\n".join(out) + "\n")


def parse_bai2(path):
    """Return (balances_rows, txn_rows) using the MoJ bai2 package."""
    from bai2 import bai2
    f = bai2.parse_from_string(path.read_text(), check_integrity=True)
    bal, txn = [], []
    for grp in f.children:
        as_of = pd.to_datetime(str(grp.header.as_of_date), format="%y%m%d") if not hasattr(
            grp.header.as_of_date, "year") else pd.Timestamp(grp.header.as_of_date)
        for acct in grp.children:
            h = acct.header
            summ = {s.type_code.code: s.amount for s in h.summary_items}
            bal.append(dict(file=path.name, statement_date=as_of, account=h.customer_account_number,
                            opening_ledger=(summ.get("010") or 0) / 100.0,
                            closing_ledger=(summ.get("015") or 0) / 100.0))
            for t in acct.children:
                tc = int(t.type_code.code)
                credit = tc < 400
                amt = t.amount / 100.0
                txn.append(dict(file=path.name, statement_date=as_of, account=h.customer_account_number,
                                type_code=tc, amount=amt if credit else -amt, bank_ref=t.bank_reference,
                                customer_ref=t.customer_reference, text=(t.text or "").strip()))
    return bal, txn
