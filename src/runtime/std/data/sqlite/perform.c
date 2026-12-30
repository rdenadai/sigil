#include "sqlite.h"

#include <errno.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

/* What the requests of std.data.sqlite do. This runs on a thread of libuv for async code, so nothing here touches a
 * Sigil value or a reference count. */

enum { OPEN_READS, OPEN_WRITES, OPEN_CREATES };
/* A REQUEST_ROWS of a Task goes to a thread for each part, so a part has several rows, and that much memory. */
enum { PART_ROWS = 100, PART_BYTES = 1 << 18, MILLISECOND = 1000000 };

/* Errors. A message never has a value of the program in it. */

static void fail(request *asked, int reason, int code, const char *format, ...) {
    if (asked->reason != NO_REASON) return; /* the first error is the cause of the others */
    va_list arguments;
    va_start(arguments, format);
    va_list again;
    va_copy(again, arguments);
    int length = vsnprintf(NULL, 0, format, arguments);
    va_end(arguments);
    asked->message = allocate((size_t)length + 1);
    vsnprintf(asked->message, (size_t)length + 1, format, again);
    va_end(again);
    asked->reason = reason;
    asked->code = code;
}

static int reason_of(int code) {
    switch (code & 0xff) {
        case SQLITE_BUSY:
        case SQLITE_LOCKED:
            return SQLITE_REASON_BUSY;
        case SQLITE_CONSTRAINT:
            return SQLITE_REASON_CONSTRAINT;
        case SQLITE_NOTADB:
        case SQLITE_CORRUPT:
            return SQLITE_REASON_NOT_A_DATABASE;
        case SQLITE_READONLY:
            return SQLITE_REASON_READ_ONLY;
        case SQLITE_ERROR:
        case SQLITE_AUTH:
        case SQLITE_MISUSE:
            return SQLITE_REASON_SQL;
        case SQLITE_MISMATCH:
        case SQLITE_TOOBIG:
        case SQLITE_RANGE:
            return SQLITE_REASON_VALUE;
        case SQLITE_ABORT: /* a rollback ended the rows that this statement was reading */
            return SQLITE_REASON_CLOSED;
        default:
            return SQLITE_REASON_OTHER;
    }
}

/* The last error of SQLite. `where` begins the message, and can be empty. */
static void fail_sqlite(request *asked, const char *where) {
    connection *used = asked->connection;
    int code = sqlite3_extended_errcode(used->handle);
    const char *message = sqlite3_errmsg(used->handle);
    if ((code & 0xff) == SQLITE_AUTH && used->refused != NULL) message = used->refused;
    fail(asked, reason_of(code), code, "%s%s", where, message);
}

/* The callbacks of SQLite. */

static int stopped(void *context) {
    const connection *used = context;
    return used->current != NULL && atomic_load_explicit(&used->current->stop, memory_order_relaxed);
}

static int64_t now(void) {
    struct timespec time;
    clock_gettime(CLOCK_MONOTONIC, &time);
    return (int64_t)time.tv_sec * 1000 + time.tv_nsec / MILLISECOND;
}

/* Another connection has the lock. The handler of SQLite would not see that the call was cancelled. */
static int wait_for_lock(void *context, int tries) {
    connection *used = context;
    if (tries == 0) used->wait_began = now();
    int64_t left = used->wait - (now() - used->wait_began);
    if (left <= 0 || stopped(used)) return 0;
    int64_t pause = tries < 10 ? 1 + tries * 2 : 25;
    nanosleep(&(struct timespec){.tv_nsec = (pause < left ? pause : left) * MILLISECOND}, NULL);
    return 1;
}

static uint8_t is_one_of(const char *name, const char *const *names) {
    for (; *names != NULL; ++names) {
        if (sqlite3_stricmp(name, *names) == 0) return 1;
    }
    return 0;
}

static int refuse(connection *used, const char *why) {
    used->refused = why;
    return SQLITE_DENY;
}

/* What the SQL of the program must not do: open other files, change how SQLite works, or begin and end a transaction
 * that this file does not know of. */
