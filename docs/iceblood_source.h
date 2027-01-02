/*
 * iceblood_source.h - Versioned C ABI for row-producing table sources loaded by iceblood.
 *
 * Loading:
 *   A shared library loaded via `LOAD '/path/to/libfoo.so'` must export:
 *     const ib_source *iceblood_source_v1(void);
 *   The returned pointer and its `name` string must remain valid for the lifetime of the
 *   process (iceblood never unloads a loaded source library).
 *
 * General ABI rules:
 *   - Every struct whose first field is `struct_size` must have `struct_size` set to the
 *     byte size of that struct by its writer. Readers must not access fields past
 *     `struct_size`. Future ABI versions may append fields without changing existing offsets.
 *   - All strings (`name`, `url`, option keys/values, error messages) are NUL-terminated UTF-8.
 *   - Jobs perform NO direct filesystem or network I/O. Instead, the host pulls read requests
 *     via `next_read()` and delivers bytes via `read_done()`.
 *
 * Threading and pointer lifetimes:
 *   - `iceblood_source_v1`:
 *       Called once on the thread executing `LOAD`. Returned `const ib_source *` lives for
 *       the lifetime of the process.
 *   - `open(host, urls, n_urls, options, n_options)`:
 *       Called from a single thread per table open. Must do no I/O.
 *       `host`, `urls`, `urls[i]`, `options`, and option strings are valid ONLY for the
 *       duration of `open()`; the library must copy any values it retains.
 *       Returns an `ib_job *` (an open job), or NULL on allocation failure.
 *   - `describe(table, out_schema, out_est)`:
 *       Called on a single thread AFTER `open` job's `step(table, 0, NULL)` returns `IB_DONE`,
 *       and before any `scan()` on `table`.
 *       Writes a struct `ArrowSchema` (`format = "+s"`) to `*out_schema` describing the table's
 *       columns. The host takes ownership of `*out_schema` and invokes `out_schema->release`.
 *       `out_est` is optional (may be NULL); if non-NULL, `out_est->struct_size` is set by
 *       the host. Row counts in `ib_estimate` are used ONLY for costing, never for `COUNT(*)`.
 *       Returns 0 on success, non-zero on failure (host queries `error(table)`).
 *   - `scan(table, req, reply)`:
 *       Called after `describe()` succeeds. May be called multiple times (including
 *       concurrently from different threads for self-joins / CTEs / repeated scans) while
 *       `table` is alive. Must do no I/O.
 *       `req`, `req->columns`, `req->filters`, `ib_filter.values`, `ib_value.bytes`, and
 *       `reply` are valid ONLY for the duration of `scan()`.
 *       `reply->filter_status` points to a host-allocated array of `req->n_filters` entries
 *       (NULL when `req->n_filters == 0`), initialized to `IB_FILTER_REFUSED`. The library
 *       sets each entry to `IB_FILTER_REFUSED`, `IB_FILTER_MAY_KEEP_MORE`, or `IB_FILTER_EXACT`.
 *       If `req->has_limit != 0` and `req->n_filters > 0`, the library may apply `req->limit`
 *       ONLY if it marks EVERY filter in `req->filters` as `IB_FILTER_EXACT`; otherwise it
 *       must ignore `req->limit` and leave `reply->limit_applied == 0`.
 *       Returns a scan `ib_job *`, or NULL on failure (host queries `error(table)`).
 *   - `step(job, worker, out)`:
 *       For an `open` job: called sequentially with `worker == 0` and `out == NULL`. Must
 *       return `IB_MORE`, `IB_WAIT`, `IB_DONE`, or `IB_FAILED` (never `IB_ROWS`).
 *       For a `scan` job: may be called concurrently by host threads using distinct `worker`
 *       IDs in `0 .. req->max_workers - 1` (at most one concurrent call per `worker` ID).
 *       When `IB_ROWS` is returned, `*out` and all buffers/arrays/schemas it references MUST
 *       remain valid and immutable until the SAME `worker` calls `step(job, worker, ...)`
 *       again or `close(job)` is called. For `IB_COL_ARROW`, the `ArrowArray` and
 *       `ArrowSchema` pointers are BORROWED from the library; the host does NOT call their
 *       `release` callbacks.
 *       No lost wakeup: if `step()` returns `IB_WAIT`, the host guarantees it will re-invoke
 *       `step()` after any `read_done()` completes on any worker or after `cancel(job)`.
 *       Return `IB_DONE` only when no future rows will be delivered to `worker` (if rows may
 *       become available after pending I/O completes, return `IB_WAIT`, not `IB_DONE`).
 *   - `next_read(job, out)`:
 *       May be called from any worker thread, concurrently with `step()` and `read_done()`.
 *       Host sets `out->struct_size = sizeof(ib_read)` before calling.
 *       Returns > 0 if a read was written to `*out`, 0 if no read is currently queued, or < 0
 *       on fatal error (host queries `error(job)`).
 *       `out->url` must remain valid until `read_done(job, out->id, ...)` returns or
 *       `close(job)` is called (the host copies `url` immediately).
 *   - `read_done(job, id, data, len, status)`:
 *       May be called from any worker thread, concurrently with `step()`, `next_read()`, and
 *       other `read_done()` calls for distinct `id`s.
 *       `data` is valid ONLY for the duration of `read_done()`; the library must copy bytes
 *       it retains past `read_done()`.
 *       For `IB_READ_SIZE` with `status == IB_IO_OK`: `len == 8` and `data` holds the object
 *       byte length as a little-endian `uint64_t`.
 *       For `IB_READ_SUFFIX` with `status == IB_IO_OK`: `data[0..len]` holds the last
 *       `min(requested_length, object_size)` bytes of the object.
 *   - `cancel(job)`:
 *       May be called from any thread at any time, concurrently with `step()`, `next_read()`,
 *       and `read_done()`. Idempotent. Signals early stop (LIMIT, error, user cancellation);
 *       subsequent `step()` calls should finish promptly with `IB_DONE` or `IB_FAILED`.
 *   - `close(job)`:
 *       Called EXACTLY ONCE for every non-NULL `ib_job *`, AFTER all `step()`, `next_read()`,
 *       `read_done()`, and `cancel()` calls on `job` have returned (and for a `table` job,
 *       after all scan jobs created from it have been closed).
 *   - `error(job)`:
 *       Called after `step()` returns `IB_FAILED`, `next_read()` returns < 0, `describe()`
 *       returns non-zero, or `scan()` returns NULL. Returned string is valid until `close(job)`.
 *       May return NULL if no message is available.
 */
