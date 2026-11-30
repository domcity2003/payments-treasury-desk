"""Unit tests for the file-format code: NACHA and BAI2 writers and parsers, and the numpy OLS."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ptd import bai2io, nacha  # noqa: E402
from ptd.treasury import OLS, block_bootstrap_ci  # noqa: E402


def _entries():
    return [nacha.Entry("22", "12345678", "111222333", 12345, "M001", "MERCHANT M001", "123456780000001"),
            nacha.Entry("22", "87654321", "999888777", 500, "M002", "MERCHANT M002", "123456780000002"),
            nacha.Entry("27", "12345678", "111222333", 9900, "M001", "MERCHANT M001", "123456780000003")]


def test_nacha_roundtrip(tmp_path):
    b = [nacha.Batch("LARKSPUR PAY", "1234567890", "CCD", "PAYOUT", pd.Timestamp("2026-01-05"), _entries())]
    p = tmp_path / "t.ach"
    nacha.write_file(p, b, pd.Timestamp("2026-01-02"), "12345678", nacha.make_routing("12345678"), "1234567890")
    lines = p.read_text().splitlines()
    assert all(len(l) == 94 for l in lines) and len(lines) % 10 == 0
    df = nacha.parse_file(p)
    assert len(df) == 3
    assert df.amount.sum() == pytest.approx(123.45 + 5.00 + 99.00)
    assert set(df.direction) == {"credit", "debit"}


def test_nacha_tamper_detected(tmp_path):
    b = [nacha.Batch("LARKSPUR PAY", "1234567890", "CCD", "PAYOUT", pd.Timestamp("2026-01-05"), _entries())]
    p = tmp_path / "t.ach"
    nacha.write_file(p, b, pd.Timestamp("2026-01-02"), "12345678", nacha.make_routing("12345678"), "1234567890")
    lines = p.read_text().splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith("6"))
    lines[i] = lines[i][:29] + "0000099999" + lines[i][39:]      # change an amount, leave the control totals
    p.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError):
        nacha.parse_file(p)


def test_aba_check_digit():
    assert nacha.make_routing("02100002") == "021000021"     # a well-known valid routing-number pattern


def test_bai2_roundtrip_and_integrity(tmp_path):
    items = [dict(type=142, amount_c=10000, bankref="BK1", custref="PB20260105", text="PROCESSOR SETTLEMENT"),
             dict(type=451, amount_c=2500, bankref="BK2", custref="123456780000001", text="ACH PAYOUT M001")]
    p = tmp_path / "t.bai"
    bai2io.write_bai2(p, pd.Timestamp("2026-01-05"), [dict(acct="000100002", open_c=100000, close_c=107500, items=items)])
    bal, txn = bai2io.parse_bai2(p)
    assert bal[0]["closing_ledger"] == 1075.00
    assert [t["amount"] for t in txn] == [100.00, -25.00]
    assert txn[0]["customer_ref"] == "PB20260105"


def test_ols_recovers_coefficients():
    rng = np.random.default_rng(0)
    X = np.column_stack([np.ones(500), rng.normal(size=500)])
    y = X @ np.array([3.0, -2.0]) + rng.normal(scale=0.1, size=500)
    m = OLS(y, X)
    assert m.params == pytest.approx([3.0, -2.0], abs=0.05)
    assert np.sqrt(np.diag(m.cov_params())).max() < 0.02


def test_block_bootstrap_ci_brackets_mean():
    rng = np.random.default_rng(1)
    d = rng.normal(1.0, 1.0, 200)
    lo, hi = block_bootstrap_ci(d, block=5)
    assert lo < d.mean() < hi
