select count(*), sum(id), count(st) from lineitem where coalesce(st,'x') <> 'x'
