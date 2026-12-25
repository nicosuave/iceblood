{% materialization incremental, adapter='iceblood' %}
  {% set existing_relation = load_cached_relation(this) %}
  {% set target_relation = this.incorporate(type='table') %}
  {% do apply_grants(target_relation, config.get('grants')) %}

  {% set on_schema_change = incremental_validate_on_schema_change(config.get('on_schema_change'), default='ignore') %}
  {% set strategy = config.get('incremental_strategy') or 'default' %}
  {% set strategy_macro = adapter.get_incremental_strategy_macro(context, strategy) %}

  {{ run_hooks(pre_hooks, inside_transaction=False) }}
  {{ run_hooks(pre_hooks, inside_transaction=True) }}

  {% if existing_relation is none or not existing_relation.is_table or should_full_refresh() %}
    {% do iceblood__build_table(existing_relation, target_relation, sql) %}
  {% else %}
    {% do iceblood__apply_increment(target_relation, sql, strategy, strategy_macro, on_schema_change) %}
  {% endif %}

  {{ run_hooks(post_hooks, inside_transaction=True) }}
  {{ run_hooks(post_hooks, inside_transaction=False) }}

  {{ return({'relations': [target_relation]}) }}
{% endmaterialization %}

{% macro iceblood__apply_increment(target_relation, sql, strategy, strategy_macro, on_schema_change) %}
  {#- One statement that reads the new rows once needs no copy of them. Anything else could change what the model's query returns, since
      that can read the target. -#}
  {% set header = config.get('sql_header') %}
  {% set direct = strategy in ['default', 'append', 'merge'] and on_schema_change in ['ignore', 'fail'] %}
  {% if direct %}
    {% if header is not none %}{% do run_query(header) %}{% endif %}
    {% set source = adapter.query_relation(sql) %}
  {% else %}
    {% set source = iceblood__staging_relation(target_relation) %}
    {% do run_query(iceblood__create_table_as(True, source, sql)) %}
  {% endif %}

  {% do iceblood__begin_if(not direct or iceblood__persists_docs()) %}
  {% set columns = process_schema_changes(on_schema_change, source, target_relation) or adapter.get_columns_in_relation(target_relation) %}
  {% set increment_sql = strategy_macro({
      'target_relation': target_relation,
      'temp_relation': source,
      'unique_key': config.get('unique_key'),
      'dest_columns': columns,
      'incremental_predicates': config.get('predicates') or config.get('incremental_predicates')
  }) %}
  {% call statement('main') %}
    {{ increment_sql }}
  {% endcall %}
  {% do persist_docs(target_relation, model) %}
  {% do adapter.commit() %}

  {% if not direct %}
    {% do iceblood__drop_staging(source) %}
  {% endif %}
{% endmacro %}

{% macro iceblood__get_incremental_default_sql(arg_dict) %}
  {% if arg_dict['unique_key'] %}
    {{ return(get_incremental_merge_sql(arg_dict)) }}
  {% endif %}
  {{ return(get_incremental_append_sql(arg_dict)) }}
{% endmacro %}

{% macro iceblood__get_incremental_append_sql(arg_dict) %}
  {{ return(iceblood__insert_sql(arg_dict)) }}
{% endmacro %}

{% macro iceblood__get_incremental_delete_insert_sql(arg_dict) %}
  {% set keys = arg_dict['unique_key'] %}
  {% if not keys %}
    {% do exceptions.raise_compiler_error('the delete+insert strategy needs a `unique_key`') %}
  {% endif %}
  {% set keys = ([keys] if keys is string else keys) | join(', ') %}
  {% set sql %}
    delete from {{ arg_dict['target_relation'] }} as DBT_INTERNAL_DEST
    where ({{ keys }}) in (select {{ keys }} from {{ arg_dict['temp_relation'] }} as DBT_INTERNAL_SOURCE)
    {%- for predicate in arg_dict['incremental_predicates'] or [] %}
      and ({{ predicate }})
    {%- endfor %};
    {{ iceblood__insert_sql(arg_dict) }}
  {% endset %}
  {{ return(sql) }}
{% endmacro %}

{% macro iceblood__get_incremental_microbatch_sql(arg_dict) %}
  {% set event_time = config.get('event_time') %}
  {% set start, end = model.batch.event_time_start, model.batch.event_time_end %}
  {% set range = event_time ~ " >= '" ~ start ~ "' and " ~ event_time ~ " < '" ~ end ~ "'" %}
  {% set sql %}
    delete from {{ arg_dict['target_relation'] }} as DBT_INTERNAL_DEST
    where {{ range }}
    {%- for predicate in arg_dict['incremental_predicates'] or [] %}
      and ({{ predicate }})
    {%- endfor %};
    {{ iceblood__insert_sql(arg_dict) }}
  {% endset %}
  {{ return(sql) }}
{% endmacro %}

{% macro iceblood__insert_sql(arg_dict) %}
  {%- set columns = get_quoted_csv(arg_dict['dest_columns'] | map(attribute='name')) -%}
  insert into {{ arg_dict['target_relation'] }} ({{ columns }})
  select {{ columns }}
  from {{ arg_dict['temp_relation'] }} as DBT_INTERNAL_SOURCE
  {{ iceblood__order_by() }}
{% endmacro %}
