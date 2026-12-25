{% macro iceblood__create_view_as(relation, sql) -%}
  {%- if config.get('contract').enforced -%}
    {{ get_assert_columns_equivalent(sql) }}
  {%- endif -%}
  {%- set header = config.get('sql_header') -%}
  {{ header if header is not none }}
  create or replace view {{ relation }} as (
    {{ sql }}
  )
{%- endmacro %}

{% materialization view, adapter='iceblood' %}
  {% set existing_relation = load_cached_relation(this) %}
  {% set target_relation = this.incorporate(type='view') %}
  {% do apply_grants(target_relation, config.get('grants')) %}

  {{ run_hooks(pre_hooks, inside_transaction=False) }}
  {{ run_hooks(pre_hooks, inside_transaction=True) }}

  {% set create_sql = iceblood__create_view_as(target_relation, sql) %}
  {% if existing_relation is not none and not existing_relation.is_view %}
    {#- CREATE OR REPLACE VIEW doesn't replace a table, so make sure that the query is right before that is gone. -#}
    {% do adapter.get_columns_in_relation(adapter.query_relation(sql)) %}
    {% do adapter.drop_relation(existing_relation) %}
  {% endif %}
  {% call statement('main') %}
    {{ create_sql }}
  {% endcall %}
  {% do persist_docs(target_relation, model) %}

  {{ run_hooks(post_hooks, inside_transaction=True) }}
  {{ run_hooks(post_hooks, inside_transaction=False) }}

  {{ return({'relations': [target_relation]}) }}
{% endmaterialization %}