static int authorize(void *context, int action, const char *first, const char *second, const char *schema,
                     const char *trigger) {
    (void)schema;
    (void)trigger;
    static const char *const about_a_name[] = {
        "table_info", "table_xinfo", "table_list", "index_list", "index_info", "index_xinfo", "foreign_key_list",
        "foreign_key_check", "integrity_check", "quick_check", "optimize", NULL};
    static const char *const settings[] = {
        "user_version", "encoding", "journal_mode", "page_count", "page_size", "freelist_count", "foreign_keys", NULL};
    connection *used = context;
    if (used->author == SQL_OF_RUNTIME) return SQLITE_OK;
    uint8_t written = used->author == SQL_OF_PROGRAM;
    switch (action) {
        case SQLITE_ATTACH:
            /* VACUUM attaches an empty name, and VACUUM INTO the file that it writes. */
            if (!written && first != NULL && first[0] == '\0') return SQLITE_OK;
            return refuse(used, "ATTACH and VACUUM INTO are not allowed");
        case SQLITE_DETACH:
            return written ? refuse(used, "DETACH is not allowed") : SQLITE_OK;
        case SQLITE_TRANSACTION:
            return written ? refuse(used, "use begin(), commit() and rollback() for a transaction") : SQLITE_OK;
        case SQLITE_SAVEPOINT:
            return written ? refuse(used, "SAVEPOINT is not allowed") : SQLITE_OK;
        case SQLITE_PRAGMA:
            if (!written || is_one_of(first, about_a_name)) return SQLITE_OK;
            if (second == NULL && is_one_of(first, settings)) return SQLITE_OK;
            return refuse(used, "this PRAGMA is not allowed");
        default:
            return SQLITE_OK;
    }
}

/* Statements */

static uint8_t run_own(request *asked, const char *sql, const char *where) {
    connection *used = asked->connection;
    used->author = SQL_OF_RUNTIME;
    int code = sqlite3_exec(used->handle, sql, NULL, NULL, NULL);
    used->author = SQL_OF_PROGRAM;
    if (code != SQLITE_OK) fail_sqlite(asked, where);
    return code == SQLITE_OK;
}

static int64_t own_number(request *asked, const char *sql) {
    connection *used = asked->connection;
    sqlite3_stmt *statement = NULL;
    int64_t found = 0;
    used->author = SQL_OF_RUNTIME;
    if (sqlite3_prepare_v2(used->handle, sql, -1, &statement, NULL) != SQLITE_OK ||
        sqlite3_step(statement) != SQLITE_ROW) {
        fail_sqlite(asked, "");
    } else {
        found = sqlite3_column_int64(statement, 0);
    }
    sqlite3_finalize(statement);
    used->author = SQL_OF_PROGRAM;
    return found;
}

static sqlite3_stmt *prepare(request *asked, const char *sql, uint64_t length, unsigned flags, const char **rest) {
    connection *used = asked->connection;
    sqlite3_stmt *made = NULL;
    used->refused = NULL;
    if (length > INT_MAX) {
        fail(asked, SQLITE_REASON_SQL, SQLITE_TOOBIG, "the SQL is too long");
    } else if (memchr(sql, '\0', (size_t)length) != NULL) {
        fail(asked, SQLITE_REASON_SQL, SQLITE_ERROR, "the SQL has the character 0");
    } else if (sqlite3_prepare_v3(used->handle, sql, (int)length, flags, &made, rest) != SQLITE_OK) {
        fail_sqlite(asked, "");
    }
    return made;
}

static int step(connection *used, sqlite3_stmt *statement) {
    used->author = SQL_OF_SQLITE;
    int code = sqlite3_step(statement);
    used->author = SQL_OF_PROGRAM;
    return code;
}

