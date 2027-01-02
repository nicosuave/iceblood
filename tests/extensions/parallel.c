#define _POSIX_C_SOURCE 200809L
#include <iceblood_extension.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

typedef struct { atomic_int active, peak; } probe;
static probe serial, scalars, updates;
static atomic_int owners, states, combines, starts;
static int single, reject_init, reject_combine;

static void release(void *owner) {
    atomic_int *count = owner;
    --*count;
}

static void track_owner(ib_call *c) {
    ++owners;
    c->owner = &owners;
    c->release = release;
}

static void enter(ib_call *c) {
    probe *p = c->user;
    int active = ++p->active;
    int peak = atomic_load(&p->peak);
    while (peak < active && !atomic_compare_exchange_weak(&p->peak, &peak, active)) {}
    // Only the first caller waits. Even if the second has already left, peak
    // records the overlap. A serialization regression must not hang the test.
    if (!peak) {
        int limit = p == &serial || single || reject_init ? 25 : 2000;
        for (int i = 0; i < limit && p->peak < 2; ++i)
            nanosleep(&(struct timespec){.tv_nsec = 1000000}, NULL);
    }
    track_owner(c);
}

static int32_t leave(ib_call *c, const char *error) {
    probe *p = c->user;
    --p->active;
    if (!error) return 1;
    strcpy(c->error, error);
    return 0;
}

static int32_t map(ib_call *c) {
    enter(c);
    for (uint64_t i = 0; i < c->count; ++i) {
        int64_t x = ((int64_t *)c->args[0].data)[i];
        if (x == -999) return leave(c, "scalar rejected input");
        ((int64_t *)c->out->data)[i] = 2 * x + 1;
        c->out->valid[i] = 1;
    }
    return leave(c, NULL);
}

static int32_t text(ib_call *c) {
    enter(c);
    memcpy(c->out->data, c->args[0].data, c->count * sizeof(ib_string));
    memcpy(c->out->valid, c->args[0].valid, c->count);
    return leave(c, NULL);
}

typedef struct { atomic_int busy; int64_t sum; } total;

static int32_t init(ib_call *c) {
    total *t = c->state;
    if (reject_init && ++starts == 2) {
        track_owner(c);
        strcpy(c->error, "init rejected partial");
        return 0;
    }
    atomic_init(&t->busy, 0);
    ++states;
    return 1;
}

static int32_t update(ib_call *c) {
    total *t = c->state;
    if (atomic_exchange(&t->busy, 1)) {
        strcpy(c->error, "concurrent updates to the same state");
        return 0;
    }
    enter(c);
    const char *error = NULL;
    for (uint64_t i = 0; i < c->count; ++i) {
        int64_t x = ((int64_t *)c->args[0].data)[i];
        if (x == -999) {
            error = "update rejected input";
            break;
        }
        t->sum += x;
    }
    atomic_store(&t->busy, 0);
    return leave(c, error);
}

static int32_t combine(ib_call *c) {
    total *dst = c->state;
    const total *src = c->other;
    ++combines;
    if (reject_combine) {
        strcpy(c->error, "combine rejected partial");
        return 0;
    }
    dst->sum += src->sum;
    return 1;
}

static int32_t finalize(ib_call *c) {
    total *t = c->state;
    *(int64_t *)c->out->data = t->sum;
    c->out->valid[0] = 1;
    return 1;
}

static int32_t destroy(ib_call *c) {
    (void)c;
    --states;
    return 1;
}

static void finish(void *user) {
    (void)user;
    fprintf(stderr, "parallel close: %d live owners, %d states, %d active, peaks %d %d %d, %d combines\n",
            atomic_load(&owners), atomic_load(&states), serial.active + scalars.active + updates.active,
            atomic_load(&serial.peak), atomic_load(&scalars.peak), atomic_load(&updates.peak),
            atomic_load(&combines));
}

static const uint64_t args[] = {IB_BIGINT};
static const ib_function functions[] = {
    {.name = "serial_map", .kind = IB_SCALAR, .argc = 1, .args = args, .result = IB_BIGINT,
     .user = &serial, .scalar = map},
    {.name = "parallel_map", .kind = IB_SCALAR, .argc = 1, .args = args, .result = IB_BIGINT,
     .user = &scalars, .scalar = map, .flags = IB_PARALLEL},
    {.name = "parallel_text", .kind = IB_SCALAR, .argc = 1, .args = (const uint64_t[]){IB_VARCHAR},
     .result = IB_VARCHAR, .user = &scalars, .scalar = text, .flags = IB_PARALLEL},
    {.name = "serial_total", .kind = IB_AGGREGATE, .argc = 1, .args = args, .result = IB_BIGINT,
     .user = &serial, .state_size = sizeof(total), .init = init, .update = update,
     .combine = combine, .finalize = finalize, .destroy = destroy},
    {.name = "parallel_total", .kind = IB_AGGREGATE, .argc = 1, .args = args, .result = IB_BIGINT,
     .user = &updates, .state_size = sizeof(total), .init = init, .update = update,
     .combine = combine, .finalize = finalize, .destroy = destroy, .flags = IB_PARALLEL},
};

const ib_extension *iceblood_extension_init_v1(uint64_t abi, const char *config, char error[IB_ERROR_SIZE]) {
    (void)error;
    static const ib_extension ext = {
        IB_ABI_V1, sizeof(ib_extension), "parallel", "1", sizeof functions / sizeof *functions,
        functions, NULL, finish
    };
    single = !strcmp(config, "single");
    reject_init = !strcmp(config, "fail-init");
    reject_combine = !strcmp(config, "fail-combine");
    return abi == IB_ABI_V1 ? &ext : NULL;
}
