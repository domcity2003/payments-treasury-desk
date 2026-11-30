-- One row per (stream, key) with ledger, network (processor / NACHA / wire / return file) and bank amounts side by side.
with params as (select (select max(statement_date) from {{ ref('stg_bank_balances') }}) as as_of),

cb_recorded as (   -- recorded chargebacks, attributed to the processor batch of the day they were netted
    select 'PB' || strftime(post_date, '%Y%m%d') as batch_id, sum(amt_gross) as l_cb
    from {{ ref('stg_ledger_events') }} where event_type = 'CHARGEBACK' group by 1
),
ledger_card as (
    select 'CARD' as stream, e.key, count(*) as l_n,
           sum(e.amt_net) - coalesce(max(c.l_cb), 0) as l_amt,
           sum(e.amt_fee) as l_fee, coalesce(max(c.l_cb), 0) as l_cb, min(e.post_date) as l_dt
    from {{ ref('stg_ledger_events') }} e left join cb_recorded c on c.batch_id = e.key
    where e.event_type = 'CARD_SETTLE' group by e.key
),
ledger_other as (
    select stream, key, count(*) as l_n, sum(cash_amount) as l_amt, cast(null as double) as l_fee,
           cast(null as double) as l_cb, min(post_date) as l_dt
    from {{ ref('stg_ledger_events') }}
    where stream in ('ACH', 'RETURN', 'WIRE', 'FEE', 'TRANSFER', 'CHARGEBACK') group by 1, 2
),
ledger as (select * from ledger_card union all select * from ledger_other),

proc_rows as (
    select batch_id, sum(case when record_type = 'SALE' then fee else 0 end) as p_fee,
           sum(case when record_type = 'CHARGEBACK' then -net else 0 end) as p_cb
    from {{ ref('stg_processor_rows') }} group by 1
),
network as (
    select 'CARD' as stream, b.batch_id as key, 1 as n_n, b.net_total as n_amt, b.settle_date as n_dt,
           r.p_fee, r.p_cb
    from {{ ref('stg_processor_batches') }} b left join proc_rows r using (batch_id)
    union all
    select 'CHARGEBACK', cb_id, count(*), sum(net), min(settle_date), null, null
    from {{ ref('stg_processor_rows') }} where record_type = 'CHARGEBACK' group by cb_id
    union all
    select 'ACH', trace, count(*), sum(cash_amount), min(effective_date), null, null
    from {{ ref('stg_nacha_entries') }} group by trace
    union all
    select 'RETURN', trace, count(*), sum(cash_amount), min(return_date), null, null
    from {{ ref('stg_ach_returns') }} group by trace
    union all
    select 'WIRE', wire_ref, count(*), sum(cash_amount), min(value_date), null, null
    from {{ ref('stg_wire_confirmations') }} group by wire_ref
),
bank as (
    select stream, key, count(*) as b_n, sum(amount) as b_amt, min(statement_date) as b_dt
    from {{ ref('stg_bank_txns') }} group by 1, 2
),
joined as (
    select coalesce(l.stream, n.stream, b.stream) as stream,
           coalesce(l.key, n.key, b.key) as key,
           coalesce(l.l_n, 0) as l_n, l.l_amt, l.l_fee, l.l_cb, l.l_dt,
           coalesce(n.n_n, 0) as n_n, n.n_amt, n.n_dt, n.p_fee, n.p_cb,
           coalesce(b.b_n, 0) as b_n, b.b_amt, b.b_dt
    from ledger l
    full outer join network n on l.stream = n.stream and l.key = n.key
    full outer join bank b on coalesce(l.stream, n.stream) = b.stream and coalesce(l.key, n.key) = b.key
)
select j.*,
       coalesce(j.n_dt, j.l_dt, j.b_dt) as expected_date,
       j.stream in ('CARD', 'ACH', 'RETURN', 'WIRE', 'CHARGEBACK') as requires_network,
       j.stream <> 'CHARGEBACK' as requires_bank,
       p.as_of
from joined j cross join params p
where coalesce(j.n_dt, j.l_dt, j.b_dt) <= p.as_of      -- items not yet due are in flight, not exceptions
