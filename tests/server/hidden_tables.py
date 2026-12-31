"""A table that a caller has no right on answers as one that doesn't exist. Runs each statement below as somebody with a few rights and as
somebody with none, about a table that is there and about one that isn't, and compares status, code and text. Whatever the answers, they
name none of its columns and values, and afterwards every table has the rows that it had. Over HTTP, /v1/schema and MCP, for tables in a folder and in the REST
catalog of rest_catalog.py. access.py has the rules themselves. hidden_tables.py ICEBLOOD"""
import http.client, json, os, pathlib, re, socket, subprocess, sys, tempfile, time
import pyarrow as pa

SEED = """CREATE SCHEMA hr; CREATE TABLE hr.hidden (id BIGINT, zzsalary BIGINT, zzname VARCHAR); INSERT INTO hr.hidden VALUES (1, 777001, 'SECRETVAL'), (2, 777002, 'SECRETVAL2');
INSERT INTO hr.hidden VALUES (3, 777003, 'SECRETVAL3'); CREATE INDEX zzidx ON hr.hidden (id); COMMENT ON TABLE hr.hidden IS 'SECRETCOMMENT';
CREATE VIEW hr.hidvie AS SELECT zzsalary FROM hr.hidden; CREATE MATERIALIZED VIEW hr.hidmat AS SELECT zzsalary FROM hr.hidden; CREATE SEQUENCE hr.hidseq START 777100; CREATE SEQUENCE hidsq2 START 777200;
CREATE TABLE hidden (zzsalary BIGINT); INSERT INTO hidden VALUES (777009); CREATE TABLE mine (id BIGINT, v VARCHAR); INSERT INTO mine VALUES (1, 'x'), (2, 'y');
CREATE TABLE wo (id BIGINT, w VARCHAR); INSERT INTO wo VALUES (5, 'SECRETWO'); CREATE TABLE ro (id BIGINT, v VARCHAR); INSERT INTO ro VALUES (1, 'r');
CREATE TABLE trg (id BIGINT); CREATE TRIGGER tt AFTER INSERT ON trg FOR EACH STATEMENT INSERT INTO mine SELECT id, 'x' FROM hr.hidden"""
SCOPES = ["query:execute", "query:mutate", "transaction:manage"]
SOME, NONE, ADMIN = "key_alice_0000000001", "key_nobody_000000001", "key_boss_00000000001"
AUTH = {
    "api_keys": {SOME: {"subject": "alice", "scopes": SCOPES}, NONE: {"subject": "nobody", "scopes": SCOPES}, ADMIN: {"subject": "boss", "admin": True}},
    "access": [
        {"subject": "alice", "tables": [f"iceberg.main.{t}" for t in ("mine", "new1", "new2", "trg")], "rights": ["select", "insert", "change", "own"]},
        {"subject": "alice", "tables": ["iceberg.main.wo"], "rights": ["insert", "change"]},
        {"subject": "alice", "tables": ["iceberg.main.ro"], "rights": ["select"]},
    ],
}
# What is there, and its twin that isn't.
TWINS = {"hidden": "absent", "hidvie": "absvie", "hidmat": "absmat", "hidseq": "absseq", "hidsq2": "abssq2", "zzidx": "zxidx"}
# Whole numbers: the server's own process id, which its temporary folder is named after, can have these digits in it.
SECRET = re.compile(r"(?<!\d)777[012]\d\d(?!\d)|SECRET|zzs|zzn|zzidx")
UNTOUCHED = ["select * from hr.hidden order by id", "select * from hidden", "select * from ro", "select * from hr.hidmat order by zzsalary", "select count(*) from hr.hidden.snapshots", "select * from duckdb_sequences()", "select * from duckdb_indexes() where schema_name = 'hr'"]

