#ifndef ICEBLOOD_EXTENSION_H
#define ICEBLOOD_EXTENSION_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

/* Experimental. Kinds, layouts and flags can change in any release. An incompatible change raises this
   number, and the loader refuses a library compiled with another one. Rebuild libraries with each release. */
#define IB_ABI_V1 1
#define IB_BOOL 1
#define IB_BIGINT 2
#define IB_DOUBLE 3
#define IB_VARCHAR 4
#define IB_INTEGER 5
#define IB_UBIGINT 6
#define IB_BLOB 7
#define IB_TINYINT 8
#define IB_SMALLINT 9
#define IB_UTINYINT 10
#define IB_USMALLINT 11
#define IB_UINTEGER 12
#define IB_FLOAT 13
#define IB_DATE 14
#define IB_TIME 15
#define IB_TIMESTAMP 16
#define IB_TIMESTAMPTZ 17
#define IB_TIMESTAMP_NS 18
#define IB_TIMESTAMPTZ_NS 19
#define IB_UUID 20
#define IB_HUGEINT 21
#define IB_UHUGEINT 22
#define IB_INTERVAL 23
#define IB_LIST 24
#define IB_STRUCT 25
#define IB_MAP 26
/* Reserved type codes: 27..44, 0x4000..0x7fff. */
/* Descriptor initializers require a constant expression. For a computed
   index, use ib_nested_type_id so the expression is evaluated once. */
#define IB_NESTED(index) ((uint64_t)(index) < 1024 ? UINT64_C(0x20000) + (uint64_t)(index) : UINT64_C(0))
static inline uint64_t ib_nested_type_id(uint64_t index) { return IB_NESTED(index); }
/* 1 <= precision <= 38 and 0 <= scale <= precision. */
#define IB_DECIMAL(precision, scale) \
    ((uint64_t)(precision) >= 1 && (uint64_t)(precision) <= 38 && (uint64_t)(scale) <= (uint64_t)(precision) \
         ? (UINT64_C(0x10000) | ((uint64_t)(precision) << 8) | (uint64_t)(scale)) : UINT64_C(0))
#define IB_SCALAR 1
#define IB_AGGREGATE 2
#define IB_TABLE 3
/* Reserved kind numbers: 4..9. */
#define IB_ROW_SOURCE 10
#define IB_CALLED_ON_NULL 1
#define IB_VOLATILE 2
/* Independent invocations may overlap. Synchronize any shared data. */
#define IB_PARALLEL 8
/* Reserved flag bits: 2, 4..18, 20..38 (and field kind bit 63). */
#define IB_MAX_ARGS 16
#define IB_ERROR_SIZE 512

typedef struct { const char *data; uint64_t size; } ib_string;
typedef struct { uint64_t lo, hi; } ib_wide;
typedef struct { int64_t micros; int32_t days, months; } ib_interval;
typedef struct { const char *name; uint64_t type; } ib_field;
typedef struct { const ib_field *columns; void *user; } ib_table;
/* Flat values. valid[i] is 1 for a value, 0 for NULL. Each slot is 64 bits
   unless listed below. Sign-extend signed integers and zero-extend unsigned.
   FLOAT and DOUBLE use double slots. DATE is days from 1970-01-01. TIME is
   microseconds from midnight. Timestamps count microseconds from the epoch
   or nanoseconds for _NS. TIMESTAMPTZ uses UTC.
   VARCHAR, BLOB and UUID use ib_string (UUID is 16 bytes in RFC order).
   HUGEINT, UHUGEINT and unscaled DECIMAL use ib_wide, signed values in
   two's complement. INTERVAL uses ib_interval. */
typedef struct { uint64_t type; void *data; uint8_t *valid; } ib_vector;
/* Each callback returns 1 on success or 0 with a NUL-terminated error.
   Pointers are borrowed for this call. Output strings live through return,
   until the next call on this thread. */