/* The statement for the SQL of a request, prepared before if the program ran it lately. */
static sqlite3_stmt *take_statement(request *asked) {
    connection *used = asked->connection;
    for (int index = 0; index < used->statement_count; ++index) {
        sqlite3_stmt *kept = used->statements[index];
        if (strcmp(sqlite3_sql(kept), asked->sql) != 0 || strlen(asked->sql) != asked->sql_length) continue;
        --used->statement_count;
        memmove(&used->statements[index], &used->statements[index + 1],
                (size_t)(used->statement_count - index) * sizeof(*used->statements));
        return kept;
    }
    const char *rest = NULL;
    sqlite3_stmt *made = prepare(asked, asked->sql, asked->sql_length, SQLITE_PREPARE_PERSISTENT, &rest);
    if (made == NULL) {
        fail(asked, SQLITE_REASON_SQL, SQLITE_ERROR, "there is no SQL statement");
        return NULL;
    }
    if (*rest == '\0') return made;
    sqlite3_stmt *second = prepare(asked, rest, (uint64_t)strlen(rest), 0, NULL);
    if (second != NULL) fail(asked, SQLITE_REASON_SQL, SQLITE_ERROR, "only one statement can run at a time");
    sqlite3_finalize(second);
    if (asked->reason == NO_REASON) return made;
    sqlite3_finalize(made);
    return NULL;
}

static void give_back(connection *used, sqlite3_stmt *statement) {
    sqlite3_reset(statement);
    sqlite3_clear_bindings(statement);
    if (used->statement_count == STATEMENTS) sqlite3_finalize(used->statements[--used->statement_count]);
    memmove(&used->statements[1], &used->statements[0], (size_t)used->statement_count * sizeof(*used->statements));
    used->statements[0] = statement;
    ++used->statement_count;
}

static void *grown(void *memory, uint64_t *capacity, uint64_t needed, size_t size) {
    if (needed <= *capacity) return memory;
    uint64_t larger = *capacity < 64 ? 64 : *capacity * 2;
    if (larger < needed) larger = needed;
    memory = larger > SIZE_MAX / size ? NULL : realloc(memory, (size_t)larger * size);
    if (memory == NULL) sigil_abort_oom();
    *capacity = larger;
    return memory;
}

static void keep_reading(request *asked, sqlite3_stmt *statement) {
    connection *used = asked->connection;
    used->reading = grown(used->reading, &used->reading_capacity, used->reading_count + 1, sizeof(sqlite3_stmt *));
    used->reading[used->reading_count++] = statement;
    asked->statement = statement;
}

static void end_reading(request *rows) {
    connection *used = rows->connection;
    if (rows->statement == NULL) return;
    uint64_t index = 0;
    while (used->reading[index] != rows->statement) ++index;
    used->reading[index] = used->reading[--used->reading_count];
    give_back(used, rows->statement);
    rows->statement = NULL;
}

/* Values */

/* The number of the parameter that `:name` stands for. SQL can also write `@name` and `$name`. */
static int place_of(sqlite3_stmt *statement, const char *name) {
    int found = 0;
    size_t size = strlen(name) + 1;
    char *written = allocate(size);
    memcpy(written, name, size);
    for (const char *mark = ":@$"; *mark != '\0' && found == 0; ++mark) {
        written[0] = *mark;
        found = sqlite3_bind_parameter_index(statement, written);
    }
    free(written);
    return found;
}

static uint8_t bind_value(request *asked, sqlite3_stmt *statement, int place, const parameter *given) {
    int code;
    /* The bytes stay in the request, which lives longer than the use of the statement. */
    switch (given->kind) {
        case SQLITE_INTEGER:
            code = sqlite3_bind_int64(statement, place, given->integer);
            break;
        case SQLITE_FLOAT:
            code = sqlite3_bind_double(statement, place, given->real);
            break;
        case SQLITE_TEXT:
            code = sqlite3_bind_text64(statement, place, (const char *)given->bytes, given->length, SQLITE_STATIC,
                                       SQLITE_UTF8);
            break;
        case SQLITE_BLOB:
            code = sqlite3_bind_blob64(statement, place, given->bytes, given->length, SQLITE_STATIC);
            break;
        default:
            code = sqlite3_bind_null(statement, place);
    }
    if (code != SQLITE_OK) fail_sqlite(asked, "");
    return code == SQLITE_OK;
}

