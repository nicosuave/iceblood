/* Standalone C11 test row-producing extension (RSF1 multi-row-group format).
 * Reads exclusively via next_read/read_done (no direct filesystem I/O).
 * Compiled by test scripts with -std=c11 -Wall -Wextra -Werror (never committed compiled). */
#include "iceblood_extension.h"
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define IB_HAS(ptr, T, field) \
    ((ptr) != NULL && (ptr)->size >= offsetof(T, field) + sizeof(((const T *)0)->field))
#define IB_ELEM_HAS(elem_size, T, field) \
    ((elem_size) >= offsetof(T, field) + sizeof(((const T *)0)->field))

_Static_assert(sizeof(ib_rs_host) == 32, "ib_rs_host size");
_Static_assert(sizeof(ib_rs_estimate) == 40, "ib_rs_estimate size");
_Static_assert(sizeof(ib_rs_read_req) == 72, "ib_rs_read_req size");
_Static_assert(sizeof(ib_rs_filter_value) == 48, "ib_rs_filter_value size");
_Static_assert(sizeof(ib_rs_filter_spec) == 32, "ib_rs_filter_spec size");
_Static_assert(sizeof(ib_rs_order_key) == 8, "ib_rs_order_key size");
_Static_assert(sizeof(ib_rs_scan_request) == 120, "ib_rs_scan_request size");
_Static_assert(sizeof(ib_rs_scan_reply) == 24, "ib_rs_scan_reply size");
_Static_assert(sizeof(ib_rs_batch) == 64, "ib_rs_batch size");
_Static_assert(sizeof(ib_rs_batch_col) == 272, "ib_rs_batch_col size");

/* ---- RSF1 type tags ---- */
enum {
    T_BOOL = 1,
    T_INT8 = 2,
    T_INT16 = 3,
    T_INT32 = 4,
    T_INT64 = 5,
    T_UINT8 = 6,
    T_UINT16 = 7,
    T_UINT32 = 8,
    T_UINT64 = 9,
    T_FLOAT32 = 10,
    T_FLOAT64 = 11,
    T_DATE32 = 12,
    T_TIME64_US = 13,
    T_TIMESTAMP_US = 14,
    T_TIMESTAMPTZ_US = 15,
    T_TIMESTAMP_NS = 16,
    T_DECIMAL128 = 17,
    T_UTF8 = 18,
    T_BINARY = 19,
    T_FIXED_BINARY = 20,
    T_DICT_UTF8 = 21,
    T_LIST_I64 = 22,
    T_STRUCT_I64_UTF8 = 23,
    T_INTERVAL_MDN = 24,
    T_MAP_UTF8_I64 = 25,
    T_LIST_U64 = 26,
    T_TIME64_NS = 27,
    T_TIMESTAMPTZ_NS = 28,
    T_TIME32_S = 29,
    T_TIME32_MS = 30,
    T_TIMESTAMP_S = 31,
    T_TIMESTAMP_MS = 32,
    T_DATE64 = 33
};

enum {
    ORDER_MODE_PER_WORKER = 0,
    ORDER_MODE_SCAN_WIDE = 1,
    ORDER_MODE_IGNORE = 2,
    ORDER_MODE_UNSORTED = 3
};

enum {
    MODE_AUTO = 0,
    MODE_ARROW = 1,
    MODE_FLAT = 2,
    MODE_MIXED = 3,
    MODE_VIEWS = 4
};

enum {
    FMODE_EXACT = 0,
    FMODE_MAY_KEEP = 1,
    FMODE_REFUSE = 2
};

enum {
    BAD_NONE = 0,
    BAD_WRONG_COUNT = 1,
    BAD_WRONG_NULL_COUNT = 2,
    BAD_OFFSETS_FLAT = 3,
    BAD_OFFSETS_ARROW = 4,
    BAD_DICT_CODE_FLAT = 5,
    BAD_DICT_CODE_ARROW = 6,
    BAD_NO_BUFFERS = 7,
    BAD_WAIT_OPEN = 8,
    BAD_WAIT_SCAN = 9,
    BAD_ERR_OPEN = 10,
    BAD_ERR_DESCRIBE = 11,
    BAD_ERR_SCAN = 12,
    BAD_ERR_STEP_OPEN = 13,
    BAD_ERR_STEP_SCAN = 14,
    BAD_ERR_NEXT_READ = 15,
    BAD_LIMIT = 16,
    BAD_FLAT_DISALLOWED = 17,
    BAD_VIEW_INDEX = 18,
    BAD_VIEW_OFFSET = 19,
    BAD_VIEW_NEG_LEN = 20,
    BAD_UNKNOWN_DICT_REF = 21,
    BAD_SMALL_INTO = 22,
    BAD_SHORT_READ = 23,
    BAD_CANCEL_INFLIGHT = 24,
    BAD_DICT_OFFSETS_FLAT = 25,
    BAD_DICT_VIEW_INDEX = 26,
    BAD_DICT_VIEW_OFFSET = 27,
    BAD_DICT_VIEW_NEG_LEN = 28,
    BAD_DICT_VIEW_CODE = 29,
    BAD_UNKNOWN_DICT_VIEW_REF = 30,
    BAD_ORDER_LIMIT = 31
};

/* ---- Global lifecycle and release counters ---- */
typedef struct {
    atomic_int_fast64_t live_jobs;
    atomic_int_fast64_t live_schemas;
    atomic_int_fast64_t live_arrays;
    atomic_int_fast64_t live_batches;
    atomic_int_fast64_t double_closes;
    atomic_int_fast64_t schema_releases;
    atomic_int_fast64_t array_releases;
    atomic_int_fast64_t batch_releases;
    atomic_int_fast64_t reads_pulled;
    atomic_int_fast64_t reads_done;
    atomic_int_fast64_t live_read_bufs;
    atomic_int_fast64_t bad_into_ptrs;
    atomic_int_fast64_t into_overflow;
    atomic_int_fast64_t cancelled_reads;
    atomic_int_fast64_t order_pushes;
    atomic_int_fast64_t rows_emitted;
    atomic_uint_fast64_t workers_mask;
    int parallel;
    int quiet;
} rsf_ext_state;

static void set_err(char *err, const char *msg) {
    if (!err) return;
    size_t n = strlen(msg);
    if (n >= IB_ERROR_SIZE) n = IB_ERROR_SIZE - 1;
    memcpy(err, msg, n);
    err[n] = '\0';
}

static uint16_t rd_u16(const uint8_t *p) {
    uint16_t v;
    memcpy(&v, p, 2);
    return v;
}
static uint32_t rd_u32(const uint8_t *p) {
    uint32_t v;
    memcpy(&v, p, 4);
    return v;
}
static uint64_t rd_u64(const uint8_t *p) {
    uint64_t v;
    memcpy(&v, p, 8);
    return v;
}
static int32_t rd_i32(const uint8_t *p) {
    int32_t v;
    memcpy(&v, p, 4);
    return v;
}
static int64_t rd_i64(const uint8_t *p) {
    int64_t v;
    memcpy(&v, p, 8);
    return v;
}
static float rd_f32(const uint8_t *p) {
    float v;
    memcpy(&v, p, 4);
    return v;
}
static double rd_f64(const uint8_t *p) {
    double v;
    memcpy(&v, p, 8);
    return v;
}

static int bit_get(const uint8_t *bm, uint64_t i) {
    if (!bm) return 1;
    return (bm[i >> 3] >> (i & 7)) & 1;
}

static void bit_set(uint8_t *bm, uint64_t i) {
    bm[i >> 3] |= (uint8_t)(1u << (i & 7));
}

/* ---- Parsed RSF1 metadata ---- */
typedef struct {
    uint8_t tag;
    uint8_t p1;
    uint8_t p2;
    uint8_t flags;
    char *name;
} rsf_col_def;

typedef struct {
    uint32_t off;
    uint32_t len;
} rsf_col_span;

typedef struct {
    uint32_t file_idx;
    uint64_t offset;
    uint32_t length;
    uint32_t n_rows;
    int64_t min_id;
    int64_t max_id;
    uint8_t has_id_bounds;
    rsf_col_span *cols; /* num_cols entries */
} rsf_group_def;

typedef struct {
    int is_scan; /* 0 = open job, 1 = scan job */
    atomic_int closed;
    rsf_ext_state *ext;
} rsf_job_hdr;

typedef struct {
    rsf_job_hdr hdr;
    pthread_mutex_t mu;
    int cancelled;
    uint32_t max_workers;
    uint64_t url_count;
    char **urls;
    int mode;
    int fmode;
    int order_mode;
    int bad;
    int use_into; /* 1 = supply req_out->into/into_size (default), 0 = NULL */
    int zero_dict_id; /* 1 = send dict_id = 0 (never cacheable) */
    uint32_t batch_rows;
    uint64_t mix_seed;

    /* Open state machine */
    uint64_t cur_file;
    int stage; /* 0=need size, 1=wait size, 2=need trailer, 3=wait trailer, 4=need footer, 5=wait footer, 6=done */
    uint64_t *file_sizes;
    uint32_t cur_footer_len;
    uint64_t cur_file_rows;
    int has_pending_req;
    ib_rs_read_req pending_req;
    uint64_t inflight_id;
    uint8_t *inflight_into;
    uint64_t inflight_into_size;
    uint64_t next_req_id;
    char io_err[IB_ERROR_SIZE];
    int has_io_err;

    /* Parsed schema & row groups across all files */
    uint32_t num_cols;
    rsf_col_def *cols;
    uint64_t num_groups;
    uint64_t cap_groups;
    rsf_group_def *groups;
    uint64_t total_rows;
    uint64_t total_bytes;
} rsf_open_job;

typedef struct {
    uint32_t kind;
    int32_t scale;
    int64_t i64;
    uint64_t u64;
    double f64;
    uint8_t *bytes;
    uint64_t bytes_len;
} rsf_fval;

typedef struct {
    uint32_t op;
    uint32_t col;
    uint64_t n_vals;
    rsf_fval *vals;
} rsf_filter;

typedef struct {
    const uint8_t *valid; /* NULL = all valid */
    const uint8_t *body;
    size_t body_len;
} rsf_col_view;

typedef struct {
    uint32_t col;
    uint8_t descending;
    uint8_t nulls_first;
} rsf_order_key;

typedef struct {
    uint32_t g;
    uint32_t row;
} rsf_topn_entry;

typedef struct {
    rsf_topn_entry *heap;
    uint64_t len;
    uint64_t cap;
    uint64_t heap_alloc;
    rsf_topn_entry *ties;
    uint64_t ties_len;
    uint64_t ties_cap;
    int is_prefix;
} rsf_topn;

enum {
    RG_EMPTY = 0,
    RG_QUEUED = 1,
    RG_INFLIGHT = 2,
    RG_READY = 3,
    RG_CLAIMED = 4,
    RG_DONE = 5,
    RG_HELD = 6
};

typedef struct {
    int state;
    uint64_t req_id;
    uint8_t *buf;
    uint64_t buf_len;
    uint8_t *into_buf;
    uint64_t into_size;
    rsf_col_view *ord_views; /* n_order entries when state == RG_HELD */
} rsf_rg_slot;

typedef struct {
    uint64_t g;
    uint8_t *rg_buf;
    uint64_t rg_len;
    uint32_t *sel;
    uint32_t n_sel;
    uint32_t pos;
    int all_rows;
    uint64_t *last_dict_id; /* per projected column on this worker */
    rsf_topn topn;
    rsf_topn_entry *emit_entries;
    uint64_t emit_len;
    uint64_t emit_pos;
    int emit_active;
} rsf_worker_cur;

typedef struct {
    rsf_job_hdr hdr;
    rsf_open_job *parent;
    pthread_mutex_t mu;
    int cancelled;
    int has_io_err;
    char io_err[IB_ERROR_SIZE];

    uint32_t max_workers;
    uint64_t n_proj;
    uint32_t *proj;
    uint64_t n_filters;
    rsf_filter *filters;
    int exact_filters;
    int has_limit;
    uint64_t limit;
    int has_order;
    uint64_t n_order;
    rsf_order_key *order_keys;
    uint64_t order_limit;
    int order_prefix;
    uint64_t active_groups;
    uint64_t groups_merged;
    rsf_topn global_topn;
    atomic_uint_fast64_t emitted_rows;
    atomic_uint_fast64_t batches_out;

    uint64_t next_req_id;
    uint64_t next_to_queue;
    uint64_t inflight_count;
    rsf_rg_slot *slots; /* parent->num_groups entries */
    uint64_t *id_to_group; /* maps req_id -> group idx (allocated parent->num_groups + 1) */
    rsf_worker_cur *wcur; /* max_workers entries */
} rsf_scan_job;

/* ---- ArrowSchema / ArrowArray release wrappers ---- */
typedef struct {
    rsf_ext_state *ext;
    char *fmt_alloc;
    char *name_alloc;
    struct ArrowSchema **children_arr;
    struct ArrowSchema *child_structs;
    struct ArrowSchema *dict_struct;
} rsf_schema_priv;

static void rsf_release_schema(struct ArrowSchema *s) {
    if (!s || !s->release) return;
    rsf_schema_priv *p = (rsf_schema_priv *)s->private_data;
    s->release = NULL;
    if (s->children) {
        for (int64_t i = 0; i < s->n_children; i++) {
            if (s->children[i] && s->children[i]->release) {
                s->children[i]->release(s->children[i]);
            }
        }
    }
    if (s->dictionary && s->dictionary->release) {
        s->dictionary->release(s->dictionary);
    }
    if (p) {
        atomic_fetch_sub(&p->ext->live_schemas, 1);
        atomic_fetch_add(&p->ext->schema_releases, 1);
        free(p->fmt_alloc);
        free(p->name_alloc);
        free(p->children_arr);
        free(p->child_structs);
        free(p->dict_struct);
        free(p);
    }
    s->private_data = NULL;
}

typedef struct {
    rsf_ext_state *ext;
    const void **buffers_arr;
    void *owned_buf[4];
    int n_owned;
    struct ArrowArray **children_arr;
    struct ArrowArray *child_structs;
    struct ArrowArray *dict_struct;
} rsf_array_priv;

static void rsf_release_array(struct ArrowArray *a) {
    if (!a || !a->release) return;
    rsf_array_priv *p = (rsf_array_priv *)a->private_data;
    a->release = NULL;
    if (a->children) {
        for (int64_t i = 0; i < a->n_children; i++) {
            if (a->children[i] && a->children[i]->release) {
                a->children[i]->release(a->children[i]);
            }
        }
    }
    if (a->dictionary && a->dictionary->release) {
        a->dictionary->release(a->dictionary);
    }
    if (p) {
        atomic_fetch_sub(&p->ext->live_arrays, 1);
        atomic_fetch_add(&p->ext->array_releases, 1);
        for (int i = 0; i < p->n_owned; i++) free(p->owned_buf[i]);
        free(p->buffers_arr);
        free(p->children_arr);
        free(p->child_structs);
        free(p->dict_struct);
        free(p);
    }
    a->private_data = NULL;
}

typedef struct {
    rsf_ext_state *ext;
    uint8_t *rg_buf;
    void **extras;
    size_t n_extras;
    size_t cap_extras;
} rsf_batch_owner;

static void rsf_batch_add_extra(rsf_batch_owner *bo, void *ptr) {
    if (!ptr) return;
    if (bo->n_extras == bo->cap_extras) {
        size_t nc = bo->cap_extras ? bo->cap_extras * 2 : 8;
        void **ne = (void **)realloc(bo->extras, nc * sizeof(void *));
        if (!ne) return;
        bo->extras = ne;
        bo->cap_extras = nc;
    }
    bo->extras[bo->n_extras++] = ptr;
}

static void rsf_release_batch(void *owner) {
    rsf_batch_owner *bo = (rsf_batch_owner *)owner;
    if (!bo) return;
    atomic_fetch_sub(&bo->ext->live_batches, 1);
    atomic_fetch_add(&bo->ext->batch_releases, 1);
    free(bo->rg_buf);
    for (size_t i = 0; i < bo->n_extras; i++) free(bo->extras[i]);
    free(bo->extras);
    free(bo);
}

static char *dup_str(const char *s, size_t n) {
    char *out = (char *)malloc(n + 1);
    if (!out) return NULL;
    if (n > 0) memcpy(out, s, n);
    out[n] = '\0';
    return out;
}

static int fill_col_schema(rsf_ext_state *ext, const rsf_col_def *c, struct ArrowSchema *out) {
    memset(out, 0, sizeof(*out));
    rsf_schema_priv *p = (rsf_schema_priv *)calloc(1, sizeof(*p));
    if (!p) return 0;
    p->ext = ext;
    atomic_fetch_add(&ext->live_schemas, 1);
    out->private_data = p;
    out->release = rsf_release_schema;
    out->flags = (c->flags & 1) ? 2 : 0; /* ARROW_FLAG_NULLABLE */
    p->name_alloc = dup_str(c->name, strlen(c->name));
    out->name = p->name_alloc;

    char fmt_buf[64];
    const char *fmt = NULL;
    switch (c->tag) {
    case T_BOOL: fmt = "b"; break;
    case T_INT8: fmt = "c"; break;
    case T_INT16: fmt = "s"; break;
    case T_INT32: fmt = "i"; break;
    case T_INT64: fmt = "l"; break;
    case T_UINT8: fmt = "C"; break;
    case T_UINT16: fmt = "S"; break;
    case T_UINT32: fmt = "I"; break;
    case T_UINT64: fmt = "L"; break;
    case T_FLOAT32: fmt = "f"; break;
    case T_FLOAT64: fmt = "g"; break;
    case T_DATE32: fmt = "tdD"; break;
    case T_DATE64: fmt = "tdm"; break;
    case T_TIME32_S: fmt = "tts"; break;
    case T_TIME32_MS: fmt = "ttm"; break;
    case T_TIME64_US: fmt = "ttu"; break;
    case T_TIME64_NS: fmt = "ttn"; break;
    case T_TIMESTAMP_S: fmt = "tss:"; break;
    case T_TIMESTAMP_MS: fmt = "tsm:"; break;
    case T_TIMESTAMP_US: fmt = "tsu:"; break;
    case T_TIMESTAMPTZ_US: fmt = "tsu:UTC"; break;
    case T_TIMESTAMP_NS: fmt = "tsn:"; break;
    case T_TIMESTAMPTZ_NS: fmt = "tsn:UTC"; break;
    case T_DECIMAL128:
        snprintf(fmt_buf, sizeof(fmt_buf), "d:%u,%u", (unsigned)c->p1, (unsigned)c->p2);
        fmt = fmt_buf;
        break;
    case T_UTF8: fmt = "u"; break;
    case T_BINARY: fmt = "z"; break;
    case T_FIXED_BINARY:
        snprintf(fmt_buf, sizeof(fmt_buf), "w:%u", (unsigned)c->p1);
        fmt = fmt_buf;
        break;
    case T_INTERVAL_MDN: fmt = "tin"; break;
    case T_DICT_UTF8: {
        fmt = "i"; /* int32 dictionary keys */
        p->dict_struct = (struct ArrowSchema *)calloc(1, sizeof(struct ArrowSchema));
        rsf_col_def vdef = { T_UTF8, 0, 0, 1, "" };
        if (!p->dict_struct || !fill_col_schema(ext, &vdef, p->dict_struct)) {
            rsf_release_schema(out);
            return 0;
        }
        out->dictionary = p->dict_struct;
        break;
    }
    case T_LIST_I64:
    case T_LIST_U64: {
        fmt = "+l";
        p->children_arr = (struct ArrowSchema **)calloc(1, sizeof(struct ArrowSchema *));
        p->child_structs = (struct ArrowSchema *)calloc(1, sizeof(struct ArrowSchema));
        rsf_col_def idef = { (uint8_t)(c->tag == T_LIST_I64 ? T_INT64 : T_UINT64), 0, 0, 1, "item" };
        if (!p->children_arr || !p->child_structs || !fill_col_schema(ext, &idef, &p->child_structs[0])) {
            rsf_release_schema(out);
            return 0;
        }
        p->children_arr[0] = &p->child_structs[0];
        out->n_children = 1;
        out->children = p->children_arr;
        break;
    }
    case T_STRUCT_I64_UTF8: {
        fmt = "+s";
        p->children_arr = (struct ArrowSchema **)calloc(2, sizeof(struct ArrowSchema *));
        p->child_structs = (struct ArrowSchema *)calloc(2, sizeof(struct ArrowSchema));
        rsf_col_def f0 = { T_INT64, 0, 0, 1, "a" };
        rsf_col_def f1 = { T_UTF8, 0, 0, 1, "b" };
        if (!p->children_arr || !p->child_structs ||
            !fill_col_schema(ext, &f0, &p->child_structs[0]) ||
            !fill_col_schema(ext, &f1, &p->child_structs[1])) {
            rsf_release_schema(out);
            return 0;
        }
        p->children_arr[0] = &p->child_structs[0];
        p->children_arr[1] = &p->child_structs[1];
        out->n_children = 2;
        out->children = p->children_arr;
        break;
    }
    case T_MAP_UTF8_I64: {
        fmt = "+m";
        p->children_arr = (struct ArrowSchema **)calloc(1, sizeof(struct ArrowSchema *));
        p->child_structs = (struct ArrowSchema *)calloc(1, sizeof(struct ArrowSchema));
        /* Build entries struct {key: Utf8 (non-null), value: Int64 (nullable)} */
        struct ArrowSchema *es = &p->child_structs[0];
        rsf_schema_priv *ep = (rsf_schema_priv *)calloc(1, sizeof(*ep));
        if (!p->children_arr || !p->child_structs || !ep) {
            free(ep);
            rsf_release_schema(out);
            return 0;
        }
        ep->ext = ext;
        atomic_fetch_add(&ext->live_schemas, 1);
        es->private_data = ep;
        es->release = rsf_release_schema;
        ep->fmt_alloc = dup_str("+s", 2);
        ep->name_alloc = dup_str("entries", 7);
        es->format = ep->fmt_alloc;
        es->name = ep->name_alloc;
        es->flags = 0;
        ep->children_arr = (struct ArrowSchema **)calloc(2, sizeof(struct ArrowSchema *));
        ep->child_structs = (struct ArrowSchema *)calloc(2, sizeof(struct ArrowSchema));
        rsf_col_def kf = { T_UTF8, 0, 0, 0, "key" };
        rsf_col_def vf = { T_INT64, 0, 0, 1, "value" };
        if (!ep->children_arr || !ep->child_structs ||
            !fill_col_schema(ext, &kf, &ep->child_structs[0]) ||
            !fill_col_schema(ext, &vf, &ep->child_structs[1])) {
            rsf_release_schema(es);
            rsf_release_schema(out);
            return 0;
        }
        ep->children_arr[0] = &ep->child_structs[0];
        ep->children_arr[1] = &ep->child_structs[1];
        es->n_children = 2;
        es->children = ep->children_arr;
        p->children_arr[0] = es;
        out->n_children = 1;
        out->children = p->children_arr;
        break;
    }
    default:
        rsf_release_schema(out);
        return 0;
    }
    p->fmt_alloc = dup_str(fmt, strlen(fmt));
    out->format = p->fmt_alloc;
    return p->fmt_alloc != NULL;
}

