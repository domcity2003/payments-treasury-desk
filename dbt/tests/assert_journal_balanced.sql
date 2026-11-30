-- debits must equal credits on every journal entry (the core double-entry test)
select entry_id, total_debit, total_credit
from {{ ref('fct_journal_entries') }}
where abs(total_debit - total_credit) > 0.005
