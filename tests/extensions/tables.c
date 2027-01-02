#include <iceblood_extension.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static ib_field fields[] = {
    {"i", IB_BIGINT}, {"label", IB_VARCHAR}, {"stamp", IB_DATE},
    {"cost", IB_DECIMAL(24, 2)}, {"payload", IB_BLOB},
};
static const uint64_t args[] = {IB_BIGINT, IB_VARCHAR, IB_DATE};
static int live, opened, fetched, destroyed;
static ib_table table = {fields, &live};
static enum { NORMAL, INIT, FETCH, EXCESS, VECTOR, VALIDITY, TEXT, OVERSIZE, QUANTILE } fault;

enum { PREFIX_SIZE = 32 };
typedef struct {
    int64_t pos, end, stamp;
    int has_stamp;
    char prefix[PREFIX_SIZE];
    size_t len;
} cursor;

static int32_t fail(ib_call *c, const char *message) {
    strcpy(c->error, message);
    return 0;
}

static void release(void *p) {
    free(p);
    --live;
}

/* Require release on init, EOF, error and destroy as well as batches with rows. */
static char *own(ib_call *c, size_t size) {
    ++live;
    c->owner = malloc(size);
    c->release = release;
    return c->owner;
}

static int32_t init(ib_call *c) {
    ++opened;
    cursor *s = c->state;
    if (!s || (uintptr_t)s % 16 || s->pos || s->len || c->user != &live ||
        c->count != 1 || (c->argc != 0 && c->argc != 1 && c->argc != 3))
        return fail(c, "bad initial state");
    if (!own(c, 1)) return fail(c, "allocation failed");
    if (fault == INIT) return fail(c, "open rejected");
    for (uint64_t j = 0; j < c->argc; ++j)
        if (c->args[j].type != args[j]) return fail(c, "wrong argument type");
    s->end = c->argc == 0 ? 3 : c->args[0].valid[0] ? *(int64_t *)c->args[0].data : 1;
    if (c->argc == 3) {
        if (c->args[1].valid[0]) {
            ib_string prefix = *(ib_string *)c->args[1].data;
            if (prefix.size > sizeof s->prefix) return fail(c, "long prefix");
            if (prefix.size) memcpy(s->prefix, prefix.data, prefix.size);
            s->len = prefix.size;
        }
        s->has_stamp = c->args[2].valid[0];
        if (s->has_stamp) s->stamp = *(int64_t *)c->args[2].data;
    }
    ++live;
    return 1;
}

static int32_t fetch(ib_call *c) {
    ++fetched;
    cursor *s = c->state;
    ib_vector *out = c->out;
    if (!s || !out || c->user != &live || c->argc || !c->count) return fail(c, "bad fetch");
    for (size_t j = 0; j < sizeof fields / sizeof *fields; ++j)
        if (out[j].type != fields[j].type || !out[j].data || !out[j].valid)
            return fail(c, "bad output column");
    size_t extra = fault == OVERSIZE ? 3 * 1024 * 1024 : 0;
    char *p = own(c, 2 * (s->len + 1) + 2 + extra);
    if (!p) return fail(c, "allocation failed");
    if (fault == FETCH && s->pos) return fail(c, "second fetch rejected");
    if (fault == QUANTILE) return fail(c, "the values of a quantile need too much memory");
    if (fault == EXCESS) { ++c->count; return 1; }

    /* Both labels and the binary value share storage released after this batch. */
    size_t len = s->len + 1;
    memcpy(p, s->prefix, s->len);
    p[s->len] = 'a';
    memcpy(p + len, p, len);
    p[2 * len - 1] = 'b';
    memcpy(p + 2 * len, "\0\xff", 2);
    uint64_t n = 0;
    while (n < c->count && n < 127 && s->pos < s->end) {
        int64_t i = s->pos++;
        ((int64_t *)out[0].data)[n] = i;
        ((ib_string *)out[1].data)[n] = (ib_string){p + (i % 3 == 1 ? len : 0), len};
        ((int64_t *)out[2].data)[n] = s->stamp;
        ((ib_wide *)out[3].data)[n] = (ib_wide){(uint64_t)i, 1};
        ((ib_string *)out[4].data)[n] = (ib_string){p + 2 * len, 2};
        out[0].valid[n] = out[3].valid[n] = out[4].valid[n] = 1;
        out[1].valid[n] = i % 3 != 2;
        out[2].valid[n] = s->has_stamp;
        ++n;
    }
    c->count = n;
    if (fault == OVERSIZE) {
        char *shared = p + 2 * len + 2;
        memset(shared, 'x', extra);
        for (uint64_t i = 0; i < n; ++i) {
            ((ib_string *)out[1].data)[i] = (ib_string){shared, extra};
            out[1].valid[i] = 1;
        }
    }
    if (fault == VECTOR) out[4].data = NULL;
    if (fault == VALIDITY) out[3].valid[0] = 2;
    if (fault == TEXT) p[0] = (char)0xff;
    return 1;
}

