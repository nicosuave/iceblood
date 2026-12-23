select count(*), max(l_comment), max(l_shipmode), sum(l_tax) from (select *, row_number() over (partition by l_orderkey order by l_shipdate desc) r from lineitem) where r = 1
