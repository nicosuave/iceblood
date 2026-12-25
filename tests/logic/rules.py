"""Which failures are refusals of something that iceblood doesn't have on purpose. Everything else is a failure of iceblood: a rule here
needs a reason, not only a wish for fewer failures. SQL that iceblood merely lacks stays an error."""

import re

PLAN = "the text of DuckDB's plans"
STORAGE = "DuckDB's own files and storage"
OPTION = "an option of DuckDB's"
INTERNAL = "a function that shows or tests DuckDB's inside"
TYPE = "a column type that Iceberg doesn't have"
CONSTRAINT = "constraints and indexes, which Iceberg tables don't have"
STATE = "the exported states of aggregates, a format of DuckDB's"
EXTENSION = "DuckDB's extensions"

# (reason, pattern for the message, pattern for the SQL); the first match counts.
RULES = [
    (PLAN, None, r"\A\s*explain\b"),
    (OPTION, r"not supported yet: the option|there is no option called|this setting isn't supported", None),
    (OPTION, r"there is no option called|there is no pragma", None),
    (OPTION, None, r"\A\s*(?:set|reset)\s+\"?(?:profiling_renderer_settings|tracked_metrics)"),
    (STORAGE, r"found `checkpoint`|found `vacuum`|found `(?:force|export|import)` where a statement", None),
    (STORAGE, None, r"\A\s*(?:force\s+)?checkpoint\b|\A\s*(?:export|import)\s+database\b"),
    (STORAGE, r"give the catalog's address|secrets of that TYPE", r"\battach\b|\bsecret\b"),
    (STORAGE, r"no such (?:table )?function|there is no (?:table )?function|there is no procedure", r"\b(?:pragma_storage_info|pragma_database_size|"
     r"pragma_metadata_info|duckdb_memory|duckdb_temporary_files|read_duckdb|checkpoint|force_checkpoint|write_log|vector_type|stats|"
     r"duckdb_logs\w*|parse_duckdb_log_message|enable_logging|disable_logging|truncate_duckdb_logs|duckdb_log_contexts|"
     r"duckdb_external_file_cache|enable_profiling|disable_profiling|storage_info)\s*\("),
    (STORAGE, r"found `using` where", r"\busing\s+compression\b"),
    (INTERNAL, r"there is no (?:table )?function|there is no procedure", r"\b(?:__internal_\w+|test_all_types|test_vector_types|sleep_ms|json_\w*serialize\w*|"
     r"\w*external_resource\w*|duckdb_optimizers|duckdb_approx_database_count|duckdb_connection_count|pragma_user_agent|get_block_size|"
     r"icu_sort_key|create_sort_key|variant_comparator|sql_auto_complete|check_peg_parser)\s*\("),
    (STATE, r"found `export_state`|to_aggregate_state|there is no function (?:finalize|combine)|aggregate_state", None),
    (TYPE, r"which Iceberg doesn't have", None),
    (TYPE, r"Iceberg can't turn a column|widens int to long", None),
    (CONSTRAINT, r"no such constraint|indexes of kind", None),
    (CONSTRAINT, None, r"\A\s*create\s+(?:unique\s+)?index\b|\A\s*alter\s+table\b.*\badd\s+(?:constraint|unique|primary)\b|\A\s*drop\s+index\b"),
    (CONSTRAINT, r"found `.*` where a (?:number|type)", r"\b(?:primary\s+key|unique|foreign\s+key)\s*\("),
    (CONSTRAINT, r"found `(?:generated|as|conflict|on)`", r"\bgenerated\s+always\b|\)\s*(?:virtual|stored)\b|\bon\s+conflict\b"),
    (CONSTRAINT, r"no function index_key|found `constraint`", None),
    (CONSTRAINT, None, r"\A\s*insert\s+or\s+(?:replace|ignore)\b"),
    (CONSTRAINT, r"found `trigger`|duckdb_triggers", None),
    (EXTENSION, r"found `(?:extension|install|load|resources)`|extension_repositories|duckdb_extensions", None),
    (EXTENSION, None, r"\A\s*(?:install|load|update\s+extensions)\b"),
]  # fmt: skip

# Options that change what later statements answer: once one of them is refused, what differs after it isn't the engine's fault.
MEANING = re.compile(
    r"\A\s*(?:set|pragma|reset|use)\s+(?:(?:global|session|local)\s+)?\"?(calendar|timezone|search_path|schema|default_collation|"
    r"ieee_floating_point_ops|error_on_division_by_zero|scalar_subquery_error_on_multiple_rows|preserve_identifier_case|integer_division|"
    r"order_by_non_integer_literal|regex_match_operator_semantics|old_implicit_casting|default_null_order|default_order|disable_timestamptz_casts|"
    r"dialect_compatibility_mode|current_dialect|binary_as_string|max_execution_time|table_function_identifier_conversion|parquet_can_have_nan|"
    r"show_behavior|json_geometry_format|max_expression_depth|lock_configuration|file_search_path|pivot_limit|allowed_\w+|enable_external_access|"
    r"legacy_\w+|disabled_\w+systems|storage_compatibility_version|errors_as_json|immediate_transaction_mode|variable)\b",
    re.I,
)


def refused(sql, message, state):
    for reason, said, asked in RULES:
        if (said is None or re.search(said, message, re.I)) and (asked is None or re.search(asked, sql, re.I | re.S)):
            return "unsupported", reason
    return None
