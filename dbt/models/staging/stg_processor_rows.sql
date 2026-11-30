select batch_id, cast(settle_date as date) as settle_date, record_type, txn_id, cb_id, merchant_id,
       gross, fee, net
from {{ source('raw', 'processor_rows') }}
where record_type in ('SALE', 'CHARGEBACK')
