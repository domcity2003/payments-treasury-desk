-- Items parked in suspense (account 1900) and how long they stayed there. Control limit: suspense_limit_days.
with params as (select (select max(statement_date) from {{ ref('stg_bank_balances') }}) as as_of),
parked as (
    select key, post_date as parked_date, event_type, amt_gross as amount, created_by, approved_by
    from {{ ref('stg_ledger_events') }} where event_type in ('SUSP_IN', 'SUSP_OUT')
),
cleared as (
    select key, min(post_date) as cleared_date
    from {{ ref('stg_ledger_events') }} where event_type like 'SUSP_CLEAR%' group by key
)
select p.key, p.parked_date, c.cleared_date, p.event_type, p.amount, p.created_by, p.approved_by,
       date_diff('day', p.parked_date, coalesce(c.cleared_date, a.as_of)) as age_days,
       c.cleared_date is null as still_open,
       date_diff('day', p.parked_date, coalesce(c.cleared_date, a.as_of)) > {{ var('suspense_limit_days') }} as over_limit
from parked p left join cleared c using (key) cross join params a
