select count(*), sum(a.id) from lineitem a left join (select id, code from lineitem where st <> 'DONE') b on a.id = b.id and b.code <> 3 where a.yr <> 2020
