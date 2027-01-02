#include <iceblood_extension.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define COUNT(a) (sizeof(a) / sizeof *(a))
#define T(i) IB_NESTED(i)
enum { NUMBERS, RECORDS, RECORD, WORDS, LOOKUP, LEAVES, FLOAT_KEYS, TREE };

static ib_field record[] = {{"label", IB_VARCHAR}, {"items", T(NUMBERS)}};
static ib_field leaves[] = {
    {"b", IB_BOOL}, {"i", IB_BIGINT}, {"d", IB_DOUBLE}, {"s", IB_VARCHAR},
    {"j", IB_INTEGER}, {"u", IB_UBIGINT}, {"bin", IB_BLOB}, {"tiny", IB_TINYINT},
    {"small", IB_SMALLINT}, {"ut", IB_UTINYINT}, {"us", IB_USMALLINT}, {"ui", IB_UINTEGER},
    {"f", IB_FLOAT}, {"dt", IB_DATE}, {"tm", IB_TIME}, {"ts", IB_TIMESTAMP},
    {"tz", IB_TIMESTAMPTZ}, {"ns", IB_TIMESTAMP_NS}, {"zn", IB_TIMESTAMPTZ_NS},
    {"id", IB_UUID}, {"h", IB_HUGEINT}, {"uh", IB_UHUGEINT}, {"iv", IB_INTERVAL},
    {"lo", IB_DECIMAL(5, 2)}, {"hi", IB_DECIMAL(38, 6)},
};
/* The list refers forward to RECORD, whose items refer back to NUMBERS. */
static ib_nested_type types[] = {
    [NUMBERS] = {IB_LIST, 1, (ib_field[]){{NULL, IB_BIGINT}}},
    [RECORDS] = {IB_LIST, 1, (ib_field[]){{NULL, T(RECORD)}}},
    [RECORD] = {IB_STRUCT, COUNT(record), record},
    [WORDS] = {IB_LIST, 1, (ib_field[]){{NULL, IB_VARCHAR}}},
    [LOOKUP] = {IB_MAP, 2, (ib_field[]){{NULL, IB_VARCHAR}, {NULL, T(NUMBERS)}}},
    [LEAVES] = {IB_STRUCT, COUNT(leaves), leaves},
    [FLOAT_KEYS] = {IB_MAP, 2, (ib_field[]){{NULL, IB_DOUBLE}, {NULL, IB_BIGINT}}},
    [TREE] = {IB_MAP, 2, (ib_field[]){{NULL, IB_VARCHAR}, {NULL, T(RECORDS)}}},
};

static atomic_int live, releases, opens, fetches, destroys;
static int bad_table, bad_final;

static int32_t fail(ib_call *c, const char *what) {
    strcpy(c->error, what);
    return 0;
}

static void release(void *owner) {
    free(owner);
    ++releases;
    --live;
}

static char *own(ib_call *c, size_t n) {
    c->owner = malloc(n ? n : 1);
    if (!c->owner) return NULL;
    ++live;
    c->release = release;
    return c->owner;
}

/* Return the input buffer itself. Raw functions reinterpret bytes in either
   direction, allowing SQL tests to compare an independent wire encoding. */
static int32_t echo(ib_call *c) {
    if (c->argc != 1 || !c->out || !c->count) return fail(c, "bad scalar frame");
    if (c->args->type != c->out->type && c->args->type != IB_BLOB && c->out->type != IB_BLOB)
        return fail(c, "bad echo type");
    if (!own(c, 1)) return fail(c, "allocation failed");
    memcpy(c->out->valid, c->args->valid, c->count);
    memcpy(c->out->data, c->args->data, c->count * sizeof(ib_string));
    return 1;
}

typedef struct { uint64_t sum; int seen; } total;

static int32_t init(ib_call *c) {
    if (!c->state) return fail(c, "missing state");
    ++live;
    return 1;
}

