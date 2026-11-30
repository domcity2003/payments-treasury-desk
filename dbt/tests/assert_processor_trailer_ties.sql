-- processor batch trailer net must equal the sum of its rows, within tolerance
select b.batch_id, b.net_total, sum(r.net) as rows_net
from {{ ref('stg_processor_batches') }} b join {{ ref('stg_processor_rows') }} r using (batch_id)
group by 1, 2
having abs(b.net_total - sum(r.net)) > {{ var('recon_tolerance') }}
