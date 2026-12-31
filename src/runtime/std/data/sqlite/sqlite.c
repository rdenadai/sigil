#include "../../../portability.h"
#include "sqlite.h"

#include <string.h>

#include "../../../lists_internal.h"

/* Connections and requests of std.data.sqlite, and how a program fills and reads one. perform.c talks to SQLite. */

static uint8_t *copied(const uint8_t *bytes, uint64_t length) {
    uint8_t *copy = allocate((size_t)length + 1); /* a text ends with a 0 for C */
    if (length > 0) memcpy(copy, bytes, (size_t)length);
    return copy;
}

static char *copied_text(const sigil_string *value) {
    return (char *)copied(sigil_string_bytes(value), sigil_string_byte_length(value));
}

/* The connections of a worker. An open transaction would keep the file locked after a trap. */
static SIGIL_THREAD_LOCAL connection *own_connections;

static void close_own_connections(void) {
    for (connection *one = own_connections; one != NULL; one = one->next_own) {
        /* A thread of libuv still uses it when the trap came from a callback. */
        if (!one->running) sigil_sqlite_close(one);
    }
}

connection *sigil_sqlite_connection_new(const sigil_string *path, int32_t mode, int64_t wait, uint8_t wal) {
    connection *made = allocate(sizeof(*made));
    made->refcount = 1;
    made->path = copied_text(path);
    made->mode = strlen(made->path) == sigil_string_byte_length(path) ? mode : -1; /* no path has a 0 in it */
    made->wait = wait;
    made->wal = wal & 1;
    if (sigil_in_worker()) {
        sigil_workers->when_trapped(close_own_connections);
        made->listed = 1;
        made->next_own = own_connections;
        if (own_connections != NULL) own_connections->previous_own = made;
        own_connections = made;
    }
    return made;
}

void sigil_sqlite_connection_retain(connection *kept) {
    if (kept != NULL) kept->refcount++;
}

void sigil_sqlite_connection_release(connection *dropped) {
    if (sigil_release_tracer != NULL) return;
    if (dropped == NULL || --dropped->refcount != 0) return;
    sigil_sqlite_close(dropped);
    if (dropped->listed) {
        *(dropped->previous_own != NULL ? &dropped->previous_own->next_own : &own_connections) = dropped->next_own;
        if (dropped->next_own != NULL) dropped->next_own->previous_own = dropped->previous_own;
    }
    free(dropped->reading);
    free(dropped->path);
    free(dropped);
}

request *sigil_sqlite_new_request(connection *used, request_kind kind) {
    request *made = allocate(sizeof(*made));
    made->refcount = 1;
    made->connection = used;
    made->kind = kind;
    made->reason = NO_REASON;
    sigil_sqlite_connection_retain(used);
    return made;
}

request *sigil_sqlite_request_new(connection *used, int32_t kind, const sigil_string *sql) {
    request *made = sigil_sqlite_new_request(used, (request_kind)kind);
    made->sql = copied_text(sql);
    made->sql_length = sigil_string_byte_length(sql);
    return made;
}

void sigil_sqlite_within(request *asked, request *owner) {
    sigil_sqlite_request_retain(owner);
    asked->owner = owner;
}

void sigil_sqlite_request_retain(request *kept) {
    if (kept != NULL) kept->refcount++;
}

/* A transaction without a commit is undone, and a statement with more rows goes back to its connection. */
static void end(request *dropped) {
    connection *used = dropped->connection;
    request *ending = sigil_sqlite_new_request(used, REQUEST_END);
    ending->statement = dropped->statement;
    ending->transaction = dropped->transaction;
    if (used->submit == NULL || !used->submit(ending)) sigil_sqlite_perform(ending);
    sigil_sqlite_request_release(ending);
}

void sigil_sqlite_request_release(request *dropped) {
    if (sigil_release_tracer != NULL) return;
    if (dropped == NULL || --dropped->refcount != 0) return;
    if (dropped->kind != REQUEST_END && (dropped->statement != NULL || dropped->transaction != 0)) end(dropped);
    for (uint64_t index = 0; index < dropped->parameter_count; ++index) {
        free(dropped->parameters[index].name);
        free(dropped->parameters[index].bytes);
    }
    if (dropped->kind != REQUEST_NEXT) {
        for (int index = 0; index < dropped->column_count; ++index) free(dropped->columns[index]);
        free(dropped->columns);
    }
    free(dropped->parameters);
    free(dropped->cells);
    free(dropped->bytes);
    free(dropped->message);
    free(dropped->sql);
    request *owner = dropped->owner;
    connection *used = dropped->connection;
    free(dropped);
    sigil_sqlite_request_release(owner);
    sigil_sqlite_connection_release(used);
}