static int32_t update(ib_call *c) {
    total *t = c->state;
    if (c->argc != 1 || c->args->type != T(NUMBERS)) return fail(c, "bad aggregate input");
    for (uint64_t row = 0; row < c->count; ++row) {
        if (!c->args->valid[row]) continue;
        ib_string s = ((ib_string *)c->args->data)[row];
        const unsigned char *p = (const unsigned char *)s.data;
        if (s.size < 4) return fail(c, "short list");
        uint32_t n = 0;
        for (int j = 0; j < 4; ++j) n |= (uint32_t)p[j] << (8 * j);
        uint64_t at = 4;
        for (uint32_t i = 0; i < n; ++i) {
            if (at == s.size || p[at] > 1) return fail(c, "bad list tag");
            if (!p[at++]) continue;
            if (s.size - at < 8) return fail(c, "short integer");
            for (int j = 0; j < 8; ++j) t->sum += (uint64_t)p[at++] << (8 * j);
            t->seen = 1;
        }
        if (at != s.size) return fail(c, "extra bytes");
    }
    return 1;
}

static int32_t combine(ib_call *c) {
    total *t = c->state;
    const total *other = c->other;
    t->sum += other->sum;
    t->seen |= other->seen;
    return 1;
}

static int32_t finish(ib_call *c) {
    const total *t = c->state;
    if (c->count != 1 || c->out->type != T(NUMBERS)) return fail(c, "bad aggregate output");
    char *p = own(c, 13);
    if (!p) return fail(c, "allocation failed");
    memcpy(p, "\1\0\0\0\1", 5);
    for (int i = 0; i < 8; ++i) p[5+i] = (char)(t->sum >> (8*i));
    *(ib_string *)c->out->data = (ib_string){p, bad_final ? 12 : 13};
    c->out->valid[0] = t->seen;
    return 1;
}

static int32_t destroy(ib_call *c) {
    (void)c;
    --live;
    return 1;
}

typedef struct { char *data; uint64_t size, seq; } cursor;
static ib_field columns[] = {{"xs", T(NUMBERS)}, {"seq", IB_BIGINT}};
static ib_table table = {columns, NULL};

static int32_t start(ib_call *c) {
    if (c->count != 1 || c->argc != 1 || c->args->type != T(NUMBERS))
        return fail(c, "bad table input");
    cursor *s = c->state;
    if (c->args->valid[0]) {
        ib_string value = *(ib_string *)c->args->data;
        s->data = malloc(value.size);
        if (!s->data) return fail(c, "allocation failed");
        s->size = value.size;
        memcpy(s->data, value.data, value.size);
    }
    ++opens;
    ++live;
    return 1;
}

static int32_t fetch(ib_call *c) {
    cursor *s = c->state;
    if (!c->count || c->out[0].type != T(NUMBERS) || c->out[1].type != IB_BIGINT)
        return fail(c, "bad table output");
    ++fetches;
    if (s->seq == 2) { c->count = 0; return 1; }
    c->count = 1;
    if (s->data) {
        char *p = own(c, s->size);
        if (!p) return fail(c, "allocation failed");
        memcpy(p, s->data, s->size);
        if (bad_table && s->seq) p[0] = (char)255;
        *(ib_string *)c->out[0].data = (ib_string){p, s->size};
        c->out[0].valid[0] = 1;
    }
    *(int64_t *)c->out[1].data = ++s->seq;
    c->out[1].valid[0] = 1;
    return 1;
}

static int32_t stop(ib_call *c) {
    cursor *s = c->state;
    free(s->data);
    ++destroys;
    --live;
    return 1;
}

static void close_nested(void *user) {
    fprintf(stderr, "%s close: %d live, %d released, %d open, %d fetch, %d destroy\n",
            (const char *)user, atomic_load(&live), atomic_load(&releases), atomic_load(&opens),
            atomic_load(&fetches), atomic_load(&destroys));
}

#define COPY(fn, input, output) {.name = fn, .kind = IB_SCALAR, .argc = 1, \
    .args = (const uint64_t[]){input}, .result = output, .scalar = echo, .flags = IB_PARALLEL}
#define ECHO(i) COPY("nest_echo", T(i), T(i))
static ib_function functions[] = {
    ECHO(NUMBERS), ECHO(RECORDS), ECHO(RECORD), ECHO(WORDS), ECHO(LOOKUP), ECHO(TREE),
    COPY("nest_pack", T(LEAVES), IB_BLOB),
    COPY("nest_unpack", IB_BLOB, T(LEAVES)),
    COPY("nest_list", IB_BLOB, T(NUMBERS)),
    COPY("nest_map", IB_BLOB, T(LOOKUP)),
    COPY("nest_keys", IB_BLOB, T(FLOAT_KEYS)),
    {.name = "nest_sum", .kind = IB_AGGREGATE, .argc = 1, .args = (const uint64_t[]){T(NUMBERS)},
     .result = T(NUMBERS), .flags = IB_PARALLEL, .state_size = sizeof(total), .init = init,
     .update = update, .combine = combine, .finalize = finish, .destroy = destroy},
    {.name = "nest_rows", .kind = IB_TABLE, .argc = 1, .args = (const uint64_t[]){T(NUMBERS)},
     .result = COUNT(columns), .user = &table, .state_size = sizeof(cursor), .init = start,
     .update = fetch, .destroy = stop},
};