static uint8_t bind_values(request *asked, sqlite3_stmt *statement) {
    uint64_t wanted = (uint64_t)sqlite3_bind_parameter_count(statement), given = asked->parameter_count;
    uint8_t named = given > 0 && asked->parameters[0].name != NULL;
    for (int place = 1; place <= (int)wanted; ++place) {
        const char *name = sqlite3_bind_parameter_name(statement, place);
        uint8_t has_name = name != NULL && name[0] != '?';
        if (has_name && given > 0 && !named) {
            fail(asked, SQLITE_REASON_VALUE, SQLITE_RANGE, "'%s' takes its value from a map", name);
        } else if (!has_name && named) {
            fail(asked, SQLITE_REASON_VALUE, SQLITE_RANGE, "a '?' takes its value from a list");
        }
        if (!has_name) continue;
        uint8_t found = 0;
        for (uint64_t index = 0; index < given && !found; ++index) {
            found = named && strcmp(asked->parameters[index].name + 1, name + 1) == 0;
        }
        if (!found) fail(asked, SQLITE_REASON_VALUE, SQLITE_RANGE, "there is no value for '%s'", name);
    }
    if (!named && given != wanted) {
        fail(asked, SQLITE_REASON_VALUE, SQLITE_RANGE, "the SQL takes %llu value%s, but the list has %llu",
             (unsigned long long)wanted, wanted == 1 ? "" : "s", (unsigned long long)given);
    }
    for (uint64_t index = 0; index < given && asked->reason == NO_REASON; ++index) {
        const parameter *value = &asked->parameters[index];
        int place = named ? place_of(statement, value->name) : (int)index + 1;
        if (place == 0) {
            fail(asked, SQLITE_REASON_VALUE, SQLITE_RANGE, "the SQL has no '%s'", value->name);
        } else {
            bind_value(asked, statement, place, value);
        }
    }
    return asked->reason == NO_REASON;
}

/* Answers */

static uint8_t describe_columns(request *asked, sqlite3_stmt *statement) {
    int count = sqlite3_column_count(statement);
    asked->columns = allocate((size_t)(count + 1) * sizeof(char *));
    for (int column = 0; column < count; ++column) {
        const char *name = sqlite3_column_name(statement, column);
        if (name == NULL) sigil_abort_oom();
        for (int other = 0; other < column; ++other) {
            if (strcmp(asked->columns[other], name) == 0) {
                fail(asked, SQLITE_REASON_SQL, SQLITE_ERROR, "two columns have the name '%s': give one another with AS",
                     name);
                return 0;
            }
        }
        size_t length = strlen(name);
        asked->columns[column] = allocate(length + 1);
        memcpy(asked->columns[column], name, length);
        asked->column_count = column + 1;
    }
    return 1;
}

static uint8_t keep_row(request *asked, sqlite3_stmt *statement) {
    asked->cells = grown(asked->cells, &asked->cell_capacity, asked->cell_count + (uint64_t)asked->column_count,
                         sizeof(cell));
    for (int column = 0; column < asked->column_count; ++column) {
        cell *kept = &asked->cells[asked->cell_count++];
        *kept = (cell){.kind = sqlite3_column_type(statement, column)};
        if (kept->kind == SQLITE_INTEGER) kept->value.integer = sqlite3_column_int64(statement, column);
        if (kept->kind == SQLITE_FLOAT) kept->value.real = sqlite3_column_double(statement, column);
        if (kept->kind != SQLITE_TEXT && kept->kind != SQLITE_BLOB) continue;
        const void *bytes = kept->kind == SQLITE_TEXT ? (const void *)sqlite3_column_text(statement, column)
                                                      : sqlite3_column_blob(statement, column);
        kept->length = (uint64_t)sqlite3_column_bytes(statement, column);
        kept->value.offset = asked->byte_count;
        if (kept->length == 0) continue;
        if (bytes == NULL) sigil_abort_oom();
        asked->bytes = grown(asked->bytes, &asked->byte_capacity, asked->byte_count + kept->length, 1);
        memcpy(asked->bytes + asked->byte_count, bytes, (size_t)kept->length);
        asked->byte_count += kept->length;
    }
    return 1;
}

