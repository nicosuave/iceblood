select count(*), sum(id) from lineitem where d <> date '2019-04-14' and st is distinct from 'DONE'