typedef struct {
    uint64_t count, argc;
    const ib_vector *args;
    ib_vector *out;
    void *state;
    const void *other;
    void *user;
    char *error;
    /* Optional. The host calls release(owner) after copying output, even on error. */
    void (*release)(void *);
    void *owner;
} ib_call;
typedef int32_t (*ib_callback)(ib_call *);
typedef struct {
    const char *name;
    uint64_t kind, argc;
    const uint64_t *args;
    /* For IB_TABLE, result is the number of output columns (1..1024),
       user points to an ib_table, and callbacks receive ib_table.user.
       init reads a single row of arguments, including NULLs. Each update
       gets out[result] and count = capacity. Set count to the number of
       rows written, zero for EOF. destroy runs once after successful init,
       including early termination. Leave scalar, combine and finalize NULL. */
    uint64_t result, flags;
    void *user;
    ib_callback scalar;
    /* Zeroed, 16-byte aligned state. Tables require init, update and destroy.
       Aggregates require init, update, combine and finalize. Their destroy
       is optional. combine reads other, leaving it valid. */
    uint64_t state_size;
    ib_callback init, update, combine, finalize, destroy;
} ib_function;
typedef struct {
    uint64_t abi, size;
    const char *name, *version;
    uint64_t count;
    const ib_function *functions;
    void *user;
    void (*close)(void *);
} ib_extension;
/* Optional descriptor suffix. Set base.size = sizeof(ib_extension_with_types)
   and return &base. Scalar, aggregate and table signatures refer to entries
   in types by IB_NESTED(zero_based_index). IB_LIST has one element field,
   IB_MAP has key and value fields, IB_STRUCT has named fields in order.
   Only struct field names are significant. References must be acyclic. */
typedef struct {
    uint64_t kind, count;
    const ib_field *fields;
} ib_nested_type;
typedef struct {
    ib_extension base;
    uint64_t type_count;
    const ib_nested_type *types;
} ib_extension_with_types;

/* Nested slots are ib_string. The outer validity byte stays in the vector.
   List and map start with a little-endian uint32_t element or pair count.
   Struct fields follow declaration order with no count. Each child starts
   with byte 0 for NULL, or 1 followed by its packed value. No padding.
   Keys must be non-NULL and unique. See docs/extensions.md for leaf formats. */

/* Startup only. config is an optional argument, empty by default.
   The descriptor, functions and user data remain live until close(user). */
const ib_extension *iceblood_extension_init_v1(uint64_t abi, const char *config, char error[IB_ERROR_SIZE]);

/* ---- Row-producing table sources (IB_ROW_SOURCE = 10) ---- */

#ifndef ARROW_C_DATA_INTERFACE
#define ARROW_C_DATA_INTERFACE
struct ArrowSchema {
    const char *format;
    const char *name;
    const char *metadata;
    int64_t flags;
    int64_t n_children;
    struct ArrowSchema **children;
    struct ArrowSchema *dictionary;
    void (*release)(struct ArrowSchema *);
    void *private_data;
};
struct ArrowArray {
    int64_t length;
    int64_t null_count;
    int64_t offset;
    int64_t n_buffers;
    int64_t n_children;
    const void **buffers;
    struct ArrowArray **children;
    struct ArrowArray *dictionary;
    void (*release)(struct ArrowArray *);
    void *private_data;
};
#endif

/* Capability bits on ib_row_source.abilities. Multi-worker execution is
   controlled separately by IB_PARALLEL on ib_function.flags. */
#define IB_RS_FILTERS     1
#define IB_RS_LIMIT       2
#define IB_RS_FLAT_BATCH  4
#define IB_RS_ORDER_LIMIT 8

/* Return values for step_open and step_scan. */
#define IB_RS_STEP_ERROR 0
#define IB_RS_STEP_ROWS  1 /* step_scan only */
#define IB_RS_STEP_MORE  2 /* more CPU work available without blocking */
#define IB_RS_STEP_WAIT  3 /* waiting on pending next_read I/O or peer workers; host wakes waiters after another worker's step_scan or read_done returns (with a 2 ms safety-net timeout) */
#define IB_RS_STEP_DONE  4 /* open finished, or this worker has no more rows */

