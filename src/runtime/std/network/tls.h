#ifndef SIGIL_STD_TLS_H
#define SIGIL_STD_TLS_H

#include "../results.h"

/* The TLS of std.network.net (SEP-072): what net.c, listener.c and streams.c know of it.
 *
 * tls.c implements it with OpenSSL, and is only linked into the programs that can ask for TLS. The others never
 * name it: they reach it through the `layer` of the settings and of the sessions, which they have none of. */

typedef struct tls_layer tls_layer;

/* Room for the paths of a certificate and of its key, which can have 4096 bytes each */
enum { TLS_PROBLEM_SIZE = 8500 };

/* What connect or listen asks for. One owner frees it. */
typedef struct {
    const tls_layer *layer;
    uint8_t is_server;
    char *files[2];    /* `trust`, or `certificate` and `key`; NULL when not given */
    const char *wrong; /* the arguments do not fit together, or NULL */
    char problem[TLS_PROBLEM_SIZE]; /* why `load` failed, or empty */
    void *context;     /* the SSL_CTX, once loaded */
} tls_settings;

/* One connection. It has the bytes in both forms, and never sees the socket. */
typedef struct {
    const tls_layer *layer;
} tls_session;

/* WAITS: it needs more bytes of the peer. ENDED: the peer said goodbye. */
typedef enum { TLS_DONE, TLS_WAITS, TLS_ENDED, TLS_FAILED } tls_step;

/* Each step that fails writes why into `problem`, and the session is of no more use. */
typedef struct {
    char text[320];
} tls_problem;

struct tls_layer {
    /* Read the files. This runs on a thread of libuv. */
    void (*load)(tls_settings *settings);
    void (*free_settings)(tls_settings *settings);
    /* `host` is the name or the address that the certificate must have, or NULL in a server. */
    tls_session *(*open)(const tls_settings *settings, const char *host);
    void (*free_session)(tls_session *session);
    /* Take bytes that came from the peer. */
    void (*receive)(tls_session *session, const void *bytes, size_t size);
    /* Give the bytes that wait for the peer. They stay valid until the next call. */
    const void *(*outgoing)(tls_session *session, size_t *size);
    /* Forget the bytes that `outgoing` gave. */
    void (*sent)(tls_session *session);
    tls_step (*greet)(tls_session *session, tls_problem *problem);
    /* Fill the buffer as far as the received bytes go. `count` is right in every case. */
    tls_step (*read)(tls_session *session, void *buffer, size_t room, size_t *count, tls_problem *problem);
    tls_step (*write)(tls_session *session, const void *bytes, size_t size, tls_problem *problem);
    void (*say_goodbye)(tls_session *session);
};

#endif