/* ---- Total float order matching Iceblood: NaN > +Inf, NaN == NaN, -0.0 == +0.0 ---- */
static int cmp_total_f64(double a, double b) {
    int na = isnan(a) ? 1 : 0;
    int nb = isnan(b) ? 1 : 0;
    if (na || nb) return na - nb;
    if (a == 0.0) a = 0.0;
    if (b == 0.0) b = 0.0;
    return (a > b) - (a < b);
}

static int cmp_bytes(const uint8_t *a, size_t alen, const uint8_t *b, size_t blen) {
    size_t m = alen < blen ? alen : blen;
    int c = m > 0 ? memcmp(a, b, m) : 0;
    if (c != 0) return c;
    return (alen > blen) - (alen < blen);
}

static int cmp_i128(int64_t ahi, uint64_t alo, int64_t bhi, uint64_t blo) {
    if (ahi != bhi) return ahi < bhi ? -1 : 1;
    if (alo != blo) return alo < blo ? -1 : 1;
    return 0;
}

static int bytes_contains(const uint8_t *hay, size_t hlen, const uint8_t *ned, size_t nlen) {
    if (nlen == 0) return 1;
    if (nlen > hlen) return 0;
    for (size_t i = 0; i + nlen <= hlen; i++) {
        if (memcmp(hay + i, ned, nlen) == 0) return 1;
    }
    return 0;
}

/* ---- Decoding one column span from a row-group buffer ---- */
static int parse_col_view(const uint8_t *rg, uint64_t rg_len, rsf_col_span sp, uint32_t n_rows, rsf_col_view *out) {
    if ((uint64_t)sp.off + (uint64_t)sp.len > rg_len || sp.len < 1) return 0;
    const uint8_t *p = rg + sp.off;
    uint8_t has_nulls = p[0];
    size_t pos = 1;
    size_t bm_len = (n_rows + 7u) / 8u;
    if (has_nulls) {
        if (pos + bm_len > sp.len) return 0;
        out->valid = p + pos;
        pos += bm_len;
    } else {
        out->valid = NULL;
    }
    out->body = p + pos;
    out->body_len = sp.len - pos;
    return 1;
}

static int eval_one_filter_row(const rsf_col_def *cd, const rsf_col_view *cv, uint32_t n_rows, uint32_t r, const rsf_filter *f) {
    int valid = bit_get(cv->valid, r);
    if (f->op == IB_RS_OP_IS_NULL) return !valid;
    if (f->op == IB_RS_OP_IS_NOT_NULL) return valid;
    if (!valid) return 0;
    if (f->n_vals == 0) return 0;

    switch (cd->tag) {
    case T_BOOL: {
        int v = bit_get(cv->body, r) ? 1 : 0;
        if (f->op == IB_RS_OP_IN) {
            for (uint64_t k = 0; k < f->n_vals; k++) if (v == (f->vals[k].i64 != 0)) return 1;
            return 0;
        }
        int t = f->vals[0].i64 != 0;
        int c = v - t;
        if (f->op == IB_RS_OP_EQ) return c == 0;
        if (f->op == IB_RS_OP_NE) return c != 0;
        if (f->op == IB_RS_OP_LT) return c < 0;
        if (f->op == IB_RS_OP_LE) return c <= 0;
        if (f->op == IB_RS_OP_GT) return c > 0;
        if (f->op == IB_RS_OP_GE) return c >= 0;
        return 1;
    }
    case T_INT8: case T_INT16: case T_INT32: case T_INT64:
    case T_UINT8: case T_UINT16: case T_UINT32:
    case T_DATE32: case T_TIME32_S: case T_TIME32_MS: case T_TIME64_US: case T_TIME64_NS:
    case T_TIMESTAMP_S: case T_TIMESTAMP_MS:
    case T_TIMESTAMP_US: case T_TIMESTAMPTZ_US: case T_TIMESTAMP_NS: case T_TIMESTAMPTZ_NS: {
        int64_t v = 0;
        switch (cd->tag) {
        case T_INT8: v = (int8_t)cv->body[r]; break;
        case T_INT16: { int16_t x; memcpy(&x, cv->body + r * 2u, 2); v = x; break; }
        case T_INT32: case T_DATE32: v = rd_i32(cv->body + r * 4u); break;
        case T_TIME32_S: v = (int64_t)rd_i32(cv->body + r * 4u) * 1000000LL; break;
        case T_TIME32_MS: v = (int64_t)rd_i32(cv->body + r * 4u) * 1000LL; break;
        case T_TIMESTAMP_S: v = rd_i64(cv->body + r * 8u) * 1000000LL; break;
        case T_TIMESTAMP_MS: v = rd_i64(cv->body + r * 8u) * 1000LL; break;
        case T_INT64: case T_TIME64_US: case T_TIME64_NS:
        case T_TIMESTAMP_US: case T_TIMESTAMPTZ_US: case T_TIMESTAMP_NS: case T_TIMESTAMPTZ_NS:
            v = rd_i64(cv->body + r * 8u); break;
        case T_UINT8: v = cv->body[r]; break;
        case T_UINT16: v = rd_u16(cv->body + r * 2u); break;
        case T_UINT32: v = (int64_t)rd_u32(cv->body + r * 4u); break;
        default: break;
        }
        if (f->op == IB_RS_OP_IN) {
            for (uint64_t k = 0; k < f->n_vals; k++) if (v == f->vals[k].i64) return 1;
            return 0;
        }
        int64_t t = f->vals[0].i64;
        if (f->op == IB_RS_OP_EQ) return v == t;
        if (f->op == IB_RS_OP_NE) return v != t;
        if (f->op == IB_RS_OP_LT) return v < t;
        if (f->op == IB_RS_OP_LE) return v <= t;
        if (f->op == IB_RS_OP_GT) return v > t;
        if (f->op == IB_RS_OP_GE) return v >= t;
        return 1;
    }
    case T_FLOAT32:
    case T_FLOAT64: {
        double v = (cd->tag == T_FLOAT32) ? (double)rd_f32(cv->body + r * 4u) : rd_f64(cv->body + r * 8u);
        if (f->op == IB_RS_OP_IN) {
            for (uint64_t k = 0; k < f->n_vals; k++) if (cmp_total_f64(v, f->vals[k].f64) == 0) return 1;
            return 0;
        }
        int c = cmp_total_f64(v, f->vals[0].f64);
        if (f->op == IB_RS_OP_EQ) return c == 0;
        if (f->op == IB_RS_OP_NE) return c != 0;
        if (f->op == IB_RS_OP_LT) return c < 0;
        if (f->op == IB_RS_OP_LE) return c <= 0;
        if (f->op == IB_RS_OP_GT) return c > 0;
        if (f->op == IB_RS_OP_GE) return c >= 0;
        return 1;
    }
    case T_DECIMAL128: {
        uint64_t vlo = rd_u64(cv->body + (size_t)r * 16u);
        int64_t vhi = rd_i64(cv->body + (size_t)r * 16u + 8u);
        if (f->op == IB_RS_OP_IN) {
            for (uint64_t k = 0; k < f->n_vals; k++)
                if (cmp_i128(vhi, vlo, f->vals[k].i64, f->vals[k].u64) == 0) return 1;
            return 0;
        }
        int c = cmp_i128(vhi, vlo, f->vals[0].i64, f->vals[0].u64);
        if (f->op == IB_RS_OP_EQ) return c == 0;
        if (f->op == IB_RS_OP_NE) return c != 0;
        if (f->op == IB_RS_OP_LT) return c < 0;
        if (f->op == IB_RS_OP_LE) return c <= 0;
        if (f->op == IB_RS_OP_GT) return c > 0;
        if (f->op == IB_RS_OP_GE) return c >= 0;
        return 1;
    }
    case T_UTF8:
    case T_BINARY:
    case T_DICT_UTF8: {
        const uint8_t *sptr = NULL;
        size_t slen = 0;
        if (cd->tag == T_DICT_UTF8) {
            uint32_t dlen = rd_u32(cv->body);
            const uint8_t *doff_p = cv->body + 4;
            uint32_t dbytes_len = rd_u32(doff_p + (size_t)dlen * 4u);
            const uint8_t *dbytes = doff_p + (size_t)(dlen + 1u) * 4u;
            const uint8_t *codes = dbytes + dbytes_len;
            uint32_t code = rd_u32(codes + (size_t)r * 4u);
            uint32_t lo = rd_u32(doff_p + (size_t)code * 4u);
            uint32_t hi = rd_u32(doff_p + (size_t)(code + 1u) * 4u);
            sptr = dbytes + lo;
            slen = hi - lo;
        } else {
            uint32_t lo = rd_u32(cv->body + (size_t)r * 4u);
            uint32_t hi = rd_u32(cv->body + (size_t)(r + 1u) * 4u);
            sptr = cv->body + (size_t)(n_rows + 1u) * 4u + lo;
            slen = hi - lo;
        }
        if (f->op == IB_RS_OP_IN) {
            for (uint64_t k = 0; k < f->n_vals; k++)
                if (cmp_bytes(sptr, slen, f->vals[k].bytes, f->vals[k].bytes_len) == 0) return 1;
            return 0;
        }
        if (f->op == IB_RS_OP_PREFIX) {
            return slen >= f->vals[0].bytes_len &&
                   (f->vals[0].bytes_len == 0 || memcmp(sptr, f->vals[0].bytes, f->vals[0].bytes_len) == 0);
        }
        if (f->op == IB_RS_OP_SUBSTRING) {
            return bytes_contains(sptr, slen, f->vals[0].bytes, f->vals[0].bytes_len);
        }
        int c = cmp_bytes(sptr, slen, f->vals[0].bytes, f->vals[0].bytes_len);
        if (f->op == IB_RS_OP_EQ) return c == 0;
        if (f->op == IB_RS_OP_NE) return c != 0;
        if (f->op == IB_RS_OP_LT) return c < 0;
        if (f->op == IB_RS_OP_LE) return c <= 0;
        if (f->op == IB_RS_OP_GT) return c > 0;
        if (f->op == IB_RS_OP_GE) return c >= 0;
        return 1;
    }
    default:
        return 1;
    }
}

static int filter_supported(const rsf_col_def *cd, const ib_rs_filter_spec *fs, uint64_t fsize) {
    if (!IB_ELEM_HAS(fsize, ib_rs_filter_spec, values)) return 0;
    if (fs->op < IB_RS_OP_EQ || fs->op > IB_RS_OP_SUBSTRING) return 0;
    if (fs->op == IB_RS_OP_IS_NULL || fs->op == IB_RS_OP_IS_NOT_NULL) return 1;
    if (fs->value_count == 0 || !fs->values || !IB_ELEM_HAS(fs->value_size, ib_rs_filter_value, bytes)) return 0;
    for (uint64_t k = 0; k < fs->value_count; k++) {
        const ib_rs_filter_value *fv =
            (const ib_rs_filter_value *)((const uint8_t *)fs->values + (size_t)k * (size_t)fs->value_size);
        if (fv->kind < IB_RS_VAL_BOOL || fv->kind > IB_RS_VAL_BYTES) return 0;
    }
    switch (cd->tag) {
    case T_BOOL: case T_INT8: case T_INT16: case T_INT32: case T_INT64:
    case T_UINT8: case T_UINT16: case T_UINT32:
    case T_FLOAT32: case T_FLOAT64:
    case T_DATE32: case T_TIME32_S: case T_TIME32_MS: case T_TIME64_US: case T_TIME64_NS:
    case T_TIMESTAMP_S: case T_TIMESTAMP_MS:
    case T_TIMESTAMP_US: case T_TIMESTAMPTZ_US: case T_TIMESTAMP_NS: case T_TIMESTAMPTZ_NS:
    case T_DECIMAL128:
    case T_UTF8: case T_BINARY: case T_DICT_UTF8:
        return 1;
    default:
        return 0;
    }
}

/* ---- Building Arrow C arrays from selected row indices ---- */
static uint64_t count_nulls_sel(const uint8_t *valid, const uint32_t *sel, uint32_t n_sel, uint8_t **bm_out) {
    if (!valid || n_sel == 0) {
        *bm_out = NULL;
        return 0;
    }
    size_t bm_len = (n_sel + 7u) / 8u;
    uint8_t *bm = (uint8_t *)calloc(1, bm_len);
    uint64_t nulls = 0;
    for (uint32_t i = 0; i < n_sel; i++) {
        if (bit_get(valid, sel[i])) bit_set(bm, i);
        else nulls++;
    }
    if (nulls == 0) {
        free(bm);
        *bm_out = NULL;
    } else {
        *bm_out = bm;
    }
    return nulls;
}

static int build_arrow_fixed(rsf_ext_state *ext, const rsf_col_view *cv, const uint32_t *sel,
                             uint32_t n_sel, size_t width, int is_bool, struct ArrowArray *out) {
    memset(out, 0, sizeof(*out));
    rsf_array_priv *p = (rsf_array_priv *)calloc(1, sizeof(*p));
    if (!p) return 0;
    p->ext = ext;
    atomic_fetch_add(&ext->live_arrays, 1);
    out->private_data = p;
    out->release = rsf_release_array;
    out->length = (int64_t)n_sel;

    uint8_t *bm = NULL;
    uint64_t nulls = count_nulls_sel(cv->valid, sel, n_sel, &bm);
    out->null_count = (int64_t)nulls;
    if (bm) p->owned_buf[p->n_owned++] = bm;

    size_t data_len = is_bool ? (n_sel + 7u) / 8u : (size_t)n_sel * width;
    uint8_t *data = (uint8_t *)calloc(1, data_len ? data_len : 1);
    if (!data) { rsf_release_array(out); return 0; }
    p->owned_buf[p->n_owned++] = data;

    if (is_bool) {
        for (uint32_t i = 0; i < n_sel; i++) {
            if (bit_get(cv->body, sel[i])) bit_set(data, i);
        }
    } else {
        for (uint32_t i = 0; i < n_sel; i++) {
            memcpy(data + (size_t)i * width, cv->body + (size_t)sel[i] * width, width);
        }
    }
    p->buffers_arr = (const void **)calloc(2, sizeof(void *));
    p->buffers_arr[0] = bm;
    p->buffers_arr[1] = data;
    out->n_buffers = 2;
    out->buffers = p->buffers_arr;
    return 1;
}

static int build_arrow_varbytes(rsf_ext_state *ext, const rsf_col_view *cv, uint32_t n_rows,
                                const uint32_t *sel, uint32_t n_sel, int bad_offsets,
                                struct ArrowArray *out) {
    memset(out, 0, sizeof(*out));
    rsf_array_priv *p = (rsf_array_priv *)calloc(1, sizeof(*p));
    if (!p) return 0;
    p->ext = ext;
    atomic_fetch_add(&ext->live_arrays, 1);
    out->private_data = p;
    out->release = rsf_release_array;
    out->length = (int64_t)n_sel;

    uint8_t *bm = NULL;
    uint64_t nulls = count_nulls_sel(cv->valid, sel, n_sel, &bm);
    out->null_count = (int64_t)nulls;
    if (bm) p->owned_buf[p->n_owned++] = bm;

    const uint8_t *src_bytes = cv->body + (size_t)(n_rows + 1u) * 4u;
    size_t total = 0;
    for (uint32_t i = 0; i < n_sel; i++) {
        uint32_t r = sel[i];
        if (bit_get(cv->valid, r)) {
            total += rd_u32(cv->body + (size_t)(r + 1u) * 4u) - rd_u32(cv->body + (size_t)r * 4u);
        }
    }
    uint32_t *offs = (uint32_t *)malloc(((size_t)n_sel + 1u) * sizeof(uint32_t));
    uint8_t *bytes = (uint8_t *)malloc(total ? total : 1);
    if (!offs || !bytes) { free(offs); free(bytes); rsf_release_array(out); return 0; }
    p->owned_buf[p->n_owned++] = offs;
    p->owned_buf[p->n_owned++] = bytes;

    uint32_t pos = 0;
    offs[0] = 0;
    for (uint32_t i = 0; i < n_sel; i++) {
        uint32_t r = sel[i];
        if (bit_get(cv->valid, r)) {
            uint32_t lo = rd_u32(cv->body + (size_t)r * 4u);
            uint32_t hi = rd_u32(cv->body + (size_t)(r + 1u) * 4u);
            if (hi > lo) {
                memcpy(bytes + pos, src_bytes + lo, hi - lo);
                pos += hi - lo;
            }
        }
        offs[i + 1] = pos;
    }
    if (bad_offsets && n_sel >= 1) {
        offs[0] = 5;
        offs[1] = 2; /* non-monotonic */
    }
    p->buffers_arr = (const void **)calloc(3, sizeof(void *));
    p->buffers_arr[0] = bm;
    p->buffers_arr[1] = offs;
    p->buffers_arr[2] = bytes;
    out->n_buffers = 3;
    out->buffers = p->buffers_arr;
    return 1;
}

