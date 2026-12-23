select l_comment, count(*) from lineitem group by l_comment order by l_comment limit 10
