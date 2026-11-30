-- Double-entry journal: every ledger event is expanded by the posting rules into balanced debit and credit lines.
select
    e.event_id as entry_id,
    e.post_date,
    e.event_type,
    r.line_no,
    cast(r.account as integer) as account,
    r.side,
    case r.amount_field
        when 'amt_gross' then e.amt_gross
        when 'amt_net' then e.amt_net
        when 'amt_fee' then e.amt_fee
        when 'amt_markup' then e.amt_markup
        when 'amt_merch' then e.amt_merch
    end as amount
from {{ ref('stg_ledger_events') }} e
join {{ ref('posting_rules') }} r on r.event_type = e.event_type