/* Run a statement until it ends, or until the answer has a part of its rows. Returns whether it ended. */
static uint8_t collect(request *asked, sqlite3_stmt *statement, uint8_t in_parts) {
    connection *used = asked->connection;
    uint64_t limit = !in_parts ? UINT64_MAX : used->submit == NULL ? 1 : PART_ROWS;
    int code = SQLITE_ROW;
    for (uint64_t rows = 0; rows < limit && asked->byte_count < (in_parts ? PART_BYTES : UINT64_MAX); ++rows) {
        int prepared = rows == 0 && asked->kind != REQUEST_NEXT
            ? sqlite3_stmt_status(statement, SQLITE_STMTSTATUS_REPREPARE, 0) : -1;
        code = step(used, statement);
        if (code != SQLITE_ROW) break;
        if (prepared >= 0 && sqlite3_stmt_status(statement, SQLITE_STMTSTATUS_REPREPARE, 0) != prepared) {
            /* SQLite can refresh a cached statement on the first step after a schema change. */
            for (int i = 0; i < asked->column_count; ++i) free(asked->columns[i]);
            free(asked->columns);
            asked->column_count = 0;
            if (!describe_columns(asked, statement)) return 1;
        }
        if (asked->kind != REQUEST_EXECUTE) keep_row(asked, statement);
    }
    asked->last_id = sqlite3_last_insert_rowid(used->handle);
    asked->ran = 1;
    if (code == SQLITE_ROW) return 0;
    if (code != SQLITE_DONE) fail_sqlite(asked, "");
    return 1;
}

static void run_statement(request *asked) {
    connection *used = asked->connection;
    sqlite3_stmt *statement = take_statement(asked);
    if (statement == NULL) return;
    if (bind_values(asked, statement) && describe_columns(asked, statement)) {
        /* sqlite3_changes64 keeps the number of an earlier statement when this one changes nothing. */
        int64_t before = sqlite3_total_changes64(used->handle);
        if (!collect(asked, statement, asked->kind == REQUEST_ROWS)) {
            keep_reading(asked, statement);
            return;
        }
        if (sqlite3_total_changes64(used->handle) != before) asked->changes = sqlite3_changes64(used->handle);
    }
    asked->finished = 1;
    give_back(used, statement);
}

static void read_more(request *asked) {
    request *rows = asked->owner;
    if (rows->finished) {
        asked->finished = 1;
        if (rows->broken) fail(asked, SQLITE_REASON_CLOSED, SQLITE_MISUSE, "an error ended these rows");
        return;
    }
    /* The active statement already returned a row and the owner keeps its column names alive. */
    asked->columns = rows->columns;
    asked->column_count = rows->column_count;
    if (collect(asked, rows->statement, 1)) {
        rows->broken = asked->reason != NO_REASON;
        rows->finished = asked->finished = 1;
        end_reading(rows);
    }
}

/* Connections */

void sigil_sqlite_close(connection *closed) {
    if (closed->handle == NULL) return;
    while (closed->statement_count > 0) sqlite3_finalize(closed->statements[--closed->statement_count]);
    /* The rows that the program still reads see that the handle is gone. */
    while (closed->reading_count > 0) sqlite3_finalize(closed->reading[--closed->reading_count]);
    closed->transaction = 0;
    sqlite3_close_v2(closed->handle);
    closed->handle = NULL;
}

/* SQLite does not call the handler of a lock when a connection turns this on while another one uses the file. */
static void use_wal(request *asked, const char *where) {
    connection *used = asked->connection;
    int64_t end = now() + used->wait;
    int code;
    used->author = SQL_OF_RUNTIME;
    while (((code = sqlite3_exec(used->handle, "PRAGMA journal_mode = WAL", NULL, NULL, NULL)) & 0xff) == SQLITE_BUSY &&
           now() < end && !stopped(used)) {
        nanosleep(&(struct timespec){.tv_nsec = 5 * MILLISECOND}, NULL);
    }
    used->author = SQL_OF_PROGRAM;
    if (code != SQLITE_OK) fail_sqlite(asked, where);
}

