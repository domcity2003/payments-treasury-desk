# Power BI export

CSV tables from the warehouse. In Power BI Desktop: Get Data > Folder, point at this folder, then relate `exceptions[key]`, `suspense_aging[key]` and `cash_position_daily[statement_date]` to a date table. Suggested pages: Cash position (cash_position_daily), Open breaks (exceptions by reason_code and aging_bucket), Forecast (forecast_13w balance_p05..p95).

All data is synthetic.
