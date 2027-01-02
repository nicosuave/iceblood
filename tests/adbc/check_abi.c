// Call the built driver through Apache's declarations. The driver manager fills missing slots,
// so do this part without it. In particular, check that 1.0 callers can use shorter structs.
#define _DEFAULT_SOURCE  // usleep
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "adbc.h"
#ifdef _WIN32
#include <windows.h>
#else
#include <dlfcn.h>
#include <unistd.h>
#endif

_Static_assert(ADBC_DRIVER_1_0_0_SIZE == 29 * 8, "1.0 driver");
_Static_assert(ADBC_DRIVER_1_1_0_SIZE == 58 * 8, "1.1 driver");
_Static_assert(ADBC_ERROR_1_0_0_SIZE == 32, "1.0 error");
_Static_assert(offsetof(struct AdbcError, sqlstate) == 12, "SQLSTATE");
_Static_assert(offsetof(struct AdbcError, release) == 24, "error release");
_Static_assert(sizeof(struct ArrowArrayStream) == 40, "stream");
_Static_assert(sizeof(struct ArrowSchema) == 72, "schema");
_Static_assert(offsetof(struct ArrowSchema, release) == 56, "schema release");
_Static_assert(sizeof(struct ArrowArray) == 80, "array");
_Static_assert(offsetof(struct ArrowArray, release) == 64, "array release");

