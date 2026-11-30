select cast(recon_date as date) as recon_date, preparer, cast(nullif(prepared_date, '') as date) as prepared_date,
       nullif(reviewer, '') as reviewer, cast(nullif(reviewed_date, '') as date) as reviewed_date
from {{ source('raw', 'recon_signoffs') }}
