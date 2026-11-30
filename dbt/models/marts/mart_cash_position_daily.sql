-- Daily cash position by account: bank closing balance (from BAI2) next to the ledger cash balance.
with cash as (
    select post_date,
           case account when 1010 then '000100001' else '000100002' end as acct,
           running_balance
    from {{ ref('gl_daily') }} where account in (1010, 1020)
)
select b.statement_date, b.account, b.account_name, b.opening_ledger as bank_opening, b.closing_ledger as bank_closing,
       c.running_balance as ledger_balance,
       round(c.running_balance - b.closing_ledger, 2) as book_minus_bank
from {{ ref('stg_bank_balances') }} b
asof left join cash c on c.acct = b.account and b.statement_date >= c.post_date
