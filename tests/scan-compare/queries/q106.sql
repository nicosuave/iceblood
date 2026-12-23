select id, low from lineitem where low in ('yy','longer than eight B') order by low desc, id limit 12
