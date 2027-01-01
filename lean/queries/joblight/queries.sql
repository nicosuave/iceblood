-- q30
select t.id, ci.id, mc.id from title t, cast_info ci, movie_companies mc
where t.id = mc.movie_id and t.id = ci.movie_id and t.production_year > 1990;
-- q46
select t.id, mi.id, mi_idx.id, ci.id from title t, movie_info mi, movie_info_idx mi_idx, cast_info ci
where t.id = mi.movie_id and t.id = mi_idx.movie_id and t.id = ci.movie_id
and mi.info_type_id = 3 and mi_idx.info_type_id = 101 and t.production_year > 2008 and t.production_year < 2014;
-- q61
select t.id, mi.id, mi_idx.id, ci.id, mk.id from title t, movie_info mi, movie_info_idx mi_idx, cast_info ci, movie_keyword mk
where t.id = mi.movie_id and t.id = mi_idx.movie_id and t.id = ci.movie_id and t.id = mk.movie_id
and mi.info_type_id = 3 and mi_idx.info_type_id = 100;
