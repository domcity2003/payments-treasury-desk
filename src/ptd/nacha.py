"""NACHA (ACH) fixed-width file writer and parser.

Written from the public NACHA file layout (94-character records: file header 1,
batch header 5, entry detail 6, batch control 8, file control 9, padded with 9s
to a multiple of 10 lines). Layout cross-checked against the open-source
moov-io/ach (Go) and carta/python-ach field tables. No code copied.
"""
from __future__ import annotations
from dataclasses import dataclass
import pandas as pd

CREDIT_CODES = {"22", "32"}   # checking / savings credit
DEBIT_CODES = {"27", "37"}    # checking / savings debit


def aba_check_digit(first8: str) -> str:
    w = [3, 7, 1, 3, 7, 1, 3, 7]
    s = sum(int(c) * k for c, k in zip(first8, w))
    return str((10 - s % 10) % 10)


def make_routing(first8: str) -> str:
    return first8 + aba_check_digit(first8)


def _a(s: str, n: int) -> str:
    return str(s)[:n].ljust(n)


def _n(v: int, n: int) -> str:
    s = str(int(v))
    if len(s) > n:
        raise ValueError(f"numeric overflow {v} in {n}")
    return s.rjust(n, "0")


@dataclass
class Entry:
    txn_code: str      # 22 credit, 27 debit
    rdfi8: str         # first 8 digits of receiving routing
    account: str
    amount_cents: int
    indiv_id: str
    name: str
    trace: str         # 15 digits


@dataclass
class Batch:
    company_name: str
    company_id: str    # 10 chars
    sec: str           # CCD
    description: str
    effective: pd.Timestamp
    entries: list


def write_file(path, batches: list[Batch], created: pd.Timestamp, odfi8: str,
               dest_routing: str, origin_id: str, file_mod: str = "A") -> dict:
    lines = []
    lines.append("1" + "01" + " " + dest_routing + _a(origin_id, 10) + created.strftime("%y%m%d")
                 + "0900" + file_mod + "094" + "10" + "1" + _a("SPONSOR BANK (SYNTH)", 23)
                 + _a("LARKSPUR PAY (SYNTH)", 23) + _a("", 8))
    tot_entries = tot_hash = tot_debit = tot_credit = 0
    for bn, b in enumerate(batches, 1):
        has_c = any(e.txn_code in CREDIT_CODES for e in b.entries)
        has_d = any(e.txn_code in DEBIT_CODES for e in b.entries)
        svc = "200" if (has_c and has_d) else ("220" if has_c else "225")
        lines.append("5" + svc + _a(b.company_name, 16) + _a("", 20) + _a(b.company_id, 10)
                     + _a(b.sec, 3) + _a(b.description, 10) + created.strftime("%y%m%d")
                     + b.effective.strftime("%y%m%d") + "   " + "1" + odfi8 + _n(bn, 7))
        bh = bd_ = bc = 0
        for e in b.entries:
            chk = aba_check_digit(e.rdfi8)
            lines.append("6" + e.txn_code + e.rdfi8 + chk + _a(e.account, 17) + _n(e.amount_cents, 10)
                         + _a(e.indiv_id, 15) + _a(e.name, 22) + "  " + "0" + e.trace)
            bh += int(e.rdfi8)
            if e.txn_code in CREDIT_CODES:
                bc += e.amount_cents
            else:
                bd_ += e.amount_cents
        lines.append("8" + svc + _n(len(b.entries), 6) + _n(bh % 10**10, 10) + _n(bd_, 12) + _n(bc, 12)
                     + _a(b.company_id, 10) + _a("", 19) + _a("", 6) + odfi8 + _n(bn, 7))
        tot_entries += len(b.entries)
        tot_hash += bh
        tot_debit += bd_
        tot_credit += bc
    nlines = len(lines) + 1
    blocks = -(-nlines // 10)
    lines.append("9" + _n(len(batches), 6) + _n(blocks, 6) + _n(tot_entries, 8) + _n(tot_hash % 10**10, 10)
                 + _n(tot_debit, 12) + _n(tot_credit, 12) + _a("", 39))
    while len(lines) % 10:
        lines.append("9" * 94)
    for ln in lines:
        assert len(ln) == 94, (len(ln), ln)
    path.write_text("\r\n".join(lines) + "\r\n", newline="")
    return {"entries": tot_entries, "debit": tot_debit, "credit": tot_credit}


def parse_file(path) -> pd.DataFrame:
    """Parse one NACHA file. Validates record length, batch and file control totals."""
    lines = [l for l in path.read_text().splitlines() if l.strip()]
    rows, batch = [], None
    seen = dict(entries=0, hash=0, debit=0, credit=0, batches=0)
    for ln in lines:
        if len(ln) != 94:
            raise ValueError(f"{path.name}: record length {len(ln)} != 94")
        t = ln[0]
        if t == "5":
            batch = dict(batch_no=int(ln[87:94]), sec=ln[50:53].strip(), desc=ln[53:63].strip(),
                         effective=pd.to_datetime(ln[69:75], format="%y%m%d"), company=ln[4:20].strip(),
                         n=0, hash=0, debit=0, credit=0)
        elif t == "6":
            amt = int(ln[29:39])
            code = ln[1:3]
            rows.append(dict(file=path.name, batch_no=batch["batch_no"], sec=batch["sec"],
                             effective_date=batch["effective"], txn_code=code, rdfi=ln[3:11] + ln[11],
                             account=ln[12:29].strip(), amount=amt / 100.0, indiv_id=ln[39:54].strip(),
                             name=ln[54:76].strip(), trace=ln[79:94],
                             direction="credit" if code in CREDIT_CODES else "debit"))
            batch["n"] += 1
            batch["hash"] += int(ln[3:11])
            batch["debit" if code in DEBIT_CODES else "credit"] += amt
        elif t == "8":
            ok = (int(ln[4:10]) == batch["n"] and int(ln[10:20]) == batch["hash"] % 10**10
                  and int(ln[20:32]) == batch["debit"] and int(ln[32:44]) == batch["credit"])
            if not ok:
                raise ValueError(f"{path.name}: batch control mismatch in batch {batch['batch_no']}")
            seen["batches"] += 1
            seen["entries"] += batch["n"]
            seen["hash"] += batch["hash"]
            seen["debit"] += batch["debit"]
            seen["credit"] += batch["credit"]
        elif t == "9" and ln != "9" * 94:
            ok = (int(ln[1:7]) == seen["batches"] and int(ln[13:21]) == seen["entries"]
                  and int(ln[21:31]) == seen["hash"] % 10**10 and int(ln[31:43]) == seen["debit"]
                  and int(ln[43:55]) == seen["credit"])
            if not ok:
                raise ValueError(f"{path.name}: file control mismatch")
    return pd.DataFrame(rows)
