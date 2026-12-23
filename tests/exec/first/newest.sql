select * from (select *, row_number() over (partition by l_suppkey order by l_shipdate desc) r from lineitem) where r = 1
