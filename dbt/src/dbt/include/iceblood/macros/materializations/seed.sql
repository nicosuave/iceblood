{% materialization seed, adapter='iceblood' %}
  {% set existing_relation = load_cached_relation(this) %}
  {% set target_relation = this.incorporate(type='table') %}
  {% do apply_grants(target_relation, config.get('grants')) %}
  {% if existing_relation is not none and not existing_relation.is_table %}
    {% do exceptions.raise_compiler_error("Cannot seed to '" ~ existing_relation ~ "', it is a view") %}
  {% endif %}
  {% set rows = load_agate_table() %}
  {% do store_result('agate_table', response='OK', agate_table=rows) %}

  {{ run_hooks(pre_hooks, inside_transaction=False) }}
  {{ run_hooks(pre_hooks, inside_transaction=True) }}

  {% do adapter.begin_transaction() %}
  {% set create_sql = create_csv_table(model, rows) %}
  {% set insert_sql = load_csv_rows(model, rows) %}
  {% set count = rows.rows | length %}
  {% call noop_statement('main', 'INSERT ' ~ count, 'INSERT', count) %}
    {{ get_csv_sql(create_sql, insert_sql) }}
  {% endcall %}
  {% do persist_docs(target_relation, model) %}
  {% do adapter.commit() %}

  {{ run_hooks(post_hooks, inside_transaction=True) }}
  {{ run_hooks(post_hooks, inside_transaction=False) }}

  {{ return({'relations': [target_relation]}) }}
{% endmaterialization %}

{% macro iceblood__create_csv_table(model, agate_table) %}
  {% set types = model['config'].get('column_types', {}) %}
  {% set quote = model['config'].get('quote_columns', none) %}
  {% set columns = [] %}
  {% for name in agate_table.column_names %}
    {% do columns.append(adapter.quote_seed_column(name | string, quote) ~ ' ' ~ types.get(name, adapter.convert_type(agate_table, loop.index0))) %}
  {% endfor %}
  {% set sql = 'create or replace table ' ~ this ~ ' (' ~ columns | join(', ') ~ ') ' ~ iceblood__table_options() %}
  {% do run_query(sql) %}
  {{ return(sql) }}
{% endmacro %}

{# Returns the first statement, for the compiled files. #}
{% macro iceblood__load_csv_rows(model, agate_table) %}
  {% set head = 'insert into ' ~ this ~ ' (' ~ get_seed_column_quoted_csv(model, agate_table.column_names) ~ ') values\n' %}
  {% set sent = [] %}
  {% for chunk in agate_table.rows | batch(get_batch_size()) %}
    {% set lines = [] %}
    {% for row in chunk %}
      {% do lines.append(adapter.seed_row(row)) %}
    {% endfor %}
    {% set sql = head ~ lines | join(',\n') %}
    {% do adapter.add_query(sql, abridge_sql_log=True) %}
    {% if not sent %}{% do sent.append(sql) %}{% endif %}
  {% endfor %}
  {{ return(sent[0] if sent else '') }}
{% endmacro %}
