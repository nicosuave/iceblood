#include <iceblood_extension.h>
#include <stdlib.h>
#include <string.h>

static int32_t fail(ib_call *c, const char *message) {
    strcpy(c->error, message);
    return 0;
}

/* Raw functions copy the representation into a different result type. This
   lets SQL submit values outside the result type's domain to the host. */
static int32_t copy(ib_call *c) {
    if (c->argc != 1) return fail(c, "expected one argument");
    const ib_vector *in = c->args;
    for (uint64_t i = 0; i < c->count; ++i) {
        if (in->valid[i] != 1) return fail(c, "unexpected NULL");
        c->out->valid[i] = 1;
    }
    uint64_t type = c->out->type;
    if (type == IB_UUID) {
        const ib_string *src = in->data;
        ib_string *dst = c->out->data;
        size_t size = 0;
        for (uint64_t i = 0; i < c->count; ++i) size += src[i].size;
        char *p = malloc(size ? size : 1);
        if (!p) return fail(c, "allocation failed");
        c->owner = p;
        c->release = free;
        for (uint64_t i = 0; i < c->count; ++i) {
            if (src[i].size) memcpy(p, src[i].data, src[i].size);
            dst[i] = (ib_string){p, src[i].size};
            p += src[i].size;
        }
    } else {
        size_t width = sizeof(uint64_t);
        if (type == IB_INTERVAL) width = sizeof(ib_interval);
        if (type == IB_HUGEINT || type == IB_UHUGEINT || type >= IB_DECIMAL(1, 0)) width = sizeof(ib_wide);
        memcpy(c->out->data, in->data, c->count * width);
    }
    return 1;
}

static int32_t echo(ib_call *c) {
    if (c->args[0].type != c->out->type) return fail(c, "unexpected vector type");
    return copy(c);
}

/* Distinguish the fields even when a round trip would hide a packing error. */
static int32_t change_interval(ib_call *c) {
    const ib_interval *src = c->args[0].data;
    ib_interval *dst = c->out->data;
    for (uint64_t i = 0; i < c->count; ++i) {
        dst[i] = (ib_interval){.months = src[i].days, .days = src[i].months, .micros = src[i].micros / 2};
        c->out->valid[i] = 1;
    }
    return 1;
}

typedef struct { ib_wide sum; int seen; } total;

static void add(total *t, ib_wide x) {
    t->sum.lo += x.lo;
    t->sum.hi += x.hi + (t->sum.lo < x.lo);
    t->seen = 1;
}

static int32_t init(ib_call *c) {
    *(total *)c->state = (total){0};
    return 1;
}

static int32_t update(ib_call *c) {
    if (c->args[0].type != IB_DECIMAL(38, 6)) return fail(c, "lost decimal type");
    const ib_wide *in = c->args[0].data;
    for (uint64_t i = 0; i < c->count; ++i) {
        if (!c->args[0].valid[i]) return fail(c, "unexpected NULL");
        add(c->state, in[i]);
    }
    return 1;
}

static int32_t combine(ib_call *c) {
    const total *src = c->other;
    if (src->seen) add(c->state, src->sum);
    return 1;
}

static int32_t finalize(ib_call *c) {
    const total *t = c->state;
    *(ib_wide *)c->out->data = t->sum;
    c->out->valid[0] = t->seen;
    return 1;
}

#define UNARY(label, input, output, callback) { .name = label, .kind = IB_SCALAR, .argc = 1, \
    .args = (const uint64_t[]){input}, .result = output, .scalar = callback }
