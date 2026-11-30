"""Shared config: paths, seed, business-day calendar. All data here is SYNTHETIC."""
from __future__ import annotations
from pathlib import Path
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar
from pandas.tseries.offsets import CustomBusinessDay

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
RAW = DATA / "raw"
DTS_DIR = DATA / "dts"
WAREHOUSE = ROOT / "warehouse" / "ptd.duckdb"
RESULTS = ROOT / "results"

SEED = 20261129
START = pd.Timestamp("2025-11-03")   # first bank-statement day
END = pd.Timestamp("2026-10-30")     # last bank-statement day (12 months)
RECON_TOLERANCE = 0.05               # dollars; differences at or below this are not breaks

_cal = USFederalHolidayCalendar()
_holidays = _cal.holidays(start="2025-01-01", end="2027-12-31")
BDAY = CustomBusinessDay(holidays=_holidays)


def bdays(start, end) -> list[pd.Timestamp]:
    return list(pd.date_range(start, end, freq=BDAY))


def add_bd(d: pd.Timestamp, n: int) -> pd.Timestamp:
    return pd.Timestamp(d) + n * BDAY


def is_bday(d) -> bool:
    return pd.Timestamp(d) == pd.Timestamp(d) + 0 * BDAY
