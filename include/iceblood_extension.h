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
#ifdef __cplusplus
}
#endif
#endif