#ifndef ICEBLOOD_SOURCE_H
#define ICEBLOOD_SOURCE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#ifndef ARROW_C_DATA_INTERFACE
#define ARROW_C_DATA_INTERFACE

#define ARROW_FLAG_DICTIONARY_ORDERED 1
#define ARROW_FLAG_NULLABLE 2
#define ARROW_FLAG_MAP_KEYS_SORTED 4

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

#endif /* ARROW_C_DATA_INTERFACE */

#define IB_SOURCE_ABI_VERSION 1u

/* Optional source capability bits (`ib_source.abilities`). Unknown bits are ignored. */
#define IB_ABILITY_FILTERS      (1ULL << 0) /* inspects ib_request.filters */
#define IB_ABILITY_LIMIT        (1ULL << 1) /* honors ib_request.limit when all filters are EXACT */
#define IB_ABILITY_FLAT_BATCH   (1ULL << 2) /* may emit flat columns in ib_batch */
#define IB_ABILITY_MULTI_WORKER (1ULL << 3) /* supports concurrent step() from multiple workers */

typedef struct ib_job ib_job;

typedef enum ib_step {
    IB_ROWS   = 0,
    IB_MORE   = 1,
    IB_WAIT   = 2,
    IB_DONE   = 3,
    IB_FAILED = 4
} ib_step;

typedef enum ib_read_kind {
    IB_READ_RANGE  = 0, /* read `length` bytes at `offset` */
    IB_READ_SUFFIX = 1, /* read last `length` bytes of `url` (or whole object if shorter) */
    IB_READ_SIZE   = 2, /* query object byte size (delivered as 8-byte LE uint64_t) */
    IB_READ_WHOLE  = 3  /* read entire object */
} ib_read_kind;

typedef enum ib_io_status {
    IB_IO_OK         = 0,
    IB_IO_NOT_FOUND  = 1,
    IB_IO_PERMISSION = 2,
    IB_IO_CANCELLED  = 3,
    IB_IO_ERROR      = 4
} ib_io_status;

typedef struct ib_host {
    uint32_t struct_size;
    uint32_t max_workers;
    uint64_t batch_rows;
    uint64_t memory_bytes;
} ib_host;

typedef struct ib_option {
    const char *key;
    const char *value;
} ib_option;

typedef struct ib_estimate {
    uint32_t struct_size;
    uint32_t has_rows;
    uint64_t estimated_rows;
    uint64_t estimated_bytes;
} ib_estimate;

typedef struct ib_read {
    uint32_t struct_size;
    uint32_t kind;      /* enum ib_read_kind */
    uint64_t id;        /* library-chosen unique request ID (> 0) */
    const char *url;    /* NUL-terminated UTF-8 URL or local path */
    uint64_t offset;    /* byte offset (IB_READ_RANGE) */
    uint64_t length;    /* byte count (IB_READ_RANGE, IB_READ_SUFFIX) */
} ib_read;

typedef enum ib_filter_op {
    IB_OP_EQ          = 0,
    IB_OP_NE          = 1,
    IB_OP_LT          = 2,
    IB_OP_LE          = 3,
    IB_OP_GT          = 4,
    IB_OP_GE          = 5,
    IB_OP_IN          = 6,
    IB_OP_IS_NULL     = 7,
    IB_OP_IS_NOT_NULL = 8,
    IB_OP_PREFIX      = 9,
    IB_OP_SUBSTRING   = 10
} ib_filter_op;

