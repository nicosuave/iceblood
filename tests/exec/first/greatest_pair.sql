select count(*), sum(m.a), sum(m.b) from (select l_orderkey, max({'a': l_partkey, 'b': l_suppkey}) m from lineitem group by l_orderkey)
