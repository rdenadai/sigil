#ifndef SIGIL_STD_SQLITE_H
#define SIGIL_STD_SQLITE_H

#include "../../results.h"

#ifdef __has_include
#if !__has_include(<sqlite3.h>)
#error "std.data.sqlite needs the SQLite library, 3.37 or later: install libsqlite3-dev (Debian, Ubuntu), sqlite-devel (Fedora) or sqlite (Homebrew, Arch)"
#endif
#endif
#include <sqlite3.h>
#include <stdatomic.h>

#if SQLITE_VERSION_NUMBER < 3037000
#error "std.data.sqlite needs SQLite 3.37 or later, and the installed one is older"
#endif

/* std.data.sqlite. Everything that a program asks of a database is a request: its SQL and values go in,
 * `sigil_sqlite_perform` does it, and the answer is read out of it. A synchronous call performs on the thread of the
 * program. An asynchronous one performs on a thread of libuv, one request after the other for each connection, so a
 * request keeps copies and no Sigil value. */

typedef enum {
    REQUEST_OPEN,
    REQUEST_CLOSE,
    REQUEST_EXECUTE,
    REQUEST_QUERY,    /* the answer has every row */
    REQUEST_ROWS,     /* the answer has the first rows, and the request keeps the statement */
    REQUEST_NEXT,     /* the next rows of a REQUEST_ROWS, which is its owner */
    REQUEST_BEGIN,    /* the request is the transaction, which its release undoes */
    REQUEST_COMMIT,   /* the owner is a REQUEST_BEGIN */
    REQUEST_ROLLBACK, /* the same */
    REQUEST_MIGRATE,  /* the values are the steps */
    REQUEST_END       /* made by a release: undoes a transaction, or gives a statement back */
} request_kind;

/* In the order of the variants of SqliteReason. */
enum {
    SQLITE_REASON_BUSY,
    SQLITE_REASON_CONSTRAINT,
    SQLITE_REASON_NOT_A_DATABASE,
    SQLITE_REASON_READ_ONLY,
    SQLITE_REASON_SQL,
    SQLITE_REASON_VALUE,
    SQLITE_REASON_CLOSED,
    SQLITE_REASON_OTHER,
    NO_REASON = -1
};

typedef struct sigil_sqlite_connection connection;
typedef struct sigil_sqlite_request request;

/* A value that goes in. The name is NULL for one that takes the next `?`. */
typedef struct {
    char *name; /* with its colon */
    int kind; /* SQLITE_NULL, SQLITE_INTEGER, SQLITE_FLOAT, SQLITE_TEXT or SQLITE_BLOB */
    int64_t integer;
    double real;
    uint8_t *bytes;
    uint64_t length;
} parameter;

/* A value that comes out. The bytes of texts and blobs are in one buffer of the request. */
typedef struct {
    int kind;
    union {
        int64_t integer;
        double real;
        uint64_t offset;
    } value;
    uint64_t length;
} cell;

struct sigil_sqlite_request {
    uint64_t refcount; /* only the thread of the program counts */
    connection *connection;
    request *owner; /* the transaction that the request belongs to, or the rows of a REQUEST_NEXT */
    request_kind kind;
    char *sql;
    uint64_t sql_length;
    parameter *parameters;
    uint64_t parameter_count, parameter_capacity;

    sqlite3_stmt *statement; /* of a REQUEST_ROWS that has more rows */
    uint8_t finished;        /* it has none */
    uint8_t broken;          /* an error ended the rows */
    uint64_t transaction;    /* the number of a transaction that began, or 0 */

    int reason, code;
    char *message;
    char **columns;
    int column_count;
    cell *cells;
    uint64_t cell_count, cell_capacity;
    uint8_t *bytes;
    uint64_t byte_count, byte_capacity;
    int64_t changes, last_id;
    uint8_t ran; /* a statement did, so last_id is set */

    /* Of a request that a Task waits for. */
    struct sigil_task *task;
    atomic_bool stop;
    uint8_t queued;
    request *next;
};

enum { STATEMENTS = 32 };

struct sigil_sqlite_connection {
    uint64_t refcount;
    char *path;
    int mode;
    int64_t wait; /* milliseconds */
    uint8_t wal;
    sqlite3 *handle; /* NULL when closed */
    sqlite3_stmt *statements[STATEMENTS]; /* prepared and not in use, the last used one first */
    int statement_count;
    sqlite3_stmt **reading; /* those of rows that have more, which a close ends */
    uint64_t reading_count, reading_capacity;
    uint64_t transaction, transactions; /* the open one or 0, and how many there were */
    int64_t last_id;
    request *current; /* what is being performed */
    int64_t wait_began;
    /* Whose SQL SQLite prepares: that of the program, that of a statement such as VACUUM while it runs, or ours. */
    enum { SQL_OF_PROGRAM, SQL_OF_SQLITE, SQL_OF_RUNTIME } author;
    const char *refused; /* why the authorizer said no */

    /* Of a connection that Tasks use: how to queue a request without a Task, and the queue. */
    uint8_t (*submit)(request *); /* returns 0 when no loop runs any more */
    request *first, *last;
    uint8_t running;
    /* In the list of its worker. */
    uint8_t listed;
    connection *previous_own, *next_own;
};

request *sigil_sqlite_new_request(connection *used, request_kind kind);
/* Do what a request asks, on any thread. No other request of the connection runs at the same time. */
void sigil_sqlite_perform(request *asked);
void sigil_sqlite_close(connection *closed);
/* What the thread of the program does with an answer. */
void sigil_sqlite_answered(request *asked);
void sigil_sqlite_request_retain(request *kept);
void sigil_sqlite_request_release(request *dropped);
void sigil_sqlite_connection_retain(connection *kept);
void sigil_sqlite_connection_release(connection *dropped);

#endif
