select batch_id, cast(settle_date as date) as settle_date, net as net_total, gross as gross_total, fee as fee_total
from {{ source('raw', 'processor_rows') }}
where record_type = 'TRAILER'
