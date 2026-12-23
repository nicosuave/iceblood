select * from (select *, row_number() over (partition by l_shipmode order by l_receiptdate desc, l_orderkey, l_linenumber) r from lineitem) where r <= 2