/* Read kinds on ib_rs_read_req.kind.
   IB_RS_READ_SIZE delivers the file length as an 8-byte little-endian uint64_t in data[0..8). */
#define IB_RS_READ_RANGE  1
#define IB_RS_READ_SUFFIX 2
#define IB_RS_READ_SIZE   3
#define IB_RS_READ_WHOLE  4

/* Completion status passed to read_done(..., status). */
#define IB_RS_IO_OK        0
#define IB_RS_IO_EOF       1
#define IB_RS_IO_NOT_FOUND 2
#define IB_RS_IO_ERROR     3
#define IB_RS_IO_CANCELLED 4

/* Filter operators on ib_rs_filter_spec.op.
   Ordering and NULL semantics apply to BOTH IB_RS_FILTER_EXACT and
   IB_RS_FILTER_MAY_KEEP_MORE, because a residual filter cannot restore rows
   dropped by the source:
   - NULL never matches any operator except IB_RS_OP_IS_NULL (and
     IB_RS_OP_IS_NOT_NULL matches non-NULL).
   - Floating-point order (FLOAT/DOUBLE) is total: NaN > +Inf, NaN == NaN,
     and -0.0 == +0.0. A source that compares by IEEE-754 rules (dropping NaN
     on val > 5) MUST return IB_RS_FILTER_REFUSED for float comparisons.
   - Text comparisons, IN, PREFIX and SUBSTRING use raw unsigned UTF-8 byte
     order (memcmp).
   - Temporal and decimal constants use Iceblood's canonical units below
     regardless of the column's Arrow physical unit. */
#define IB_RS_OP_EQ          1
#define IB_RS_OP_NE          2
#define IB_RS_OP_LT          3
#define IB_RS_OP_LE          4
#define IB_RS_OP_GT          5
#define IB_RS_OP_GE          6
#define IB_RS_OP_IN          7
#define IB_RS_OP_IS_NULL     8
#define IB_RS_OP_IS_NOT_NULL 9
#define IB_RS_OP_PREFIX      10
#define IB_RS_OP_SUBSTRING   11

/* Constant value kinds on ib_rs_filter_value.kind (canonical units). */
#define IB_RS_VAL_BOOL         1 /* i64: 0 or 1 */
#define IB_RS_VAL_INT64        2 /* i64: signed 64-bit integer */
#define IB_RS_VAL_DOUBLE       3 /* f64: IEEE-754 double (total order above) */
#define IB_RS_VAL_DATE32       4 /* i64: days since 1970-01-01 */
#define IB_RS_VAL_TIMESTAMP    5 /* i64: microseconds since UTC epoch */
#define IB_RS_VAL_TIMESTAMP_NS 6 /* i64: nanoseconds since UTC epoch */
#define IB_RS_VAL_TIME64       7 /* i64: microseconds since midnight */
#define IB_RS_VAL_DECIMAL128   8 /* i64: high word, u64: low word (signed 2's complement), scale */
#define IB_RS_VAL_BYTES        9 /* bytes: raw UTF-8 or binary bytes */

/* Per-filter dispositions written to ib_rs_scan_reply.filter_status[i]. */
#define IB_RS_FILTER_REFUSED       0
#define IB_RS_FILTER_MAY_KEEP_MORE 1
#define IB_RS_FILTER_EXACT         2