static int32_t destroy(ib_call *c) {
    ++destroyed;
    if (c->user == &live && c->state) --live;
    return own(c, 1) != NULL;
}

static void close_tables(void *user) {
    fprintf(stderr, "tables close: %d live, %d open, %d fetch, %d destroy\n",
            user == &live ? live : -1, opened, fetched, destroyed);
}

#define ROWS(n) {.name = "native_rows", .kind = IB_TABLE, .args = args, .argc = n, \
    .result = sizeof fields / sizeof *fields, .user = &table, .state_size = sizeof(cursor), \
    .init = init, .update = fetch, .destroy = destroy}

const ib_extension *iceblood_extension_init_v1(uint64_t abi, const char *config, char error[IB_ERROR_SIZE]) {
    static ib_function rows[] = {ROWS(0), ROWS(1), ROWS(3)};
    static ib_extension ext = {
        IB_ABI_V1, sizeof(ib_extension), "tables", "1", 3, rows, &live, close_tables
    };
    if (abi != IB_ABI_V1 || !config) return NULL;
    if (!*config) return &ext;
    if (!strcmp(config, "fail-init")) fault = INIT;
    else if (!strcmp(config, "fail-fetch")) fault = FETCH;
    else if (!strcmp(config, "excess")) fault = EXCESS;
    else if (!strcmp(config, "vector")) fault = VECTOR;
    else if (!strcmp(config, "validity")) fault = VALIDITY;
    else if (!strcmp(config, "text")) fault = TEXT;
    else if (!strcmp(config, "quantile-error")) fault = QUANTILE;
    else if (!strcmp(config, "oversize")) fault = OVERSIZE;
    else if (!strcmp(config, "schema")) rows[0].user = NULL;
    else if (!strcmp(config, "columns")) table.columns = NULL;
    else if (!strcmp(config, "empty")) rows[0].result = 0;
    else if (!strcmp(config, "many")) rows[0].result = 1025;
    else if (!strcmp(config, "name")) fields[1].name = "1bad";
    else if (!strcmp(config, "duplicate")) fields[1].name = "I";
    else if (!strcmp(config, "type")) fields[1].type = 999;
    else if (!strcmp(config, "state")) rows[0].state_size = 0;
    else if (!strcmp(config, "init")) rows[0].init = NULL;
    else if (!strcmp(config, "fetch")) rows[0].update = NULL;
    else if (!strcmp(config, "destroy")) rows[0].destroy = NULL;
    else if (!strcmp(config, "flags")) rows[0].flags = IB_VOLATILE;
    else if (!strcmp(config, "combine")) rows[0].combine = fetch;
    else if (!strcmp(config, "builtin")) rows[0].name = "range";
    else { strcpy(error, "unknown tables config"); return NULL; }
    return &ext;
}
