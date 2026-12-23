with t as (select * from orders where o_totalprice > (select avg(o_totalprice) from orders)) select * from t order by o_totalprice, o_orderkey limit 4
