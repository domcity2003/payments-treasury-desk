select trace, cast(return_date as date) as return_date, code, kind, merchant as merchant_id, amount,
       case when kind = 'CREDIT' then amount else -amount end as cash_amount
from {{ source('raw', 'ach_returns') }}
