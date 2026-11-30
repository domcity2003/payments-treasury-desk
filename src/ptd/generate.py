"""Seeded SYNTHETIC data generator for a fictional card + payments company ("Larkspur Pay").

Everything here is simulated. It writes the files a real back office would receive:
  - ledger_events.csv         the company's own payments-system postings (the books)
  - processor/settlement_*.csv   daily card processor settlement files (with batch trailer)
  - nacha/ach_*.ach           ACH origination files in real NACHA format
  - ach_returns.csv           ACH return notices
  - wires/wire_confirmations.csv
  - bank/bai2_*.bai           sponsor-bank prior-day statements in BAI2 format
  - recon_signoffs.csv        daily reconciliation sign-off log
and an ANSWER KEY (data/answer_key.csv) listing every injected break so the
reconciliation can be scored, including false alarms.
"""
from __future__ import annotations
import shutil
import numpy as np
import pandas as pd
from . import nacha, bai2io
from .common import RAW, DATA, SEED, START, END, add_bd, bdays, BDAY

OPS, SET = "000100001", "000100002"
ODFI8 = "12345678"
DEST_ROUTING = nacha.make_routing(ODFI8)
N_MERCH = 40
FEE_RATE, FEE_FIXED_C = 0.0065, 10        # contract processor fee: 0.65% + $0.10
FEE_RATE_BAD = 0.0079                       # what the processor wrongly charges on mismatch batches
WIRE_FEE_C, WIRE_FEE_BAD_C = 2500, 4000
ACCT_FEE_C, ACCT_FEE_BAD_C = 35000, 42500
OPEN_OPS_C, OPEN_SET_C = 120_000_000, 50_000_000
SET_BUFFER_C = 60_000_000
BLANK_REF_RATE = 0.04                       # share of bank ACH lines that arrive without a trace number

INJECT = dict(card_timing=10, card_fee=10, card_cutoff=2, card_benign=12, unrec_cb=8,
              ach_timing=12, ach_dup_ledger=4, ach_dup_bank=3, missing_return=8,
              wire_timing=3, wire_dup_bank=1, wire_fee=8, acct_fee=1,
              sod_recon=6, missing_signoff=5, late_signoff=4, sod_manual=2)


def d2s(d) -> str:
    return pd.Timestamp(d).strftime("%Y-%m-%d")


