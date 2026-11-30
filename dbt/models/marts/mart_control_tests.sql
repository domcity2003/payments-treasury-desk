-- One row per control with its population, exceptions and result for the period.
with ex as (select control_id, count(*) as n from {{ ref('mart_control_exceptions') }} group by 1)
select 'PTD-C01' as control_id, 'Every journal entry balances' as test,
       (select count(*) from {{ ref('fct_journal_entries') }}) as population,
       (select count(*) from {{ ref('fct_journal_entries') }} where abs(total_debit - total_credit) > 0.005) as exceptions
union all
select 'PTD-C02', 'Daily recon has a reviewer sign-off', (select count(*) from {{ ref('stg_recon_signoffs') }}),
       coalesce((select n from ex where control_id = 'PTD-C02'), 0)
union all
select 'PTD-C03', 'Review signed within {{ var("signoff_limit_days") }} days of recon date',
       (select count(*) from {{ ref('stg_recon_signoffs') }} where reviewer is not null),
       coalesce((select n from ex where control_id = 'PTD-C03'), 0)
union all
select 'PTD-C04', 'Preparer is not the reviewer', (select count(*) from {{ ref('stg_recon_signoffs') }} where reviewer is not null),
       coalesce((select n from ex where control_id = 'PTD-C04'), 0)
union all
select 'PTD-C05', 'Manual journals approved by someone else',
       (select count(*) from {{ ref('stg_ledger_events') }} where created_by <> 'system'),
       coalesce((select n from ex where control_id = 'PTD-C05'), 0)
union all
select 'PTD-C06', 'Suspense items cleared within {{ var("suspense_limit_days") }} days',
       (select count(*) from {{ ref('mart_suspense_aging') }}), coalesce((select n from ex where control_id = 'PTD-C06'), 0)
union all
select 'PTD-C07', 'Transfers in transit net to zero each day',
       (select count(*) from {{ ref('gl_daily') }} where account = 1015),
       (select count(*) from {{ ref('gl_daily') }} where account = 1015 and abs(running_balance) > 0.005)