static int build_arrow_dict_utf8(rsf_ext_state *ext, const rsf_col_view *cv,
                                 const uint32_t *sel, uint32_t n_sel, int bad_code,
                                 struct ArrowArray *out) {
    memset(out, 0, sizeof(*out));
    rsf_array_priv *p = (rsf_array_priv *)calloc(1, sizeof(*p));
    if (!p) return 0;
    p->ext = ext;
    atomic_fetch_add(&ext->live_arrays, 1);
    out->private_data = p;
    out->release = rsf_release_array;
    out->length = (int64_t)n_sel;

    uint8_t *bm = NULL;
    uint64_t nulls = count_nulls_sel(cv->valid, sel, n_sel, &bm);
    out->null_count = (int64_t)nulls;
    if (bm) p->owned_buf[p->n_owned++] = bm;

    uint32_t dlen = rd_u32(cv->body);
    const uint8_t *doff_p = cv->body + 4;
    uint32_t dbytes_len = rd_u32(doff_p + (size_t)dlen * 4u);
    const uint8_t *dbytes = doff_p + (size_t)(dlen + 1u) * 4u;
    const uint8_t *codes_p = dbytes + dbytes_len;

    int32_t *keys = (int32_t *)calloc(n_sel ? n_sel : 1, sizeof(int32_t));
    if (!keys) { rsf_release_array(out); return 0; }
    p->owned_buf[p->n_owned++] = keys;
    for (uint32_t i = 0; i < n_sel; i++) {
        keys[i] = (int32_t)rd_u32(codes_p + (size_t)sel[i] * 4u);
    }
    if (bad_code && n_sel > 0) {
        keys[0] = (int32_t)(dlen + 7u);
        if (bm) bit_set(bm, 0);
    }
    p->buffers_arr = (const void **)calloc(2, sizeof(void *));
    p->buffers_arr[0] = bm;
    p->buffers_arr[1] = keys;
    out->n_buffers = 2;
    out->buffers = p->buffers_arr;

    /* Build dictionary values ArrowArray (Utf8) */
    p->dict_struct = (struct ArrowArray *)calloc(1, sizeof(struct ArrowArray));
    rsf_array_priv *dp = (rsf_array_priv *)calloc(1, sizeof(*dp));
    if (!p->dict_struct || !dp) { free(dp); rsf_release_array(out); return 0; }
    dp->ext = ext;
    atomic_fetch_add(&ext->live_arrays, 1);
    p->dict_struct->private_data = dp;
    p->dict_struct->release = rsf_release_array;
    p->dict_struct->length = (int64_t)dlen;
    p->dict_struct->null_count = 0;

    uint32_t *doffs_c = (uint32_t *)malloc(((size_t)dlen + 1u) * 4u);
    uint8_t *dbytes_c = (uint8_t *)malloc(dbytes_len ? dbytes_len : 1);
    memcpy(doffs_c, doff_p, ((size_t)dlen + 1u) * 4u);
    if (dbytes_len > 0) memcpy(dbytes_c, dbytes, dbytes_len);
    dp->owned_buf[dp->n_owned++] = doffs_c;
    dp->owned_buf[dp->n_owned++] = dbytes_c;
    dp->buffers_arr = (const void **)calloc(3, sizeof(void *));
    dp->buffers_arr[0] = NULL;
    dp->buffers_arr[1] = doffs_c;
    dp->buffers_arr[2] = dbytes_c;
    p->dict_struct->n_buffers = 3;
    p->dict_struct->buffers = dp->buffers_arr;
    out->dictionary = p->dict_struct;
    return 1;
}

static int build_arrow_list64(rsf_ext_state *ext, const rsf_col_view *cv, uint32_t n_rows,
                              const uint32_t *sel, uint32_t n_sel, struct ArrowArray *out) {
    memset(out, 0, sizeof(*out));
    rsf_array_priv *p = (rsf_array_priv *)calloc(1, sizeof(*p));
    if (!p) return 0;
    p->ext = ext;
    atomic_fetch_add(&ext->live_arrays, 1);
    out->private_data = p;
    out->release = rsf_release_array;
    out->length = (int64_t)n_sel;

    uint8_t *bm = NULL;
    uint64_t nulls = count_nulls_sel(cv->valid, sel, n_sel, &bm);
    out->null_count = (int64_t)nulls;
    if (bm) p->owned_buf[p->n_owned++] = bm;

    uint32_t total_src_items = rd_u32(cv->body + (size_t)n_rows * 4u);
    const uint8_t *ip = cv->body + (size_t)(n_rows + 1u) * 4u;
    uint8_t item_has_nulls = ip[0];
    size_t pos = 1;
    const uint8_t *item_valid = NULL;
    if (item_has_nulls) {
        item_valid = ip + pos;
        pos += (total_src_items + 7u) / 8u;
    }
    const uint8_t *item_vals = ip + pos;

    uint32_t out_items = 0;
    for (uint32_t i = 0; i < n_sel; i++) {
        uint32_t r = sel[i];
        if (bit_get(cv->valid, r)) {
            out_items += rd_u32(cv->body + (size_t)(r + 1u) * 4u) - rd_u32(cv->body + (size_t)r * 4u);
        }
    }
    uint32_t *offs = (uint32_t *)malloc(((size_t)n_sel + 1u) * 4u);
    uint8_t *c_vals = (uint8_t *)calloc(out_items ? out_items : 1, 8);
    uint8_t *c_bm = item_valid ? (uint8_t *)calloc(1, (out_items + 7u) / 8u ? (out_items + 7u) / 8u : 1) : NULL;
    uint64_t c_nulls = 0;
    uint32_t w = 0;
    offs[0] = 0;
    for (uint32_t i = 0; i < n_sel; i++) {
        uint32_t r = sel[i];
        if (bit_get(cv->valid, r)) {
            uint32_t lo = rd_u32(cv->body + (size_t)r * 4u);
            uint32_t hi = rd_u32(cv->body + (size_t)(r + 1u) * 4u);
            for (uint32_t k = lo; k < hi; k++) {
                memcpy(c_vals + (size_t)w * 8u, item_vals + (size_t)k * 8u, 8);
                if (c_bm) {
                    if (bit_get(item_valid, k)) bit_set(c_bm, w);
                    else c_nulls++;
                }
                w++;
            }
        }
        offs[i + 1] = w;
    }
    if (c_bm && c_nulls == 0) { free(c_bm); c_bm = NULL; }

    p->owned_buf[p->n_owned++] = offs;
    p->buffers_arr = (const void **)calloc(2, sizeof(void *));
    p->buffers_arr[0] = bm;
    p->buffers_arr[1] = offs;
    out->n_buffers = 2;
    out->buffers = p->buffers_arr;

    p->children_arr = (struct ArrowArray **)calloc(1, sizeof(struct ArrowArray *));
    p->child_structs = (struct ArrowArray *)calloc(1, sizeof(struct ArrowArray));
    rsf_array_priv *cp = (rsf_array_priv *)calloc(1, sizeof(*cp));
    cp->ext = ext;
    atomic_fetch_add(&ext->live_arrays, 1);
    p->child_structs[0].private_data = cp;
    p->child_structs[0].release = rsf_release_array;
    p->child_structs[0].length = (int64_t)out_items;
    p->child_structs[0].null_count = (int64_t)c_nulls;
    if (c_bm) cp->owned_buf[cp->n_owned++] = c_bm;
    cp->owned_buf[cp->n_owned++] = c_vals;
    cp->buffers_arr = (const void **)calloc(2, sizeof(void *));
    cp->buffers_arr[0] = c_bm;
    cp->buffers_arr[1] = c_vals;
    p->child_structs[0].n_buffers = 2;
    p->child_structs[0].buffers = cp->buffers_arr;
    p->children_arr[0] = &p->child_structs[0];
    out->n_children = 1;
    out->children = p->children_arr;
    return 1;
}

static int build_arrow_struct_i64_utf8(rsf_ext_state *ext, const rsf_col_view *cv, uint32_t n_rows,
                                       const uint32_t *sel, uint32_t n_sel, struct ArrowArray *out) {
    memset(out, 0, sizeof(*out));
    rsf_array_priv *p = (rsf_array_priv *)calloc(1, sizeof(*p));
    if (!p) return 0;
    p->ext = ext;
    atomic_fetch_add(&ext->live_arrays, 1);
    out->private_data = p;
    out->release = rsf_release_array;
    out->length = (int64_t)n_sel;

    uint8_t *bm = NULL;
    uint64_t nulls = count_nulls_sel(cv->valid, sel, n_sel, &bm);
    out->null_count = (int64_t)nulls;
    if (bm) p->owned_buf[p->n_owned++] = bm;
    p->buffers_arr = (const void **)calloc(1, sizeof(void *));
    p->buffers_arr[0] = bm;
    out->n_buffers = 1;
    out->buffers = p->buffers_arr;

    /* Body: [u32 c0_len][c0_payload][u32 c1_len][c1_payload] */
    uint32_t c0_len = rd_u32(cv->body);
    rsf_col_view c0v, c1v;
    rsf_col_span sp0 = { 4u, c0_len };
    uint32_t c1_len = rd_u32(cv->body + 4u + c0_len);
    rsf_col_span sp1 = { 8u + c0_len, c1_len };
    if (!parse_col_view(cv->body, cv->body_len, sp0, n_rows, &c0v) ||
        !parse_col_view(cv->body, cv->body_len, sp1, n_rows, &c1v)) {
        rsf_release_array(out);
        return 0;
    }
    p->children_arr = (struct ArrowArray **)calloc(2, sizeof(struct ArrowArray *));
    p->child_structs = (struct ArrowArray *)calloc(2, sizeof(struct ArrowArray));
    if (!build_arrow_fixed(ext, &c0v, sel, n_sel, 8, 0, &p->child_structs[0]) ||
        !build_arrow_varbytes(ext, &c1v, n_rows, sel, n_sel, 0, &p->child_structs[1])) {
        rsf_release_array(out);
        return 0;
    }
    p->children_arr[0] = &p->child_structs[0];
    p->children_arr[1] = &p->child_structs[1];
    out->n_children = 2;
    out->children = p->children_arr;
    return 1;
}

static int build_arrow_map_utf8_i64(rsf_ext_state *ext, const rsf_col_view *cv, uint32_t n_rows,
                                    const uint32_t *sel, uint32_t n_sel, struct ArrowArray *out) {
    memset(out, 0, sizeof(*out));
    rsf_array_priv *p = (rsf_array_priv *)calloc(1, sizeof(*p));
    if (!p) return 0;
    p->ext = ext;
    atomic_fetch_add(&ext->live_arrays, 1);
    out->private_data = p;
    out->release = rsf_release_array;
    out->length = (int64_t)n_sel;

    uint8_t *bm = NULL;
    uint64_t nulls = count_nulls_sel(cv->valid, sel, n_sel, &bm);
    out->null_count = (int64_t)nulls;
    if (bm) p->owned_buf[p->n_owned++] = bm;

    uint32_t total_pairs = rd_u32(cv->body + (size_t)n_rows * 4u);
    size_t after_offs = (size_t)(n_rows + 1u) * 4u;
    uint32_t k_len = rd_u32(cv->body + after_offs);
    uint32_t v_len = rd_u32(cv->body + after_offs + 4u + k_len);
    rsf_col_view kv, vv;
    rsf_col_span ksp = { (uint32_t)(after_offs + 4u), k_len };
    rsf_col_span vsp = { (uint32_t)(after_offs + 8u + k_len), v_len };
    if (!parse_col_view(cv->body, cv->body_len, ksp, total_pairs, &kv) ||
        !parse_col_view(cv->body, cv->body_len, vsp, total_pairs, &vv)) {
        rsf_release_array(out);
        return 0;
    }

    uint32_t out_pairs = 0;
    for (uint32_t i = 0; i < n_sel; i++) {
        uint32_t r = sel[i];
        if (bit_get(cv->valid, r)) {
            out_pairs += rd_u32(cv->body + (size_t)(r + 1u) * 4u) - rd_u32(cv->body + (size_t)r * 4u);
        }
    }
    uint32_t *offs = (uint32_t *)malloc(((size_t)n_sel + 1u) * 4u);
    uint32_t *pair_sel = (uint32_t *)malloc((out_pairs ? out_pairs : 1u) * sizeof(uint32_t));
    uint32_t w = 0;
    offs[0] = 0;
    for (uint32_t i = 0; i < n_sel; i++) {
        uint32_t r = sel[i];
        if (bit_get(cv->valid, r)) {
            uint32_t lo = rd_u32(cv->body + (size_t)r * 4u);
            uint32_t hi = rd_u32(cv->body + (size_t)(r + 1u) * 4u);
            for (uint32_t k = lo; k < hi; k++) pair_sel[w++] = k;
        }
        offs[i + 1] = w;
    }
    p->owned_buf[p->n_owned++] = offs;
    p->buffers_arr = (const void **)calloc(2, sizeof(void *));
    p->buffers_arr[0] = bm;
    p->buffers_arr[1] = offs;
    out->n_buffers = 2;
    out->buffers = p->buffers_arr;

    /* Child 0 is struct {key: Utf8, value: Int64} */
    p->children_arr = (struct ArrowArray **)calloc(1, sizeof(struct ArrowArray *));
    p->child_structs = (struct ArrowArray *)calloc(1, sizeof(struct ArrowArray));
    struct ArrowArray *ea = &p->child_structs[0];
    rsf_array_priv *ep = (rsf_array_priv *)calloc(1, sizeof(*ep));
    ep->ext = ext;
    atomic_fetch_add(&ext->live_arrays, 1);
    ea->private_data = ep;
    ea->release = rsf_release_array;
    ea->length = (int64_t)out_pairs;
    ea->null_count = 0;
    ep->buffers_arr = (const void **)calloc(1, sizeof(void *));
    ep->buffers_arr[0] = NULL;
    ea->n_buffers = 1;
    ea->buffers = ep->buffers_arr;
    ep->children_arr = (struct ArrowArray **)calloc(2, sizeof(struct ArrowArray *));
    ep->child_structs = (struct ArrowArray *)calloc(2, sizeof(struct ArrowArray));
    int ok = build_arrow_varbytes(ext, &kv, total_pairs, pair_sel, out_pairs, 0, &ep->child_structs[0]) &&
             build_arrow_fixed(ext, &vv, pair_sel, out_pairs, 8, 0, &ep->child_structs[1]);
    free(pair_sel);
    if (!ok) {
        rsf_release_array(ea);
        rsf_release_array(out);
        return 0;
    }
    ep->children_arr[0] = &ep->child_structs[0];
    ep->children_arr[1] = &ep->child_structs[1];
    ea->n_children = 2;
    ea->children = ep->children_arr;
    p->children_arr[0] = ea;
    out->n_children = 1;
    out->children = p->children_arr;
    return 1;
}

static int build_arrow_col(rsf_ext_state *ext, const rsf_col_def *cd, const rsf_col_view *cv,
                           uint32_t n_rows, const uint32_t *sel, uint32_t n_sel, int bad,
                           ib_rs_batch_col *out_col) {
    out_col->kind = IB_RS_COL_ARROW;
    int ok = 0;
    switch (cd->tag) {
    case T_BOOL: ok = build_arrow_fixed(ext, cv, sel, n_sel, 1, 1, &out_col->arrow); break;
    case T_INT8: case T_UINT8: ok = build_arrow_fixed(ext, cv, sel, n_sel, 1, 0, &out_col->arrow); break;
    case T_INT16: case T_UINT16: ok = build_arrow_fixed(ext, cv, sel, n_sel, 2, 0, &out_col->arrow); break;
    case T_INT32: case T_UINT32: case T_FLOAT32: case T_DATE32: case T_TIME32_S: case T_TIME32_MS:
        ok = build_arrow_fixed(ext, cv, sel, n_sel, 4, 0, &out_col->arrow); break;
    case T_INT64: case T_UINT64: case T_FLOAT64: case T_DATE64:
    case T_TIME64_US: case T_TIME64_NS:
    case T_TIMESTAMP_S: case T_TIMESTAMP_MS:
    case T_TIMESTAMP_US: case T_TIMESTAMPTZ_US: case T_TIMESTAMP_NS: case T_TIMESTAMPTZ_NS:
        ok = build_arrow_fixed(ext, cv, sel, n_sel, 8, 0, &out_col->arrow); break;
    case T_DECIMAL128: case T_INTERVAL_MDN:
        ok = build_arrow_fixed(ext, cv, sel, n_sel, 16, 0, &out_col->arrow); break;
    case T_FIXED_BINARY:
        ok = build_arrow_fixed(ext, cv, sel, n_sel, cd->p1, 0, &out_col->arrow); break;
    case T_UTF8: case T_BINARY:
        ok = build_arrow_varbytes(ext, cv, n_rows, sel, n_sel, bad == BAD_OFFSETS_ARROW, &out_col->arrow); break;
    case T_DICT_UTF8:
        /* Populate explicit schema on dictionary columns to exercise per-batch schema handling too. */
        if (!fill_col_schema(ext, cd, &out_col->schema)) return 0;
        ok = build_arrow_dict_utf8(ext, cv, sel, n_sel, bad == BAD_DICT_CODE_ARROW, &out_col->arrow);
        break;
    case T_LIST_I64: case T_LIST_U64:
        ok = build_arrow_list64(ext, cv, n_rows, sel, n_sel, &out_col->arrow); break;
    case T_STRUCT_I64_UTF8:
        ok = build_arrow_struct_i64_utf8(ext, cv, n_rows, sel, n_sel, &out_col->arrow); break;
    case T_MAP_UTF8_I64:
        ok = build_arrow_map_utf8_i64(ext, cv, n_rows, sel, n_sel, &out_col->arrow); break;
    default: return 0;
    }
    if (!ok) return 0;
    if (bad == BAD_WRONG_COUNT) out_col->arrow.length = (int64_t)n_sel + 5;
    if (bad == BAD_WRONG_NULL_COUNT) out_col->arrow.null_count = out_col->arrow.null_count == 0 ? 1 : 0;
    if (bad == BAD_NO_BUFFERS) {
        out_col->arrow.null_count = 0;
        out_col->arrow.n_buffers = 0;
        out_col->arrow.buffers = NULL;
    }
    return 1;
}

/* ---- Flat column builder (zero-copy into rg_buf when contiguous slice selected!) ---- */
static int flat_prim_info(uint8_t tag, uint32_t *kind_out, size_t *width_out) {
    switch (tag) {
    case T_BOOL: *kind_out = IB_RS_COL_BOOL; *width_out = 1; return 1;
    case T_INT8: *kind_out = IB_RS_COL_INT8; *width_out = 1; return 1;
    case T_INT16: *kind_out = IB_RS_COL_INT16; *width_out = 2; return 1;
    case T_INT32: case T_DATE32: case T_TIME32_S: case T_TIME32_MS:
        *kind_out = IB_RS_COL_INT32; *width_out = 4; return 1;
    case T_INT64: case T_DATE64: case T_TIME64_US: case T_TIME64_NS:
    case T_TIMESTAMP_S: case T_TIMESTAMP_MS:
    case T_TIMESTAMP_US: case T_TIMESTAMPTZ_US: case T_TIMESTAMP_NS: case T_TIMESTAMPTZ_NS:
        *kind_out = IB_RS_COL_INT64; *width_out = 8; return 1;
    case T_UINT8: *kind_out = IB_RS_COL_UINT8; *width_out = 1; return 1;
    case T_UINT16: *kind_out = IB_RS_COL_UINT16; *width_out = 2; return 1;
    case T_UINT32: *kind_out = IB_RS_COL_UINT32; *width_out = 4; return 1;
    case T_UINT64: *kind_out = IB_RS_COL_UINT64; *width_out = 8; return 1;
    case T_FLOAT32: *kind_out = IB_RS_COL_FLOAT32; *width_out = 4; return 1;
    case T_FLOAT64: *kind_out = IB_RS_COL_DOUBLE; *width_out = 8; return 1;
    default: return 0;
    }
}