/* Another module has a different type at index zero, and a matching type
   at index one. The list element name has no effect on overload identity. */
static ib_nested_type other_types[] = {
    {IB_LIST, 1, (ib_field[]){{NULL, IB_BOOL}}},
    {IB_LIST, 1, (ib_field[]){{"value", IB_BIGINT}}},
};
static ib_function other_functions[] = {ECHO(0), ECHO(1)};
static ib_extension_with_types other = {
    {IB_ABI_V1, sizeof(other), "second", "1", 1, other_functions, "second", close_nested},
    COUNT(other_types), other_types
};

static ib_extension_with_types ext = {
    {IB_ABI_V1, sizeof(ext), "nested", "1", COUNT(functions), functions, "nested", close_nested},
    COUNT(types), types
};

static void chain(int n, int branch) {
    static ib_nested_type levels[33];
    static ib_field fields[33][2];
    for (int i = 0; i < n; ++i) {
        uint64_t child = i + 1 == n ? IB_BIGINT : ib_nested_type_id(i + 1);
        fields[i][0] = (ib_field){"a", child};
        fields[i][1] = (ib_field){"b", child};
        levels[i] = (ib_nested_type){branch ? IB_STRUCT : IB_LIST, branch ? 2 : 1, fields[i]};
    }
    ext.types = levels;
    ext.type_count = n;
    ext.base.count = 1;
}

const ib_extension *iceblood_extension_init_v1(uint64_t abi, const char *config, char error[IB_ERROR_SIZE]) {
    static ib_field child;
    if (abi != IB_ABI_V1 || !config) return NULL;
    if (!*config) return &ext.base;
    if (!strcmp(config, "other")) return &other.base;
    if (!strcmp(config, "duplicate")) { ++other.base.functions; return &other.base; }
    if (!strcmp(config, "table")) bad_table = 1;
    else if (!strcmp(config, "final")) bad_final = 1;
    else if (!strcmp(config, "short")) --ext.base.size;
    else if (!strcmp(config, "legacy")) ext.base.size = sizeof(ib_extension);
    else if (!strcmp(config, "null-types")) ext.types = NULL;
    else if (!strcmp(config, "empty")) ext.type_count = 0;
    else if (!strcmp(config, "many")) ext.type_count = 1025;
    else if (!strcmp(config, "null-fields")) types[RECORD].fields = NULL;
    else if (!strcmp(config, "kind")) types[RECORD].kind = IB_VARCHAR;
    else if (!strcmp(config, "list")) types[NUMBERS].count = 0;
    else if (!strcmp(config, "map")) types[LOOKUP].count = 1;
    else if (!strcmp(config, "struct")) types[RECORD].count = 0;
    else if (!strcmp(config, "unnamed")) record[0].name = NULL;
    else if (!strcmp(config, "blank")) record[0].name = "";
    else if (!strcmp(config, "repeated")) record[0].name = "ITEMS";
    else if (!strcmp(config, "cycle")) record[1].type = T(RECORDS);
    else if (!strcmp(config, "self")) record[1].type = T(RECORD);
    else if (!strcmp(config, "missing")) record[1].type = T(100);
    else if (!strcmp(config, "result")) functions[0].result = T(100);
    else if (!strcmp(config, "column")) columns[0].type = T(100);
    else if (!strcmp(config, "raw")) record[1].type = IB_LIST;
    else if (!strcmp(config, "unused")) {
        child.type = T(100);
        types[NUMBERS].fields = &child;
        ext.base.count = 1;
        ext.base.functions = &functions[3];
    }
    else if (!strcmp(config, "max-depth")) chain(32, 0);
    else if (!strcmp(config, "deep")) chain(33, 0);
    else if (!strcmp(config, "expanded")) chain(12, 1);
    else { strcpy(error, "unknown nested config"); return NULL; }
    return &ext.base;
}