static void open_file(request *asked) {
    static const int flags[] = {SQLITE_OPEN_READONLY, SQLITE_OPEN_READWRITE, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE};
    connection *used = asked->connection;
    if (used->mode < OPEN_READS || used->mode > OPEN_CREATES || used->path[0] == '\0') {
        fail(asked, SQLITE_REASON_OTHER, SQLITE_CANTOPEN, "open '%s': no file can have this name", used->path);
        return;
    }
    size_t length = strlen(used->path);
    char *path = allocate(length + 3);
    /* SQLite can be built to read this as an URI, which could change how it opens the file. */
    snprintf(path, length + 3, "%s%s", strncmp(used->path, "file:", 5) == 0 ? "./" : "", used->path);
    char *where = allocate(length + 16);
    snprintf(where, length + 16, "open '%s': ", used->path);
    int code = sqlite3_open_v2(path, &used->handle, flags[used->mode] | SQLITE_OPEN_FULLMUTEX, NULL);
    if (used->handle == NULL) sigil_abort_oom();
    if (code == SQLITE_CANTOPEN && sqlite3_system_errno(used->handle) != 0) {
        fail(asked, SQLITE_REASON_OTHER, code, "%s%s", where, strerror(sqlite3_system_errno(used->handle)));
    } else if (code != SQLITE_OK) {
        fail_sqlite(asked, where);
    }
    sqlite3_busy_handler(used->handle, wait_for_lock, used);
    sqlite3_progress_handler(used->handle, 1000, stopped, used);
    /* A file from a stranger can neither call functions that do more than compute nor harm the database. */
    sqlite3_db_config(used->handle, SQLITE_DBCONFIG_DEFENSIVE, 1, NULL);
    sqlite3_db_config(used->handle, SQLITE_DBCONFIG_TRUSTED_SCHEMA, 0, NULL);
    sqlite3_db_config(used->handle, SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION, 0, NULL);
    sqlite3_set_authorizer(used->handle, authorize, used);
    /* The last one reads the file, so what is no database is an error here. */
    if (asked->reason == NO_REASON) {
        run_own(asked, "PRAGMA foreign_keys = ON; PRAGMA cell_size_check = ON; SELECT count(*) FROM sqlite_schema",
                where);
    }
    if (asked->reason == NO_REASON && used->wal && used->mode != OPEN_READS) {
        use_wal(asked, where);
    }
    if (asked->reason != NO_REASON) sigil_sqlite_close(used);
    free(where);
    free(path);
}

/* Transactions */

static void begin(request *asked) {
    connection *used = asked->connection;
    /* One that will write takes the lock now, where it can wait. Later it could only fail. */
    uint8_t reads = sqlite3_db_readonly(used->handle, "main") == 1;
    if (run_own(asked, reads ? "BEGIN" : "BEGIN IMMEDIATE", "")) {
        used->transaction = asked->transaction = ++used->transactions;
    }
}

static void finish(request *asked, const char *sql) {
    if (run_own(asked, sql, "")) asked->connection->transaction = 0;
}

static void end(request *asked) {
    connection *used = asked->connection;
    if (used->handle == NULL) return; /* that ended both */
    end_reading(asked);
    if (asked->transaction != 0 && asked->transaction == used->transaction) finish(asked, "ROLLBACK");
}

/* A step of `migrate` can change a table in ways that SQLite only offers as "copy it, drop it, rename the copy", which
 * the check of foreign keys would refuse, or answer with deleted rows. So it is off, and what the step leaves is
 * checked. */
static void check_foreign_keys(request *asked, const char *where) {
    connection *used = asked->connection;
    sqlite3_stmt *statement = NULL;
    used->author = SQL_OF_RUNTIME;
    int code = sqlite3_prepare_v2(used->handle, "PRAGMA foreign_key_check", -1, &statement, NULL);
    if (code == SQLITE_OK) code = sqlite3_step(statement);
    if (code == SQLITE_ROW) {
        fail(asked, SQLITE_REASON_CONSTRAINT, SQLITE_CONSTRAINT_FOREIGNKEY,
             "%sa row of '%s' refers to no row of '%s'", where, (const char *)sqlite3_column_text(statement, 0),
             (const char *)sqlite3_column_text(statement, 2));
    } else if (code != SQLITE_DONE) {
        fail_sqlite(asked, where);
    }
    sqlite3_finalize(statement);
    used->author = SQL_OF_PROGRAM;
}

static void run_step(request *asked, const parameter *written, const char *where) {
    connection *used = asked->connection;
    const char *sql = (const char *)written->bytes;
    const char *last = sql + written->length;
    while (sql < last && asked->reason == NO_REASON) {
        const char *rest = last;
        sqlite3_stmt *statement = prepare(asked, sql, (uint64_t)(last - sql), 0, &rest);
        sql = rest;
        if (statement == NULL) continue; /* a comment, or an error */
        int code;
        do {
            code = step(used, statement);
        } while (code == SQLITE_ROW);
        if (code != SQLITE_DONE) fail_sqlite(asked, "");
        sqlite3_finalize(statement);
    }
    if (asked->reason == NO_REASON) check_foreign_keys(asked, "");
    if (asked->reason == NO_REASON) return;
    size_t length = strlen(where) + strlen(asked->message) + 1;
    char *message = allocate(length);
    snprintf(message, length, "%s%s", where, asked->message);
    free(asked->message);
    asked->message = message;
}