/* Column batch encodings on ib_rs_batch_col.kind. */
#define IB_RS_COL_ARROW       1
#define IB_RS_COL_INT64       2
#define IB_RS_COL_DOUBLE      3
#define IB_RS_COL_FLOAT64     IB_RS_COL_DOUBLE
#define IB_RS_COL_STRING      4
#define IB_RS_COL_DICT_STRING 5
#define IB_RS_COL_BOOL        6  /* values: uint8_t[n_rows], 0 = false, nonzero = true */
#define IB_RS_COL_INT8        7  /* values: int8_t[n_rows] */
#define IB_RS_COL_INT16       8  /* values: int16_t[n_rows] */
#define IB_RS_COL_INT32       9  /* values: int32_t[n_rows]; also Date32 and Time32 in described unit */
#define IB_RS_COL_UINT8       10 /* values: uint8_t[n_rows] */
#define IB_RS_COL_UINT16      11 /* values: uint16_t[n_rows] */
#define IB_RS_COL_UINT32      12 /* values: uint32_t[n_rows] */
#define IB_RS_COL_UINT64      13 /* values: uint64_t[n_rows] */
#define IB_RS_COL_FLOAT32     14 /* values: float[n_rows] */
#define IB_RS_COL_STRING_VIEW      15 /* values: 16-byte Arrow string views + data_buffers */
#define IB_RS_COL_DICT_STRING_VIEW 16 /* codes[n_rows] + values[dict_len] 16-byte views + data_buffers */

/* Flags on ib_rs_scan_request.order_flags.
   A library MUST ignore order_keys and order_limit if any unrecognized bit is set. */
#define IB_RS_ORDER_PREFIX 1 /* order_keys is a proper leading prefix of SQL's ORDER BY; keep ALL ties on order_keys */

/* Sort key passed in ib_rs_scan_request.order_keys for ordered LIMIT (top-N) pushdown.
   `column` is a 0-based index into describe()'s schema (matching ib_rs_filter_spec.column,
   NOT a projected position in req->columns), so ORDER BY keys that are not projected in the
   SELECT list still identify their table column directly. */
typedef struct {
    uint32_t column;     /* 0-based index into describe() schema */
    uint8_t descending;  /* 0 = ASC, 1 = DESC */
    uint8_t nulls_first; /* 0 = NULLS LAST, 1 = NULLS FIRST */
    uint8_t reserved[2]; /* 0 */
} ib_rs_order_key;

/* Struct versioning:
   The host allocates ib_rs_host, ib_rs_estimate, ib_rs_read_req,
   ib_rs_scan_request, ib_rs_scan_reply and ib_rs_batch, and fills each
   struct's leading `size` field with its own sizeof(...). A library MUST read
   or write a field only when `size` covers it (size >= offsetof(T, f) + sizeof(f)).
   For arrays of structs (`filters`, `values`, `order_keys`, `cols`), the host
   supplies the element stride (`filter_size`, `value_size`, `order_size`,
   `col_size`); libraries MUST step through those arrays by the supplied stride
   and access only fields within that element size.
   A library MUST answer IB_RS_FILTER_REFUSED for any filter op or value kind
   it does not recognize. */

typedef struct {
    ib_string key;
    ib_string value;
} ib_rs_option;

typedef struct {
    uint64_t size; /* sizeof(ib_rs_host) */
    uint32_t max_workers;
    uint32_t reserved;
    uint64_t batch_rows; /* Hint (65,536 by default); larger or smaller batches are fine because the host slices internally. */
    uint64_t memory_bytes;
} ib_rs_host;

typedef struct {
    uint64_t size;  /* sizeof(ib_rs_estimate) */
    uint64_t flags; /* 0 for now */
    uint8_t has_rows;
    uint8_t reserved[7];
    uint64_t estimated_rows;
    uint64_t estimated_bytes;
} ib_rs_estimate;

typedef struct {
    uint64_t size; /* sizeof(ib_rs_read_req) */
    uint64_t id;
    uint32_t kind; /* IB_RS_READ_* */
    uint32_t reserved;
    ib_string url; /* Library-owned; must stay live through return of next_read. Host copies before returning. */
    uint64_t offset;
    uint64_t length;
    /* Optional library-owned destination buffer (NULL keeps host-owned read_done buffer).
       When non-NULL, the buffer must remain live until read_done() is called for this id.
       The host writes at most into_size bytes, never writes past into_size regardless of
       what a server or file returns, and passes `into` back as read_done's `data` pointer.
       If the payload exceeds into_size, the host delivers IB_RS_IO_ERROR with size == 0. */
    void *into;
    uint64_t into_size;
} ib_rs_read_req;