static void check(AdbcDriverInitFunc init, int version, const char *uri, const char *iceblood) {
    struct AdbcDriver d = {0};
    struct AdbcError err = {0};
    struct AdbcDatabase db = {0};
    struct AdbcConnection cn = {0};
    struct ArrowArrayStream stream = {0};
    struct ArrowSchema schema = {0};
    struct ArrowArray rows = {0};
    unsigned char *extra = (unsigned char *)&d + ADBC_DRIVER_1_0_0_SIZE;
    size_t n = sizeof(d) - ADBC_DRIVER_1_0_0_SIZE;
    if (version == ADBC_VERSION_1_0_0) memset(extra, 0x5a, n);
    assert(init(version, &d, &err) == ADBC_STATUS_OK);
    if (version == ADBC_VERSION_1_0_0) {
        for (size_t i = 0; i < n; ++i) assert(extra[i] == 0x5a);
    } else {
        assert(d.ConnectionCancel && d.StatementCancel && d.StatementExecuteSchema);
        assert(d.ErrorFromArrayStream && d.StatementSetOptionInt);
    }
    assert(d.DatabaseNew(&db, &err) == ADBC_STATUS_OK && db.private_data);
    err.private_data = &db;
    assert(d.DatabaseSetOption(&db, "adbc.iceblood.token", "secret", &err) == ADBC_STATUS_OK);
    assert(d.DatabaseInit(&db, &err) == ADBC_STATUS_INVALID_ARGUMENT);
    assert(err.message && strstr(err.message, "uri") && err.release);
    err.release(&err);
    assert(!err.release && err.private_data == &db);
    memset(&err, 0, sizeof(err));
    assert(d.DatabaseSetOption(&db, "adbc.iceblood.token", "", &err) == ADBC_STATUS_OK);
    assert(d.DatabaseSetOption(&db, "uri", uri, &err) == ADBC_STATUS_OK);
    assert(d.DatabaseInit(&db, &err) == ADBC_STATUS_OK);
    assert(d.ConnectionNew(&cn, &err) == ADBC_STATUS_OK);
    assert(d.ConnectionInit(&cn, &db, &err) == ADBC_STATUS_OK);
    assert(d.ConnectionGetTableTypes(&cn, &stream, &err) == ADBC_STATUS_OK);
    assert(stream.get_schema(&stream, &schema) == 0);
    assert(schema.n_children == 1 && strcmp(schema.children[0]->name, "table_type") == 0);
    assert(strcmp(schema.children[0]->format, "u") == 0);
    assert(stream.get_next(&stream, &rows) == 0 && rows.release);
    assert(rows.length == 2 && rows.n_children == 1);
    struct ArrowArray child = *rows.children[0];
    rows.children[0]->release = NULL;  // Move the child out. It must survive its parent and stream.
    rows.release(&rows);
    assert(!rows.release);
    assert(stream.get_next(&stream, &rows) == 0 && !rows.release);
    stream.release(&stream);
    schema.release(&schema);
    assert(!stream.release && !schema.release);
    assert(child.n_buffers == 3 && ((const int32_t *)child.buffers[1])[1] == 5 && ((const int32_t *)child.buffers[1])[2] == 9);
    assert(memcmp(child.buffers[2], "tableview", 9) == 0);
    child.release(&child);
    assert(!child.release);

    // A schema-only result still owns its schema after EOF. Each export is independent.
    struct AdbcStatement empty = {0};
    struct ArrowSchema after = {0};
    assert(d.StatementNew(&cn, &empty, &err) == ADBC_STATUS_OK);
    assert(d.StatementSetSqlQuery(&empty, "select cast(null as decimal(38,9)) as amount where false", &err) == ADBC_STATUS_OK);
    assert(d.StatementExecuteQuery(&empty, &stream, NULL, &err) == ADBC_STATUS_OK);
    assert(stream.get_schema(&stream, &schema) == 0 && schema.release);
    assert(schema.n_children == 1 && strcmp(schema.children[0]->format, "d:38,9") == 0);
    while (1) {
        assert(stream.get_next(&stream, &rows) == 0);
        if (!rows.release) break;
        assert(rows.length == 0);
        rows.release(&rows);
    }
    assert(stream.get_next(&stream, &rows) == 0 && !rows.release);
    assert(stream.get_schema(&stream, &after) == 0 && after.release);
    schema.release(&schema);
    stream.release(&stream);
    assert(d.StatementRelease(&empty, &err) == ADBC_STATUS_OK);
    assert(after.n_children == 1 && strcmp(after.children[0]->format, "d:38,9") == 0);
    assert(strcmp(after.children[0]->name, "amount") == 0);
    after.release(&after);
    assert(d.ConnectionRelease(&cn, &err) == ADBC_STATUS_OK && !cn.private_data);
    assert(d.DatabaseRelease(&db, &err) == ADBC_STATUS_OK && !db.private_data);

    // Queries without uri: by the engine in this process, then by one in its own.
    for (int apart = 0; version == ADBC_VERSION_1_1_0 && apart < (iceblood ? 2 : 1); apart++) {
        struct AdbcStatement st = {0};
        int64_t affected = -1;
        assert(d.DatabaseNew(&db, &err) == ADBC_STATUS_OK && db.private_data);
        if (apart) assert(d.DatabaseSetOption(&db, "adbc.iceblood.engine", iceblood, &err) == ADBC_STATUS_OK);
        assert(d.DatabaseSetOption(&db, "adbc.iceblood.init", "none", &err) == ADBC_STATUS_OK);
        assert(d.DatabaseInit(&db, &err) == ADBC_STATUS_OK);
        assert(d.ConnectionNew(&cn, &err) == ADBC_STATUS_OK);
        assert(d.ConnectionInit(&cn, &db, &err) == ADBC_STATUS_OK);
        assert(d.StatementNew(&cn, &st, &err) == ADBC_STATUS_OK);
        assert(d.StatementSetSqlQuery(&st, "select 42 as n", &err) == ADBC_STATUS_OK);
        assert(d.StatementExecuteQuery(&st, &stream, &affected, &err) == ADBC_STATUS_OK);
        assert(stream.get_schema(&stream, &schema) == 0);
        assert(schema.n_children == 1 && strcmp(schema.children[0]->name, "n") == 0);
        assert(strcmp(schema.children[0]->format, "i") == 0);
        assert(stream.get_next(&stream, &rows) == 0 && rows.release);
        assert(rows.length == 1 && rows.n_children == 1);
        assert(((const int32_t *)rows.children[0]->buffers[1])[0] == 42);
        rows.release(&rows);
        assert(stream.get_next(&stream, &rows) == 0 && !rows.release);
        stream.release(&stream);
        schema.release(&schema);
        assert(d.StatementRelease(&st, &err) == ADBC_STATUS_OK && !st.private_data);
        assert(d.ConnectionRelease(&cn, &err) == ADBC_STATUS_OK && !cn.private_data);
        assert(d.DatabaseRelease(&db, &err) == ADBC_STATUS_OK && !db.private_data);
    }

    assert(d.release(&d, &err) == ADBC_STATUS_OK && !d.release);
}

int main(int argc, char **argv) {
    assert(argc == 3 || argc == 4);
#ifdef _WIN32
    HMODULE lib = LoadLibraryA(argv[1]);
    assert(lib);
    AdbcDriverInitFunc init = (AdbcDriverInitFunc)GetProcAddress(lib, "AdbcDriverInit");
#else
    void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) { fprintf(stderr, "%s\n", dlerror()); return 1; }
    AdbcDriverInitFunc init = (AdbcDriverInitFunc)dlsym(lib, "AdbcDriverInit");
#endif
    assert(init);
    const char *iceblood = argc == 4 ? argv[3] : NULL;
    check(init, ADBC_VERSION_1_0_0, argv[2], iceblood);
    check(init, ADBC_VERSION_1_1_0, argv[2], iceblood);
    // Some driver managers unload a driver once it is released. The engine's idle threads must outlive that.
#ifdef _WIN32
    FreeLibrary(lib);
    Sleep(500);
#else
    dlclose(lib);
    usleep(500000);
#endif
    return 0;
}
