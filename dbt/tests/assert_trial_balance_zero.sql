-- across the whole ledger, total debits equal total credits
select sum(case when side = 'debit' then amount else 0 end) as debits,
       sum(case when side = 'credit' then amount else 0 end) as credits
from {{ ref('fct_journal_lines') }}
having abs(sum(case when side = 'debit' then amount else -amount end)) > 0.01
