select event, count(*) n, count(distinct user_id) users, count(distinct session_id) sessions from mixed group by event order by n desc