typedef struct {
    uint32_t kind;   /* IB_RS_VAL_* */
    int32_t scale;   /* For IB_RS_VAL_DECIMAL128 */
    int64_t i64;     /* BOOL, INT64, DATE32, TIMESTAMP*, TIME64, or DECIMAL128 high word */
    uint64_t u64;    /* For IB_RS_VAL_DECIMAL128 low word */
    double f64;      /* For IB_RS_VAL_DOUBLE */
    ib_string bytes; /* For IB_RS_VAL_BYTES */
} ib_rs_filter_value;

typedef struct {
    uint32_t op;     /* IB_RS_OP_* */
    uint32_t column; /* 0-based index into describe() schema */
    uint64_t value_count;
    uint64_t value_size; /* sizeof(ib_rs_filter_value); libraries must step values by this stride */
    const ib_rs_filter_value *values;
} ib_rs_filter_spec;

typedef struct {
    uint64_t size;  /* sizeof(ib_rs_scan_request) */
    uint64_t flags; /* 0 for now */
    uint32_t max_workers;
    uint8_t has_limit;
    uint8_t want_flat;
    uint8_t reserved[2];
    uint64_t batch_rows; /* Hint (65,536 by default); larger or smaller batches are fine because the host slices internally. */
    uint64_t limit;
    uint64_t column_count;
    const uint32_t *columns; /* 0-based indices into describe() schema */
    uint64_t filter_count;
    uint64_t filter_size; /* sizeof(ib_rs_filter_spec); libraries must step filters by this stride */
    const ib_rs_filter_spec *filters;
    /* Ordered LIMIT (top-N) pushdown hint (present when size covers these fields and the
       source advertises IB_RS_ORDER_LIMIT). Mutually exclusive with unordered limit: when
       order_count > 0, has_limit == 0, limit == 0, and order_limit == n + offset (> 0).
       Permission only, never a duty: the host ALWAYS sorts and slices LIMIT n OFFSET m
       itself, so a source may ignore order_keys, emit unsorted rows, or emit more than
       order_limit rows. If any unknown bit is set in order_flags, ignore order_keys.
       Filter contract: the host passes order_keys only when no row-dropping or multiplying
       operator sits above the scan and every offered filter is eligible for Exact evaluation;
       in scan(), the library MUST ignore order_keys and order_limit unless it marks EVERY
       offered filter IB_RS_FILTER_EXACT (and MUST leave reply->limit_applied == 0).
       Ties and pruning scope:
       - Full key list ((order_flags & IB_RS_ORDER_PREFIX) == 0): a matching row r may be
         dropped ONLY IF at least order_limit other rows in this scan — all passing ALL
         filters and guaranteed to be emitted (not themselves dropped) — sort <= r by the
         full order_keys list. Pruning is valid per worker, per split, or scan-wide; for
         scan-wide pruning, a shared cutoff may advance only from rows already emitted or
         irrevocably committed for emission so concurrent workers cannot drop each other's ties.
       - Prefix key list ((order_flags & IB_RS_ORDER_PREFIX) != 0): order_keys is only a
         leading prefix of SQL's ORDER BY; a matching row r may be dropped ONLY IF at least
         order_limit committed matching rows sort STRICTLY BEFORE r (<, never ==), keeping
         all ties on order_keys.
       Comparison semantics (MUST match Iceblood exactly, otherwise ignore order_keys):
       - NULLs follow nulls_first (regardless of descending).
       - Boolean: false (0) < true (1).
       - Integers (Int8..64, UInt8..64): exact signed or unsigned order (UInt64 is unsigned).
       - Float32 / Float64: total order -Inf < finite < -0.0 == +0.0 < +Inf < NaN == NaN.
       - Utf8 / LargeUtf8 / Binary / LargeBinary / FixedSizeBinary: unsigned byte order
         (memcmp); collated text columns are never passed. Dictionary columns compare by
         dictionary value order, not raw codes.
       - Date32: signed days since 1970-01-01. Date64: floored days floor(ms / 86400000).
       - Time32 / Time64 / Timestamp (any unit/timezone): exact instant in the described unit.
       - Decimal128: signed 128-bit two's-complement unscaled integer.
       - IntervalMonthDayNano: 128-bit signed (months * 30 + days) * 86400000000 + (nanos / 1000)
         microseconds (nanos / 1000 truncated toward zero).
       Note: dropping rows that belong in the top order_limit (e.g. emitting fewer than
       order_limit matching rows when more exist) cannot be detected by the host. */
    uint64_t order_count;
    uint64_t order_size; /* sizeof(ib_rs_order_key); libraries must step order_keys by this stride */
    const ib_rs_order_key *order_keys;
    uint64_t order_limit; /* Top-N row count already including OFFSET (n + m) */
    uint64_t order_flags; /* Bitmask of IB_RS_ORDER_* */
} ib_rs_scan_request;