static int tag_supports_flat(uint8_t tag) {
    uint32_t k = 0;
    size_t w = 0;
    if (flat_prim_info(tag, &k, &w)) return 1;
    return tag == T_UTF8 || tag == T_BINARY || tag == T_DICT_UTF8;
}

static int build_string_view_col(const rsf_col_view *cv, uint32_t n_rows,
                                 const uint32_t *sel, uint32_t start_row, uint32_t n_sel, int all_rows,
                                 int bad, rsf_batch_owner *bo, ib_rs_batch_col *out_col) {
    out_col->kind = IB_RS_COL_STRING_VIEW;
    int contig_zc = all_rows && (!cv->valid || (start_row % 8u == 0));
    if (contig_zc) {
        out_col->valid = cv->valid ? cv->valid + (start_row / 8u) : NULL;
        out_col->valid_len = cv->valid ? (n_sel + 7u) / 8u : 0;
    } else {
        uint8_t *bm = NULL;
        (void)count_nulls_sel(cv->valid, sel, n_sel, &bm);
        rsf_batch_add_extra(bo, bm);
        out_col->valid = bm;
        out_col->valid_len = bm ? (n_sel + 7u) / 8u : 0;
    }
    const uint8_t *src_bytes = cv->body + (size_t)(n_rows + 1u) * 4u;
    uint32_t total_src_bytes = rd_u32(cv->body + (size_t)n_rows * 4u);
    uint8_t *views = (uint8_t *)calloc(n_sel ? (size_t)n_sel : 1u, 16u);
    rsf_batch_add_extra(bo, views);

    /* Point out-of-line views straight into rg_buf's string bytes buffer (zero-copy!). */
    const void **buf_ptrs = (const void **)malloc(sizeof(void *));
    uint64_t *buf_lens = (uint64_t *)malloc(sizeof(uint64_t));
    buf_ptrs[0] = src_bytes;
    buf_lens[0] = total_src_bytes;
    rsf_batch_add_extra(bo, (void *)buf_ptrs);
    rsf_batch_add_extra(bo, buf_lens);

    for (uint32_t i = 0; i < n_sel; i++) {
        uint32_t r = all_rows ? (start_row + i) : sel[i];
        if (!bit_get(cv->valid, r)) continue;
        uint32_t lo = rd_u32(cv->body + (size_t)r * 4u);
        uint32_t hi = rd_u32(cv->body + (size_t)(r + 1u) * 4u);
        int32_t slen = (int32_t)(hi - lo);
        uint8_t *v = views + (size_t)i * 16u;
        memcpy(v, &slen, 4);
        if (slen <= 12) {
            if (slen > 0) memcpy(v + 4, src_bytes + lo, (size_t)slen);
        } else {
            memcpy(v + 4, src_bytes + lo, 4);
            int32_t bidx = 0;
            int32_t boff = (int32_t)lo;
            memcpy(v + 8, &bidx, 4);
            memcpy(v + 12, &boff, 4);
        }
    }
    if (n_sel > 0 && (bad == BAD_VIEW_INDEX || bad == BAD_VIEW_OFFSET || bad == BAD_VIEW_NEG_LEN)) {
        /* Force row 0 valid and inject the requested malformed view. */
        if (out_col->valid) {
            uint8_t *bm = (uint8_t *)malloc((n_sel + 7u) / 8u);
            memcpy(bm, out_col->valid, (n_sel + 7u) / 8u);
            bit_set(bm, 0);
            rsf_batch_add_extra(bo, bm);
            out_col->valid = bm;
        }
        uint8_t *v = views;
        if (bad == BAD_VIEW_NEG_LEN) {
            int32_t neg = -3;
            memcpy(v, &neg, 4);
        } else if (bad == BAD_VIEW_INDEX) {
            int32_t slen = 20;
            int32_t bidx = 5;
            int32_t boff = 0;
            memcpy(v, &slen, 4);
            memcpy(v + 8, &bidx, 4);
            memcpy(v + 12, &boff, 4);
        } else if (bad == BAD_VIEW_OFFSET) {
            int32_t slen = 20;
            int32_t bidx = 0;
            int32_t boff = (int32_t)(total_src_bytes + 100u);
            memcpy(v, &slen, 4);
            memcpy(v + 8, &bidx, 4);
            memcpy(v + 12, &boff, 4);
        }
    }
    out_col->values = views;
    out_col->values_len = n_sel;
    out_col->data_buffers = buf_ptrs;
    out_col->data_buffer_lens = buf_lens;
    out_col->n_data_buffers = 1;
    return 1;
}

static int build_flat_col(const rsf_col_def *cd, const rsf_col_view *cv, uint32_t n_rows,
                          const uint32_t *sel, uint32_t start_row, uint32_t n_sel, int all_rows,
                          uint64_t dict_id, int reuse_dict, int use_views,
                          int bad, rsf_batch_owner *bo, ib_rs_batch_col *out_col) {
    int contig_zc = all_rows && (!cv->valid || (start_row % 8u == 0));
    uint32_t pkind = 0;
    size_t pwidth = 0;
    if (flat_prim_info(cd->tag, &pkind, &pwidth)) {
        out_col->kind = pkind;
        if (cd->tag == T_BOOL) {
            /* RSF1 stores booleans bit-packed; unpack into 1-byte-per-row flat values. */
            uint8_t *bm = NULL;
            if (contig_zc) {
                out_col->valid = cv->valid ? cv->valid + (start_row / 8u) : NULL;
                out_col->valid_len = cv->valid ? (n_sel + 7u) / 8u : 0;
            } else {
                (void)count_nulls_sel(cv->valid, sel, n_sel, &bm);
                rsf_batch_add_extra(bo, bm);
                out_col->valid = bm;
                out_col->valid_len = bm ? (n_sel + 7u) / 8u : 0;
            }
            uint8_t *vals = (uint8_t *)malloc(n_sel ? (size_t)n_sel : 1u);
            rsf_batch_add_extra(bo, vals);
            if (all_rows) {
                for (uint32_t i = 0; i < n_sel; i++) vals[i] = (uint8_t)bit_get(cv->body, start_row + i);
            } else {
                for (uint32_t i = 0; i < n_sel; i++) vals[i] = (uint8_t)bit_get(cv->body, sel[i]);
            }
            out_col->values = vals;
            out_col->values_len = n_sel;
            return 1;
        }
        if (contig_zc) {
            out_col->valid = cv->valid ? cv->valid + (start_row / 8u) : NULL;
            out_col->valid_len = cv->valid ? (n_sel + 7u) / 8u : 0;
            out_col->values = cv->body + (size_t)start_row * pwidth;
            out_col->values_len = n_sel;
            return 1;
        }
        uint8_t *bm = NULL;
        (void)count_nulls_sel(cv->valid, sel, n_sel, &bm);
        rsf_batch_add_extra(bo, bm);
        uint8_t *vals = (uint8_t *)malloc((n_sel ? (size_t)n_sel : 1u) * pwidth);
        rsf_batch_add_extra(bo, vals);
        for (uint32_t i = 0; i < n_sel; i++) {
            memcpy(vals + (size_t)i * pwidth, cv->body + (size_t)sel[i] * pwidth, pwidth);
        }
        out_col->valid = bm;
        out_col->valid_len = bm ? (n_sel + 7u) / 8u : 0;
        out_col->values = vals;
        out_col->values_len = n_sel;
        return 1;
    }
    if (cd->tag == T_UTF8 || cd->tag == T_BINARY) {
        if (use_views || bad == BAD_VIEW_INDEX || bad == BAD_VIEW_OFFSET || bad == BAD_VIEW_NEG_LEN) {
            return build_string_view_col(cv, n_rows, sel, start_row, n_sel, all_rows, bad, bo, out_col);
        }
        out_col->kind = IB_RS_COL_STRING;
        if (all_rows && start_row == 0 && n_sel == n_rows && bad != BAD_OFFSETS_FLAT) {
            const uint32_t *offs = (const uint32_t *)cv->body;
            uint32_t end_off = rd_u32(cv->body + (size_t)n_rows * 4u);
            out_col->valid = cv->valid;
            out_col->valid_len = cv->valid ? (n_rows + 7u) / 8u : 0;
            out_col->offsets = offs;
            out_col->offsets_len = (uint64_t)n_rows + 1u;
            out_col->bytes = cv->body + (size_t)(n_rows + 1u) * 4u;
            out_col->bytes_len = end_off;
            return 1;
        }
        uint8_t *bm = NULL;
        (void)count_nulls_sel(cv->valid, sel, n_sel, &bm);
        rsf_batch_add_extra(bo, bm);
        const uint8_t *src_bytes = cv->body + (size_t)(n_rows + 1u) * 4u;
        size_t total = 0;
        for (uint32_t i = 0; i < n_sel; i++) {
            uint32_t r = sel[i];
            if (bit_get(cv->valid, r)) {
                total += rd_u32(cv->body + (size_t)(r + 1u) * 4u) - rd_u32(cv->body + (size_t)r * 4u);
            }
        }
        uint32_t *offs = (uint32_t *)malloc(((size_t)n_sel + 1u) * 4u);
        uint8_t *bytes = (uint8_t *)malloc(total ? total : 1u);
        rsf_batch_add_extra(bo, offs);
        rsf_batch_add_extra(bo, bytes);
        uint32_t pos = 0;
        offs[0] = 0;
        for (uint32_t i = 0; i < n_sel; i++) {
            uint32_t r = sel[i];
            if (bit_get(cv->valid, r)) {
                uint32_t lo = rd_u32(cv->body + (size_t)r * 4u);
                uint32_t hi = rd_u32(cv->body + (size_t)(r + 1u) * 4u);
                if (hi > lo) { memcpy(bytes + pos, src_bytes + lo, hi - lo); pos += hi - lo; }
            }
            offs[i + 1] = pos;
        }
        if (bad == BAD_OFFSETS_FLAT && n_sel >= 1) { offs[0] = 7; offs[1] = 1; }
        out_col->valid = bm;
        out_col->valid_len = bm ? (n_sel + 7u) / 8u : 0;
        out_col->offsets = offs;
        out_col->offsets_len = (uint64_t)n_sel + 1u;
        out_col->bytes = bytes;
        out_col->bytes_len = total;
        return 1;
    }
    if (cd->tag == T_DICT_UTF8) {
        int as_views = use_views || bad == BAD_DICT_VIEW_INDEX || bad == BAD_DICT_VIEW_OFFSET ||
                       bad == BAD_DICT_VIEW_NEG_LEN || bad == BAD_DICT_VIEW_CODE ||
                       bad == BAD_UNKNOWN_DICT_VIEW_REF;
        uint32_t dlen = rd_u32(cv->body);
        const uint8_t *doff_p = cv->body + 4;
        uint32_t dbytes_len = rd_u32(doff_p + (size_t)dlen * 4u);
        const uint8_t *dbytes = doff_p + (size_t)(dlen + 1u) * 4u;
        const uint8_t *codes_p = dbytes + dbytes_len;

        if (as_views) {
            out_col->kind = IB_RS_COL_DICT_STRING_VIEW;
            if (bad == BAD_UNKNOWN_DICT_VIEW_REF) {
                reuse_dict = 1;
                dict_id = 0xfeedfaceULL;
            }
            if (contig_zc && bad != BAD_DICT_VIEW_CODE) {
                out_col->valid = cv->valid ? cv->valid + (start_row / 8u) : NULL;
                out_col->valid_len = cv->valid ? (n_sel + 7u) / 8u : 0;
                out_col->codes = (const uint32_t *)(codes_p + (size_t)start_row * 4u);
                out_col->codes_len = n_sel;
            } else {
                uint8_t *bm = NULL;
                (void)count_nulls_sel(cv->valid, sel, n_sel, &bm);
                rsf_batch_add_extra(bo, bm);
                uint32_t *codes = (uint32_t *)malloc((n_sel ? (size_t)n_sel : 1u) * 4u);
                rsf_batch_add_extra(bo, codes);
                for (uint32_t i = 0; i < n_sel; i++) {
                    codes[i] = rd_u32(codes_p + (size_t)sel[i] * 4u);
                }
                if (bad == BAD_DICT_VIEW_CODE && n_sel > 0) {
                    codes[0] = dlen + 7u;
                    if (bm) bit_set(bm, 0);
                }
                out_col->valid = bm;
                out_col->valid_len = bm ? (n_sel + 7u) / 8u : 0;
                out_col->codes = codes;
                out_col->codes_len = n_sel;
            }
            out_col->dict_id = dict_id;
            if (reuse_dict) {
                out_col->values = NULL;
                out_col->values_len = 0;
                out_col->data_buffers = NULL;
                out_col->data_buffer_lens = NULL;
                out_col->n_data_buffers = 0;
            } else {
                uint8_t *views = (uint8_t *)calloc(dlen ? (size_t)dlen : 1u, 16u);
                rsf_batch_add_extra(bo, views);
                const void **buf_ptrs = (const void **)malloc(sizeof(void *));
                uint64_t *buf_lens = (uint64_t *)malloc(sizeof(uint64_t));
                buf_ptrs[0] = dbytes;
                buf_lens[0] = dbytes_len;
                rsf_batch_add_extra(bo, (void *)buf_ptrs);
                rsf_batch_add_extra(bo, buf_lens);
                for (uint32_t d = 0; d < dlen; d++) {
                    uint32_t lo = rd_u32(doff_p + (size_t)d * 4u);
                    uint32_t hi = rd_u32(doff_p + (size_t)(d + 1u) * 4u);
                    int32_t slen = (int32_t)(hi - lo);
                    uint8_t *v = views + (size_t)d * 16u;
                    memcpy(v, &slen, 4);
                    if (slen <= 12) {
                        if (slen > 0) memcpy(v + 4, dbytes + lo, (size_t)slen);
                    } else {
                        memcpy(v + 4, dbytes + lo, 4);
                        int32_t bidx = 0;
                        int32_t boff = (int32_t)lo;
                        memcpy(v + 8, &bidx, 4);
                        memcpy(v + 12, &boff, 4);
                    }
                }
                if (dlen > 0) {
                    uint8_t *v = views;
                    if (bad == BAD_DICT_VIEW_NEG_LEN) {
                        int32_t neg = -5;
                        memcpy(v, &neg, 4);
                    } else if (bad == BAD_DICT_VIEW_INDEX) {
                        int32_t slen = 20, bidx = 4, boff = 0;
                        memcpy(v, &slen, 4);
                        memcpy(v + 8, &bidx, 4);
                        memcpy(v + 12, &boff, 4);
                    } else if (bad == BAD_DICT_VIEW_OFFSET) {
                        int32_t slen = 20, bidx = 0, boff = (int32_t)(dbytes_len + 64u);
                        memcpy(v, &slen, 4);
                        memcpy(v + 8, &bidx, 4);
                        memcpy(v + 12, &boff, 4);
                    }
                }
                out_col->values = views;
                out_col->values_len = dlen;
                out_col->data_buffers = buf_ptrs;
                out_col->data_buffer_lens = buf_lens;
                out_col->n_data_buffers = 1;
            }
            return 1;
        }
        out_col->kind = IB_RS_COL_DICT_STRING;

        if (bad == BAD_UNKNOWN_DICT_REF) {
            /* Intentionally reference an unknown dict_id with offsets == NULL. */
            reuse_dict = 1;
            dict_id = 0xdeadbeefULL;
        }
        if (contig_zc && bad != BAD_DICT_CODE_FLAT && bad != BAD_DICT_OFFSETS_FLAT) {
            out_col->valid = cv->valid ? cv->valid + (start_row / 8u) : NULL;
            out_col->valid_len = cv->valid ? (n_sel + 7u) / 8u : 0;
            if (reuse_dict) {
                out_col->offsets = NULL;
                out_col->offsets_len = 0;
                out_col->bytes = NULL;
                out_col->bytes_len = 0;
            } else {
                out_col->offsets = (const uint32_t *)doff_p;
                out_col->offsets_len = (uint64_t)dlen + 1u;
                out_col->bytes = dbytes;
                out_col->bytes_len = dbytes_len;
            }
            out_col->codes = (const uint32_t *)(codes_p + (size_t)start_row * 4u);
            out_col->codes_len = n_sel;
            out_col->dict_id = dict_id;
            return 1;
        }
        uint8_t *bm = NULL;
        (void)count_nulls_sel(cv->valid, sel, n_sel, &bm);
        rsf_batch_add_extra(bo, bm);
        uint32_t *codes = (uint32_t *)malloc((n_sel ? (size_t)n_sel : 1u) * 4u);
        rsf_batch_add_extra(bo, codes);
        for (uint32_t i = 0; i < n_sel; i++) {
            codes[i] = rd_u32(codes_p + (size_t)sel[i] * 4u);
        }
        if (bad == BAD_DICT_CODE_FLAT && n_sel > 0) {
            codes[0] = dlen + 11u;
            if (bm) bit_set(bm, 0);
        }
        out_col->valid = bm;
        out_col->valid_len = bm ? (n_sel + 7u) / 8u : 0;
        if (bad == BAD_DICT_OFFSETS_FLAT) {
            uint32_t *bad_offs = (uint32_t *)malloc(((size_t)dlen + 1u) * 4u);
            memcpy(bad_offs, doff_p, ((size_t)dlen + 1u) * 4u);
            if (dlen >= 1) { bad_offs[0] = 9; bad_offs[1] = 2; }
            rsf_batch_add_extra(bo, bad_offs);
            out_col->offsets = bad_offs;
            out_col->offsets_len = (uint64_t)dlen + 1u;
            out_col->bytes = dbytes;
            out_col->bytes_len = dbytes_len;
        } else if (reuse_dict) {
            out_col->offsets = NULL;
            out_col->offsets_len = 0;
            out_col->bytes = NULL;
            out_col->bytes_len = 0;
        } else {
            out_col->offsets = (const uint32_t *)doff_p;
            out_col->offsets_len = (uint64_t)dlen + 1u;
            out_col->bytes = dbytes;
            out_col->bytes_len = dbytes_len;
        }
        out_col->codes = codes;
        out_col->codes_len = n_sel;
        out_col->dict_id = dict_id;
        return 1;
    }
    return 0;
}

/* ---- Ordered LIMIT (top-N) comparator and max-heap with prefix tie-keeping ---- */
static int order_col_supported(uint8_t tag) {
    switch (tag) {
    case T_BOOL: case T_INT8: case T_INT16: case T_INT32: case T_INT64:
    case T_UINT8: case T_UINT16: case T_UINT32: case T_UINT64:
    case T_FLOAT32: case T_FLOAT64:
    case T_DATE32: case T_DATE64:
    case T_TIME32_S: case T_TIME32_MS: case T_TIME64_US: case T_TIME64_NS:
    case T_TIMESTAMP_S: case T_TIMESTAMP_MS:
    case T_TIMESTAMP_US: case T_TIMESTAMPTZ_US: case T_TIMESTAMP_NS: case T_TIMESTAMPTZ_NS:
    case T_DECIMAL128: case T_INTERVAL_MDN:
    case T_UTF8: case T_BINARY: case T_FIXED_BINARY: case T_DICT_UTF8:
        return 1;
    default:
        return 0;
    }
}

static int64_t date64_floor_day(int64_t ms) {
    int64_t rem = ms % 86400000LL;
    return ms / 86400000LL - (rem < 0 ? 1 : 0);
}

