-- Bank statement lines. Some ACH lines arrive without a trace number (4% in the synthetic data).
-- Second-pass match: same merchant, same amount, bank date 0-4 days after the NACHA effective date,
-- and only when exactly one NACHA entry fits (and it is not already claimed by a keyed bank line).
with b as (
    select
        cast(statement_date as date) as statement_date, account,
        case account when '000100001' then 'OPERATING' when '000100002' then 'SETTLEMENT' end as account_name,
        type_code, amount, bank_ref, nullif(customer_ref, '') as ref0, text,
        case
            when text like 'RETURN%' then 'RETURN'
            when customer_ref like 'PB%' then 'CARD'
            when customer_ref like 'BT%' then 'TRANSFER'
            when customer_ref like 'WF%' or customer_ref like 'AFEE%' then 'FEE'
            when customer_ref like 'W%' then 'WIRE'
            else 'ACH'
        end as stream
    from {{ source('raw', 'bai2_txns') }}
),
keyed as (select distinct ref0 as trace from b where ref0 is not null and stream = 'ACH'),
cand as (
    select b.bank_ref, n.trace,
           count(*) over (partition by b.bank_ref) as n_for_bank,
           count(*) over (partition by n.trace) as n_for_trace
    from b join {{ ref('stg_nacha_entries') }} n
      on b.ref0 is null and b.stream = 'ACH'
     and n.merchant_id = regexp_extract(b.text, '(M[0-9]{3})', 1)
     and abs(n.cash_amount - b.amount) < 0.005
     and b.statement_date between n.effective_date and n.effective_date + 4
    where n.trace not in (select trace from keyed)
)
select
    row_number() over (order by b.statement_date, b.account, b.bank_ref) as bank_txn_id,
    b.statement_date, b.account, b.account_name, b.type_code, b.amount, b.bank_ref,
    coalesce(b.ref0, c.trace, 'UNKEYED-' || b.bank_ref) as key,
    b.ref0 is null as key_missing,
    c.trace is not null as key_inferred,
    b.text, b.stream
from b left join cand c on c.bank_ref = b.bank_ref and c.n_for_bank = 1 and c.n_for_trace = 1