typedef struct {
    uint64_t size; /* sizeof(ib_rs_scan_reply) */
    /* May only be set to 1 when req->has_limit == 1 (unordered limit) AND every offered
       filter is marked IB_RS_FILTER_EXACT. Must remain 0 for ordered LIMIT (order_count > 0). */
    uint8_t limit_applied;
    uint8_t reserved[7];
    /* Host-allocated array of req->filter_count bytes, zeroed (IB_RS_FILTER_REFUSED). */
    uint8_t *filter_status;
} ib_rs_scan_reply;

typedef struct {
    uint32_t kind; /* IB_RS_COL_* */
    uint32_t reserved;
    /* Optional Arrow LSB-first validity bitmap for flat columns (NULL = all valid).
       When non-NULL, valid_len must be >= (n_rows + 7) / 8. */
    const uint8_t *valid;
    uint64_t valid_len;
    /* Flat primitive columns reuse values / values_len (>= n_rows) in their physical width:
       IB_RS_COL_BOOL (uint8_t, 0 = false, nonzero = true), IB_RS_COL_INT8/16/32/64,
       IB_RS_COL_UINT8/16/32/64, IB_RS_COL_FLOAT32, IB_RS_COL_DOUBLE (IB_RS_COL_FLOAT64).
       By the column's describe() type, Date32 and Time32 use IB_RS_COL_INT32, and Date64,
       Time64 and Timestamp (any unit/timezone) use IB_RS_COL_INT64 in the unit described. */
    const void *values;
    uint64_t values_len;
    /* IB_RS_COL_STRING: offsets has offsets_len (>= n_rows + 1) monotonic uint32_t
       offsets with offsets[n_rows] <= bytes_len.
       IB_RS_COL_DICT_STRING: codes has codes_len (>= n_rows) uint32_t indices < dict_len.
       When offsets != NULL, offsets has offsets_len (dict_len + 1) monotonic uint32_t
       dictionary offsets with offsets[dict_len] <= bytes_len; if dict_id != 0 the host
       caches this dictionary on the calling worker for this column.
       When offsets == NULL and dict_id != 0, the host reuses the dictionary that THIS
       SAME WORKER most recently sent for THIS COLUMN under the same dict_id (never
       across workers); referencing any other dict_id or omitting offsets with dict_id == 0
       fails the query. Codes are bounds-checked in every batch. */
    const uint32_t *offsets;
    uint64_t offsets_len;
    const uint8_t *bytes;
    uint64_t bytes_len;
    const uint32_t *codes;
    uint64_t codes_len;
    uint64_t dict_id;
    /* IB_RS_COL_STRING_VIEW: values points to values_len (>= n_rows) 16-byte Arrow string
       views ({ int32_t length; uint8_t prefix[4]; int32_t buffer_index; int32_t offset; }).
       Views with length <= 12 store bytes inline at bytes [4..4 + length). Views with
       length > 12 reference data_buffers[buffer_index][offset..offset + length) with
       0 <= buffer_index < n_data_buffers, offset >= 0, and
       (uint64_t)offset + (uint64_t)length <= data_buffer_lens[buffer_index].
       IB_RS_COL_DICT_STRING_VIEW: codes has codes_len (>= n_rows) uint32_t indices < dict_len.
       When values != NULL, values points to values_len (== dict_len) 16-byte Arrow string
       views backed by data_buffers/data_buffer_lens/n_data_buffers with the same bounds rules;
       if dict_id != 0 the host caches this dictionary on the calling worker for this column
       (with dict_id == 0 nothing is retained after the batch).
       When values == NULL and dict_id != 0, the host reuses the dictionary that THIS SAME
       WORKER most recently sent for THIS COLUMN under the same dict_id (whether originally
       sent as IB_RS_COL_DICT_STRING or IB_RS_COL_DICT_STRING_VIEW); referencing any other
       dict_id or omitting values with dict_id == 0 fails the query. Codes are bounds-checked
       in every batch. */
    const void *const *data_buffers;
    const uint64_t *data_buffer_lens;
    uint64_t n_data_buffers;
    /* IB_RS_COL_ARROW: optional per-batch ArrowSchema (leave schema.format == NULL to
       use the column's describe() schema; set it e.g. to send a DictionaryArray for a
       Utf8 column). If schema.release != NULL, the host calls it once, even on error.
       The host ALWAYS calls arrow.release(&arrow) once if non-NULL, even on error. */
    struct ArrowSchema schema;
    struct ArrowArray arrow;
} ib_rs_batch_col;

