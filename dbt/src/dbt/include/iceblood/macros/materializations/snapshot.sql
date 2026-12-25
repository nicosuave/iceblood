{# The materialization and its MERGE are dbt's own. #}
{% macro iceblood__post_snapshot(staging_relation) %}
  {% do iceblood__drop_staging(staging_relation) %}
{% endmacro %}
