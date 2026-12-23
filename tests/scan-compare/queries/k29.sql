select count(*), sum(id) from lineitem where not (code = 1 or exists (select 1 from lineitem b where b.id = lineitem.id + 300000 and b.st = 'OPEN'))
