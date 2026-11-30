select
    entry_id,
    min(post_date) as post_date,
    min(event_type) as event_type,
    count(*) as n_lines,
    round(sum(case when side = 'debit' then amount else 0 end), 2) as total_debit,
    round(sum(case when side = 'credit' then amount else 0 end), 2) as total_credit
from {{ ref('fct_journal_lines') }}
group by entry_id