typedef enum ib_value_kind {
    IB_VAL_BOOL         = 0, /* i64: 0 or 1 */
    IB_VAL_INT64        = 1, /* i64 */
    IB_VAL_DOUBLE       = 2, /* f64 */
    IB_VAL_DATE32       = 3, /* i64: days since 1970-01-01 */
    IB_VAL_TIMESTAMP    = 4, /* i64: microseconds since 1970-01-01 */
    IB_VAL_TIMESTAMP_NS = 5, /* i64: nanoseconds since 1970-01-01 */
    IB_VAL_TIME64       = 6, /* i64: microseconds since midnight */
    IB_VAL_DECIMAL128   = 7, /* i64: high 64 bits, u64: low 64 bits, scale: decimal scale */
    IB_VAL_BYTES        = 8  /* bytes[0..u64]: UTF-8 text or raw bytes */
} ib_value_kind;

typedef struct ib_value {
    uint32_t kind;        /* enum ib_value_kind */
    int32_t  scale;       /* decimal scale for IB_VAL_DECIMAL128, else 0 */
    int64_t  i64;
    uint64_t u64;
    double   f64;
    const uint8_t *bytes;
} ib_value;

typedef struct ib_filter {
    uint32_t struct_size;
    uint32_t op;          /* enum ib_filter_op */
    uint32_t column;      /* 0-based column index into describe() schema */
    uint32_t n_values;    /* 0 for IS [NOT] NULL, 1 for binary/string ops, >= 1 for IB_OP_IN */
    const ib_value *values;
} ib_filter;

typedef enum ib_filter_status {
    IB_FILTER_REFUSED       = 0,
    IB_FILTER_MAY_KEEP_MORE = 1,
    IB_FILTER_EXACT         = 2
} ib_filter_status;

typedef struct ib_request {
    uint32_t struct_size;
    uint32_t max_workers;
    uint32_t n_columns;
    uint32_t n_filters;
    const uint32_t *columns;
    const ib_filter *filters;
    uint64_t batch_rows;
    uint64_t limit;
    uint32_t has_limit;
    uint32_t want_flat;
} ib_request;

typedef struct ib_reply {
    uint32_t struct_size;
    uint32_t limit_applied;
    uint32_t *filter_status;
} ib_reply;

typedef enum ib_col_kind {
    IB_COL_ARROW       = 0, /* data = const struct ArrowArray *, extra = const struct ArrowSchema * */
    IB_COL_INT64       = 1, /* data = const int64_t *, data_len >= n_rows */
    IB_COL_DOUBLE      = 2, /* data = const double *, data_len >= n_rows */
    IB_COL_STRING      = 3, /* data = const uint32_t *offsets (data_len >= n_rows + 1), extra = const uint8_t *bytes (extra_len >= offsets[n_rows]) */
    IB_COL_DICT_STRING = 4  /* data = const uint32_t *codes (data_len >= n_rows), extra = const uint32_t *dict_offsets (extra_len >= dict_len + 1), dict_bytes[0..dict_bytes_len] */
} ib_col_kind;

typedef struct ib_col {
    uint32_t struct_size;
    uint32_t kind;            /* enum ib_col_kind */
    int64_t  null_count;      /* -1 if unknown, 0 if all valid */
    const uint8_t *validity;  /* LSB-first Arrow validity bitmap, or NULL if all valid */
    uint64_t validity_bytes;  /* byte length of validity bitmap (must be >= (n_rows + 7) / 8 when validity != NULL) */
    const void *data;
    uint64_t data_len;
    const void *extra;
    uint64_t extra_len;
    const uint8_t *dict_bytes;
    uint64_t dict_bytes_len;
    uint64_t dict_len;
    uint64_t dict_id;
} ib_col;

typedef struct ib_batch {
    uint32_t struct_size;
    uint32_t n_columns;
    uint64_t n_rows;
    const ib_col *columns;
} ib_batch;

typedef struct ib_source {
    uint32_t abi_version;
    uint32_t struct_size;
    uint64_t abilities;
    const char *name;
    ib_job *(*open)(const ib_host *host, const char *const *urls, size_t n_urls, const ib_option *options, size_t n_options);
    int (*describe)(ib_job *table, struct ArrowSchema *out_schema, ib_estimate *out_est);
    ib_job *(*scan)(ib_job *table, const ib_request *req, ib_reply *reply);
    enum ib_step (*step)(ib_job *job, uint32_t worker, ib_batch *out);
    int (*next_read)(ib_job *job, ib_read *out);
    void (*read_done)(ib_job *job, uint64_t id, const uint8_t *data, size_t len, int status);
    void (*cancel)(ib_job *job);
    void (*close)(ib_job *job);
    const char *(*error)(ib_job *job);
} ib_source;

typedef const ib_source *(*iceblood_source_v1_fn)(void);

#ifdef __cplusplus
}
#endif

#endif /* ICEBLOOD_SOURCE_H */
