-- the transfers-in-transit account must be zero at the end of every day
select post_date, running_balance from {{ ref('gl_daily') }}
where account = 1015 and abs(running_balance) > 0.005