static void get_str_cell(const rsf_col_def *cd, const rsf_col_view *cv, uint32_t n_rows,
                         uint32_t r, const uint8_t **ptr_out, size_t *len_out) {
    if (cd->tag == T_FIXED_BINARY) {
        *ptr_out = cv->body + (size_t)r * (size_t)cd->p1;
        *len_out = (size_t)cd->p1;
    } else if (cd->tag == T_DICT_UTF8) {
        uint32_t dlen = rd_u32(cv->body);
        const uint8_t *doff_p = cv->body + 4u;
        uint32_t dbytes_len = rd_u32(doff_p + (size_t)dlen * 4u);
        const uint8_t *dbytes = doff_p + (size_t)(dlen + 1u) * 4u;
        const uint8_t *codes_p = dbytes + dbytes_len;
        uint32_t code = rd_u32(codes_p + (size_t)r * 4u);
        uint32_t lo = rd_u32(doff_p + (size_t)code * 4u);
        uint32_t hi = rd_u32(doff_p + (size_t)(code + 1u) * 4u);
        *ptr_out = dbytes + lo;
        *len_out = (size_t)(hi - lo);
    } else {
        uint32_t lo = rd_u32(cv->body + (size_t)r * 4u);
        uint32_t hi = rd_u32(cv->body + (size_t)(r + 1u) * 4u);
        *ptr_out = cv->body + (size_t)(n_rows + 1u) * 4u + lo;
        *len_out = (size_t)(hi - lo);
    }
}

static int cmp_order_entries(const rsf_scan_job *s, rsf_topn_entry a, rsf_topn_entry b) {
    const rsf_open_job *parent = s->parent;
    const rsf_col_view *va = s->slots[a.g].ord_views;
    const rsf_col_view *vb = s->slots[b.g].ord_views;
    uint32_t na = parent->groups[a.g].n_rows;
    uint32_t nb = parent->groups[b.g].n_rows;
    for (uint64_t k = 0; k < s->n_order; k++) {
        const rsf_order_key *ok = &s->order_keys[k];
        const rsf_col_def *cd = &parent->cols[ok->col];
        const rsf_col_view *ca = &va[k];
        const rsf_col_view *cb = &vb[k];
        int ha = bit_get(ca->valid, a.row);
        int hb = bit_get(cb->valid, b.row);
        if (!ha || !hb) {
            if (!ha && !hb) continue;
            int a_null = !ha;
            return (a_null == (int)ok->nulls_first) ? -1 : 1;
        }
        int raw = 0;
        switch (cd->tag) {
        case T_BOOL: {
            int xa = bit_get(ca->body, a.row);
            int xb = bit_get(cb->body, b.row);
            raw = (xa > xb) - (xa < xb);
            break;
        }
        case T_INT8: {
            int8_t xa = (int8_t)ca->body[a.row];
            int8_t xb = (int8_t)cb->body[b.row];
            raw = (xa > xb) - (xa < xb);
            break;
        }
        case T_INT16: {
            int16_t xa = (int16_t)rd_u16(ca->body + (size_t)a.row * 2u);
            int16_t xb = (int16_t)rd_u16(cb->body + (size_t)b.row * 2u);
            raw = (xa > xb) - (xa < xb);
            break;
        }
        case T_INT32: case T_DATE32: case T_TIME32_S: case T_TIME32_MS: {
            int32_t xa = rd_i32(ca->body + (size_t)a.row * 4u);
            int32_t xb = rd_i32(cb->body + (size_t)b.row * 4u);
            raw = (xa > xb) - (xa < xb);
            break;
        }
        case T_INT64: case T_TIME64_US: case T_TIME64_NS:
        case T_TIMESTAMP_S: case T_TIMESTAMP_MS:
        case T_TIMESTAMP_US: case T_TIMESTAMPTZ_US: case T_TIMESTAMP_NS: case T_TIMESTAMPTZ_NS: {
            int64_t xa = rd_i64(ca->body + (size_t)a.row * 8u);
            int64_t xb = rd_i64(cb->body + (size_t)b.row * 8u);
            raw = (xa > xb) - (xa < xb);
            break;
        }
        case T_DATE64: {
            int64_t xa = date64_floor_day(rd_i64(ca->body + (size_t)a.row * 8u));
            int64_t xb = date64_floor_day(rd_i64(cb->body + (size_t)b.row * 8u));
            raw = (xa > xb) - (xa < xb);
            break;
        }
        case T_UINT8: {
            uint8_t xa = ca->body[a.row];
            uint8_t xb = cb->body[b.row];
            raw = (xa > xb) - (xa < xb);
            break;
        }
        case T_UINT16: {
            uint16_t xa = rd_u16(ca->body + (size_t)a.row * 2u);
            uint16_t xb = rd_u16(cb->body + (size_t)b.row * 2u);
            raw = (xa > xb) - (xa < xb);
            break;
        }
        case T_UINT32: {
            uint32_t xa = rd_u32(ca->body + (size_t)a.row * 4u);
            uint32_t xb = rd_u32(cb->body + (size_t)b.row * 4u);
            raw = (xa > xb) - (xa < xb);
            break;
        }
        case T_UINT64: {
            uint64_t xa = rd_u64(ca->body + (size_t)a.row * 8u);
            uint64_t xb = rd_u64(cb->body + (size_t)b.row * 8u);
            raw = (xa > xb) - (xa < xb);
            break;
        }
        case T_FLOAT32: {
            double xa = (double)rd_f32(ca->body + (size_t)a.row * 4u);
            double xb = (double)rd_f32(cb->body + (size_t)b.row * 4u);
            raw = cmp_total_f64(xa, xb);
            break;
        }
        case T_FLOAT64: {
            double xa = rd_f64(ca->body + (size_t)a.row * 8u);
            double xb = rd_f64(cb->body + (size_t)b.row * 8u);
            raw = cmp_total_f64(xa, xb);
            break;
        }
        case T_DECIMAL128: {
            uint64_t alo = rd_u64(ca->body + (size_t)a.row * 16u);
            int64_t ahi = rd_i64(ca->body + (size_t)a.row * 16u + 8u);
            uint64_t blo = rd_u64(cb->body + (size_t)b.row * 16u);
            int64_t bhi = rd_i64(cb->body + (size_t)b.row * 16u + 8u);
            raw = cmp_i128(ahi, alo, bhi, blo);
            break;
        }
        case T_INTERVAL_MDN: {
            int32_t am = rd_i32(ca->body + (size_t)a.row * 16u);
            int32_t ad = rd_i32(ca->body + (size_t)a.row * 16u + 4u);
            int64_t an = rd_i64(ca->body + (size_t)a.row * 16u + 8u);
            int32_t bm = rd_i32(cb->body + (size_t)b.row * 16u);
            int32_t bd = rd_i32(cb->body + (size_t)b.row * 16u + 4u);
            int64_t bn = rd_i64(cb->body + (size_t)b.row * 16u + 8u);
            __int128 ta = ((__int128)am * 30 + (__int128)ad) * (__int128)86400000000LL + (__int128)(an / 1000);
            __int128 tb = ((__int128)bm * 30 + (__int128)bd) * (__int128)86400000000LL + (__int128)(bn / 1000);
            raw = (ta > tb) - (ta < tb);
            break;
        }
        case T_UTF8: case T_BINARY: case T_FIXED_BINARY: case T_DICT_UTF8: {
            const uint8_t *pa = NULL, *pb = NULL;
            size_t la = 0, lb = 0;
            get_str_cell(cd, ca, na, a.row, &pa, &la);
            get_str_cell(cd, cb, nb, b.row, &pb, &lb);
            raw = cmp_bytes(pa, la, pb, lb);
            break;
        }
        default:
            raw = 0;
            break;
        }
        if (raw != 0) return ok->descending ? -raw : raw;
    }
    return 0;
}

static void topn_free(rsf_topn *t) {
    free(t->heap);
    free(t->ties);
    t->heap = NULL;
    t->ties = NULL;
    t->len = 0;
    t->cap = 0;
    t->heap_alloc = 0;
    t->ties_len = 0;
    t->ties_cap = 0;
}

static void topn_add_tie(rsf_topn *t, rsf_topn_entry e) {
    if (t->ties_len == t->ties_cap) {
        uint64_t nc = t->ties_cap ? t->ties_cap * 2u : 16u;
        rsf_topn_entry *nt = (rsf_topn_entry *)realloc(t->ties, (size_t)nc * sizeof(rsf_topn_entry));
        if (!nt) return;
        t->ties = nt;
        t->ties_cap = nc;
    }
    t->ties[t->ties_len++] = e;
}

static void topn_sift_up(rsf_topn *t, const rsf_scan_job *s, uint64_t idx) {
    while (idx > 0) {
        uint64_t p = (idx - 1u) / 2u;
        if (cmp_order_entries(s, t->heap[idx], t->heap[p]) > 0) {
            rsf_topn_entry tmp = t->heap[idx];
            t->heap[idx] = t->heap[p];
            t->heap[p] = tmp;
            idx = p;
        } else {
            break;
        }
    }
}

static void topn_sift_down(rsf_topn *t, const rsf_scan_job *s, uint64_t idx) {
    for (;;) {
        uint64_t l = idx * 2u + 1u;
        uint64_t r = l + 1u;
        uint64_t big = idx;
        if (l < t->len && cmp_order_entries(s, t->heap[l], t->heap[big]) > 0) big = l;
        if (r < t->len && cmp_order_entries(s, t->heap[r], t->heap[big]) > 0) big = r;
        if (big == idx) break;
        rsf_topn_entry tmp = t->heap[idx];
        t->heap[idx] = t->heap[big];
        t->heap[big] = tmp;
        idx = big;
    }
}

static void topn_push(rsf_topn *t, const rsf_scan_job *s, uint32_t g, uint32_t row) {
    rsf_topn_entry cand = { g, row };
    if (t->cap == 0) return;
    if (t->len < t->cap) {
        if (t->len == t->heap_alloc) {
            uint64_t nc = t->heap_alloc ? t->heap_alloc * 2u : 64u;
            if (nc > t->cap) nc = t->cap;
            rsf_topn_entry *nh = (rsf_topn_entry *)realloc(t->heap, (size_t)nc * sizeof(rsf_topn_entry));
            if (!nh) return;
            t->heap = nh;
            t->heap_alloc = nc;
        }
        t->heap[t->len++] = cand;
        topn_sift_up(t, s, t->len - 1u);
        return;
    }
    int c = cmp_order_entries(s, cand, t->heap[0]);
    if (c > 0) return;
    if (c == 0) {
        if (t->is_prefix) topn_add_tie(t, cand);
        return;
    }
    rsf_topn_entry old_root = t->heap[0];
    t->heap[0] = cand;
    topn_sift_down(t, s, 0);
    if (t->is_prefix) {
        if (cmp_order_entries(s, old_root, t->heap[0]) == 0) {
            topn_add_tie(t, old_root);
        } else {
            t->ties_len = 0;
        }
    }
}

static int cmp_entry_by_group(const void *pa, const void *pb) {
    const rsf_topn_entry *a = (const rsf_topn_entry *)pa;
    const rsf_topn_entry *b = (const rsf_topn_entry *)pb;
    if (a->g != b->g) return a->g < b->g ? -1 : 1;
    /* Deliberately reverse row order within a group so output is unsorted. */
    if (a->row != b->row) return a->row > b->row ? -1 : 1;
    return 0;
}

static void topn_build_emit(rsf_topn *t, int scramble, rsf_topn_entry **out_entries, uint64_t *out_len) {
    uint64_t total = t->len + t->ties_len;
    *out_entries = NULL;
    *out_len = 0;
    if (total == 0) return;
    rsf_topn_entry *arr = (rsf_topn_entry *)malloc((size_t)total * sizeof(rsf_topn_entry));
    if (!arr) return;
    if (t->len > 0) memcpy(arr, t->heap, (size_t)t->len * sizeof(rsf_topn_entry));
    if (t->ties_len > 0) memcpy(arr + t->len, t->ties, (size_t)t->ties_len * sizeof(rsf_topn_entry));
    qsort(arr, (size_t)total, sizeof(rsf_topn_entry), cmp_entry_by_group);
    if (scramble && total > 1) {
        /* Scramble rows within each contiguous group run so host re-sort is always exercised. */
        uint64_t i = 0;
        while (i < total) {
            uint64_t j = i + 1u;
            while (j < total && arr[j].g == arr[i].g) j++;
            for (uint64_t a = i, b = j - 1u; a < b; a++, b--) {
                rsf_topn_entry tmp = arr[a];
                arr[a] = arr[b];
                arr[b] = tmp;
            }
            i = j;
        }
    }
    *out_entries = arr;
    *out_len = total;
}

/* ---- Footer parsing ---- */
static int parse_footer(rsf_open_job *j, uint32_t file_idx, const uint8_t *data, size_t len) {
    size_t pos = 0;
    if (len < 4) return 0;
    uint32_t ncols = rd_u32(data + pos); pos += 4;
    if (ncols == 0 || ncols > 1024) return 0;
    rsf_col_def *cols = (rsf_col_def *)calloc(ncols, sizeof(rsf_col_def));
    if (!cols) return 0;
    for (uint32_t c = 0; c < ncols; c++) {
        if (pos + 6 > len) goto fail;
        cols[c].tag = data[pos++];
        cols[c].p1 = data[pos++];
        cols[c].p2 = data[pos++];
        cols[c].flags = data[pos++];
        uint16_t nlen = rd_u16(data + pos); pos += 2;
        if (pos + nlen > len) goto fail;
        cols[c].name = dup_str((const char *)(data + pos), nlen);
        pos += nlen;
    }
    if (file_idx == 0) {
        j->num_cols = ncols;
        j->cols = cols;
    } else {
        int match = (ncols == j->num_cols);
        for (uint32_t c = 0; match && c < ncols; c++) {
            if (cols[c].tag != j->cols[c].tag || strcmp(cols[c].name, j->cols[c].name) != 0) match = 0;
        }
        for (uint32_t c = 0; c < ncols; c++) free(cols[c].name);
        free(cols);
        cols = NULL;
        if (!match) return 0;
    }
    if (pos + 4 > len) return 0;
    uint32_t ng = rd_u32(data + pos); pos += 4;
    for (uint32_t g = 0; g < ng; g++) {
        if (pos + 33 > len) return 0;
        rsf_group_def gd;
        memset(&gd, 0, sizeof(gd));
        gd.file_idx = file_idx;
        gd.offset = rd_u64(data + pos); pos += 8;
        gd.length = rd_u32(data + pos); pos += 4;
        gd.n_rows = rd_u32(data + pos); pos += 4;
        gd.min_id = rd_i64(data + pos); pos += 8;
        gd.max_id = rd_i64(data + pos); pos += 8;
        gd.has_id_bounds = data[pos++];
        if (pos + (size_t)j->num_cols * 8u > len) return 0;
        gd.cols = (rsf_col_span *)calloc(j->num_cols, sizeof(rsf_col_span));
        for (uint32_t c = 0; c < j->num_cols; c++) {
            gd.cols[c].off = rd_u32(data + pos); pos += 4;
            gd.cols[c].len = rd_u32(data + pos); pos += 4;
        }
        if (j->num_groups == j->cap_groups) {
            uint64_t nc = j->cap_groups ? j->cap_groups * 2 : 16;
            rsf_group_def *ngd = (rsf_group_def *)realloc(j->groups, (size_t)nc * sizeof(rsf_group_def));
            if (!ngd) { free(gd.cols); return 0; }
            j->groups = ngd;
            j->cap_groups = nc;
        }
        j->groups[j->num_groups++] = gd;
    }
    return 1;
fail:
    if (cols) {
        for (uint32_t c = 0; c < ncols; c++) free(cols[c].name);
        free(cols);
    }
    return 0;
}

/* ---- Callbacks ---- */
static int opt_eq(ib_string s, const char *lit) {
    size_t n = strlen(lit);
    return s.size == n && (n == 0 || memcmp(s.data, lit, n) == 0);
}

