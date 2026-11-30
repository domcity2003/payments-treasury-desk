-- BAI2 closing = opening + that day's items, and each opening equals the prior closing
with item_sums as (
    select statement_date, account, sum(amount) as items from {{ ref('stg_bank_txns') }} group by 1, 2
),
b as (
    select s.statement_date, s.account, s.opening_ledger, s.closing_ledger, coalesce(i.items, 0) as items,
           lag(s.closing_ledger) over (partition by s.account order by s.statement_date) as prior_close
    from {{ ref('stg_bank_balances') }} s left join item_sums i using (statement_date, account)
)
select * from b
where abs(opening_ledger + items - closing_ledger) > 0.005
   or (prior_close is not null and abs(prior_close - opening_ledger) > 0.005)