def run(seed: int = SEED, verbose: bool = True) -> dict:
    rng = np.random.default_rng(seed)
    if RAW.exists():
        shutil.rmtree(RAW)
    for sub in ("processor", "nacha", "wires", "bank"):
        (RAW / sub).mkdir(parents=True)
    DATA.mkdir(exist_ok=True)

    first = add_bd(START, -2)
    cal = bdays(first, add_bd(END, 40))       # extended so look-ahead dates resolve
    win = [d for d in cal if START <= d <= END]
    sale_days = [d for d in cal if first <= d <= END]
    m_end_days = {d for d in win if add_bd(d, 1).month != d.month}   # last bday of month
    m_first_days = {d for d in win if add_bd(d, -1).month != d.month}

    ledger: list[dict] = []
    answer: list[dict] = []
    bank: list[dict] = []        # {date, account, type, amount_c (signed), custref, text}
    seq = dict(ev=0, bank=0, ak=0, trace=0, cb=0, wire=0, bt=0)

    def nxt(k):
        seq[k] += 1
        return seq[k]

    def ev(post, etype, stream, key, ref_id="", merchant="", gross=0, fee=0, net=0, markup=0, merch=0,
           created="system", approved="system"):
        ledger.append(dict(event_id=f"E{nxt('ev'):07d}", post_date=d2s(post), event_type=etype, stream=stream,
                           key=key, ref_id=ref_id, merchant_id=merchant, amt_gross=gross / 100, amt_fee=fee / 100,
                           amt_net=net / 100, amt_markup=markup / 100, amt_merch=merch / 100,
                           created_by=created, approved_by=approved))

    def bk(date, account, btype, amount_c, custref, text):
        bank.append(dict(date=pd.Timestamp(date), account=account, type=btype, amount_c=int(amount_c),
                         custref=custref, text=text))

    def ak(btype, stream, key, date, amount_c, category="break", note=""):
        answer.append(dict(break_id=f"AK{nxt('ak'):04d}", category=category, break_type=btype, stream=stream,
                           key=key, expected_date=d2s(date), amount=amount_c / 100, note=note))

    # ---- merchants -------------------------------------------------------
    m_ids = [f"M{i:03d}" for i in range(1, N_MERCH + 1)]
    w = 1 / np.arange(1, N_MERCH + 1) ** 0.8
    w = w / w.sum()
    mk_rate = rng.uniform(0.010, 0.016, N_MERCH)
    m_acct = {m: str(rng.integers(10**9, 10**10 - 1)) for m in m_ids}
    m_rdfi = {m: f"{rng.integers(1_0000000, 9_9999999):08d}"[:8] for m in m_ids}
    m_sub_fee_c = {m: int(rng.integers(99, 500)) * 100 for m in m_ids}

    # ---- card sales --------------------------------------------------------
    parts = []
    for i, d in enumerate(sale_days):
        dow = [1.15, 1.05, 1.0, 1.0, 0.95][d.weekday()]
        monthly = 1.10 if (add_bd(d, 3).month != d.month) else 1.0
        season = 1.2 if d.month in (11, 12) else 1.0
        lam = 600 * (1 + 0.25 * i / len(sale_days)) * dow * monthly * season
        n = rng.poisson(lam)
        mi = rng.choice(N_MERCH, n, p=w)
        gross_c = np.round(rng.lognormal(np.log(300), 0.9, n) * 100).astype(np.int64).clip(500, 5_000_000)
        parts.append(pd.DataFrame(dict(capture=d, settle=add_bd(d, 2), mi=mi, gross_c=gross_c)))
    sales = pd.concat(parts, ignore_index=True)
    sales["txn_id"] = [f"T{i:09d}" for i in range(1, len(sales) + 1)]
    sales["merchant"] = [m_ids[i] for i in sales.mi]
    sales["fee_c"] = np.round(sales.gross_c * FEE_RATE + FEE_FIXED_C).astype(np.int64)
    sales["markup_c"] = np.round(sales.gross_c * mk_rate[sales.mi]).astype(np.int64)
    sales["merch_c"] = sales.gross_c - sales.markup_c
    sales = sales[sales.capture <= END].copy()

    # ---- chargebacks (record at settle + 10..40 bdays, full amount) --------
    cbs = sales[(sales.settle <= END)].sample(frac=0.004, random_state=seed).copy()
    cbs["net_date"] = [add_bd(s, int(k)) for s, k in zip(cbs.settle, rng.integers(10, 41, len(cbs)))]
    cbs = cbs[cbs.net_date <= END].sort_values("net_date").copy()
    cbs["cb_id"] = [f"CB{i:06d}" for i in range(1, len(cbs) + 1)]

    # ---- choose injected card batches (disjoint sets) ----------------------
    elig = [d for d in win if add_bd(START, 5) <= d <= add_bd(END, -8)]
    elig_nm = [d for d in elig if d not in m_end_days]
    pool = list(rng.permutation(len(elig_nm)))

    def take(n):
        out = [elig_nm[pool.pop()] for _ in range(n)]
        return set(out)
    card_timing, card_fee, card_benign = take(INJECT["card_timing"]), take(INJECT["card_fee"]), take(INJECT["card_benign"])
    me_elig = [d for d in sorted(m_end_days) if add_bd(START, 20) <= d <= add_bd(END, -8)]
    card_cutoff = {me_elig[1], me_elig[len(me_elig) // 2 + 2]} if len(me_elig) > 4 else set(me_elig[:2])
    unrec_cb = set(rng.choice(cbs.cb_id.values[: len(cbs) - 5], INJECT["unrec_cb"], replace=False))

    # ---- card: processor files, bank deposits, ledger ----------------------
    proc_batches = []
    for s in win:
        batch_id = f"PB{s.strftime('%Y%m%d')}"
        rows = sales[sales.settle == s].copy()
        if rows.empty:
            continue
        # expected (contract) fee is in rows.fee_c; processor may charge more
        proc_fee = rows.fee_c.values.copy()
        if s in card_fee:
            proc_fee = np.round(rows.gross_c * FEE_RATE_BAD + FEE_FIXED_C).astype(np.int64).values
        pr = pd.DataFrame(dict(batch_id=batch_id, record_type="SALE", txn_id=rows.txn_id.values, cb_id="",
                               merchant_id=rows.merchant.values, capture_date=rows.capture.map(d2s).values,
                               gross=rows.gross_c.values / 100, fee=proc_fee / 100,
                               net=(rows.gross_c.values - proc_fee) / 100))
        cb_today = cbs[cbs.net_date == s]
        if len(cb_today):
            cr = pd.DataFrame(dict(batch_id=batch_id, record_type="CHARGEBACK", txn_id=cb_today.txn_id.values,
                                   cb_id=cb_today.cb_id.values, merchant_id=cb_today.merchant.values,
                                   capture_date=cb_today.capture.map(d2s).values, gross=-cb_today.gross_c.values / 100,
                                   fee=0.0, net=-cb_today.gross_c.values / 100))
            pr = pd.concat([pr, cr], ignore_index=True)
        pr.insert(0, "settle_date", d2s(s))
        net_c = int(round(pr.net.sum() * 100))
        noise = 0
        if s in card_benign:
            noise = int(rng.choice([-3, -2, -1, 1, 2, 3]))
        trailer = dict(settle_date=d2s(s), batch_id=batch_id, record_type="TRAILER", txn_id="", cb_id="",
                       merchant_id="", capture_date="", gross=round(pr.gross.sum(), 2), fee=round(pr.fee.sum(), 2),
                       net=(net_c + noise) / 100)
        pd.concat([pr, pd.DataFrame([trailer])], ignore_index=True).to_csv(
            RAW / "processor" / f"settlement_{s.strftime('%Y%m%d')}.csv", index=False)
        proc_batches.append((s, batch_id, net_c + noise))
        # bank deposit
        bdate = add_bd(s, 1) if s in card_timing else s
        bk(bdate, SET, 142, net_c + noise, batch_id, f"PROCESSOR SETTLEMENT {batch_id}")
        if s in card_timing:
            ak("TIMING", "CARD", batch_id, s, net_c + noise, note="bank credit one business day late")
        if s in card_fee:
            diff = int((proc_fee - rows.fee_c.values).sum())
            ak("FEE_MISMATCH", "CARD", batch_id, s, diff, note="processor fee above contract rate")
        if s in card_benign:
            ak("BENIGN_ROUNDING", "CARD", batch_id, s, noise, category="benign",
               note="cent-level trailer rounding; should NOT be flagged")
        # ledger: settle events per txn (+ cutoff shift)
        post = add_bd(s, 1) if s in card_cutoff else s
        if s in card_cutoff:
            ak("CUTOFF", "CARD", batch_id, s, net_c, note="settlement booked in next month")
        for r in rows.itertuples():
            ev(post, "CARD_SETTLE", "CARD", batch_id, r.txn_id, r.merchant, r.gross_c, r.fee_c, r.gross_c - r.fee_c)
    # ledger sales
    for r in sales.itertuples():
        ev(r.capture, "CARD_SALE", "CARD_SALE", r.txn_id, r.txn_id, r.merchant, r.gross_c, 0, 0, r.markup_c, r.merch_c)
    # chargebacks in ledger
    for r in cbs.itertuples():
        if r.cb_id in unrec_cb:
            ak("UNRECORDED_CHARGEBACK", "CHARGEBACK", r.cb_id, r.net_date, r.gross_c,
               note="processor netted a chargeback the ledger never recorded")
            continue
        ev(r.net_date, "CHARGEBACK", "CHARGEBACK", r.cb_id, r.txn_id, r.merchant, r.gross_c)

    # ---- ACH payouts and collections (NACHA) --------------------------------
    payouts = []
    cb_by = cbs.groupby(["net_date", "merchant"]).gross_c.sum()
    for s in win:
        rows = sales[sales.settle == s]
        if rows.empty:
            continue
        pay = rows.groupby("merchant").merch_c.sum()
        for m, amt in pay.items():
            amt = int(amt - cb_by.get((s, m), 0))
            if amt <= 0:
                continue
            payouts.append(dict(orig=s, eff=add_bd(s, 1), merchant=m, amt=amt, trace=ODFI8 + f"{nxt('trace'):07d}"))
    pay_df = pd.DataFrame(payouts)
    colls = []
    for d in sorted(m_first_days):
        for m in m_ids:
            colls.append(dict(orig=d, eff=add_bd(d, 1), merchant=m, amt=m_sub_fee_c[m], trace=ODFI8 + f"{nxt('trace'):07d}"))
    col_df = pd.DataFrame(colls)

    pelig = pay_df[(pay_df.eff >= add_bd(START, 5)) & (pay_df.eff <= add_bd(END, -8))].index.values
    pperm = list(rng.permutation(pelig))
    ach_timing = {pperm.pop() for _ in range(INJECT["ach_timing"])}
    ach_dup_l = {pperm.pop() for _ in range(INJECT["ach_dup_ledger"])}
    ach_dup_b = {pperm.pop() for _ in range(INJECT["ach_dup_bank"])}

    all_files = sorted(set(pay_df.orig) | set(col_df.orig))
    for fd in all_files:
        batches = []
        pp = pay_df[pay_df.orig == fd]
        if len(pp):
            batches.append(nacha.Batch("LARKSPUR PAY", "1234567890", "CCD", "PAYOUT", add_bd(fd, 1), [
                nacha.Entry("22", m_rdfi[r.merchant], m_acct[r.merchant], r.amt, r.merchant, f"MERCHANT {r.merchant}", r.trace)
                for r in pp.itertuples()]))
        cc = col_df[col_df.orig == fd]
        if len(cc):
            batches.append(nacha.Batch("LARKSPUR PAY", "1234567890", "CCD", "SUBSCRIPT", add_bd(fd, 1), [
                nacha.Entry("27", m_rdfi[r.merchant], m_acct[r.merchant], r.amt, r.merchant, f"MERCHANT {r.merchant}", r.trace)
                for r in cc.itertuples()]))
        nacha.write_file(RAW / "nacha" / f"ach_{fd.strftime('%Y%m%d')}.ach", batches, fd, ODFI8, DEST_ROUTING, "1234567890")

    for i, r in pay_df.iterrows():
        if r.eff > END:
            continue
        bdate = add_bd(r.eff, 1) if i in ach_timing else r.eff
        bk(bdate, SET, 451, -r.amt, r.trace, f"ACH PAYOUT {r.merchant}")
        ev(r.eff, "ACH_PAYOUT", "ACH", r.trace, r.trace, r.merchant, r.amt)
        if i in ach_timing:
            ak("TIMING", "ACH", r.trace, r.eff, r.amt, note="bank debit posted one business day late")
        if i in ach_dup_l:
            ev(r.eff, "ACH_PAYOUT", "ACH", r.trace, r.trace, r.merchant, r.amt)
            ak("DUPLICATE_LEDGER", "ACH", r.trace, r.eff, r.amt, note="payout posted twice in the ledger")
        if i in ach_dup_b:
            bk(bdate, SET, 451, -r.amt, r.trace, f"ACH PAYOUT {r.merchant}")
            ak("DUPLICATE_BANK", "ACH", r.trace, r.eff, r.amt, note="bank debited the payout twice")
    for r in col_df.itertuples():
        if r.eff > END:
            continue
        bk(r.eff, SET, 142, r.amt, r.trace, f"ACH COLLECTION {r.merchant}")
        ev(r.eff, "ACH_COLLECT", "ACH", r.trace, r.trace, r.merchant, r.amt)

    # ---- ACH returns ----------------------------------------------------------
    rets = []
    for r in pay_df.itertuples():
        if rng.random() < 0.004:
            rets.append(dict(trace=r.trace, kind="CREDIT", code=str(rng.choice(["R02", "R03", "R04"])), amt=r.amt,
                             merchant=r.merchant, rdate=add_bd(r.eff, 2)))
    for r in col_df.itertuples():
        if rng.random() < 0.04:
            rets.append(dict(trace=r.trace, kind="DEBIT", code=str(rng.choice(["R01", "R01", "R09"])), amt=r.amt,
                             merchant=r.merchant, rdate=add_bd(r.eff, 2)))
    ret_df = pd.DataFrame(rets)
    ret_df = ret_df[ret_df.rdate <= END].sort_values("rdate").reset_index(drop=True)
    miss_pool = ret_df[ret_df.rdate <= add_bd(END, -35)].index.values
    missing_ret = set(rng.choice(miss_pool, INJECT["missing_return"], replace=False))
    clear_set = set(rng.choice(sorted(missing_ret), 5, replace=False))
    sod_manual_idx = set(rng.choice(sorted(missing_ret), INJECT["sod_manual"], replace=False))
    for i, r in ret_df.iterrows():
        sign = 1 if r.kind == "CREDIT" else -1     # returned credit brings cash back; returned debit takes it
        bk(r.rdate, SET, 142 if sign > 0 else 451, sign * r.amt, r.trace, f"RETURN {r.code}")
        et = "ACH_RETURN_CREDIT" if r.kind == "CREDIT" else "ACH_RETURN_DEBIT"
        if i in missing_ret:
            ak("MISSING_RETURN", "RETURN", r.trace, r.rdate, r.amt, note=f"{r.code} return never booked in ledger")
            pdate = add_bd(r.rdate, 1)
            appr = "clerk1" if i in sod_manual_idx else "mgr1"
            e_in = "SUSP_IN" if sign > 0 else "SUSP_OUT"
            ev(pdate, e_in, "SUSPENSE", r.trace, r.trace, r.merchant, r.amt, created="clerk1", approved=appr)
            if i in sod_manual_idx:
                ak("SOD_MANUAL_JE", "CONTROL", ledger[-1]["event_id"], pdate, r.amt, category="control",
                   note="manual suspense journal created and approved by the same user")
            if i in clear_set:
                cdate = add_bd(pdate, int(rng.integers(3, 26)))
                if cdate <= END:
                    ev(cdate, "SUSP_CLEAR_IN" if sign > 0 else "SUSP_CLEAR_OUT", "SUSPENSE", r.trace, r.trace,
                       r.merchant, r.amt, created="clerk2", approved="mgr1")
        else:
            ev(r.rdate, et, "RETURN", r.trace, r.trace, r.merchant, r.amt)
    ret_out = ret_df.rename(columns={"rdate": "return_date", "amt": "amount"}).assign(
        return_date=lambda x: x.return_date.map(d2s))
    ret_out["amount"] = ret_out.amount / 100
    ret_out[["trace", "return_date", "code", "kind", "amount", "merchant"]].to_csv(RAW / "ach_returns.csv", index=False)

    # ---- wires -----------------------------------------------------------------
    wires = []   # dict(date, dir, amt, ref, cp)
    months = pd.period_range(START, END, freq="M")
    for p in months:
        mdays = [d for d in win if d.to_period("M") == p]
        if not mdays:
            continue
        wires.append(dict(date=mdays[0], dir="OUT", amt=1_850_000, cp="LANDLORD", purpose="RENT"))
        mid = [d for d in mdays if d.day <= 15][-1]
        wires.append(dict(date=mid, dir="OUT", amt=int(rng.integers(4_200_000, 4_600_000)), cp="PAYROLL", purpose="PAYROLL"))
        wires.append(dict(date=mdays[-1], dir="OUT", amt=int(rng.integers(4_200_000, 4_600_000)), cp="PAYROLL", purpose="PAYROLL"))
        for _ in range(8):
            wires.append(dict(date=mdays[int(rng.integers(0, len(mdays)))], dir="OUT",
                              amt=int(rng.integers(150_000, 3_000_000)), cp=f"VENDOR{rng.integers(1, 15):02d}", purpose="VENDOR"))
    for fd in ("2026-01-15", "2026-07-15"):
        wires.append(dict(date=pd.Timestamp(fd), dir="IN", amt=200_000_000, cp="INVESTOR", purpose="FUNDING"))
    wires.sort(key=lambda x: x["date"])
    for i, wr in enumerate(wires):
        wr["ref"] = f"W{i + 1:08d}"
    welig = [i for i, wr in enumerate(wires) if wr["dir"] == "OUT" and add_bd(START, 5) <= wr["date"] <= add_bd(END, -8)
             and wr["date"] not in m_end_days]
    wperm = list(rng.permutation(welig))
    wire_timing = {wperm.pop() for _ in range(INJECT["wire_timing"])}
    wire_dup = {wperm.pop() for _ in range(INJECT["wire_dup_bank"])}
    wire_fee = {wperm.pop() for _ in range(INJECT["wire_fee"])}
    conf = []
    for i, wr in enumerate(wires):
        sign = -1 if wr["dir"] == "OUT" else 1
        conf.append(dict(wire_ref=wr["ref"], direction=wr["dir"], value_date=d2s(wr["date"]), amount=wr["amt"] / 100,
                         imad=f"{wr['date'].strftime('%Y%m%d')}MMQFMP{i:08d}", counterparty=wr["cp"], financing=wr["purpose"] == "FUNDING"))
        bdate = add_bd(wr["date"], 1) if i in wire_timing else wr["date"]
        bk(bdate, OPS, 195 if sign > 0 else 495, sign * wr["amt"], wr["ref"], f"WIRE {wr['dir']} {wr['cp']}")
        ev(wr["date"], "WIRE_IN" if sign > 0 else "WIRE_OUT", "WIRE", wr["ref"], wr["ref"], "", wr["amt"],
           created="system", approved="system")
        if i in wire_timing:
            ak("TIMING", "WIRE", wr["ref"], wr["date"], wr["amt"], note="bank value dated one business day late")
        if i in wire_dup:
            bk(bdate, OPS, 495, sign * wr["amt"], wr["ref"], f"WIRE {wr['dir']} {wr['cp']}")
            ak("DUPLICATE_BANK", "WIRE", wr["ref"], wr["date"], wr["amt"], note="bank sent the wire twice")
        if wr["dir"] == "OUT":
            fee_key = "WF" + wr["ref"]
            fee_c = WIRE_FEE_BAD_C if i in wire_fee else WIRE_FEE_C
            bk(bdate, OPS, 698, -fee_c, fee_key, f"WIRE FEE {wr['ref']}")
            ev(wr["date"], "BANK_FEE", "FEE", fee_key, wr["ref"], "", WIRE_FEE_C)
            if i in wire_timing:
                ak("TIMING", "FEE", fee_key, wr["date"], WIRE_FEE_C, note="wire fee posted with the late wire")
            if i in wire_fee:
                ak("FEE_MISMATCH", "FEE", fee_key, wr["date"], fee_c - WIRE_FEE_C, note="bank wire fee above schedule")
    pd.DataFrame(conf).to_csv(RAW / "wires" / "wire_confirmations.csv", index=False)
    # monthly account fee
    afee_months = [d for d in sorted(m_end_days)]
    bad_afee = afee_months[int(rng.integers(2, len(afee_months) - 2))]
    for d in afee_months:
        key = "AFEE" + d.strftime("%Y%m")
        c = ACCT_FEE_BAD_C if d == bad_afee else ACCT_FEE_C
        bk(d, OPS, 698, -c, key, f"ACCOUNT ANALYSIS FEE {d.strftime('%Y%m')}")
        ev(d, "BANK_FEE", "FEE", key, key, "", ACCT_FEE_C)
        if d == bad_afee:
            ak("FEE_MISMATCH", "FEE", key, d, c - ACCT_FEE_C, note="monthly analysis fee above schedule")

    # ---- opening balances + weekly sweep (SETTLE excess -> OPS) --------------------
    ev(first, "OPENING_OPS", "OPENING", "OPEN-OPS", "", "", OPEN_OPS_C)
    ev(first, "OPENING_SET", "OPENING", "OPEN-SET", "", "", OPEN_SET_C)
    bank = [b for b in bank if b["date"] <= END]
    bdf = pd.DataFrame(bank)
    bal = {OPS: OPEN_OPS_C, SET: OPEN_SET_C}
    daily = {k: v for k, v in bdf.groupby("date")} if len(bdf) else {}
    for d in win:
        day = daily.get(d)
        if day is not None:
            for a in (OPS, SET):
                bal[a] += int(day[day.account == a].amount_c.sum())
        if d.weekday() == 4 or add_bd(d, 1).isocalendar().week != d.isocalendar().week:
            sweep = int((bal[SET] - SET_BUFFER_C) // 100_000 * 100_000)
            if sweep > 0:
                n = nxt("bt")
                ko, ki = f"BT{n:05d}-O", f"BT{n:05d}-I"
                bank.append(dict(date=d, account=SET, type=495, amount_c=-sweep, custref=ko, text="BOOK TRANSFER OUT"))
                bank.append(dict(date=d, account=OPS, type=195, amount_c=sweep, custref=ki, text="BOOK TRANSFER IN"))
                ev(d, "SWEEP_OUT", "TRANSFER", ko, ko, "", sweep)
                ev(d, "SWEEP_IN", "TRANSFER", ki, ki, "", sweep)
                bal[SET] -= sweep
                bal[OPS] += sweep
    bdf = pd.DataFrame([b for b in bank if b["date"] <= END])

    # ---- BAI2 daily statements ----------------------------------------------------
    run_bal = {OPS: OPEN_OPS_C, SET: OPEN_SET_C}
    bdf = bdf.sort_values(["date", "account"], kind="stable").reset_index(drop=True)
    min_bal = {OPS: 10**18, SET: 10**18}
    rng_blank = np.random.default_rng(seed + 1)   # separate stream so other draws are unchanged
    for d in win:
        day = bdf[bdf.date == d]
        accts = []
        for a in (OPS, SET):
            items = []
            for r in day[day.account == a].itertuples():
                cref = r.custref
                if r.text.startswith(("ACH PAYOUT", "ACH COLLECTION")) and rng_blank.random() < BLANK_REF_RATE:
                    cref = ""        # bank dropped the trace number: the matcher must infer it
                items.append(dict(type=r.type, amount_c=abs(r.amount_c), bankref=f"BK{nxt('bank'):08d}",
                                  custref=cref, text=r.text.replace(",", " ")))
            o = run_bal[a]
            run_bal[a] += int(day[day.account == a].amount_c.sum())
            min_bal[a] = min(min_bal[a], run_bal[a])
            accts.append(dict(acct=a, open_c=o, close_c=run_bal[a], items=items))
        bai2io.write_bai2(RAW / "bank" / f"bai2_{d.strftime('%Y%m%d')}.bai", d, accts)

    # ---- sign-off log (control evidence) ----------------------------------------------
    so_days = [d for d in win if d < END]
    sperm = list(rng.permutation(len(so_days)))
    sod = {so_days[sperm.pop()] for _ in range(INJECT["sod_recon"])}
    miss = {so_days[sperm.pop()] for _ in range(INJECT["missing_signoff"])}
    late = {so_days[sperm.pop()] for _ in range(INJECT["late_signoff"])}
    so = []
    for d in so_days:
        prep = str(rng.choice(["ana", "ben", "chris"]))
        rev = prep if d in sod else str(rng.choice(["dana", "eli"]))
        pdt = add_bd(d, 1)
        rdt = add_bd(d, 5) if d in late else add_bd(d, 1)
        rec = dict(recon_date=d2s(d), preparer=prep, prepared_date=d2s(pdt), reviewer=rev, reviewed_date=d2s(rdt))
        if d in miss:
            rec.update(reviewer="", reviewed_date="")
            ak("MISSING_SIGNOFF", "CONTROL", d2s(d), d, 0, category="control", note="no reviewer sign-off recorded")
        if d in sod:
            ak("SOD_RECON", "CONTROL", d2s(d), d, 0, category="control", note="preparer and reviewer are the same person")
        if d in late:
            ak("LATE_SIGNOFF", "CONTROL", d2s(d), d, 0, category="control", note="review signed more than 2 business days late")
        so.append(rec)
    pd.DataFrame(so).to_csv(RAW / "recon_signoffs.csv", index=False)

    # ---- ledger events out -------------------------------------------------------------
    led = pd.DataFrame(ledger)
    led = led[pd.to_datetime(led.post_date) <= END].sort_values(["post_date", "event_id"])
    led.to_csv(RAW / "ledger_events.csv", index=False)
    ans = pd.DataFrame(answer)
    ans.to_csv(DATA / "answer_key.csv", index=False)
    info = dict(sales=len(sales), chargebacks=len(cbs), payouts=len(pay_df), ledger_events=len(led),
                bank_items=len(bdf), injected_breaks=int((ans.category == "break").sum()),
                injected_controls=int((ans.category == "control").sum()), min_ops_bal=min_bal[OPS] / 100,
                min_set_bal=min_bal[SET] / 100, end_ops=run_bal[OPS] / 100, end_set=run_bal[SET] / 100)
    if verbose:
        print(info)
    return info


if __name__ == "__main__":
    run()