/* The number of steps that a database has had is its user_version. */
static void migrate(request *asked) {
    int64_t steps = (int64_t)asked->parameter_count;
    int64_t done = own_number(asked, "PRAGMA user_version");
    if (asked->reason != NO_REASON || done == steps) return;
    run_own(asked, "PRAGMA foreign_keys = OFF", "");
    while (asked->reason == NO_REASON && run_own(asked, "BEGIN IMMEDIATE", "")) {
        /* Another program can have done a step since. */
        done = own_number(asked, "PRAGMA user_version");
        if (done < 0 || done > steps) {
            fail(asked, SQLITE_REASON_OTHER, SQLITE_ERROR,
                 "the database has had %lld steps, but this program knows only %lld", (long long)done, (long long)steps);
        }
        if (asked->reason == NO_REASON && done < steps) {
            char text[64];
            snprintf(text, sizeof(text), "step %lld: ", (long long)done + 1);
            run_step(asked, &asked->parameters[done], text);
            snprintf(text, sizeof(text), "PRAGMA user_version = %lld", (long long)done + 1);
            if (asked->reason == NO_REASON) run_own(asked, text, "");
            if (asked->reason == NO_REASON) run_own(asked, "COMMIT", "");
        }
        if (!sqlite3_get_autocommit(asked->connection->handle)) {
            asked->connection->author = SQL_OF_RUNTIME;
            sqlite3_exec(asked->connection->handle, "ROLLBACK", NULL, NULL, NULL);
            asked->connection->author = SQL_OF_PROGRAM;
        }
        if (done >= steps) break;
    }
    asked->connection->author = SQL_OF_RUNTIME;
    sqlite3_exec(asked->connection->handle, "PRAGMA foreign_keys = ON", NULL, NULL, NULL);
    asked->connection->author = SQL_OF_PROGRAM;
}

/* Whether the connection can do a request now. */
static uint8_t is_ready(request *asked) {
    connection *used = asked->connection;
    if (used->handle == NULL) {
        fail(asked, SQLITE_REASON_CLOSED, SQLITE_MISUSE, "the database is closed");
        return 0;
    }
    const request *within = asked->kind == REQUEST_NEXT ? asked->owner->owner : asked->owner;
    if (within != NULL && within->transaction != used->transaction) {
        fail(asked, SQLITE_REASON_CLOSED, SQLITE_MISUSE, "the transaction has ended");
    } else if (within == NULL && used->transaction != 0) {
        fail(asked, SQLITE_REASON_BUSY, SQLITE_BUSY, "a transaction is open: use its methods until it ends");
    }
    return asked->reason == NO_REASON;
}

void sigil_sqlite_perform(request *asked) {
    connection *used = asked->connection;
    used->current = asked;
    if (asked->kind == REQUEST_OPEN) {
        open_file(asked);
    } else if (asked->kind == REQUEST_CLOSE) {
        sigil_sqlite_close(used);
    } else if (asked->kind == REQUEST_END) {
        end(asked);
    } else if (is_ready(asked)) {
        switch (asked->kind) {
            case REQUEST_NEXT:
                read_more(asked);
                break;
            case REQUEST_BEGIN:
                begin(asked);
                break;
            case REQUEST_COMMIT:
                finish(asked, "COMMIT");
                break;
            case REQUEST_ROLLBACK:
                finish(asked, "ROLLBACK");
                break;
            case REQUEST_MIGRATE:
                migrate(asked);
                break;
            default:
                run_statement(asked);
        }
    }
    /* SQLite undoes a transaction itself after some errors, such as a full disk or a cancelled change. */
    if (used->handle != NULL && used->transaction != 0 && sqlite3_get_autocommit(used->handle)) used->transaction = 0;
    used->current = NULL;
}
