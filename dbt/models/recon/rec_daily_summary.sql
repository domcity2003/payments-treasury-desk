-- Daily three-way reconciliation result: items due each day, how many matched, how many broke.
select expected_date as recon_date, stream,
       count(*) as items,
       sum(case when is_matched then 1 else 0 end) as matched,
       sum(case when is_matched then 0 else 1 end) as exceptions,
       round(sum(coalesce(l_amt, 0)), 2) as ledger_amount,
       round(sum(coalesce(n_amt, 0)), 2) as network_amount,
       round(sum(coalesce(b_amt, 0)), 2) as bank_amount
from {{ ref('rec_items') }}
group by 1, 2