#define ECHO(type) UNARY("rich_echo", type, type, echo)
static ib_function functions[] = {
    ECHO(IB_TINYINT), ECHO(IB_SMALLINT), ECHO(IB_UTINYINT), ECHO(IB_USMALLINT), ECHO(IB_UINTEGER),
    ECHO(IB_FLOAT), ECHO(IB_DATE), ECHO(IB_TIME), ECHO(IB_TIMESTAMP), ECHO(IB_TIMESTAMPTZ),
    ECHO(IB_TIMESTAMP_NS), ECHO(IB_TIMESTAMPTZ_NS), ECHO(IB_UUID),
    {.name = "rich_echo", .kind = IB_SCALAR, .argc = 1, .args = (const uint64_t[]){IB_HUGEINT},
     .result = IB_HUGEINT, .flags = IB_PARALLEL, .scalar = echo},
    ECHO(IB_UHUGEINT), ECHO(IB_INTERVAL), ECHO(IB_DECIMAL(4, 1)), ECHO(IB_DECIMAL(5, 2)),
    ECHO(IB_DECIMAL(18, 6)), ECHO(IB_DECIMAL(38, 6)), ECHO(IB_DECIMAL(38, 0)), ECHO(IB_DECIMAL(38, 10)),
    UNARY("rich_raw_tinyint", IB_BIGINT, IB_TINYINT, copy),
    UNARY("rich_raw_smallint", IB_BIGINT, IB_SMALLINT, copy),
    UNARY("rich_raw_utinyint", IB_BIGINT, IB_UTINYINT, copy),
    UNARY("rich_raw_usmallint", IB_BIGINT, IB_USMALLINT, copy),
    UNARY("rich_raw_uinteger", IB_BIGINT, IB_UINTEGER, copy),
    UNARY("rich_raw_date", IB_BIGINT, IB_DATE, copy),
    UNARY("rich_raw_time", IB_BIGINT, IB_TIME, copy),
    UNARY("rich_ticks", IB_TIMESTAMP, IB_BIGINT, copy),
    UNARY("rich_ticks", IB_TIMESTAMPTZ, IB_BIGINT, copy),
    UNARY("rich_ticks", IB_TIMESTAMP_NS, IB_BIGINT, copy),
    UNARY("rich_ticks", IB_TIMESTAMPTZ_NS, IB_BIGINT, copy),
    UNARY("rich_raw_float", IB_DOUBLE, IB_FLOAT, copy),
    UNARY("rich_raw_uuid", IB_BLOB, IB_UUID, copy),
    UNARY("rich_unsigned_bits", IB_UHUGEINT, IB_HUGEINT, copy),
    UNARY("rich_unscaled", IB_DECIMAL(5, 2), IB_HUGEINT, copy),
    UNARY("rich_raw_small", IB_HUGEINT, IB_DECIMAL(5, 2), copy),
    UNARY("rich_raw_large", IB_HUGEINT, IB_DECIMAL(38, 0), copy),
    UNARY("rich_interval", IB_INTERVAL, IB_INTERVAL, change_interval),
    {.name = "rich_sum", .kind = IB_AGGREGATE, .argc = 1, .args = (const uint64_t[]){IB_DECIMAL(38, 6)},
     .result = IB_DECIMAL(38, 6), .state_size = sizeof(total), .init = init, .update = update,
     .combine = combine, .finalize = finalize},
};

const ib_extension *iceblood_extension_init_v1(uint64_t abi, const char *config, char error[IB_ERROR_SIZE]) {
    static ib_extension ext = {
        IB_ABI_V1, sizeof(ib_extension), "rich", "1", sizeof functions / sizeof *functions,
        functions, NULL, NULL
    };
    if (abi != IB_ABI_V1 || !config) return NULL;
    if (!*config) return &ext;
    if (!strcmp(config, "zero")) functions[0].result = IB_DECIMAL(0, 0);
    else if (!strcmp(config, "precision")) functions[0].result = IB_DECIMAL(39, 0);
    else if (!strcmp(config, "scale")) {
        static const uint64_t invalid[] = {IB_DECIMAL(5, 6)};
        functions[0].args = invalid;
    } else if (!strcmp(config, "extra")) functions[0].result = IB_DECIMAL(5, 2) | (UINT64_C(1) << 32);
    else {
        strcpy(error, "unknown config");
        return NULL;
    }
    return &ext;
}