static int32_t cb_open(void *user, const ib_rs_host *host,
                       uint64_t url_count, const ib_string *urls,
                       uint64_t opt_count, const ib_rs_option *options,
                       void **job_out, char *error) {
    rsf_ext_state *ext = (rsf_ext_state *)user;
    (void)host;
    if (url_count == 0) { set_err(error, "rsf: at least one url required"); return 0; }

    int mode = MODE_AUTO;
    int fmode = FMODE_EXACT;
    int order_mode = ORDER_MODE_PER_WORKER;
    int bad = BAD_NONE;
    int use_into = 1;
    int zero_dict_id = 0;
    uint32_t batch_rows = 0; /* 0 = whole row group; > 0 slices each row group into batch_rows chunks */
    uint64_t mix_seed = 0x517cc1b727220a95ULL;

    for (uint64_t i = 0; i < opt_count; i++) {
        if (opt_eq(options[i].key, "mode")) {
            if (opt_eq(options[i].value, "arrow")) mode = MODE_ARROW;
            else if (opt_eq(options[i].value, "flat")) mode = MODE_FLAT;
            else if (opt_eq(options[i].value, "mixed")) mode = MODE_MIXED;
            else if (opt_eq(options[i].value, "views")) mode = MODE_VIEWS;
            else { set_err(error, "rsf: unknown mode"); return 0; }
        } else if (opt_eq(options[i].key, "filter_mode")) {
            if (opt_eq(options[i].value, "exact")) fmode = FMODE_EXACT;
            else if (opt_eq(options[i].value, "may_keep")) fmode = FMODE_MAY_KEEP;
            else if (opt_eq(options[i].value, "refuse")) fmode = FMODE_REFUSE;
            else { set_err(error, "rsf: unknown filter_mode"); return 0; }
        } else if (opt_eq(options[i].key, "order_mode")) {
            if (opt_eq(options[i].value, "per_worker")) order_mode = ORDER_MODE_PER_WORKER;
            else if (opt_eq(options[i].value, "scan_wide")) order_mode = ORDER_MODE_SCAN_WIDE;
            else if (opt_eq(options[i].value, "ignore")) order_mode = ORDER_MODE_IGNORE;
            else if (opt_eq(options[i].value, "unsorted")) order_mode = ORDER_MODE_UNSORTED;
            else { set_err(error, "rsf: unknown order_mode"); return 0; }
        } else if (opt_eq(options[i].key, "bad")) {
            if (opt_eq(options[i].value, "wrong_count")) bad = BAD_WRONG_COUNT;
            else if (opt_eq(options[i].value, "wrong_null_count")) bad = BAD_WRONG_NULL_COUNT;
            else if (opt_eq(options[i].value, "bad_offsets_flat")) bad = BAD_OFFSETS_FLAT;
            else if (opt_eq(options[i].value, "bad_offsets_arrow")) bad = BAD_OFFSETS_ARROW;
            else if (opt_eq(options[i].value, "bad_dict_code_flat")) bad = BAD_DICT_CODE_FLAT;
            else if (opt_eq(options[i].value, "bad_dict_code_arrow")) bad = BAD_DICT_CODE_ARROW;
            else if (opt_eq(options[i].value, "no_buffers")) bad = BAD_NO_BUFFERS;
            else if (opt_eq(options[i].value, "wait_open")) bad = BAD_WAIT_OPEN;
            else if (opt_eq(options[i].value, "wait_scan")) bad = BAD_WAIT_SCAN;
            else if (opt_eq(options[i].value, "err_open")) bad = BAD_ERR_OPEN;
            else if (opt_eq(options[i].value, "err_describe")) bad = BAD_ERR_DESCRIBE;
            else if (opt_eq(options[i].value, "err_scan")) bad = BAD_ERR_SCAN;
            else if (opt_eq(options[i].value, "err_step_open")) bad = BAD_ERR_STEP_OPEN;
            else if (opt_eq(options[i].value, "err_step_scan")) bad = BAD_ERR_STEP_SCAN;
            else if (opt_eq(options[i].value, "err_next_read")) bad = BAD_ERR_NEXT_READ;
            else if (opt_eq(options[i].value, "bad_limit")) bad = BAD_LIMIT;
            else if (opt_eq(options[i].value, "flat_disallowed")) bad = BAD_FLAT_DISALLOWED;
            else if (opt_eq(options[i].value, "bad_view_index")) bad = BAD_VIEW_INDEX;
            else if (opt_eq(options[i].value, "bad_view_offset")) bad = BAD_VIEW_OFFSET;
            else if (opt_eq(options[i].value, "bad_view_neg_len")) bad = BAD_VIEW_NEG_LEN;
            else if (opt_eq(options[i].value, "unknown_dict_ref")) bad = BAD_UNKNOWN_DICT_REF;
            else if (opt_eq(options[i].value, "small_into")) bad = BAD_SMALL_INTO;
            else if (opt_eq(options[i].value, "short_read")) bad = BAD_SHORT_READ;
            else if (opt_eq(options[i].value, "cancel_inflight")) bad = BAD_CANCEL_INFLIGHT;
            else if (opt_eq(options[i].value, "bad_dict_offsets_flat")) bad = BAD_DICT_OFFSETS_FLAT;
            else if (opt_eq(options[i].value, "bad_dict_view_index")) bad = BAD_DICT_VIEW_INDEX;
            else if (opt_eq(options[i].value, "bad_dict_view_offset")) bad = BAD_DICT_VIEW_OFFSET;
            else if (opt_eq(options[i].value, "bad_dict_view_neg_len")) bad = BAD_DICT_VIEW_NEG_LEN;
            else if (opt_eq(options[i].value, "bad_dict_view_code")) bad = BAD_DICT_VIEW_CODE;
            else if (opt_eq(options[i].value, "unknown_dict_view_ref")) bad = BAD_UNKNOWN_DICT_VIEW_REF;
            else if (opt_eq(options[i].value, "bad_order_limit")) bad = BAD_ORDER_LIMIT;
            else { set_err(error, "rsf: unknown bad switch"); return 0; }
        } else if (opt_eq(options[i].key, "dict_id")) {
            if (opt_eq(options[i].value, "reuse")) zero_dict_id = 0;
            else if (opt_eq(options[i].value, "zero")) zero_dict_id = 1;
            else { set_err(error, "rsf: unknown dict_id mode"); return 0; }
        } else if (opt_eq(options[i].key, "read_into")) {
            if (opt_eq(options[i].value, "into")) use_into = 1;
            else if (opt_eq(options[i].value, "null")) use_into = 0;
            else { set_err(error, "rsf: unknown read_into"); return 0; }
        } else if (opt_eq(options[i].key, "batch_rows")) {
            char *tmp = dup_str(options[i].value.data, (size_t)options[i].value.size);
            unsigned long v = tmp ? strtoul(tmp, NULL, 10) : 0;
            free(tmp);
            if (v == 0) { set_err(error, "rsf: invalid batch_rows"); return 0; }
            batch_rows = (uint32_t)v;
        } else if (opt_eq(options[i].key, "seed")) {
            char *tmp = dup_str(options[i].value.data, (size_t)options[i].value.size);
            unsigned long long v = tmp ? strtoull(tmp, NULL, 10) : 0;
            free(tmp);
            mix_seed = (uint64_t)v;
        } else {
            set_err(error, "rsf: unknown option");
            return 0;
        }
    }

    if (bad == BAD_ERR_OPEN) { set_err(error, "rsf: injected open error"); return 0; }

    rsf_open_job *j = (rsf_open_job *)calloc(1, sizeof(*j));
    if (!j) { set_err(error, "rsf: oom"); return 0; }
    j->hdr.is_scan = 0;
    j->hdr.ext = ext;
    atomic_init(&j->hdr.closed, 0);
    pthread_mutex_init(&j->mu, NULL);
    j->max_workers = IB_HAS(host, ib_rs_host, max_workers) ? host->max_workers : 1u;
    j->url_count = url_count;
    j->urls = (char **)calloc((size_t)url_count, sizeof(char *));
    j->file_sizes = (uint64_t *)calloc((size_t)url_count, sizeof(uint64_t));
    for (uint64_t i = 0; i < url_count; i++) {
        j->urls[i] = dup_str(urls[i].data, (size_t)urls[i].size);
    }
    j->mode = mode;
    j->fmode = fmode;
    j->order_mode = order_mode;
    j->bad = bad;
    j->use_into = use_into;
    j->zero_dict_id = zero_dict_id;
    j->batch_rows = batch_rows;
    j->mix_seed = mix_seed;
    j->next_req_id = 1;
    atomic_fetch_add(&ext->live_jobs, 1);
    *job_out = j;
    return 1;
}

static int32_t cb_step_open(void *job, char *error) {
    rsf_open_job *j = (rsf_open_job *)job;
    pthread_mutex_lock(&j->mu);
    if (j->bad == BAD_ERR_STEP_OPEN) {
        pthread_mutex_unlock(&j->mu);
        set_err(error, "rsf: injected step_open error");
        return IB_RS_STEP_ERROR;
    }
    if (j->bad == BAD_WAIT_OPEN) {
        pthread_mutex_unlock(&j->mu);
        return IB_RS_STEP_WAIT;
    }
    if (j->has_io_err) {
        set_err(error, j->io_err);
        pthread_mutex_unlock(&j->mu);
        return IB_RS_STEP_ERROR;
    }
    if (j->cancelled) {
        set_err(error, "rsf: open cancelled");
        pthread_mutex_unlock(&j->mu);
        return IB_RS_STEP_ERROR;
    }
    if (j->stage == 6) {
        pthread_mutex_unlock(&j->mu);
        return IB_RS_STEP_DONE;
    }
    if (j->has_pending_req || j->inflight_id != 0) {
        pthread_mutex_unlock(&j->mu);
        return IB_RS_STEP_WAIT;
    }
    if (j->cur_file >= j->url_count) {
        j->stage = 6;
        pthread_mutex_unlock(&j->mu);
        return IB_RS_STEP_DONE;
    }
    const char *u = j->urls[j->cur_file];
    ib_rs_read_req r;
    memset(&r, 0, sizeof(r));
    r.id = j->next_req_id++;
    r.url.data = u;
    r.url.size = strlen(u);
    if (j->stage == 0) {
        r.kind = IB_RS_READ_SIZE;
        r.length = 8;
        j->stage = 1;
    } else if (j->stage == 2) {
        r.kind = IB_RS_READ_SUFFIX;
        r.length = 16;
        j->stage = 3;
    } else if (j->stage == 4) {
        uint64_t fsz = j->file_sizes[j->cur_file];
        r.kind = IB_RS_READ_RANGE;
        if (j->bad == BAD_SHORT_READ) {
            /* Request a range extending past EOF so host delivers a short read. */
            r.offset = fsz - 8u;
            r.length = 64u;
        } else {
            r.offset = fsz - 16u - j->cur_footer_len;
            r.length = j->cur_footer_len;
        }
        j->stage = 5;
    }
    j->pending_req = r;
    j->has_pending_req = 1;
    pthread_mutex_unlock(&j->mu);
    return IB_RS_STEP_WAIT;
}

static int32_t cb_describe(void *job, struct ArrowSchema *schema_out,
                           ib_rs_estimate *est_out, char *error) {
    rsf_open_job *j = (rsf_open_job *)job;
    if (j->bad == BAD_ERR_DESCRIBE) { set_err(error, "rsf: injected describe error"); return 0; }

    memset(schema_out, 0, sizeof(*schema_out));
    rsf_schema_priv *p = (rsf_schema_priv *)calloc(1, sizeof(*p));
    if (!p) { set_err(error, "rsf: oom"); return 0; }
    p->ext = j->hdr.ext;
    atomic_fetch_add(&j->hdr.ext->live_schemas, 1);
    schema_out->private_data = p;
    schema_out->release = rsf_release_schema;
    p->fmt_alloc = dup_str("+s", 2);
    p->name_alloc = dup_str("", 0);
    schema_out->format = p->fmt_alloc;
    schema_out->name = p->name_alloc;
    schema_out->n_children = (int64_t)j->num_cols;
    p->children_arr = (struct ArrowSchema **)calloc(j->num_cols, sizeof(struct ArrowSchema *));
    p->child_structs = (struct ArrowSchema *)calloc(j->num_cols, sizeof(struct ArrowSchema));
    for (uint32_t c = 0; c < j->num_cols; c++) {
        if (!fill_col_schema(j->hdr.ext, &j->cols[c], &p->child_structs[c])) {
            rsf_release_schema(schema_out);
            set_err(error, "rsf: failed to build column schema");
            return 0;
        }
        p->children_arr[c] = &p->child_structs[c];
    }
    schema_out->children = p->children_arr;

    if (est_out) {
        if (IB_HAS(est_out, ib_rs_estimate, flags)) est_out->flags = 0;
        if (IB_HAS(est_out, ib_rs_estimate, has_rows)) est_out->has_rows = 1;
        if (IB_HAS(est_out, ib_rs_estimate, estimated_rows)) est_out->estimated_rows = j->total_rows;
        if (IB_HAS(est_out, ib_rs_estimate, estimated_bytes)) est_out->estimated_bytes = j->total_bytes;
    }
    return 1;
}

static int rg_may_match_filters(const rsf_group_def *gd, const rsf_open_job *parent,
                                uint64_t n_filters, const rsf_filter *filters) {
    if (!gd->has_id_bounds) return 1;
    for (uint64_t i = 0; i < n_filters; i++) {
        const rsf_filter *f = &filters[i];
        if (f->col >= parent->num_cols) continue;
        if (parent->cols[f->col].tag != T_INT64 || strcmp(parent->cols[f->col].name, "id") != 0) continue;
        if (f->n_vals == 0) continue;
        if (f->op == IB_RS_OP_EQ && (f->vals[0].i64 < gd->min_id || f->vals[0].i64 > gd->max_id)) return 0;
        if (f->op == IB_RS_OP_LT && gd->min_id >= f->vals[0].i64) return 0;
        if (f->op == IB_RS_OP_LE && gd->min_id > f->vals[0].i64) return 0;
        if (f->op == IB_RS_OP_GT && gd->max_id <= f->vals[0].i64) return 0;
        if (f->op == IB_RS_OP_GE && gd->max_id < f->vals[0].i64) return 0;
    }
    return 1;
}

static int32_t cb_scan(void *table_job, const ib_rs_scan_request *req,
                       void **scan_job_out, ib_rs_scan_reply *reply, char *error) {
    rsf_open_job *parent = (rsf_open_job *)table_job;
    if (parent->bad == BAD_ERR_SCAN) { set_err(error, "rsf: injected scan error"); return 0; }

    rsf_scan_job *s = (rsf_scan_job *)calloc(1, sizeof(*s));
    if (!s) { set_err(error, "rsf: oom"); return 0; }
    s->hdr.is_scan = 1;
    s->hdr.ext = parent->hdr.ext;
    atomic_init(&s->hdr.closed, 0);
    s->parent = parent;
    pthread_mutex_init(&s->mu, NULL);
    s->max_workers = (IB_HAS(req, ib_rs_scan_request, max_workers) && req->max_workers > 0) ? req->max_workers : 1u;
    s->n_proj = IB_HAS(req, ib_rs_scan_request, columns) ? req->column_count : 0;
    if (s->n_proj > 0) {
        s->proj = (uint32_t *)malloc((size_t)s->n_proj * sizeof(uint32_t));
        memcpy(s->proj, req->columns, (size_t)s->n_proj * sizeof(uint32_t));
    }

    int all_exact = 1;
    uint64_t fcount = IB_HAS(req, ib_rs_scan_request, filters) ? req->filter_count : 0;
    uint64_t fsize = IB_HAS(req, ib_rs_scan_request, filter_size) ? req->filter_size : 0;
    uint8_t *fstatus = IB_HAS(reply, ib_rs_scan_reply, filter_status) ? reply->filter_status : NULL;
    s->n_filters = fcount;
    if (s->n_filters > 0) {
        s->filters = (rsf_filter *)calloc((size_t)s->n_filters, sizeof(rsf_filter));
    }
    for (uint64_t i = 0; i < fcount; i++) {
        const ib_rs_filter_spec *fs =
            (const ib_rs_filter_spec *)((const uint8_t *)req->filters + (size_t)i * (size_t)fsize);
        int ok = (parent->fmode != FMODE_REFUSE) &&
                 IB_ELEM_HAS(fsize, ib_rs_filter_spec, values) &&
                 (fs->column < parent->num_cols) &&
                 filter_supported(&parent->cols[fs->column], fs, fsize);
        if (!ok) {
            if (fstatus) fstatus[i] = IB_RS_FILTER_REFUSED;
            all_exact = 0;
        } else if (parent->fmode == FMODE_MAY_KEEP) {
            if (fstatus) fstatus[i] = IB_RS_FILTER_MAY_KEEP_MORE;
            all_exact = 0;
        } else {
            if (fstatus) fstatus[i] = IB_RS_FILTER_EXACT;
        }
        if (ok) {
            s->filters[i].op = fs->op;
            s->filters[i].col = fs->column;
            s->filters[i].n_vals = fs->value_count;
            if (fs->value_count > 0) {
                s->filters[i].vals = (rsf_fval *)calloc((size_t)fs->value_count, sizeof(rsf_fval));
                for (uint64_t k = 0; k < fs->value_count; k++) {
                    const ib_rs_filter_value *fv =
                        (const ib_rs_filter_value *)((const uint8_t *)fs->values + (size_t)k * (size_t)fs->value_size);
                    s->filters[i].vals[k].kind = fv->kind;
                    s->filters[i].vals[k].scale = fv->scale;
                    s->filters[i].vals[k].i64 = fv->i64;
                    s->filters[i].vals[k].u64 = fv->u64;
                    s->filters[i].vals[k].f64 = fv->f64;
                    if (fv->kind == IB_RS_VAL_BYTES && fv->bytes.size > 0) {
                        s->filters[i].vals[k].bytes = (uint8_t *)malloc((size_t)fv->bytes.size);
                        memcpy(s->filters[i].vals[k].bytes, fv->bytes.data, (size_t)fv->bytes.size);
                        s->filters[i].vals[k].bytes_len = fv->bytes.size;
                    }
                }
            }
        }
    }
    s->exact_filters = (parent->fmode == FMODE_EXACT);
    uint8_t req_has_limit = IB_HAS(req, ib_rs_scan_request, has_limit) ? req->has_limit : 0;
    uint64_t req_limit = IB_HAS(req, ib_rs_scan_request, limit) ? req->limit : 0;
    uint64_t req_ord_count = IB_HAS(req, ib_rs_scan_request, order_flags) ? req->order_count : 0;
    uint64_t req_ord_size = IB_HAS(req, ib_rs_scan_request, order_flags) ? req->order_size : 0;
    uint64_t req_ord_limit = IB_HAS(req, ib_rs_scan_request, order_flags) ? req->order_limit : 0;
    uint64_t req_ord_flags = IB_HAS(req, ib_rs_scan_request, order_flags) ? req->order_flags : 0;
    if (req_ord_count > 0 && req_ord_limit > 0) {
        atomic_fetch_add(&parent->hdr.ext->order_pushes, 1);
    }
    if (parent->bad == BAD_LIMIT || (parent->bad == BAD_ORDER_LIMIT && req_ord_count > 0)) {
        if (parent->bad == BAD_LIMIT && fcount > 0 && fstatus) fstatus[0] = IB_RS_FILTER_REFUSED;
        if (IB_HAS(reply, ib_rs_scan_reply, limit_applied)) reply->limit_applied = 1; /* intentionally violates contract */
    } else if (req_has_limit && req_ord_count == 0 && all_exact) {
        if (IB_HAS(reply, ib_rs_scan_reply, limit_applied)) reply->limit_applied = 1;
        s->has_limit = 1;
        s->limit = req_limit;
    } else {
        if (IB_HAS(reply, ib_rs_scan_reply, limit_applied)) reply->limit_applied = 0;
    }

    int ord_flags_ok = (req_ord_flags & ~(uint64_t)IB_RS_ORDER_PREFIX) == 0;
    if (req_ord_count > 0 && req_ord_limit > 0 && req->order_keys != NULL &&
        IB_ELEM_HAS(req_ord_size, ib_rs_order_key, nulls_first) &&
        all_exact && ord_flags_ok && parent->order_mode != ORDER_MODE_IGNORE) {
        int keys_ok = 1;
        s->order_keys = (rsf_order_key *)calloc((size_t)req_ord_count, sizeof(rsf_order_key));
        for (uint64_t k = 0; k < req_ord_count; k++) {
            const ib_rs_order_key *ok =
                (const ib_rs_order_key *)((const uint8_t *)req->order_keys + (size_t)k * (size_t)req_ord_size);
            if (ok->column >= parent->num_cols || !order_col_supported(parent->cols[ok->column].tag)) {
                keys_ok = 0;
                break;
            }
            s->order_keys[k].col = ok->column;
            s->order_keys[k].descending = ok->descending ? 1u : 0u;
            s->order_keys[k].nulls_first = ok->nulls_first ? 1u : 0u;
        }
        if (keys_ok) {
            s->has_order = 1;
            s->n_order = req_ord_count;
            s->order_limit = req_ord_limit;
            s->order_prefix = (req_ord_flags & (uint64_t)IB_RS_ORDER_PREFIX) != 0;
            s->global_topn.cap = req_ord_limit;
            s->global_topn.is_prefix = s->order_prefix;
        } else {
            free(s->order_keys);
            s->order_keys = NULL;
        }
    }

    s->next_req_id = 1;
    s->slots = (rsf_rg_slot *)calloc(parent->num_groups ? (size_t)parent->num_groups : 1u, sizeof(rsf_rg_slot));
    s->id_to_group = (uint64_t *)calloc(parent->num_groups + 2u, sizeof(uint64_t));
    s->wcur = (rsf_worker_cur *)calloc(s->max_workers ? (size_t)s->max_workers : 1u, sizeof(rsf_worker_cur));
    for (uint32_t w = 0; w < (s->max_workers ? s->max_workers : 1u); w++) {
        if (s->n_proj > 0) {
            s->wcur[w].last_dict_id = (uint64_t *)calloc((size_t)s->n_proj, sizeof(uint64_t));
        }
        if (s->has_order) {
            s->wcur[w].topn.cap = s->order_limit;
            s->wcur[w].topn.is_prefix = s->order_prefix;
        }
    }
    s->active_groups = 0;
    s->groups_merged = 0;
    for (uint64_t g = 0; g < parent->num_groups; g++) {
        if (parent->fmode != FMODE_REFUSE && !rg_may_match_filters(&parent->groups[g], parent, s->n_filters, s->filters)) {
            s->slots[g].state = RG_DONE; /* pruned whole row group */
        } else {
            s->slots[g].state = RG_EMPTY;
            s->active_groups++;
        }
    }
    atomic_init(&s->emitted_rows, 0);
    atomic_init(&s->batches_out, 0);
    atomic_fetch_add(&parent->hdr.ext->live_jobs, 1);
    *scan_job_out = s;
    return 1;
}

