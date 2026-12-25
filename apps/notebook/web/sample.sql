-- Makes the tables of the browser's notebook in the current directory. The rides are made up, always the same ones.
create temp table stations as
select row_number() over () as id, name, district, docks, pull
from (values
    ('Harbor Gate', 'Waterfront', 42, 16), ('Ferry Steps', 'Waterfront', 30, 11), ('Lighthouse Road', 'Waterfront', 18, 5),
    ('Fish Market', 'Waterfront', 24, 8), ('Central Station', 'Old Town', 60, 22), ('Clock Tower', 'Old Town', 28, 12),
    ('Mill Bridge', 'Old Town', 22, 9), ('Opera House', 'Old Town', 26, 8), ('Baker Lane', 'Old Town', 16, 6),
    ('University Hall', 'Hillside', 48, 17), ('Library Square', 'Hillside', 32, 11), ('Observatory', 'Hillside', 12, 3),
    ('Botanic Garden', 'Hillside', 20, 7), ('Maple Avenue', 'Hillside', 18, 5), ('Foundry Yard', 'Riverside', 36, 13),
    ('Canal Lock', 'Riverside', 20, 7), ('Boat House', 'Riverside', 24, 9), ('Tannery Row', 'Riverside', 14, 4),
    ('Orchard Park', 'Northfield', 30, 10), ('Stadium', 'Northfield', 40, 9), ('Windmill Hill', 'Northfield', 14, 3),
    ('Garden City', 'Northfield', 22, 6), ('Airport Link', 'Northfield', 26, 4), ('Quarry Lake', 'Northfield', 16, 5)
) t(name, district, docks, pull);

-- One number between 0 and 1 for each candidate and purpose.
create or replace macro dice(i, salt) as (hash(i * 31 + salt) % 1000003) / 1000003.0;

-- Each station as often as it is popular.
create temp table spots as select id, row_number() over (order by id, n) - 1 as spot from stations, range(1, 23) r(n) where n <= pull;

create temp table rides_made as
with tries as (
    select range as i, timestamp '2025-01-01' + to_seconds((range * 31536000 // 5600000 + (dice(range, 1) * 22)::bigint)) as started, dice(range, 2) < 0.68 as member
    from range(5600000)
), likely as (
    select *, hour(started) + minute(started) / 60.0 as h, isodow(started) > 5 as weekend,
        0.42 - 0.34 * cos(2 * pi() * (dayofyear(started) - 20) / 365) as season,
        0.75 + 0.25 * dice(dayofyear(started), 3) - (dice(dayofyear(started), 4) < 0.18)::int * 0.4 as weather
    from tries
), kept as (
    select * from likely
    where dice(i, 5) < season * weather * case
        when member and not weekend then exp(-power((h - 8.2) / 1.1, 2)) + exp(-power((h - 17.6) / 1.6, 2)) + 0.22 * exp(-power((h - 13) / 4.0, 2))
        when weekend then 0.75 * exp(-power((h - 14.5) / 3.8, 2)) + 0.05
        else 0.5 * exp(-power((h - 15) / 4.2, 2)) + 0.03 end
)
select k.i, k.started, k.member, a.id as from_id, b.id as to_id, (4 + (if(k.member, 9, 22)) * -ln(1 - dice(k.i, 6) * 0.985))::decimal(5, 1) as minutes
from kept k
join spots a on a.spot = (dice(k.i, 7) * (select count(*) from spots))::bigint % (select count(*) from spots)
join spots b on b.spot = (dice(k.i, 8) * (select count(*) from spots))::bigint % (select count(*) from spots);

copy (select id, name, district, docks from stations order by id) to 'stations.parquet' (format parquet);
copy (
    select row_number() over (order by started, i) as id, started, from_id, to_id, minutes, (minutes::double * (0.14 + 0.08 * dice(i, 9)))::decimal(5, 2) as km,
        if(member, 'Member', 'Day pass') as rider, if(member, 0, 1 + ceil(minutes::double / 15) * 1.25)::decimal(6, 2) as paid
    from rides_made order by started, i
) to 'rides.parquet' (format parquet, compression zstd);
