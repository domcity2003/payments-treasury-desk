-- completeness: every ledger event produced a journal entry
select e.event_id from {{ ref('stg_ledger_events') }} e
left join {{ ref('fct_journal_entries') }} j on j.entry_id = e.event_id
where j.entry_id is null
