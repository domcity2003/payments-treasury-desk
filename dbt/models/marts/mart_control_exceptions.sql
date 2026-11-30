-- Control test exceptions, found by SQL over the control evidence (sign-off log, manual journals, suspense).
select 'PTD-C04' as control_id, 'SOD_RECON' as exception_type, cast(recon_date as varchar) as key,
       'preparer ' || preparer || ' also reviewed' as detail
from {{ ref('stg_recon_signoffs') }} where reviewer = preparer
union all
select 'PTD-C02', 'MISSING_SIGNOFF', cast(recon_date as varchar), 'no reviewer sign-off'
from {{ ref('stg_recon_signoffs') }} where reviewer is null
union all
select 'PTD-C03', 'LATE_SIGNOFF', cast(recon_date as varchar),
       'reviewed ' || cast(date_diff('day', recon_date, reviewed_date) as varchar) || ' days after recon date'
from {{ ref('stg_recon_signoffs') }}
where reviewer is not null and date_diff('day', recon_date, reviewed_date) > {{ var('signoff_limit_days') }}
union all
select 'PTD-C05', 'SOD_MANUAL_JE', event_id, 'created and approved by ' || created_by
from {{ ref('stg_ledger_events') }} where created_by <> 'system' and created_by = approved_by
union all
select 'PTD-C06', 'SUSPENSE_OVER_LIMIT', key, 'age ' || cast(age_days as varchar) || ' days'
from {{ ref('mart_suspense_aging') }} where over_limit
