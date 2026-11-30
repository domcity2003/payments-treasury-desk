-- net debit minus credit by account and day, plus running balance (debit-positive)
with d as (
    select post_date, account,
           sum(case when side = 'debit' then amount else -amount end) as net_debit
    from {{ ref('fct_journal_lines') }}
    group by 1, 2
)
select post_date, account, round(net_debit, 2) as net_debit,
       round(sum(net_debit) over (partition by account order by post_date), 2) as running_balance
from d
