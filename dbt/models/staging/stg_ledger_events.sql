-- postings from the company payment system; cash_amount is the signed cash effect used for reconciliation
select
    e.event_id,
    cast(e.post_date as date) as post_date,
    e.event_type,
    e.stream,
    cast(e."key" as varchar) as key,
    cast(e.ref_id as varchar) as ref_id,
    e.merchant_id,
    e.amt_gross, e.amt_fee, e.amt_net, e.amt_markup, e.amt_merch,
    e.created_by, e.approved_by,
    case e.event_type
        when 'CARD_SETTLE' then e.amt_net
        when 'CHARGEBACK' then -e.amt_gross
        when 'ACH_PAYOUT' then -e.amt_gross
        when 'ACH_COLLECT' then e.amt_gross
        when 'ACH_RETURN_CREDIT' then e.amt_gross
        when 'ACH_RETURN_DEBIT' then -e.amt_gross
        when 'WIRE_OUT' then -e.amt_gross
        when 'WIRE_IN' then e.amt_gross
        when 'BANK_FEE' then -e.amt_gross
        when 'SWEEP_OUT' then -e.amt_gross
        when 'SWEEP_IN' then e.amt_gross
    end as cash_amount
from {{ source('raw', 'ledger_events') }} e
