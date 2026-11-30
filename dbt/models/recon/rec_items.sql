-- Every reconciled item with its status, for the daily summary.
select i.stream, i.key, i.expected_date, i.l_amt, i.n_amt, i.b_amt, i.l_n, i.n_n, i.b_n,
       e.key is null as is_matched
from {{ ref('int_recon_items') }} i
left join (select distinct stream, key from {{ ref('rec_exceptions') }}) e
    on e.stream = i.stream and e.key = i.key