typedef struct {
    uint64_t size;      /* sizeof(ib_rs_batch) */
    uint64_t n_rows;
    uint64_t col_count; /* Number of projected columns; cols has col_count zeroed entries. */
    uint64_t col_size;  /* sizeof(ib_rs_batch_col); libraries must step cols by this stride */
    ib_rs_batch_col *cols;
    uint64_t bytes;     /* Optional byte estimate; 0 lets the host estimate from copied buffers. */
    /* Optional release hook for flat column buffers in this batch. If non-NULL, the host
       calls release(owner) exactly once after copying flat buffers, even on error. */
    void (*release)(void *owner);
    void *owner;
} ib_rs_batch;

/* Descriptor pointed to by ib_function.user when ib_function.kind == IB_ROW_SOURCE.
   ib_function.name = NAME exposes SQL table function read_NAME(path_or_list, opt := const, ...).
   Set ib_function.argc = 0, args = NULL, result = 0, state_size = 0, all other callbacks NULL.
   ib_function.flags may be 0 (single-worker: worker == 0 only) or IB_PARALLEL (multi-worker).
   All nine callbacks are required (non-NULL). Every error buffer is char[IB_ERROR_SIZE]. */
typedef struct {
    uint64_t size;      /* sizeof(ib_row_source); allows appending callbacks in later versions */
    uint64_t abilities; /* Bitmask of IB_RS_FILTERS | IB_RS_LIMIT | IB_RS_FLAT_BATCH | IB_RS_ORDER_LIMIT */
    void *user;         /* Passed to open(); must remain live until ib_extension.close(user) */

    /* Starts a table open job. Returns 1 and writes *job_out != NULL, or 0 with error.
       Thread/overlap: called on one thread per statement; may overlap other open jobs.
       Ownership: host, urls and options (and all bytes inside them) are borrowed for open() only. */
    int32_t (*open)(void *user, const ib_rs_host *host,
                    uint64_t url_count, const ib_string *urls,
                    uint64_t opt_count, const ib_rs_option *options,
                    void **job_out, char *error);

    /* Describes the opened table's schema and costing estimate (never used for COUNT(*)).
       Called once after step_open returns IB_RS_STEP_DONE. Returns 1 or 0 with error.
       Thread/overlap: called on one thread after step_open completes, before scan().
       Ownership: library populates *schema_out as a struct ("+s") with one child per column;
       host takes ownership and calls schema_out->release(schema_out) once if non-NULL, even on error. */
    int32_t (*describe)(void *job, struct ArrowSchema *schema_out,
                        ib_rs_estimate *est_out, char *error);

    /* Starts a scan job on an opened table_job. Returns 1 (writing *scan_job_out != NULL and
       filling *reply) or 0 with error.
       Thread/overlap: may be called multiple times (including concurrently) on the same table_job
       after describe() succeeds; table_job stays live until all scan jobs on it are closed.
       Ownership: req and its arrays/strings are borrowed for scan() only. reply->filter_status is
       host-allocated (req->filter_count bytes, zeroed to IB_RS_FILTER_REFUSED). */
    int32_t (*scan)(void *table_job, const ib_rs_scan_request *req,
                    void **scan_job_out, ib_rs_scan_reply *reply, char *error);

    /* Advances an open job without blocking on I/O. Returns IB_RS_STEP_MORE, WAIT, DONE, or ERROR.
       Thread/overlap: called sequentially on one thread for this open job; cancel() may overlap.
       Returning WAIT when no reads are pending via next_read is a protocol error. */
    int32_t (*step_open)(void *job, char *error);

    /* Advances a scan job directly on scan worker `worker` (0..max_workers-1) without blocking on I/O.
       Returns IB_RS_STEP_ROWS (after filling *batch), MORE, WAIT, DONE, or ERROR.
       Thread/overlap: runs directly on the scan's own worker threads (never via a request channel).
       At most one call per (job, worker) is active at a time; distinct workers overlap concurrently
       when IB_PARALLEL is set. cancel(), next_read() and read_done() may overlap on other workers.
       Ownership: batch->cols is host-allocated and zeroed. For IB_RS_COL_ARROW, host takes ownership
       of arrow (and optional schema) and calls release() exactly once even on error. For flat
       columns, buffers must stay live until batch->release(batch->owner) (or step_scan return if
       batch->release == NULL). */
    int32_t (*step_scan)(void *job, uint32_t worker, uint8_t allow_flat,
                         ib_rs_batch *batch, char *error);

    /* Pulls the next pending I/O read request for an open or scan job.
       Returns 1 if *req_out was filled, 0 if no read is pending, or -1 with error.
       Thread/overlap: may be called concurrently from any scan worker; cancel()/read_done() may overlap.
       Ownership: library owns req_out->url.data through return of next_read; host copies immediately. */
    int32_t (*next_read)(void *job, ib_rs_read_req *req_out, char *error);

    /* Delivers completion of read `id` with status IB_RS_IO_*.
       Called EXACTLY ONCE for every read pulled via next_read() (returning 1), including
       after cancel() and on errors (e.g. IB_RS_IO_CANCELLED / IB_RS_IO_ERROR), and always
       strictly before close().
       Thread/overlap: may be called from a DIFFERENT worker thread than the one that called next_read,
       and may overlap step_scan / next_read / cancel on other workers.
       Ownership: when req.into != NULL, data == req.into and size <= req.into_size (the library
       regains ownership on entry to read_done). When req.into == NULL, data[0..size) is host-owned
       and borrowed for the duration of read_done() only. */
    void (*read_done)(void *job, uint64_t id, const uint8_t *data, uint64_t size, int32_t status);

    /* Requests early termination of an open or scan job. Idempotent.
       Thread/overlap: may be called from any thread and may overlap step_open, step_scan,
       next_read and read_done. */
    void (*cancel)(void *job);

    /* Frees all state of an open job or scan job.
       Thread/overlap: called EXACTLY ONCE per job, strictly after every other callback on that job
       has returned (and for an open job, after every scan job created from it has been closed). */
    void (*close)(void *job);
} ib_row_source;
#ifdef __cplusplus
}
#endif
#endif
