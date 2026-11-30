-- completeness: every bank item key appears in the reconciliation population
select b.stream, b.key from {{ ref('stg_bank_txns') }} b
left join {{ ref('int_recon_items') }} i on i.stream = b.stream and i.key = b.key
where i.key is null
