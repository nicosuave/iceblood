{% macro iceblood__get_catalog(information_schema, schemas) %}
  {% if not schemas %}
    {{ return(iceblood__catalog_of(information_schema, 'false')) }}
  {% endif %}
  {% set names = [] %}
  {% for schema in schemas %}{% do names.append(adapter.literal(schema)) %}{% endfor %}
  {{ return(iceblood__catalog_of(information_schema, 'schema_name in (' ~ names | join(', ') ~ ')')) }}
{% endmacro %}

{% macro iceblood__get_catalog_relations(information_schema, relations) %}
  {% set wanted = {} %}
  {% for relation in relations %}
    {% do wanted.setdefault(relation.schema, []).append(adapter.literal(relation.identifier)) %}
  {% endfor %}
  {% set conditions = [] %}
  {% for schema, names in wanted.items() %}
    {% do conditions.append('(schema_name = ' ~ adapter.literal(schema) ~ ' and relation_name in (' ~ names | join(', ') ~ '))') %}
  {% endfor %}
  {{ return(iceblood__catalog_of(information_schema, conditions | join(' or ') if conditions else 'false')) }}
{% endmacro %}

{% macro iceblood__catalog_of(information_schema, condition) %}
  {% set database = adapter.literal(information_schema.database) %}
  {% set sql %}
    with relations as (
      select schema_name, table_name as relation_name, 'BASE TABLE' as kind, comment, estimated_size as rows
      from duckdb_tables()
      where database_name = {{ database }} and ({{ condition | replace('relation_name', 'table_name') }})
      union all
      select schema_name, view_name, 'VIEW', comment, null
      from duckdb_views()
      where database_name = {{ database }} and ({{ condition | replace('relation_name', 'view_name') }})
    ),
    columns as (
      select schema_name, table_name as relation_name, column_name, column_index, data_type, comment
      from duckdb_columns()
      where database_name = {{ database }} and ({{ condition | replace('relation_name', 'table_name') }})
    )
    select
      {{ database }} as table_database,
      r.schema_name as table_schema,
      r.relation_name as table_name,
      r.kind as table_type,
      r.comment as table_comment,
      c.column_name,
      c.column_index,
      c.data_type as column_type,
      c.comment as column_comment,
      null as table_owner,
      'Rows' as "stats:row_count:label",
      r.rows as "stats:row_count:value",
      'Rows in the current snapshot' as "stats:row_count:description",
      r.rows is not null as "stats:row_count:include"
    from relations r
    join columns c on c.schema_name = r.schema_name and c.relation_name = r.relation_name
    order by table_schema, table_name, column_index
  {% endset %}
  {{ return(run_query(sql)) }}
{% endmacro %}

{# The last commit that changed rows, so not a compaction. #}
{% macro iceblood__get_relation_last_modified(information_schema, relations) %}
  {% call statement('last_modified', fetch_result=True) %}
    {% for relation in relations %}
      select
        {{ adapter.literal(relation.schema) }} as schema,
        {{ adapter.literal(relation.identifier) }} as identifier,
        max(committed_at) as last_modified,
        {{ current_timestamp() }} as snapshotted_at
      from {{ relation }}.snapshots
      where operation <> 'replace'
      {{ 'union all' if not loop.last }}
    {% endfor %}
  {% endcall %}
  {{ return(load_result('last_modified')) }}
{% endmacro %}
