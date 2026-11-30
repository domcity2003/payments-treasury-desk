select cast(statement_date as date) as statement_date, account,
       case account when '000100001' then 'OPERATING' when '000100002' then 'SETTLEMENT' end as account_name,
       opening_ledger, closing_ledger
from {{ source('raw', 'bai2_balances') }}