static int32_t cb_step_scan(void *job, uint32_t worker, uint8_t allow_flat,
                            ib_rs_batch *batch, char *error) {
    rsf_scan_job *s = (rsf_scan_job *)job;
    rsf_open_job *parent = s->parent;
    atomic_fetch_or(&s->hdr.ext->workers_mask, (uint64_t)1u << (worker & 63u));
    if (!s->hdr.ext->parallel && worker != 0) {
        set_err(error, "rsf: non-parallel source invoked with worker != 0");
        return IB_RS_STEP_ERROR;
    }
    if (parent->bad == BAD_ERR_STEP_SCAN) {
        set_err(error, "rsf: injected step_scan error");
        return IB_RS_STEP_ERROR;
    }
    if (parent->bad == BAD_WAIT_SCAN) {
        return IB_RS_STEP_WAIT;
    }

    rsf_worker_cur *wc = (worker < s->max_workers) ? &s->wcur[worker] : &s->wcur[0];
    uint64_t claimed_g = UINT64_MAX;
    uint8_t *rg_buf = NULL;
    uint64_t rg_len = 0;
    uint32_t *sel = NULL;
    uint32_t n_sel = 0;
    uint32_t slice_start = 0;
    uint32_t slice_n = 0;
    int all_rows = 1;
    int free_rg_on_release = 1;

    if (s->has_order) {
        /* Ordered LIMIT (top-N) pruning path: per_worker or scan_wide/unsorted. */
        if (wc->emit_active) {
            if (wc->emit_pos >= wc->emit_len) return IB_RS_STEP_DONE;
            uint32_t g0 = wc->emit_entries[wc->emit_pos].g;
            uint64_t end = wc->emit_pos + 1u;
            uint64_t max_take = parent->batch_rows > 0 ? parent->batch_rows : UINT64_MAX;
            while (end < wc->emit_len && wc->emit_entries[end].g == g0 && (end - wc->emit_pos) < max_take) {
                end++;
            }
            uint32_t cnt = (uint32_t)(end - wc->emit_pos);
            free(wc->sel);
            wc->sel = (uint32_t *)malloc((size_t)cnt * sizeof(uint32_t));
            for (uint32_t i = 0; i < cnt; i++) wc->sel[i] = wc->emit_entries[wc->emit_pos + i].row;
            wc->emit_pos = end;
            claimed_g = g0;
            rg_buf = s->slots[g0].buf;
            rg_len = s->slots[g0].buf_len;
            sel = wc->sel;
            n_sel = cnt;
            slice_start = 0;
            slice_n = cnt;
            all_rows = 0;
            free_rg_on_release = 0; /* owned by s->slots[g0] until cb_close */
        } else {
            int any_pending = 0;
            int queued_any = 0;
            pthread_mutex_lock(&s->mu);
            if (s->has_io_err) {
                set_err(error, s->io_err);
                pthread_mutex_unlock(&s->mu);
                return IB_RS_STEP_ERROR;
            }
            if (s->cancelled) {
                pthread_mutex_unlock(&s->mu);
                return IB_RS_STEP_DONE;
            }
            uint64_t prefetch_target = (uint64_t)s->max_workers * 2u;
            if (prefetch_target < 2) prefetch_target = 2;
            uint64_t active = 0;
            for (uint64_t g = 0; g < parent->num_groups; g++) {
                if (s->slots[g].state == RG_QUEUED || s->slots[g].state == RG_INFLIGHT || s->slots[g].state == RG_READY) {
                    active++;
                }
            }
            while (active < prefetch_target && s->next_to_queue < parent->num_groups) {
                uint64_t g = s->next_to_queue++;
                if (s->slots[g].state == RG_EMPTY) {
                    s->slots[g].state = RG_QUEUED;
                    active++;
                    queued_any = 1;
                }
            }
            if (parent->bad == BAD_CANCEL_INFLIGHT && s->inflight_count > 0) {
                pthread_mutex_unlock(&s->mu);
                set_err(error, "rsf: injected error while reads in flight");
                return IB_RS_STEP_ERROR;
            }
            for (uint64_t g = 0; g < parent->num_groups; g++) {
                if (s->slots[g].state == RG_READY) {
                    claimed_g = g;
                    rg_buf = s->slots[g].buf;
                    rg_len = s->slots[g].buf_len;
                    s->slots[g].state = RG_HELD; /* keep buf alive for top-N comparisons and emission */
                    break;
                }
            }
            if (claimed_g == UINT64_MAX) {
                for (uint64_t g = 0; g < parent->num_groups; g++) {
                    int st = s->slots[g].state;
                    if (st == RG_EMPTY || st == RG_QUEUED || st == RG_INFLIGHT || st == RG_READY) {
                        any_pending = 1;
                        break;
                    }
                }
            }
            pthread_mutex_unlock(&s->mu);

            if (claimed_g == UINT64_MAX) {
                if (any_pending) return queued_any ? IB_RS_STEP_MORE : IB_RS_STEP_WAIT;
                if (parent->order_mode == ORDER_MODE_PER_WORKER) {
                    topn_build_emit(&wc->topn, 1, &wc->emit_entries, &wc->emit_len);
                    wc->emit_pos = 0;
                    wc->emit_active = 1;
                    return (wc->emit_len > 0) ? IB_RS_STEP_MORE : IB_RS_STEP_DONE;
                }
                /* In scan_wide/unsorted mode, the last worker to finish merging emits global_topn. */
                return IB_RS_STEP_DONE;
            }

            const rsf_group_def *gd = &parent->groups[claimed_g];
            uint32_t n_rows = gd->n_rows;
            rsf_col_view *ov = (rsf_col_view *)calloc((size_t)s->n_order, sizeof(rsf_col_view));
            for (uint64_t k = 0; k < s->n_order; k++) {
                uint32_t col = s->order_keys[k].col;
                if (!parse_col_view(rg_buf, rg_len, gd->cols[col], n_rows, &ov[k])) {
                    free(ov);
                    set_err(error, "rsf: corrupt order key column");
                    return IB_RS_STEP_ERROR;
                }
            }
            s->slots[claimed_g].ord_views = ov;

            int any_active_filter = 0;
            if (s->exact_filters) {
                for (uint64_t fi = 0; fi < s->n_filters; fi++) {
                    if (s->filters[fi].op != 0) { any_active_filter = 1; break; }
                }
            }
            uint32_t *matched = NULL;
            uint32_t n_matched = n_rows;
            if (any_active_filter) {
                matched = (uint32_t *)malloc((n_rows ? (size_t)n_rows : 1u) * sizeof(uint32_t));
                rsf_col_view *fviews = (rsf_col_view *)calloc(parent->num_cols, sizeof(rsf_col_view));
                for (uint64_t fi = 0; fi < s->n_filters; fi++) {
                    if (s->filters[fi].op == 0) continue;
                    uint32_t col = s->filters[fi].col;
                    if (!parse_col_view(rg_buf, rg_len, gd->cols[col], n_rows, &fviews[col])) {
                        free(fviews); free(matched);
                        set_err(error, "rsf: corrupt row group column");
                        return IB_RS_STEP_ERROR;
                    }
                }
                n_matched = 0;
                for (uint32_t r = 0; r < n_rows; r++) {
                    int keep = 1;
                    for (uint64_t fi = 0; fi < s->n_filters; fi++) {
                        if (s->filters[fi].op == 0) continue;
                        uint32_t col = s->filters[fi].col;
                        if (!eval_one_filter_row(&parent->cols[col], &fviews[col], n_rows, r, &s->filters[fi])) {
                            keep = 0;
                            break;
                        }
                    }
                    if (keep) matched[n_matched++] = r;
                }
                free(fviews);
            }
            if (parent->order_mode == ORDER_MODE_PER_WORKER) {
                for (uint32_t i = 0; i < n_matched; i++) {
                    uint32_t r = matched ? matched[i] : i;
                    topn_push(&wc->topn, s, (uint32_t)claimed_g, r);
                }
                free(matched);
                return IB_RS_STEP_MORE;
            }
            int is_last = 0;
            pthread_mutex_lock(&s->mu);
            for (uint32_t i = 0; i < n_matched; i++) {
                uint32_t r = matched ? matched[i] : i;
                topn_push(&s->global_topn, s, (uint32_t)claimed_g, r);
            }
            s->groups_merged++;
            if (s->groups_merged == s->active_groups) {
                is_last = 1;
                topn_build_emit(&s->global_topn, 1, &wc->emit_entries, &wc->emit_len);
                wc->emit_pos = 0;
                wc->emit_active = 1;
            }
            pthread_mutex_unlock(&s->mu);
            free(matched);
            if (is_last && wc->emit_len == 0) return IB_RS_STEP_DONE;
            return IB_RS_STEP_MORE;
        }
    } else if (wc->rg_buf != NULL && wc->pos < wc->n_sel) {
        claimed_g = wc->g;
        rg_buf = wc->rg_buf;
        rg_len = wc->rg_len;
        all_rows = wc->all_rows;
        slice_start = wc->pos;
        uint32_t rem = wc->n_sel - wc->pos;
        slice_n = (parent->batch_rows > 0 && rem > parent->batch_rows) ? parent->batch_rows : rem;
        wc->pos += slice_n;
        sel = wc->sel ? (wc->sel + slice_start) : NULL;
        n_sel = slice_n;
        if (wc->pos >= wc->n_sel) {
            /* Last slice of this row group: hand rg_buf ownership to batch release. */
            free_rg_on_release = 1;
            wc->rg_buf = NULL;
            wc->rg_len = 0;
            wc->n_sel = 0;
            wc->pos = 0;
        } else {
            free_rg_on_release = 0;
        }
    } else {
        /* Claim a ready row group or queue more reads. */
        int all_done = 0;
        int queued_any = 0;

        pthread_mutex_lock(&s->mu);
        if (s->has_io_err) {
            set_err(error, s->io_err);
            pthread_mutex_unlock(&s->mu);
            return IB_RS_STEP_ERROR;
        }
        if (s->cancelled) {
            pthread_mutex_unlock(&s->mu);
            return IB_RS_STEP_DONE;
        }
        if (s->has_limit && atomic_load(&s->emitted_rows) >= s->limit) {
            pthread_mutex_unlock(&s->mu);
            return IB_RS_STEP_DONE;
        }

        /* Prefetch up to max_workers * 2 row groups into RG_QUEUED */
        uint64_t prefetch_target = (uint64_t)s->max_workers * 2u;
        if (prefetch_target < 2) prefetch_target = 2;
        uint64_t active = 0;
        for (uint64_t g = 0; g < parent->num_groups; g++) {
            if (s->slots[g].state == RG_QUEUED || s->slots[g].state == RG_INFLIGHT || s->slots[g].state == RG_READY) {
                active++;
            }
        }
        while (active < prefetch_target && s->next_to_queue < parent->num_groups) {
            uint64_t g = s->next_to_queue++;
            if (s->slots[g].state == RG_EMPTY) {
                s->slots[g].state = RG_QUEUED;
                active++;
                queued_any = 1;
            }
        }

        if (parent->bad == BAD_CANCEL_INFLIGHT && s->inflight_count > 0) {
            pthread_mutex_unlock(&s->mu);
            set_err(error, "rsf: injected error while reads in flight");
            return IB_RS_STEP_ERROR;
        }
        /* Pick first READY row group */
        for (uint64_t g = 0; g < parent->num_groups; g++) {
            if (s->slots[g].state == RG_READY) {
                claimed_g = g;
                rg_buf = s->slots[g].buf;
                rg_len = s->slots[g].buf_len;
                s->slots[g].buf = NULL;
                s->slots[g].buf_len = 0;
                s->slots[g].state = RG_DONE;
                break;
            }
        }
        if (claimed_g == UINT64_MAX) {
            all_done = 1;
            for (uint64_t g = 0; g < parent->num_groups; g++) {
                if (s->slots[g].state != RG_DONE) { all_done = 0; break; }
            }
        }
        pthread_mutex_unlock(&s->mu);

        if (claimed_g == UINT64_MAX) {
            if (all_done) return IB_RS_STEP_DONE;
            return queued_any ? IB_RS_STEP_MORE : IB_RS_STEP_WAIT;
        }

        const rsf_group_def *gd = &parent->groups[claimed_g];
        uint32_t n_rows = gd->n_rows;

        /* Evaluate exact filters if active; otherwise fast-path all rows! */
        int any_active_filter = 0;
        if (s->exact_filters) {
            for (uint64_t fi = 0; fi < s->n_filters; fi++) {
                if (s->filters[fi].op != 0) { any_active_filter = 1; break; }
            }
        }

        uint32_t *full_sel = NULL;
        uint32_t full_n_sel = n_rows;
        all_rows = 1;
        if (any_active_filter) {
            all_rows = 0;
            full_sel = (uint32_t *)malloc((n_rows ? (size_t)n_rows : 1u) * sizeof(uint32_t));
            rsf_col_view *fviews = (rsf_col_view *)calloc(parent->num_cols, sizeof(rsf_col_view));
            for (uint64_t fi = 0; fi < s->n_filters; fi++) {
                if (s->filters[fi].op == 0) continue;
                uint32_t col = s->filters[fi].col;
                if (!parse_col_view(rg_buf, rg_len, gd->cols[col], n_rows, &fviews[col])) {
                    free(fviews); free(full_sel); free(rg_buf);
                    set_err(error, "rsf: corrupt row group column");
                    return IB_RS_STEP_ERROR;
                }
            }
            full_n_sel = 0;
            for (uint32_t r = 0; r < n_rows; r++) {
                int keep = 1;
                for (uint64_t fi = 0; fi < s->n_filters; fi++) {
                    if (s->filters[fi].op == 0) continue;
                    uint32_t col = s->filters[fi].col;
                    if (!eval_one_filter_row(&parent->cols[col], &fviews[col], n_rows, r, &s->filters[fi])) {
                        keep = 0;
                        break;
                    }
                }
                if (keep) full_sel[full_n_sel++] = r;
            }
            free(fviews);
        }

        /* Apply exact LIMIT atomically across workers */
        if (s->has_limit && full_n_sel > 0) {
            uint64_t prev = atomic_fetch_add(&s->emitted_rows, full_n_sel);
            if (prev >= s->limit) {
                full_n_sel = 0;
            } else if (prev + full_n_sel > s->limit) {
                full_n_sel = (uint32_t)(s->limit - prev);
                all_rows = 0;
            }
        }
        if (full_n_sel == 0) {
            free(full_sel);
            free(rg_buf);
            return IB_RS_STEP_MORE;
        }

        slice_start = 0;
        slice_n = (parent->batch_rows > 0 && full_n_sel > parent->batch_rows) ? parent->batch_rows : full_n_sel;
        free(wc->sel);
        wc->sel = full_sel;
        if (slice_n < full_n_sel) {
            wc->g = claimed_g;
            wc->rg_buf = rg_buf;
            wc->rg_len = rg_len;
            wc->n_sel = full_n_sel;
            wc->pos = slice_n;
            wc->all_rows = all_rows;
            free_rg_on_release = 0;
        } else {
            wc->rg_buf = NULL;
            wc->rg_len = 0;
            wc->n_sel = 0;
            wc->pos = 0;
            free_rg_on_release = 1;
        }
        sel = full_sel;
        n_sel = slice_n;
    }

    const rsf_group_def *gd = &parent->groups[claimed_g];
    uint32_t n_rows = gd->n_rows;

    uint32_t *temp_sel = NULL;
    if (!sel && (parent->mode == MODE_ARROW || parent->mode == MODE_MIXED || !allow_flat || !all_rows ||
                 (slice_start % 8u != 0) ||
                 parent->bad == BAD_OFFSETS_FLAT || parent->bad == BAD_DICT_CODE_FLAT ||
                 parent->bad == BAD_DICT_OFFSETS_FLAT || parent->bad == BAD_DICT_VIEW_CODE)) {
        temp_sel = (uint32_t *)malloc((size_t)n_sel * sizeof(uint32_t));
        for (uint32_t i = 0; i < n_sel; i++) temp_sel[i] = slice_start + i;
        sel = temp_sel;
    }

    uint64_t bnum = atomic_fetch_add(&s->batches_out, 1);
    int force_flat = (parent->bad == BAD_FLAT_DISALLOWED || parent->bad == BAD_VIEW_INDEX ||
                      parent->bad == BAD_VIEW_OFFSET || parent->bad == BAD_VIEW_NEG_LEN ||
                      parent->bad == BAD_UNKNOWN_DICT_REF || parent->bad == BAD_DICT_OFFSETS_FLAT ||
                      parent->bad == BAD_DICT_VIEW_INDEX || parent->bad == BAD_DICT_VIEW_OFFSET ||
                      parent->bad == BAD_DICT_VIEW_NEG_LEN || parent->bad == BAD_DICT_VIEW_CODE ||
                      parent->bad == BAD_UNKNOWN_DICT_VIEW_REF);
    int force_views = (parent->bad == BAD_VIEW_INDEX || parent->bad == BAD_VIEW_OFFSET ||
                       parent->bad == BAD_VIEW_NEG_LEN || parent->bad == BAD_DICT_VIEW_INDEX ||
                       parent->bad == BAD_DICT_VIEW_OFFSET || parent->bad == BAD_DICT_VIEW_NEG_LEN ||
                       parent->bad == BAD_DICT_VIEW_CODE || parent->bad == BAD_UNKNOWN_DICT_VIEW_REF);

    if (!IB_HAS(batch, ib_rs_batch, owner) || !IB_ELEM_HAS(batch->col_size, ib_rs_batch_col, arrow)) {
        free(temp_sel);
        if (free_rg_on_release) free(rg_buf);
        set_err(error, "rsf: ib_rs_batch or ib_rs_batch_col too small");
        return IB_RS_STEP_ERROR;
    }

    rsf_batch_owner *bo = (rsf_batch_owner *)calloc(1, sizeof(*bo));
    bo->ext = s->hdr.ext;
    bo->rg_buf = free_rg_on_release ? rg_buf : NULL;
    atomic_fetch_add(&s->hdr.ext->live_batches, 1);

    batch->n_rows = n_sel;
    batch->col_count = s->n_proj;
    batch->bytes = (n_rows > 0) ? ((rg_len * (uint64_t)n_sel) / (uint64_t)n_rows + 1u) : rg_len;
    batch->release = rsf_release_batch;
    batch->owner = bo;

    uint64_t col_stride = batch->col_size;
    for (uint64_t i = 0; i < s->n_proj; i++) {
        ib_rs_batch_col *dst_col = (ib_rs_batch_col *)((uint8_t *)batch->cols + (size_t)i * (size_t)col_stride);
        uint32_t col_idx = s->proj[i];
        const rsf_col_def *cd = &parent->cols[col_idx];
        rsf_col_view cv;
        if (!parse_col_view(rg_buf, rg_len, gd->cols[col_idx], n_rows, &cv)) {
            free(temp_sel);
            set_err(error, "rsf: corrupt projected column");
            return IB_RS_STEP_ERROR;
        }
        int col_bad = (i == 0) ? parent->bad : BAD_NONE;
        int col_flat = 0;
        int col_views = 0;
        if (force_flat) {
            col_flat = 1;
            col_views = force_views;
        } else if (allow_flat) {
            if (parent->mode == MODE_FLAT || parent->mode == MODE_AUTO) {
                col_flat = 1;
            } else if (parent->mode == MODE_VIEWS) {
                col_flat = 1;
                col_views = 1;
            } else if (parent->mode == MODE_MIXED) {
                /* Per-column, per-batch deterministic random selection across Arrow / Flat / StringView. */
                uint64_t h = parent->mix_seed ^ (claimed_g * 0x9e3779b97f4a7c15ULL) ^
                             (bnum * 0xbf58476d1ce4e5b9ULL) ^ (i * 0x94d049bb133111ebULL);
                h ^= h >> 30;
                h *= 0xbf58476d1ce4e5b9ULL;
                h ^= h >> 27;
                h *= 0x94d049bb133111ebULL;
                h ^= h >> 31;
                if (cd->tag == T_UTF8 || cd->tag == T_BINARY || cd->tag == T_DICT_UTF8) {
                    uint64_t pick = h % 3u;
                    col_flat = (pick != 0);
                    col_views = (pick == 2);
                } else {
                    col_flat = ((h & 1u) != 0);
                }
            }
        }
        if (col_flat && tag_supports_flat(cd->tag) &&
            col_bad != BAD_WRONG_COUNT && col_bad != BAD_WRONG_NULL_COUNT &&
            col_bad != BAD_OFFSETS_ARROW && col_bad != BAD_DICT_CODE_ARROW && col_bad != BAD_NO_BUFFERS) {
            uint64_t dict_id = 0;
            int reuse_dict = 0;
            if (cd->tag == T_DICT_UTF8) {
                if (parent->zero_dict_id) {
                    dict_id = 0;
                    reuse_dict = 0;
                } else {
                    dict_id = (claimed_g + 1u) * 1000u + col_idx + 1u;
                    if (wc->last_dict_id && wc->last_dict_id[i] == dict_id) {
                        reuse_dict = 1;
                    } else if (wc->last_dict_id) {
                        wc->last_dict_id[i] = dict_id;
                    }
                }
            }
            if (!sel && !col_views && (cd->tag == T_UTF8 || cd->tag == T_BINARY) && (slice_start != 0 || n_sel != n_rows)) {
                temp_sel = (uint32_t *)malloc((size_t)n_sel * sizeof(uint32_t));
                for (uint32_t k = 0; k < n_sel; k++) temp_sel[k] = slice_start + k;
                sel = temp_sel;
            }
            if (!build_flat_col(cd, &cv, n_rows, sel, slice_start, n_sel, all_rows, dict_id, reuse_dict, col_views, col_bad, bo, dst_col)) {
                free(temp_sel);
                set_err(error, "rsf: failed to build flat column");
                return IB_RS_STEP_ERROR;
            }
        } else {
            if (!sel) {
                temp_sel = (uint32_t *)malloc((size_t)n_sel * sizeof(uint32_t));
                for (uint32_t k = 0; k < n_sel; k++) temp_sel[k] = slice_start + k;
                sel = temp_sel;
            }
            if (!build_arrow_col(s->hdr.ext, cd, &cv, n_rows, sel, n_sel, col_bad, dst_col)) {
                free(temp_sel);
                set_err(error, "rsf: failed to build arrow column");
                return IB_RS_STEP_ERROR;
            }
        }
    }
    free(temp_sel);
    if (free_rg_on_release && wc->sel) {
        free(wc->sel);
        wc->sel = NULL;
    }
    atomic_fetch_add(&s->hdr.ext->rows_emitted, n_sel);
    return IB_RS_STEP_ROWS;
}

