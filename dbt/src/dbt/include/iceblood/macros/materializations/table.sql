{# ---- Configs of a table ---- #}

{% macro iceblood__sorted_by() %}
  {{ return(adapter.config_list('sorted_by', config.get('sorted_by') or config.get('sort_by'))) }}
{% endmacro %}

{% macro iceblood__order_by() %}
  {%- set keys = iceblood__sorted_by() -%}
  {{ return('order by ' ~ keys | join(', ') if keys else '') }}
{% endmacro %}

{% macro iceblood__table_options() %}
  {%- set out = [] -%}
  {%- set partitions = adapter.config_list('partitioned_by', config.get('partitioned_by') or config.get('partition_by')) -%}
  {%- if partitions -%}
    {%- do out.append('partitioned by (' ~ partitions | join(', ') ~ ')') -%}
  {%- endif -%}
  {%- set properties = config.get('table_properties') or {} -%}
  {%- if properties is not mapping -%}
    {%- do exceptions.raise_compiler_error('`table_properties` has to be a mapping of names to values') -%}
  {%- endif -%}
  {%- if properties -%}
    {%- set pairs = [] -%}
    {%- for name, value in properties.items() -%}
      {%- do pairs.append(adapter.literal(name | string) ~ ' = ' ~ adapter.literal((value | string | lower) if value is boolean else value | string)) -%}
    {%- endfor -%}
    {%- do out.append('with (' ~ pairs | join(', ') ~ ')') -%}
  {%- endif -%}
  {{ return(out | join(' ')) }}
{% endmacro %}

{# ---- CREATE TABLE ---- #}

{% macro iceblood__create_table_as(temporary, relation, sql) -%}
  {%- set header = config.get('sql_header') -%}
  {{ header if header is not none }}
  {% if temporary -%}
    create or replace {{ 'temporary' if adapter.has_temp_tables() }} table {{ relation }} as (
      {{ sql }}
    )
  {%- elif config.get('contract').enforced -%}
    {{ get_assert_columns_equivalent(sql) }}
    create or replace table {{ relation }} {{ get_table_columns_and_constraints() }} {{ iceblood__table_options() }};
    insert into {{ relation }} ({{ adapter.dispatch('get_column_names', 'dbt')() }})
    {{ get_select_subquery(sql) }}
    {{ iceblood__order_by() }}
  {%- else -%}
    create or replace table {{ relation }} {{ iceblood__table_options() }} as (
      {%- if iceblood__sorted_by() %}
      select * from (
        {{ sql }}
      ) as model_subq
      {{ iceblood__order_by() }}
      {%- else %}
      {{ sql }}
      {%- endif %}
    )
  {%- endif %}
{%- endmacro %}

{# Replaces whatever `existing_relation` is by a table with the rows of `sql`. Readers see the old table until the new one is complete. #}
{% macro iceblood__build_table(existing_relation, target_relation, sql) %}
  {% set staging = none %}
  {% if existing_relation is not none and not existing_relation.is_table %}
    {#- CREATE OR REPLACE TABLE doesn't replace a view. The rows come first, so the view is only gone while they are copied. -#}
    {% set staging = iceblood__staging_relation(target_relation) %}
    {% do run_query(iceblood__create_table_as(True, staging, sql)) %}
    {% do adapter.drop_relation(existing_relation) %}
    {% set sql = 'select * from ' ~ staging %}
  {% endif %}

  {% set create_sql = iceblood__create_table_as(False, target_relation, sql) %}
  {% do iceblood__begin_if(config.get('contract').enforced or iceblood__persists_docs()) %}
  {% call statement('main') %}
    {{ create_sql }}
  {% endcall %}
  {% do persist_docs(target_relation, model) %}
  {% do adapter.commit() %}

  {% if iceblood__sorted_by() %}
    {% do run_query('alter table ' ~ target_relation ~ ' write ordered by ' ~ iceblood__sorted_by() | join(', ')) %}
  {% endif %}
  {% if staging is not none %}
    {% do iceblood__drop_staging(staging) %}
  {% endif %}
{% endmacro %}

{% macro iceblood__persists_docs() %}
  {{ return(config.persist_relation_docs() or config.persist_column_docs()) }}
{% endmacro %}

{% macro iceblood__begin_if(needed) %}
  {% if needed %}{% do adapter.begin_transaction() %}{% endif %}
{% endmacro %}

{% macro iceblood__staging_relation(target_relation) %}
  {{ return(make_temp_relation(target_relation)) }}
{% endmacro %}

{# Not through `adapter.drop_relation`, whose cache doesn't know it. #}
{% macro iceblood__drop_staging(relation) %}
  {% do run_query('drop table if exists ' ~ relation) %}
{% endmacro %}

{% materialization table, adapter='iceblood' %}
  {% set existing_relation = load_cached_relation(this) %}
  {% set target_relation = this.incorporate(type='table') %}
  {% do apply_grants(target_relation, config.get('grants')) %}

  {{ run_hooks(pre_hooks, inside_transaction=False) }}
  {{ run_hooks(pre_hooks, inside_transaction=True) }}
  {% do iceblood__build_table(existing_relation, target_relation, sql) %}
  {{ run_hooks(post_hooks, inside_transaction=True) }}
  {{ run_hooks(post_hooks, inside_transaction=False) }}

  {{ return({'relations': [target_relation]}) }}
{% endmaterialization %}
