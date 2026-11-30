select wire_ref, direction, cast(value_date as date) as value_date, amount, imad, counterparty, financing,
       case when direction = 'OUT' then -amount else amount end as cash_amount
from {{ source('raw', 'wire_confirmations') }}