static uint8_t *alloc_guarded_into(rsf_ext_state *ext, uint64_t n) {
    uint8_t *p = (uint8_t *)malloc((size_t)n + 8u);
    if (!p) return NULL;
    memset(p + n, 0xA5, 8u);
    atomic_fetch_add(&ext->live_read_bufs, 1);
    return p;
}

static void check_and_release_into(rsf_ext_state *ext, uint8_t *p, uint64_t n, int do_free) {
    if (!p) return;
    for (size_t i = 0; i < 8u; i++) {
        if (p[n + i] != 0xA5) {
            atomic_fetch_add(&ext->into_overflow, 1);
            break;
        }
    }
    atomic_fetch_sub(&ext->live_read_bufs, 1);
    if (do_free) free(p);
}

static int32_t cb_next_read(void *job, ib_rs_read_req *req_out, char *error) {
    rsf_job_hdr *hdr = (rsf_job_hdr *)job;
    if (!hdr->is_scan) {
        rsf_open_job *j = (rsf_open_job *)job;
        pthread_mutex_lock(&j->mu);
        if (j->bad == BAD_ERR_NEXT_READ) {
            pthread_mutex_unlock(&j->mu);
            set_err(error, "rsf: injected next_read error");
            return -1;
        }
        if (!j->has_pending_req) {
            pthread_mutex_unlock(&j->mu);
            return 0;
        }
        uint8_t *into = NULL;
        uint64_t into_sz = 0;
        if (j->use_into && IB_HAS(req_out, ib_rs_read_req, into_size)) {
            into_sz = j->pending_req.length;
            if (j->bad == BAD_SMALL_INTO && j->stage == 3 && into_sz > 4) {
                into_sz = 4; /* intentionally smaller than 16-byte trailer */
            }
            into = alloc_guarded_into(j->hdr.ext, into_sz);
            if (!into) {
                pthread_mutex_unlock(&j->mu);
                set_err(error, "rsf: oom allocating open into buffer");
                return -1;
            }
        }
        if (IB_HAS(req_out, ib_rs_read_req, id)) req_out->id = j->pending_req.id;
        if (IB_HAS(req_out, ib_rs_read_req, kind)) req_out->kind = j->pending_req.kind;
        if (IB_HAS(req_out, ib_rs_read_req, reserved)) req_out->reserved = 0;
        if (IB_HAS(req_out, ib_rs_read_req, url)) req_out->url = j->pending_req.url;
        if (IB_HAS(req_out, ib_rs_read_req, offset)) req_out->offset = j->pending_req.offset;
        if (IB_HAS(req_out, ib_rs_read_req, length)) req_out->length = j->pending_req.length;
        if (IB_HAS(req_out, ib_rs_read_req, into)) req_out->into = into;
        if (IB_HAS(req_out, ib_rs_read_req, into_size)) req_out->into_size = into_sz;
        j->has_pending_req = 0;
        j->inflight_id = j->pending_req.id;
        j->inflight_into = into;
        j->inflight_into_size = into_sz;
        atomic_fetch_add(&j->hdr.ext->reads_pulled, 1);
        pthread_mutex_unlock(&j->mu);
        return 1;
    }
    rsf_scan_job *s = (rsf_scan_job *)job;
    rsf_open_job *parent = s->parent;
    pthread_mutex_lock(&s->mu);
    if (parent->bad == BAD_ERR_NEXT_READ) {
        pthread_mutex_unlock(&s->mu);
        set_err(error, "rsf: injected next_read error");
        return -1;
    }
    for (uint64_t g = 0; g < parent->num_groups; g++) {
        if (s->slots[g].state == RG_QUEUED) {
            const rsf_group_def *gd = &parent->groups[g];
            const char *u = parent->urls[gd->file_idx];
            uint8_t *into = NULL;
            uint64_t into_sz = 0;
            if (parent->use_into && IB_HAS(req_out, ib_rs_read_req, into_size)) {
                into_sz = gd->length;
                if (parent->bad == BAD_SMALL_INTO && into_sz > 4) {
                    into_sz = 4; /* intentionally smaller than row group */
                }
                into = alloc_guarded_into(s->hdr.ext, into_sz);
                if (!into) {
                    pthread_mutex_unlock(&s->mu);
                    set_err(error, "rsf: oom allocating scan into buffer");
                    return -1;
                }
            }
            uint64_t rid = s->next_req_id++;
            s->slots[g].state = RG_INFLIGHT;
            s->slots[g].req_id = rid;
            s->slots[g].into_buf = into;
            s->slots[g].into_size = into_sz;
            s->id_to_group[rid] = g;
            s->inflight_count++;
            if (IB_HAS(req_out, ib_rs_read_req, id)) req_out->id = rid;
            if (IB_HAS(req_out, ib_rs_read_req, kind)) req_out->kind = IB_RS_READ_RANGE;
            if (IB_HAS(req_out, ib_rs_read_req, reserved)) req_out->reserved = 0;
            if (IB_HAS(req_out, ib_rs_read_req, url)) {
                req_out->url.data = u;
                req_out->url.size = strlen(u);
            }
            if (IB_HAS(req_out, ib_rs_read_req, offset)) req_out->offset = gd->offset;
            if (IB_HAS(req_out, ib_rs_read_req, length)) req_out->length = gd->length;
            if (IB_HAS(req_out, ib_rs_read_req, into)) req_out->into = into;
            if (IB_HAS(req_out, ib_rs_read_req, into_size)) req_out->into_size = into_sz;
            atomic_fetch_add(&s->hdr.ext->reads_pulled, 1);
            pthread_mutex_unlock(&s->mu);
            return 1;
        }
    }
    pthread_mutex_unlock(&s->mu);
    return 0;
}

static void cb_read_done(void *job, uint64_t id, const uint8_t *data, uint64_t size, int32_t status) {
    rsf_job_hdr *hdr = (rsf_job_hdr *)job;
    atomic_fetch_add(&hdr->ext->reads_done, 1);
    if (status == IB_RS_IO_CANCELLED) {
        atomic_fetch_add(&hdr->ext->cancelled_reads, 1);
    }
    if (!hdr->is_scan) {
        rsf_open_job *j = (rsf_open_job *)job;
        pthread_mutex_lock(&j->mu);
        uint8_t *owned_into = NULL;
        uint64_t owned_sz = 0;
        if (j->inflight_id == id) {
            j->inflight_id = 0;
            owned_into = j->inflight_into;
            owned_sz = j->inflight_into_size;
            j->inflight_into = NULL;
            j->inflight_into_size = 0;
        }
        if (owned_into && data != owned_into) {
            atomic_fetch_add(&j->hdr.ext->bad_into_ptrs, 1);
        }
        if (status != IB_RS_IO_OK) {
            j->has_io_err = 1;
            snprintf(j->io_err, sizeof(j->io_err), "rsf: open read failed (status %d)", status);
        } else if (j->stage == 1) {
            if (size != 8) {
                j->has_io_err = 1;
                set_err(j->io_err, "rsf: expected 8-byte size");
            } else {
                uint64_t fsz = rd_u64(data);
                j->file_sizes[j->cur_file] = fsz;
                j->total_bytes += fsz;
                if (fsz < 16) {
                    j->has_io_err = 1;
                    set_err(j->io_err, "rsf: file too small");
                } else {
                    j->stage = 2;
                }
            }
        } else if (j->stage == 3) {
            if (size < 16 || memcmp(data + size - 4, "RSF1", 4) != 0) {
                j->has_io_err = 1;
                set_err(j->io_err, "rsf: invalid RSF1 magic");
            } else {
                j->cur_file_rows = rd_u64(data + size - 16);
                j->cur_footer_len = rd_u32(data + size - 8);
                if ((uint64_t)j->cur_footer_len + 16u > j->file_sizes[j->cur_file]) {
                    j->has_io_err = 1;
                    set_err(j->io_err, "rsf: invalid footer length");
                } else {
                    j->total_rows += j->cur_file_rows;
                    j->stage = 4;
                }
            }
        } else if (j->stage == 5) {
            if (j->bad == BAD_SHORT_READ) {
                j->has_io_err = 1;
                snprintf(j->io_err, sizeof(j->io_err), "rsf: short read delivered %llu bytes", (unsigned long long)size);
            } else if (!parse_footer(j, (uint32_t)j->cur_file, data, (size_t)size)) {
                j->has_io_err = 1;
                set_err(j->io_err, "rsf: failed to parse footer");
            } else {
                j->cur_file++;
                j->stage = (j->cur_file >= j->url_count) ? 6 : 0;
            }
        }
        check_and_release_into(j->hdr.ext, owned_into, owned_sz, 1);
        pthread_mutex_unlock(&j->mu);
        return;
    }

    rsf_scan_job *s = (rsf_scan_job *)job;
    pthread_mutex_lock(&s->mu);
    if (s->inflight_count > 0) s->inflight_count--;
    uint8_t *owned_into = NULL;
    uint64_t owned_sz = 0;
    uint64_t g = UINT64_MAX;
    if (id < s->parent->num_groups + 2u) {
        g = s->id_to_group[id];
        if (g < s->parent->num_groups && s->slots[g].state == RG_INFLIGHT && s->slots[g].req_id == id) {
            owned_into = s->slots[g].into_buf;
            owned_sz = s->slots[g].into_size;
            s->slots[g].into_buf = NULL;
            s->slots[g].into_size = 0;
        } else {
            g = UINT64_MAX;
        }
    }
    if (owned_into && data != owned_into) {
        atomic_fetch_add(&s->hdr.ext->bad_into_ptrs, 1);
    }
    if (status != IB_RS_IO_OK) {
        check_and_release_into(s->hdr.ext, owned_into, owned_sz, 1);
        if (status != IB_RS_IO_CANCELLED && !s->cancelled) {
            s->has_io_err = 1;
            snprintf(s->io_err, sizeof(s->io_err), "rsf: scan read failed (status %d)", status);
        }
    } else if (g != UINT64_MAX) {
        if (owned_into) {
            /* Zero-copy handoff: move caller-allocated `into` buffer directly to RG_READY! */
            check_and_release_into(s->hdr.ext, owned_into, owned_sz, 0);
            s->slots[g].buf = owned_into;
            s->slots[g].buf_len = size;
            s->slots[g].state = RG_READY;
        } else {
            uint8_t *copy = (uint8_t *)malloc(size ? (size_t)size : 1u);
            if (!copy) {
                s->has_io_err = 1;
                set_err(s->io_err, "rsf: oom in read_done");
            } else {
                if (size > 0) memcpy(copy, data, (size_t)size);
                s->slots[g].buf = copy;
                s->slots[g].buf_len = size;
                s->slots[g].state = RG_READY;
            }
        }
    } else {
        check_and_release_into(s->hdr.ext, owned_into, owned_sz, 1);
    }
    pthread_mutex_unlock(&s->mu);
}

static void cb_cancel(void *job) {
    rsf_job_hdr *hdr = (rsf_job_hdr *)job;
    if (!hdr->is_scan) {
        rsf_open_job *j = (rsf_open_job *)job;
        pthread_mutex_lock(&j->mu);
        j->cancelled = 1;
        pthread_mutex_unlock(&j->mu);
    } else {
        rsf_scan_job *s = (rsf_scan_job *)job;
        pthread_mutex_lock(&s->mu);
        s->cancelled = 1;
        pthread_mutex_unlock(&s->mu);
    }
}

static void cb_close(void *job) {
    rsf_job_hdr *hdr = (rsf_job_hdr *)job;
    if (atomic_exchange(&hdr->closed, 1) != 0) {
        atomic_fetch_add(&hdr->ext->double_closes, 1);
        return;
    }
    atomic_fetch_sub(&hdr->ext->live_jobs, 1);
    if (!hdr->is_scan) {
        rsf_open_job *j = (rsf_open_job *)job;
        for (uint64_t i = 0; i < j->url_count; i++) free(j->urls[i]);
        free(j->urls);
        free(j->file_sizes);
        for (uint32_t c = 0; c < j->num_cols; c++) free(j->cols[c].name);
        free(j->cols);
        for (uint64_t g = 0; g < j->num_groups; g++) free(j->groups[g].cols);
        free(j->groups);
        pthread_mutex_destroy(&j->mu);
        free(j);
    } else {
        rsf_scan_job *s = (rsf_scan_job *)job;
        free(s->proj);
        for (uint64_t i = 0; i < s->n_filters; i++) {
            for (uint64_t k = 0; k < s->filters[i].n_vals; k++) free(s->filters[i].vals[k].bytes);
            free(s->filters[i].vals);
        }
        free(s->filters);
        for (uint64_t g = 0; g < s->parent->num_groups; g++) {
            free(s->slots[g].buf);
            free(s->slots[g].ord_views);
        }
        free(s->slots);
        free(s->id_to_group);
        free(s->order_keys);
        topn_free(&s->global_topn);
        if (s->wcur) {
            uint32_t nw = s->max_workers ? s->max_workers : 1u;
            for (uint32_t w = 0; w < nw; w++) {
                free(s->wcur[w].rg_buf);
                free(s->wcur[w].sel);
                free(s->wcur[w].last_dict_id);
                topn_free(&s->wcur[w].topn);
                free(s->wcur[w].emit_entries);
            }
            free(s->wcur);
        }
        pthread_mutex_destroy(&s->mu);
        free(s);
    }
}

/* ---- Extension registration ---- */
typedef struct {
    rsf_ext_state state;
    ib_row_source rs_desc;
    ib_function funcs[2];
    ib_extension ext;
    char name_buf[32];
} rsf_instance;

static void ext_close(void *user) {
    rsf_instance *inst = (rsf_instance *)user;
    if (!inst) return;
    if (!inst->state.quiet) {
        fprintf(stderr, "rsf close: %lld live jobs, %lld live schemas, %lld live arrays, %lld live batches, %lld double_closes, workers_mask=%llu, releases(schema=%lld array=%lld batch=%lld), reads(pulled=%lld done=%lld live_bufs=%lld bad_into=%lld overflow=%lld cancelled=%lld), order(pushes=%lld rows=%lld)\n",
                (long long)atomic_load(&inst->state.live_jobs),
                (long long)atomic_load(&inst->state.live_schemas),
                (long long)atomic_load(&inst->state.live_arrays),
                (long long)atomic_load(&inst->state.live_batches),
                (long long)atomic_load(&inst->state.double_closes),
                (unsigned long long)atomic_load(&inst->state.workers_mask),
                (long long)atomic_load(&inst->state.schema_releases),
                (long long)atomic_load(&inst->state.array_releases),
                (long long)atomic_load(&inst->state.batch_releases),
                (long long)atomic_load(&inst->state.reads_pulled),
                (long long)atomic_load(&inst->state.reads_done),
                (long long)atomic_load(&inst->state.live_read_bufs),
                (long long)atomic_load(&inst->state.bad_into_ptrs),
                (long long)atomic_load(&inst->state.into_overflow),
                (long long)atomic_load(&inst->state.cancelled_reads),
                (long long)atomic_load(&inst->state.order_pushes),
                (long long)atomic_load(&inst->state.rows_emitted));
    }
    free(inst);
}

#if defined(__GNUC__) || defined(__clang__)
__attribute__((visibility("default")))
#endif
const ib_extension *iceblood_extension_init_v1(uint64_t abi, const char *config, char error[IB_ERROR_SIZE]) {
    if (abi != IB_ABI_V1) { set_err(error, "rsf: unsupported abi"); return NULL; }
    rsf_instance *inst = (rsf_instance *)calloc(1, sizeof(*inst));
    if (!inst) { set_err(error, "rsf: oom"); return NULL; }
    inst->state.parallel = 1;
    inst->state.quiet = 0;
    snprintf(inst->name_buf, sizeof(inst->name_buf), "rsf");
    uint64_t fn_count = 1;
    int bad_size = 0;
    int missing_cb = 0;

    if (config && config[0] != '\0') {
        if (strcmp(config, "serial") == 0) inst->state.parallel = 0;
        else if (strcmp(config, "quiet") == 0) inst->state.quiet = 1;
        else if (strcmp(config, "conflict-parquet") == 0) snprintf(inst->name_buf, sizeof(inst->name_buf), "parquet");
        else if (strcmp(config, "dup") == 0) fn_count = 2;
        else if (strcmp(config, "bad-size") == 0) bad_size = 1;
        else if (strcmp(config, "missing-cb") == 0) missing_cb = 1;
        else if (strncmp(config, "name=", 5) == 0) snprintf(inst->name_buf, sizeof(inst->name_buf), "%s", config + 5);
        else if (strcmp(config, "alt") == 0) { /* second library with same function name "rsf" */ }
        else { free(inst); set_err(error, "rsf: unknown config"); return NULL; }
    }

    inst->rs_desc.size = bad_size ? 16u : (uint64_t)sizeof(ib_row_source);
    inst->rs_desc.abilities = IB_RS_FILTERS | IB_RS_LIMIT | IB_RS_FLAT_BATCH | IB_RS_ORDER_LIMIT;
    inst->rs_desc.user = &inst->state;
    inst->rs_desc.open = cb_open;
    inst->rs_desc.describe = cb_describe;
    inst->rs_desc.scan = cb_scan;
    inst->rs_desc.step_open = cb_step_open;
    inst->rs_desc.step_scan = missing_cb ? NULL : cb_step_scan;
    inst->rs_desc.next_read = cb_next_read;
    inst->rs_desc.read_done = cb_read_done;
    inst->rs_desc.cancel = cb_cancel;
    inst->rs_desc.close = cb_close;

    for (uint64_t i = 0; i < fn_count; i++) {
        inst->funcs[i].name = inst->name_buf;
        inst->funcs[i].kind = IB_ROW_SOURCE;
        inst->funcs[i].flags = inst->state.parallel ? IB_PARALLEL : 0;
        inst->funcs[i].user = &inst->rs_desc;
    }

    inst->ext.abi = IB_ABI_V1;
    inst->ext.size = sizeof(ib_extension);
    inst->ext.name = (config && strcmp(config, "alt") == 0) ? "rsf_alt" : "rsf";
    inst->ext.version = "1.0.0";
    inst->ext.count = fn_count;
    inst->ext.functions = inst->funcs;
    inst->ext.user = inst;
    inst->ext.close = ext_close;
    return &inst->ext;
}
