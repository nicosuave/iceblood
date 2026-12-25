{# ---- Schemas and relations ---- #}

{% macro iceblood__list_schemas(database) %}
  {{ return(run_query("select schema_name from information_schema.schemata where catalog_name = " ~ adapter.literal(database))) }}
{% endmacro %}

{% macro iceblood__check_schema_exists(information_schema, schema) %}
  {% set sql %}
    select count(*) from information_schema.schemata
    where catalog_name = {{ adapter.literal(information_schema.database) }} and schema_name = {{ adapter.literal(schema) }}
  {% endset %}
  {{ return(run_query(sql)) }}
{% endmacro %}

{% macro iceblood__list_relations_without_caching(schema_relation) %}
  {% set sql %}
    select table_catalog, table_name, table_schema, case table_type when 'VIEW' then 'view' else 'table' end
    from information_schema.tables
    where table_catalog = {{ adapter.literal(schema_relation.database) }} and table_schema = {{ adapter.literal(schema_relation.schema) }}
  {% endset %}
  {{ return(run_query(sql)) }}
{% endmacro %}

{% macro iceblood__drop_schema(relation) %}
  {% call statement('drop_schema') %}
    drop schema if exists {{ relation.without_identifier() }} cascade
  {% endcall %}
{% endmacro %}

{% macro iceblood__drop_relation(relation) %}
  {% call statement('drop_relation') %}
    drop {{ relation.type }} if exists {{ relation }}
  {% endcall %}
{% endmacro %}

{% macro iceblood__rename_relation(from_relation, to_relation) %}
  {% call statement('rename_relation') %}
    alter {{ from_relation.type or 'table' }} {{ from_relation }} rename to {{ adapter.quote(to_relation.identifier) }}
  {% endcall %}
{% endmacro %}

{% macro iceblood__make_temp_relation(base_relation, suffix) %}
  {#- A temporary table has neither schema nor database. A server has none, so there it is a table next to the target. -#}
  {% set path = {'identifier': base_relation.identifier ~ suffix} %}
  {% if adapter.has_temp_tables() %}
    {% do path.update({'database': none, 'schema': none}) %}
  {% endif %}
  {{ return(base_relation.incorporate(path=path, type='table')) }}
{% endmacro %}

{# ---- Columns ---- #}

{% macro iceblood__get_columns_in_relation(relation) %}
  {{ return(sql_convert_columns_in_relation(run_query('select column_name, column_type from (describe select * from ' ~ relation ~ ')'))) }}
{% endmacro %}

{% macro iceblood__get_empty_subquery_sql(select_sql, select_sql_header=none) %}
  {#- The query goes into DESCRIBE, so the header is run by itself. -#}
  {% if select_sql_header is not none %}
    {% do run_query(select_sql_header) %}
  {% endif %}
  select * from (
    {{ select_sql }}
  ) as __dbt_sbq
  where false
  limit 0
{% endmacro %}

{% macro iceblood__alter_relation_add_remove_columns(relation, add_columns, remove_columns) %}
  {% for column in add_columns or [] %}
    {% do run_query('alter table ' ~ relation.render() ~ ' add column ' ~ column.quoted ~ ' ' ~ column.data_type) %}
  {% endfor %}
  {% for column in remove_columns or [] %}
    {% do run_query('alter table ' ~ relation.render() ~ ' drop column ' ~ column.quoted) %}
  {% endfor %}
{% endmacro %}

{% macro iceblood__alter_column_type(relation, column_name, new_column_type) %}
  {% do run_query('alter table ' ~ relation.render() ~ ' alter column ' ~ adapter.quote(column_name) ~ ' type ' ~ new_column_type) %}
{% endmacro %}

{# ---- Comments ---- #}

{% macro iceblood__alter_relation_comment(relation, comment) %}
  comment on {{ relation.type }} {{ relation.render() }} is {{ adapter.literal(comment) }}
{% endmacro %}

{% macro iceblood__alter_column_comment(relation, column_dict) %}
  {% set existing = adapter.get_columns_in_relation(relation) | map(attribute='name') | list %}
  {% for name in column_dict if name in existing or (not column_dict[name]['quote'] and name | lower in existing | map('lower') | list) %}
    comment on column {{ relation.render() }}.{{ adapter.quote(name) if column_dict[name]['quote'] else name }} is {{ adapter.literal(column_dict[name]['description']) }};
  {% endfor %}
{% endmacro %}

{# ---- Permissions ---- #}

{% macro iceblood__apply_grants(relation, grant_config, should_revoke=True) %}
  {% if grant_config %}
    {% do exceptions.raise_compiler_error('iceblood has no `grants`: permissions on ' ~ relation ~ ' belong to the Iceberg catalog') %}
  {% endif %}
{% endmacro %}

{# ---- Time ---- #}

{% macro iceblood__current_timestamp() -%}
  now()
{%- endmacro %}

{% macro iceblood__snapshot_get_time() -%}
  (now() at time zone 'UTC')
{%- endmacro %}

{% macro iceblood__snapshot_string_as_time(timestamp) %}
  {{ return("'" ~ timestamp ~ "'::timestamp") }}
{% endmacro %}

{# ---- Hooks ---- #}

{# dbt's own version sends `commit;` before the first hook outside of a transaction, which is an error where none is open. #}
{% macro run_hooks(hooks, inside_transaction=True) %}
  {% for hook in hooks | selectattr('transaction', 'equalto', inside_transaction) %}
    {% set rendered = render(hook.get('sql')) | trim %}
    {% if rendered %}
      {% call statement(auto_begin=inside_transaction) %}
        {{ rendered }}
      {% endcall %}
    {% endif %}
  {% endfor %}
{% endmacro %}
