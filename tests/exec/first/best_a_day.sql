select l_shipdate, l_extendedprice from (select l_shipdate, l_extendedprice, row_number() over (partition by l_shipdate order by l_extendedprice desc) r from lineitem) where r = 1
