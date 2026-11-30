-- Exception table: one row per detected break with a reason code and an aging bucket.
{% set tol = var('recon_tolerance') %}
with items as (select * from {{ ref('int_recon_items') }}),
suspense as (select distinct key from {{ ref('stg_ledger_events') }} where stream = 'SUSPENSE'),
x as (
    select stream, key, 'DUPLICATE_LEDGER' as reason_code, abs(l_amt) * (l_n - 1) / l_n as amount,
           expected_date, cast(null as date) as resolved_date, as_of
    from items where stream <> 'CARD' and l_n > 1
    union all
    select stream, key, 'DUPLICATE_BANK', abs(b_amt) * (b_n - 1) / b_n, expected_date, null, as_of
    from items where stream <> 'CARD' and b_n > 1
    union all
    select stream, key,
           case stream when 'RETURN' then 'MISSING_RETURN' when 'CHARGEBACK' then 'UNRECORDED_CHARGEBACK'
                       else 'UNRECORDED_IN_LEDGER' end,
           abs(coalesce(n_amt, b_amt)), expected_date, null, as_of
    from items where l_n = 0 and (n_n > 0 or b_n > 0)
    union all
    select stream, key, 'TIMING', abs(b_amt / b_n), expected_date, b_dt, as_of
    from items where l_n > 0 and b_n > 0 and b_dt > expected_date
    union all
    select stream, key,
           case when date_trunc('month', l_dt) <> date_trunc('month', expected_date) then 'CUTOFF'
                else 'LEDGER_DATE_DIFF' end,
           abs(l_amt), expected_date, null, as_of
    from items where l_n > 0 and l_dt <> expected_date and b_n > 0 and b_dt = expected_date
    union all
    select stream, key, 'FEE_MISMATCH', abs(p_fee - l_fee), expected_date, null, as_of
    from items where stream = 'CARD' and l_n > 0 and n_n > 0 and abs(p_fee - l_fee) > {{ tol }}
    union all
    select stream, key, 'FEE_MISMATCH', abs(b_amt - l_amt), expected_date, null, as_of
    from items where stream = 'FEE' and l_n = 1 and b_n = 1 and abs(l_amt - b_amt) > {{ tol }}
    union all
    select stream, key, 'AMOUNT_DIFF', abs(b_amt - l_amt), expected_date, null, as_of
    from items where stream in ('ACH', 'RETURN', 'WIRE', 'TRANSFER') and l_n = 1 and b_n = 1
      and abs(l_amt - b_amt) > {{ tol }}
    union all
    select stream, key, 'BANK_AMOUNT_DIFF', abs(b_amt - n_amt), expected_date, null, as_of
    from items where n_n = 1 and b_n = 1 and abs(n_amt - b_amt) > {{ tol }}
    union all
    select stream, key, 'UNEXPLAINED_CARD_DIFF',
           abs((l_amt - n_amt) - (p_fee - l_fee) - (p_cb - l_cb)), expected_date, null, as_of
    from items where stream = 'CARD' and l_n > 0 and n_n > 0
      and abs((l_amt - n_amt) - (p_fee - l_fee) - (p_cb - l_cb)) > {{ tol }}
    union all
    select stream, key, 'NOT_IN_BANK', abs(coalesce(l_amt, n_amt)), expected_date, null, as_of
    from items where requires_bank and b_n = 0 and (l_n > 0 or n_n > 0)
    union all
    select stream, key, 'NOT_IN_NETWORK', abs(l_amt), expected_date, null, as_of
    from items where requires_network and n_n = 0 and l_n > 0
)
select
    row_number() over (order by x.expected_date, x.stream, x.key, x.reason_code) as exception_id,
    x.stream, x.key, x.reason_code, round(x.amount, 2) as amount, x.expected_date as first_seen_date,
    x.resolved_date,
    case when x.resolved_date is null then 'OPEN' else 'RESOLVED' end as status,
    date_diff('day', x.expected_date, coalesce(x.resolved_date, x.as_of)) as age_days,
    case
        when date_diff('day', x.expected_date, coalesce(x.resolved_date, x.as_of)) <= 1 then '0-1d'
        when date_diff('day', x.expected_date, coalesce(x.resolved_date, x.as_of)) <= 3 then '2-3d'
        when date_diff('day', x.expected_date, coalesce(x.resolved_date, x.as_of)) <= 7 then '4-7d'
        when date_diff('day', x.expected_date, coalesce(x.resolved_date, x.as_of)) <= 30 then '8-30d'
        else '31d+'
    end as aging_bucket,
    s.key is not null as in_suspense,
    x.as_of
from x left join suspense s on s.key = x.key and x.stream = 'RETURN'
