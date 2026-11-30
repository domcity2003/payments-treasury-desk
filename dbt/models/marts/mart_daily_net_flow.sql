-- Daily operating cash flow from the bank statements, both accounts combined.
-- Internal transfers and equity funding wires are excluded: they are not operating flows.
with t as (
    select b.statement_date, b.stream, b.amount,
           coalesce(w.financing, false) as financing
    from {{ ref('stg_bank_txns') }} b
    left join {{ ref('stg_wire_confirmations') }} w on b.stream = 'WIRE' and w.wire_ref = b.key
),
dates as (select distinct statement_date from {{ ref('stg_bank_balances') }})
select d.statement_date as flow_date,
       round(coalesce(sum(case when t.stream = 'CARD' then t.amount end), 0), 2) as card_deposits,
       round(coalesce(sum(case when t.stream = 'ACH' and t.amount < 0 then t.amount end), 0), 2) as ach_payouts,
       round(coalesce(sum(case when t.stream = 'ACH' and t.amount > 0 then t.amount end), 0), 2) as ach_collections,
       round(coalesce(sum(case when t.stream = 'RETURN' then t.amount end), 0), 2) as ach_returns,
       round(coalesce(sum(case when t.stream = 'WIRE' and not t.financing then t.amount end), 0), 2) as wires_operating,
       round(coalesce(sum(case when t.stream = 'FEE' then t.amount end), 0), 2) as bank_fees,
       round(coalesce(sum(case when t.stream <> 'TRANSFER' and not t.financing then t.amount end), 0), 2) as operating_net_flow,
       round(coalesce(sum(case when t.financing then t.amount end), 0), 2) as financing_flow
from dates d left join t on t.statement_date = d.statement_date
group by d.statement_date
order by 1
