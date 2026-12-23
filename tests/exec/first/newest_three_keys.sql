select count(*), max(l_comment), max(l_shipmode), sum(l_tax) from (select *, row_number() over (partition by l_suppkey order by l_shipdate desc, l_orderkey, l_linenumber) r from lineitem) where r = 1