/* The values that go in. */

static parameter *bind_one(request *asked, const sigil_string *name, int kind) {
    if (asked->parameter_count == asked->parameter_capacity) {
        asked->parameter_capacity = asked->parameter_capacity == 0 ? 4 : asked->parameter_capacity * 2;
        parameter *grown = realloc(asked->parameters, (size_t)asked->parameter_capacity * sizeof(*grown));
        if (grown == NULL) sigil_abort_oom();
        asked->parameters = grown;
    }
    parameter *added = &asked->parameters[asked->parameter_count++];
    *added = (parameter){.kind = kind};
    if (sigil_string_byte_length(name) > 0) added->name = copied_text(name);
    return added;
}

void sigil_sqlite_bind_null(request *asked, const sigil_string *name) {
    bind_one(asked, name, SQLITE_NULL);
}

void sigil_sqlite_bind_int(request *asked, const sigil_string *name, int64_t value) {
    bind_one(asked, name, SQLITE_INTEGER)->integer = value;
}

void sigil_sqlite_bind_real(request *asked, const sigil_string *name, double value) {
    bind_one(asked, name, SQLITE_FLOAT)->real = value;
}

void sigil_sqlite_bind_text(request *asked, const sigil_string *name, const sigil_string *value) {
    parameter *added = bind_one(asked, name, SQLITE_TEXT);
    added->length = sigil_string_byte_length(value);
    added->bytes = copied(sigil_string_bytes(value), added->length);
}

void sigil_sqlite_bind_bytes(request *asked, const sigil_string *name, const sigil_list *value) {
    parameter *added = bind_one(asked, name, SQLITE_BLOB);
    added->length = value->length;
    added->bytes = copied(value->data, added->length);
}

/* The answer. The Sigil code asks only for rows, columns and kinds that there are. */

void sigil_sqlite_answered(request *asked) {
    if (asked->ran) asked->connection->last_id = asked->last_id;
}

void sigil_sqlite_now(request *asked) {
    sigil_sqlite_perform(asked);
    sigil_sqlite_answered(asked);
}

void sigil_sqlite_pull(request *asked) {
    sigil_sqlite_now(asked);
}

int32_t sigil_sqlite_reason(const request *asked) {
    return asked->reason;
}

int32_t sigil_sqlite_code(const request *asked) {
    return asked->code;
}

sigil_string *sigil_sqlite_message(const request *asked) {
    return text(asked->message == NULL ? "" : asked->message);
}

int64_t sigil_sqlite_changes(const request *asked) {
    return asked->changes;
}

int64_t sigil_sqlite_last_id(const connection *used) {
    return used->last_id;
}

uint8_t sigil_sqlite_finished(const request *asked) {
    return asked->finished;
}

int64_t sigil_sqlite_row_count(const request *asked) {
    return asked->column_count == 0 ? 0 : (int64_t)(asked->cell_count / (uint64_t)asked->column_count);
}

int64_t sigil_sqlite_column_count(const request *asked) {
    return asked->column_count;
}

sigil_string *sigil_sqlite_column_name(const request *asked, int64_t column) {
    return text(asked->columns[column]);
}

static const cell *cell_at(const request *asked, int64_t row, int64_t column) {
    return &asked->cells[row * asked->column_count + column];
}

int32_t sigil_sqlite_kind_at(const request *asked, int64_t row, int64_t column) {
    return cell_at(asked, row, column)->kind;
}

int64_t sigil_sqlite_int_at(const request *asked, int64_t row, int64_t column) {
    return cell_at(asked, row, column)->value.integer;
}

double sigil_sqlite_real_at(const request *asked, int64_t row, int64_t column) {
    return cell_at(asked, row, column)->value.real;
}

/* Option[string]: a file can hold a text that is not UTF-8, which is None. */
typedef struct {
    uint8_t present;
    sigil_string *text;
} text_option;

void sigil_sqlite_text_at(const request *asked, int64_t row, int64_t column, text_option *found) {
    const cell *read = cell_at(asked, row, column);
    uint64_t bad_offset;
    found->text = sigil_string_from_utf8(asked->bytes + read->value.offset, read->length, &bad_offset);
    found->present = found->text != NULL;
}

/* `ops` describes byte. */
sigil_list *sigil_sqlite_bytes_at(const request *asked, int64_t row, int64_t column, const sigil_type_ops *ops) {
    const cell *read = cell_at(asked, row, column);
    sigil_list *made = sigil_list_new(ops, read->length == 0 ? NULL : asked->bytes + read->value.offset, read->length);
    if (made == NULL) sigil_abort_oom();
    return made;
}