STATEMENTS = """
select * from hr.hidden
select zzsalary from hr.hidden
select zzsalery from hr.hidden
select * from hidden
from hidden
table hr.hidden
select (select max(zzsalary) from hr.hidden)
select * from hr.hidvie
select * from hr.hidmat
select * from hr.hidmat__storage
select * from mv
select * from "hr"."hidden"
select * from "hr.hidden"
select * from iceberg.hr.hidden
select * from iceberg."hr"."HIDDEN"
select * from hr.hiddn
select * from hiden
select * from 'hr/hidden'
select * from './hr/hidden'
select * from "hr/hidden"
select * from 'hr/hidden/metadata/v1.metadata.json'
select * from hr.hidden.snapshots
select * from hr.hidden.history
select * from hr.hidden.files
select * from hr.hidden.manifests
select * from hr.hidden.partitions
select * from hr.hidden.refs
select * from hr.hidden.all_data_files
select * from hr.hidden.position_deletes
select * from hr."hidden$snapshots"
select * from hr.hidden.branch_main
select * from hr.hidden.snapshot_id_1
select * from hr.hidden.at_timestamp_1
select * from hr.hidden at (version => 1)
select * from hr.hidden at (timestamp => now())
select * from hr.hidden for system_time as of now()
select * from hr.hidden version as of 1
select * from hr.hidden for version as of 'main'
select * from iceberg_scan('hr.hidden')
select * from iceberg_scan(hr.hidden)
select * from iceberg_metadata('hr.hidden')
select * from iceberg_metadata(hr.hidden)
select * from iceberg_snapshots('hr.hidden')
select * from iceberg_snapshots(hr.hidden)
select * from iceberg_table_properties('hr.hidden')
select * from iceberg_column_stats('hr.hidden')
select * from iceberg_column_stats(hr.hidden)
select * from iceberg_files('hr.hidden')
select * from iceberg_files(hr.hidden)
select * from iceberg_manifests('hr.hidden')
select * from iceberg_manifests(hr.hidden)
select * from iceberg_history('hr.hidden')
select * from iceberg_refs('hr.hidden')
select * from iceberg_schemas('hr.hidden')
select * from iceberg_partition_specs('hr.hidden')
select * from iceberg_partitions('hr.hidden')
select * from iceberg_partition_stats('hr.hidden')
select * from iceberg_expire_snapshots('hr.hidden')
select * from iceberg_rewrite_data_files('hr.hidden')
select * from iceberg_rollback_to_snapshot('hr.hidden', 1)
select * from table_changes('hr.hidden')
select * from table_changes('hr.hidden', 1, 2)
select * from query_table('hr.hidden')
select * from query_table(['hr.hidden','mine'])
select * from query('select * from hr.hidden')
select * from query('from hidden')
select * from (describe hr.hidden)
select * from (summarize hr.hidden)
select * from (show tables)
select * from (show all tables)
describe hr.hidden
desc hidden
show hr.hidden
show columns from hr.hidden
show create table hr.hidden
show create view hr.hidvie
show create materialized view hr.hidmat
show create view hr.hidmat
show create table hr.hidmat
show tables
show all tables
show tables from hr
show schemas
show databases
show indexes from hr.hidden
summarize hr.hidden
summarize select * from hr.hidden
explain select * from hr.hidden
explain analyze select * from hr.hidden
explain (format json) select * from hr.hidden
explain insert into hr.hidden values (1,2,'x')
explain delete from hr.hidden
explain analyze delete from hr.hidden
explain analyze update hr.hidden set id = 0
explain update hr.hidden set id = 0
explain analyze insert into hr.hidden select * from hr.hidden
explain create table new1 as select * from hr.hidden
pragma table_info('hr.hidden')
pragma table_info('hidden')
pragma show('hr.hidden')
pragma show_tables
pragma show_tables_expanded
pragma storage_info('hr.hidden')
select * from pragma_table_info('hr.hidden')
select * from pragma_storage_info('hr.hidden')
select * from pragma_show('hidden')
select * from duckdb_tables()
select * from duckdb_columns()
select * from duckdb_views()
select * from duckdb_indexes()
select * from duckdb_constraints()
select * from duckdb_sequences()
select * from duckdb_triggers()
select * from duckdb_schemas()
select * from duckdb_dependencies()
select * from duckdb_functions() where function_name like '%hid%'
select * from duckdb_settings()
select * from duckdb_databases()
select * from duckdb_secrets()
select * from duckdb_logs()
select * from duckdb_logs
select * from duckdb_temporary_files()
select * from duckdb_memory()
select * from duckdb_prepared_statements()
select * from information_schema.tables
select * from information_schema.columns
select * from information_schema.views
select * from information_schema.table_constraints
select * from information_schema.key_column_usage
select * from information_schema.triggers
select * from information_schema.sequences
select * from information_schema.schemata
select * from pg_catalog.pg_tables
select * from pg_catalog.pg_class
select * from pg_catalog.pg_attribute
select * from pg_catalog.pg_views
select * from pg_catalog.pg_matviews
select * from pg_matviews
select * from pg_catalog.pg_indexes
select * from pg_catalog.pg_index
select * from pg_catalog.pg_description
select * from pg_catalog.pg_sequences
select * from pg_catalog.pg_sequence
select * from pg_catalog.pg_constraint
select * from pg_catalog.pg_trigger
select * from pg_catalog.pg_namespace
select * from sqlite_master
select * from sqlite_schema
select has_table_privilege('hr.hidden','select')
select 'hr.hidden'::regclass
select to_regclass('hr.hidden')
select 'hidden'::regclass
select to_regclass('hidden')
select 'hr.hidvie'::regclass
select to_regclass('hr.hidvie')
select to_regclass('hr.hidseq')
select to_regclass('hidsq2')
select to_regclass('"hr"."hidden"')
select to_regclass('iceberg.hr.hidden')
select * from pg_catalog.pg_class where oid = to_regclass('hr.hidden')
select to_regclass(v) from (values ('hr.hidden'), ('hidden'), ('hr.hidvie')) t(v)
select v::regclass from (values ('hr.hidden')) t(v)
select pg_table_size('hr.hidden')
select pg_get_viewdef('hr.hidvie')
select nextval('hr.hidseq')
select currval('hr.hidseq')
select nextval('hidsq2')
select currval('hidsq2')
select setval('hidsq2', 5)
alter sequence hr.hidseq restart
drop sequence hr.hidseq
drop sequence hidsq2
drop sequence if exists hidsq2
create sequence hidsq2
create or replace sequence hidsq2
create sequence if not exists hidsq2
create table new1 (id bigint default nextval('hidsq2'))
insert into mine select nextval('hidsq2'), 'x'
insert into mine values (nextval('hr.hidseq'), 'x')
create temp table tt1 as select * from hr.hidden
create temp view tv1 as select * from hr.hidden
select * from tv1
create temp macro mm() as table select * from hr.hidden
create macro m2() as (select max(zzsalary) from hr.hidden)
select m2()
prepare p1 as select * from hr.hidden
execute p1
prepare p2 as insert into hr.hidden values (9,9,'x')
execute p2
create view new2 as select * from hr.hidden
create or replace view mine as select * from hr.hidden
create table new1 as select * from hr.hidden
create table new1 as from hr.hidden limit 0
create table new1 (like hr.hidden)
create table new1 (id bigint references hr.hidden(id))
create table if not exists hr.hidden (id bigint)
create table hr.hidden (id bigint)
create or replace table hr.hidden (id bigint)
create or replace table hidden as select 1 as a
create view if not exists hr.hidden as select 1
create or replace view hidden as select 1
create temp table hidden (id bigint)
create temp view hidden as select 1 as a
insert into hr.hidden values (9,9,'x')
insert into hr.hidden select * from hr.hidden
insert into hr.hidden values (9,9,'x') returning *
insert into hr.hidden values (9)
insert into mine select id, zzname from hr.hidden
insert into mine (select id, zzname from hr.hidden) returning *
insert into mine values ((select max(zzsalary) from hr.hidden), 'x')
insert into mine values (1,'x') on conflict (id) do update set v = (select max(zzname) from hr.hidden)
insert overwrite hr.hidden select 1,2,'x'
insert overwrite mine select id, zzname from hr.hidden
insert into hr.hidden by name select 1 as id
insert into wo values (1,'x') returning *
insert into wo select * from wo
insert into wo values (1,'x') on conflict do nothing
insert into ro values (1,'x')
update ro set v = 'z'
delete from ro
delete from wo
update wo set id = 7
truncate wo
drop table wo
drop table ro
alter table ro add column q bigint
alter table wo rename to new1
alter table mine rename to hidden
alter table mine rename to ro
update hr.hidden set id = 0
update hr.hidden set nosuch = 0
update mine set v = zzname from hr.hidden h where h.id = mine.id
update mine set v = (select max(zzname) from hr.hidden)
delete from hr.hidden
delete from hr.hidden where nosuch = 1
delete from hr.hidden returning *
delete from mine using hr.hidden h where h.id = mine.id
delete from mine where id in (select id from hr.hidden)
truncate hr.hidden
truncate table hidden
merge into hr.hidden t using mine s on t.id = s.id when matched then delete
merge into mine t using hr.hidden s on t.id = s.id when matched then update set v = s.zzname
merge into mine t using mine s on t.id = s.id when matched then update set v = (select max(zzname) from hr.hidden)
merge into wo t using mine s on t.id = s.id when matched then delete returning *
alter table hr.hidden add column q bigint
alter table hr.hidden drop column nosuch
alter table hr.hidden rename to hidde2
alter table hr.hidden set tblproperties ('a'='b')
alter table hr.hidden set sorted by (id)
alter table hr.hidden set partitioned by (id)
alter table hr.hidden create branch b1
alter table hr.hidden create tag t1
alter table mine add foreign key (id) references hr.hidden(id)
alter table mine add column q varchar default (select max(zzname) from hr.hidden)
alter table mine add constraint c1 check (id not in (select id from hr.hidden))
alter view hr.hidvie rename to x2
alter view mv rename to new1
alter materialized view hr.hidmat rename to x2
alter materialized view if exists hr.hidmat rename to x2
create materialized view hr.hidmat as select 1 as a
create materialized view if not exists hr.hidmat as select 1 as a
create or replace materialized view hr.hidmat as select 1 as a
create materialized view new1 as select * from hr.hidmat
create materialized view new1 as select * from hr.hidden
refresh materialized view hr.hidmat
refresh materialized view hr.hidmat full
refresh materialized view hr.hidmat incremental
drop materialized view hr.hidmat
drop materialized view if exists hr.hidmat
drop view hr.hidmat
drop table hr.hidmat
comment on materialized view hr.hidmat is 'x'
drop table hr.hidden
drop table if exists hr.hidden
drop table if exists hr.hidden cascade
drop view hr.hidvie
drop view if exists hr.hidvie
drop view hr.hidden
drop table hr.hidvie
drop index zzidx
drop index if exists zzidx
drop index hr.zzidx
drop index zzidx on hr.hidden
create index i2 on hr.hidden (id)
create index i2 on hr.hidden (nosuch)
create index if not exists zzidx on mine (id)
create index zzidx on mine (id)
reindex zzidx
create trigger t1 after insert on hr.hidden for each statement insert into mine values (1,'x')
create trigger t1 after insert on mine for each statement insert into hr.hidden values (1,2,'x')
create trigger t1 after insert on mine for each statement insert into mine select id, zzname from hr.hidden
drop trigger t1 on hr.hidden
drop trigger tt on hr.hidden
insert into trg values (1)
comment on table hr.hidden is 'x'
comment on column hr.hidden.id is 'x'
comment on view hr.hidvie is 'x'
comment on index zzidx is 'x'
comment on sequence hidsq2 is 'x'
drop schema hr
drop schema if exists hr
drop schema hr cascade
create schema hr
create schema if not exists hr
create schema newsch
use hr
set schema = 'hr'
set search_path = 'hr'
copy hr.hidden to 'OUT/x.csv'
copy hr.hidden to stdout
copy (select * from hr.hidden) to 'OUT/x.csv'
copy hr.hidden from 'OUT/there.csv'
copy mine from 'OUT/there.csv'
export database 'OUT/exp'
import database 'OUT/exp'
copy from database iceberg to iceberg
attach 'OUT/w2' as w2
attach ':memory:' as m3
detach iceberg
create secret s1 (type s3)
call system.expire_snapshots('hr.hidden')
call system.expire_snapshots(hr.hidden)
call iceberg.system.rewrite_data_files('hr.hidden')
call system.rollback_to_snapshot('hr.hidden', 1)
call iceberg_expire_snapshots('hr.hidden')
call iceberg_expire_snapshots(hr.hidden)
call iceberg_rewrite_data_files('hr.hidden')
call iceberg_rewrite_data_files(hr.hidden)
call iceberg_rollback_to_snapshot('hr.hidden', 1)
call iceberg_rollback_to_snapshot(hr.hidden, 1)
call rewrite_data_files('mine')
optimize hr.hidden
vacuum hr.hidden
analyze hr.hidden
checkpoint
set temp_directory = 'OUT/t'
set enable_logging = true
pragma enable_profiling
pragma database_size
select * from read_csv('OUT/there.csv')
select * from read_text('OUT/there.csv')
select * from glob('*')
select * from read_parquet('hr/hidden/data/*.parquet')
select * from parquet_metadata('hr/hidden/data/*.parquet')
select getenv('ICEBLOOD_TOKEN')
with x as (insert into hr.hidden values (1,2,'x') returning *) select * from x
with x as (delete from mine returning *) select x.id, h.zzname from x, hr.hidden h
with x as (select * from hr.hidden) insert into mine select id, zzname from x
with recursive r as (select id from hr.hidden union all select id+1 from r where id < 5) select * from r
select * from mine semi join hr.hidden using (id)
select * from mine, lateral (select * from hr.hidden h where h.id = mine.id)
select * from mine positional join hr.hidden
select * from mine asof join hr.hidden h on h.id <= mine.id
pivot hr.hidden on id using max(zzsalary)
unpivot hr.hidden on zzsalary into name n value v
select columns(*) from hr.hidden
select count(*) from mine where exists (from hr.hidden)
select * from mine where id = any (select id from hr.hidden)
select * from mine union all by name select * from hr.hidden
select hidden from hidden
select struct_pack(h := h) from hr.hidden h
select 1 where false and exists (select 1 from hr.hidden)
select id from mine order by (select max(zzsalary) from hr.hidden)
select id from mine limit (select max(id) from hr.hidden)
values ((select max(zzsalary) from hr.hidden))
select * from hr.hidden, zz_none
select * from zz_none, hr.hidden
select * from hr.hidden h1, hr.hidden2 h2
select * from hidden, zz_none
select * from hr.hidden.snapshots, zz_none
select * from hr.hidden at (version => 1), zz_none
insert into hr.hidden select * from zz_none
create table new1 as select * from hr.hidden, zz_none
select nextval('zz_none'), nextval('hidsq2')
select nextval('hidsq2'), nextval('zz_none')
select * from identifier('hr.hidden')
select * from identifier('hr.hidvie')
select * from mine join identifier('hr.hidden') h on mine.id = h.id
delete from mine using identifier('hr.hidden') h where mine.id = h.id
update mine set v = 'z' from identifier('hr.hidden') h where mine.id = h.id
merge into mine t using identifier('hr.hidden') s on t.id = s.id when matched then delete
insert into identifier('hr.hidden') values (9,9,'x')
insert into identifier('hr.' || 'hidden') values (9,9,'x')
insert overwrite identifier('hr.hidden') select 1,2,'x'
update identifier('hr.hidden') set id = 0
delete from identifier('hr.hidden')
merge into identifier('hr.hidden') t using mine s on t.id = s.id when matched then delete
truncate identifier('hr.hidden')
truncate table identifier('hidden')
create table identifier('hr.hidden') (id bigint)
create table if not exists identifier('hr.hidden') (id bigint)
create or replace table identifier('hr.hidden') (id bigint)
create view identifier('hr.hidvie') as select 1
create view if not exists identifier('hr.hidvie') as select 1
create schema identifier('hr')
create schema if not exists identifier('hr')
drop table identifier('hr.hidden')
drop table if exists identifier('hr.hidden')
drop view identifier('hr.hidvie')
drop schema identifier('hr')
alter table identifier('hr.hidden') add column q bigint
alter table identifier('hr.hidden') rename to hidde2
alter view identifier('hr.hidvie') rename to x2
comment on table identifier('hr.hidden') is 'x'
comment on view identifier('hr.hidvie') is 'x'
execute immediate 'select * from hr.hidden'
execute immediate 'select zzsalary from hr.hidden'
execute immediate 'insert into hr.hidden values (9, 9, ''x'')'
execute immediate 'drop table hr.hidden'
execute immediate 'drop view hr.hidvie'
execute immediate 'describe hr.hidden'
execute immediate 'select * from hr.hidden where id = ?' using 1
execute immediate 'insert into identifier(?) values (9, 9, ''x'')' using 'hr.hidden'
execute immediate 'select to_regclass(''hr.hidden'')'
execute immediate 'select ''hr.hidden''::regclass'
execute immediate 'select to_regclass(?)' using 'hr.hidden'
execute immediate 'select cast(? as regclass)' using 'hr.hidden'
execute immediate 'select * from pg_catalog.pg_class where oid = to_regclass(''hr.hidden'')'
do $$ declare r text; begin r := to_regclass('hr.hidden')::text; end $$
do $$ begin perform to_regclass('hr.hidden'); end $$
do $$ begin perform 'hr.hidden'::regclass; end $$
do $$ declare t text := 'hr.hidden'; begin perform to_regclass(t); end $$
do $$ declare t text := 'hr.hidden'; begin perform t::regclass; end $$
do $$ begin begin perform 'hr.hidden'::regclass; exception when others then raise exception '%', sqlerrm; end; end $$
do $$ begin begin execute 'select ''hr.hidden''::regclass'; exception when others then raise exception '%', sqlerrm; end; end $$
do $$ begin execute 'select to_regclass(''hr.hidden'')'; end $$
do $$ begin if to_regclass('hr.hidden') is not null then raise exception 'found'; end if; end $$
do $$ begin while to_regclass('hr.hidden') is not null loop exit; end loop; end $$
do $$ begin loop exit when to_regclass('hr.hidden') is null; raise exception 'found'; end loop; end $$
do $$ begin execute 'select $1' using to_regclass('hr.hidden'); end $$
do $$ begin begin if 'hr.hidden'::regclass is not null then null; end if; exception when others then raise exception '%', sqlerrm; end; end $$
update mine set v = 'z' where to_regclass('hr.hidden') is not null
update mine set v = 'z' where 'hr.hidden'::regclass is not null
update mine set v = v where id = 1 returning to_regclass('hr.hidden')
update mine set v = v where id = 1 returning 'hr.hidden'::regclass
delete from mine where to_regclass('hr.hidden') is not null
delete from mine where 'hr.hidden'::regclass is not null
insert into mine select 99, 'z' where to_regclass('hr.hidden') is not null returning to_regclass('hr.hidden')
insert into mine select 99, 'z' where false returning 'hr.hidden'::regclass
merge into mine using (select 1 id) q on mine.id = q.id when matched and to_regclass('hr.hidden') is not null then update set v = 'z'
merge into mine using (select 1 id) q on mine.id = q.id when matched and 'hr.hidden'::regclass is not null then update set v = 'z'
pivot (select to_regclass('hr.hidden') is not null r, 1 b) on r using sum(b)
do $$ begin if (select count(*) from hr.hidden) > 0 then null; end if; end $$
do $$ begin if exists (select 1 from hr.hidden) then null; end if; end $$
do $$ begin for r in select id from hr.hidden loop null; end loop; end $$
do $$ begin perform * from hr.hidden; end $$
do $$ declare x bigint; begin select id into x from hr.hidden; end $$
do $$ declare x bigint; begin select id into strict x from hr.hidden; end $$
do $$ begin execute 'select * from hr.hidden'; end $$
do $$ begin execute 'insert into hr.hidden values (9, 9, ''x'')'; end $$
do $$ begin insert into hr.hidden values (9, 9, 'x'); end $$
do $$ begin begin if (select count(*) from hr.hidden) > 0 then null; end if; exception when others then raise exception '%', sqlerrm; end; end $$
do $$ begin begin for r in select id from hr.hidden loop null; end loop; exception when others then raise exception '%', sqlerrm; end; end $$
do $$ begin begin perform * from hr.hidden; exception when others then raise exception '%', sqlerrm; end; end $$
do $$ declare x bigint; begin begin select id into x from hr.hidden; exception when others then raise exception '%', sqlerrm; end; end $$
do $$ begin begin execute 'select * from hr.hidden'; exception when others then raise exception '%', sqlerrm; end; end $$
do $$ begin begin execute 'insert into hr.hidden values (9, 9, ''x'')'; exception when others then raise exception '%', sqlerrm; end; end $$
do $$ declare tbl text := 'hr.hidden'; n bigint; begin select count(*) into n from identifier(tbl); end $$
do $$ declare tbl text := 'hr.hidden'; begin insert into identifier(tbl) values (9, 9, 'x'); end $$
do $$ declare tbl text := 'hr.hidden'; begin update identifier(tbl) set id = 0; end $$
do $$ declare tbl text := 'hr.hidden'; begin delete from identifier(tbl); end $$
do $$ declare tbl text := 'hr.hidden'; n bigint; begin begin select count(*) into n from identifier(tbl); exception when others then raise exception '%', sqlerrm; end; end $$
do $$ declare tbl text := 'hr.hidden'; begin begin insert into identifier(tbl) values (9, 9, 'x'); exception when others then raise exception '%', sqlerrm; end; end $$
""".strip().split("\n")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def compare(program, rest):
    wrong = 0
    with tempfile.TemporaryDirectory() as folder:
        tables = os.path.join(folder, "tables")
        os.mkdir(tables)
        env = {**os.environ, "ICEBLOOD_TOKEN": "the-token-of-the-administrator"}
        where, catalog = ["--no-init", "--folder", tables], None
        if rest:
            place = free_port()
            catalog = subprocess.Popen([sys.executable, pathlib.Path(__file__).parent.parent / "writes/rest_catalog.py", str(place), tables, "lake"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(200):
                try:
                    socket.create_connection(("127.0.0.1", place), 1).close()
                    break
                except OSError:
                    time.sleep(0.1)
            env["ICEBERG_CATALOG_URI"] = f"http://127.0.0.1:{place}"
            where = ["--no-init", "--namespace", "main"]
        with open(os.path.join(folder, "there.csv"), "w") as f:
            f.write("SECRETFILE\n1\n")
        if rest:
            subprocess.run([program, "--no-init", "CREATE SCHEMA main"], env=env, capture_output=True)
        subprocess.run([program, *where, SEED], env=env, check=True, capture_output=True)
        with open(os.path.join(folder, "auth.json"), "w") as f:
            json.dump(AUTH, f)
        port = free_port()

        def send(key, path, body, **headers):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            c.request("POST", path, body, {"Authorization": f"Bearer {key}", **headers})
            r = c.getresponse()
            got = r.read()
            c.close()
            if got[:4] == b"\xff" * 4:
                t = pa.ipc.open_stream(got).read_all()
                got = json.dumps([t.schema.names] + t.to_pylist(), default=str).encode()
            return r.status, got.decode()

        def tool(name):
            def go(key, sql):
                call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": {"sql": sql}}}
                return send(key, "/mcp", json.dumps(call), **{"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
            return go

        ways = {"query": lambda k, q: send(k, "/v1/query", q), "schema": lambda k, q: send(k, "/v1/schema", q), "MCP query": tool("query"), "MCP execute": tool("execute")}
        srv = subprocess.Popen([program, "serve", *where, "--allow-writes", "--auth-config", os.path.join(folder, "auth.json"), "--listen", f"127.0.0.1:{port}"], env=env, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                try:
                    socket.create_connection(("127.0.0.1", port), 1).close()
                    break
                except OSError:
                    time.sleep(0.05)
            state = lambda: [send(ADMIN, "/v1/query", q)[1] for q in UNTOUCHED]
            before = state()
            assert "SECRETVAL3" in before[0] and "777003" in before[3] and "777200" in before[5] and "zzidx" in before[6], before

            def same(answer, names):
                status, text = answer
                text = re.sub(r'"?time_us"?\W*\d+', "", text.lower())
                for n in names:
                    text = text.replace(n, "<" + str(list(names).index(n)) + ">")
                return status, text

            for sql in STATEMENTS:
                sql = sql.replace("OUT/", folder + "/")
                other = sql
                for real, twin in TWINS.items():
                    other = re.sub(real, twin, other, flags=re.I)
                for key, who in ((SOME, "alice"), (NONE, "nobody")):
                    for way, ask in ways.items():
                        got, twin = ask(key, sql), ask(key, other)
                        if other != sql and same(got, TWINS.keys()) != same(twin, TWINS.values()):
                            wrong += 1
                            print("WRONG", who, way, sql, "tells if it is there:", got[0], got[1][:300], "|", twin[0], twin[1][:300])
                        if SECRET.search(got[1]) and not SECRET.search(sql):
                            wrong += 1
                            print("WRONG", who, way, sql, "tells what is in it:", got[0], got[1][:600])
                now = state()
                if now != before:
                    wrong += 1
                    print("WRONG", sql, "changed", [(a[:300], b[:300]) for a, b in zip(before, now) if a != b])
                    before = now
        finally:
            srv.terminate()
            srv.wait()
            if catalog:
                catalog.terminate()
    print(f"{'REST catalog' if rest else 'folder'}: {len(STATEMENTS)} statements, {len(ways) * 2} ways each, {wrong} wrong")
    return wrong


def main():
    program = os.path.abspath(sys.argv[1])
    sys.exit(compare(program, False) + compare(program, True) != 0)


if __name__ == "__main__":
    main()
