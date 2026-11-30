-- cash_amount is from our bank view: credits we originate leave the account, debits we originate come in
select trace, file, batch_no, sec, cast(effective_date as date) as effective_date, txn_code, direction,
       indiv_id as merchant_id, amount,
       case when direction = 'credit' then -amount else amount end as cash_amount
from {{ source('raw', 'nacha_entries') }}
