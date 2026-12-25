#define _DEFAULT_SOURCE
#include "net.h"

#include "listener.h"
#include "streams.h"

#include "../lists_internal.h"
#include "../tasks/tasks.h"

/* Natives of std.net: DNS lookups, and what starts with one: a connection (SEP-040) or a listener
 * (SEP-064). streams.c reads, writes and closes the connections, and listener.c accepts them. With TLS (SEP-072), its
 * files come first, and a connection is only given out after its check.
 *
 * Everything here runs on the loop thread. libuv resolves names on its workers, which only see the
 * C buffers of a `lookup`, never a Sigil value. */

/* Result[list[string], NetError] */
typedef struct {
    uint8_t ok;
    sigil_list *addresses;
    std_error error;
} addresses_result;

/* Result[TcpListener, NetError] */
typedef struct {
    uint8_t ok;
    sigil_listener *listener;
    std_error error;
} listener_result;

/* resolve, connect and listen */

typedef enum { RESOLVE, CONNECT, LISTEN } purpose;

typedef struct {
    sigil_task *task;  /* NULL once cancelled */
    char *host;        /* NULL when it is not a usable name */
    int32_t port;
    uint8_t shared; /* for listen */
    purpose purpose;
    const sigil_type_ops *string_ops; /* for the list of resolve */
    tls_settings *tls;                /* or NULL */
    uint8_t busy;                     /* a native callback will still use this */
    uv_req_t *waiting;                /* the request of that callback, before there is a stream */
    struct addrinfo *addresses;
    struct addrinfo *next;
    sigil_stream *stream; /* the connection in progress */
    int refusal; /* why the last addresses did not accept, or 0 */
    uv_work_t loading;
    uv_getaddrinfo_t request;
    uv_connect_t connection;
} lookup;

static void free_lookup(lookup *search) {
    uv_freeaddrinfo(search->addresses);
    if (search->tls != NULL) search->tls->layer->free_settings(search->tls);
    free(search->host);
    free(search);
}

static void release_lookup(void *env) {
    lookup *search = env;
    if (!search->busy) free_lookup(search);
}

static void fail_lookup(lookup *search, cause why, const char *reason) {
    char operation[280];
    const char *host = search->host != NULL ? search->host : "";
    if (search->purpose == RESOLVE) {
        snprintf(operation, sizeof(operation), "resolve '%s'", host);
    } else {
        const char *verb = search->purpose == CONNECT ? "connect" : "listen";
        snprintf(operation, sizeof(operation), "%s '%s' port %d", verb, host, (int)search->port);
    }
    /* Longer than the message of a failure: it can have the paths of two files. */
    char message[280 + TLS_PROBLEM_SIZE];
    snprintf(message, sizeof(message), "%s: %s", operation, reason);
    std_error error = new_error(why, text(message));
    if (search->purpose == RESOLVE) {
        addresses_result *result = allocate(sizeof(*result));
        result->error = error;
        sigil_task_complete(search->task, result);
    } else if (search->purpose == LISTEN) {
        listener_result *result = allocate(sizeof(*result));
        result->error = error;
        sigil_task_complete(search->task, result);
    } else {
        stream_result *result = allocate(sizeof(*result));
        result->error = error;
        sigil_task_complete(search->task, result);
    }
}

static uint8_t usable(const struct addrinfo *address) {
    return address->ai_family == AF_INET || address->ai_family == AF_INET6;
}

static void finish_resolve(lookup *search) {
    size_t count = 0;
    for (struct addrinfo *item = search->addresses; item != NULL; item = item->ai_next) count += usable(item);
    if (count == 0) {
        fail_lookup(search, because(NET_DNS_FAILED), "no usable address");
        return;
    }
    sigil_string **names = allocate(count * sizeof(*names));
    size_t index = 0;
    for (struct addrinfo *item = search->addresses; item != NULL; item = item->ai_next) {
        if (!usable(item)) continue;
        char name[INET6_ADDRSTRLEN] = "";
        if (item->ai_family == AF_INET) {
            uv_ip4_name((struct sockaddr_in *)item->ai_addr, name, sizeof(name));
        } else {
            uv_ip6_name((struct sockaddr_in6 *)item->ai_addr, name, sizeof(name));
        }
        names[index++] = text(name);
    }
    addresses_result *result = allocate(sizeof(*result));
    result->ok = 1;
    result->addresses = sigil_list_new(search->string_ops, names, count);
    if (result->addresses == NULL) sigil_abort_oom();
    for (index = 0; index < count; ++index) sigil_string_release(names[index]);
    free(names);
    sigil_task_complete(search->task, result);
}

/* An address that this machine cannot reach says less than one that answered. */
static uint8_t is_unreachable(int status) {
    return status == UV_ENETUNREACH || status == UV_EHOSTUNREACH || status == UV_EADDRNOTAVAIL ||
           status == UV_EAFNOSUPPORT;
}

static void set_port(const struct addrinfo *address, int32_t port) {
    if (address->ai_family == AF_INET) {
        ((struct sockaddr_in *)address->ai_addr)->sin_port = htons((uint16_t)port);
    } else {
        ((struct sockaddr_in6 *)address->ai_addr)->sin6_port = htons((uint16_t)port);
    }
}

static void connect_next(lookup *search);

static void connection_failed(lookup *search, int status) {
    sigil_stream_abandon(search->stream);
    search->stream = NULL;
    if (search->refusal == 0 || is_unreachable(search->refusal)) search->refusal = status;
}

static void give_connection(lookup *search) {
    stream_result *result = allocate(sizeof(*result));
    result->ok = 1;
    result->stream = search->stream;
    sigil_stream_retain(result->stream);
    sigil_task_complete(search->task, result);
}

/* The next address would be the same server, so a failure of its check is the end. */
static void greeted(void *owner, const failure *error) {
    lookup *search = owner;
    if (!error->happened) {
        give_connection(search);
        return;
    }
    sigil_stream_abandon(search->stream);
    fail_lookup(search, error->why, error->message);
}

static void connected(uv_connect_t *connection, int status) {
    lookup *search = connection->data;
    search->busy = 0;
    if (search->task == NULL) {
        free_lookup(search);
    } else if (status != 0) {
        connection_failed(search, status);
        connect_next(search);
    } else if (search->tls != NULL) {
        sigil_stream_secure(search->stream, search->tls->layer->open(search->tls, search->host));
        sigil_stream_greet(search->stream, greeted, search);
    } else {
        give_connection(search);
    }
}

/* Try the addresses in the order of the resolver until one accepts the connection. */
static void connect_next(lookup *search) {
    while (search->next != NULL) {
        struct addrinfo *item = search->next;
        search->next = item->ai_next;
        if (!usable(item)) continue;
        set_port(item, search->port);
        search->stream = sigil_stream_new_tcp();
        sigil_stream_set_peer(search->stream, item->ai_addr);
        search->connection.data = search;
        uv_tcp_t *socket = (uv_tcp_t *)sigil_stream_handle(search->stream);
        int status = uv_tcp_connect(&search->connection, socket, item->ai_addr, connected);
        if (status == 0) {
            search->busy = 1;
            return;
        }
        connection_failed(search, status);
    }
    if (search->refusal == 0) {
        fail_lookup(search, because(NET_DNS_FAILED), "no usable address");
    } else {
        fail_lookup(search, sigil_net_cause(search->refusal), uv_strerror(search->refusal));
    }
}

/* A listener has one address: the first of the resolver. */
static void finish_listen(lookup *search) {
    struct addrinfo *address = search->addresses;
    while (address != NULL && !usable(address)) address = address->ai_next;
    if (address == NULL) {
        fail_lookup(search, because(NET_DNS_FAILED), "no usable address");
        return;
    }
    set_port(address, search->port);
    int status;
    sigil_listener *listener = sigil_listener_open(address->ai_addr, search->shared, &status);
    if (listener == NULL) {
        fail_lookup(search, sigil_net_cause(status), uv_strerror(status));
        return;
    }
    if (search->tls != NULL) sigil_listener_secure(listener, search->tls);
    search->tls = NULL;
    listener_result *result = allocate(sizeof(*result));
    result->ok = 1;
    result->listener = listener;
    sigil_task_complete(search->task, result);
}

static void looked_up(uv_getaddrinfo_t *request, int status, struct addrinfo *addresses) {
    lookup *search = request->data;
    search->busy = 0;
    search->addresses = search->next = addresses;
    if (search->task == NULL) {
        free_lookup(search);
    } else if (status != 0) {
        fail_lookup(search, because(NET_DNS_FAILED), uv_strerror(status));
    } else if (search->purpose == RESOLVE) {
        finish_resolve(search);
    } else if (search->purpose == LISTEN) {
        finish_listen(search);
    } else {
        connect_next(search);
    }
}

static void look_up(lookup *search) {
    search->request.data = search;
    struct addrinfo hints = {.ai_family = AF_UNSPEC, .ai_socktype = SOCK_STREAM};
    int status = uv_getaddrinfo(sigil_uv_loop(), &search->request, looked_up, search->host, NULL, &hints);
    if (status == 0) {
        search->busy = 1;
        search->waiting = (uv_req_t *)&search->request;
    } else {
        /* libuv rejects a name that is too long or cannot be encoded before any lookup. */
        fail_lookup(search, because(NET_INVALID_ARGUMENT), uv_strerror(status));
    }
}

static void load_files(uv_work_t *loading) {
    tls_settings *settings = ((lookup *)loading->data)->tls;
    settings->layer->load(settings);
}

static void files_loaded(uv_work_t *loading, int status) {
    (void)status; /* only a cancelled Task stops it */
    lookup *search = loading->data;
    search->busy = 0;
    if (search->task == NULL) {
        free_lookup(search);
    } else if (search->tls->problem[0] != '\0') {
        fail_lookup(search, because(NET_TLS_FAILED), search->tls->problem);
    } else {
        look_up(search);
    }
}

static void start_lookup(sigil_task *task, void *env) {
    lookup *search = env;
    search->task = task;
    if (search->host == NULL) {
        fail_lookup(search, because(NET_INVALID_ARGUMENT), "the host must be a name without NUL characters");
        return;
    }
    int32_t lowest = search->purpose == CONNECT; /* port 0 lets the system choose one to listen at */
    if (search->port < lowest || search->port > 65535) {
        fail_lookup(search, because(NET_INVALID_ARGUMENT),
                    lowest == 0 ? "the port must be between 0 and 65535" : "the port must be between 1 and 65535");
        return;
    }
    if (search->tls == NULL) {
        look_up(search);
        return;
    }
    if (search->tls->wrong != NULL) {
        fail_lookup(search, because(NET_INVALID_ARGUMENT), search->tls->wrong);
        return;
    }
    search->loading.data = search;
    if (uv_queue_work(sigil_uv_loop(), &search->loading, load_files, files_loaded) != 0) abort();
    search->busy = 1;
    search->waiting = (uv_req_t *)&search->loading;
}

static void stop_lookup(void *env) {
    lookup *search = env;
    search->task = NULL;
    if (search->stream != NULL) {
        sigil_stream_abandon(search->stream);
    } else {
        /* A worker that already runs cannot stop; its result is discarded. */
        uv_cancel(search->waiting);
    }
}

static lookup *new_lookup(purpose why, const sigil_string *host, int32_t port) {
    lookup *search = allocate(sizeof(*search));
    search->purpose = why;
    search->port = port;
    size_t length = (size_t)sigil_string_byte_length(host);
    const uint8_t *bytes = sigil_string_bytes(host);
    if (length == 0 || memchr(bytes, 0, length) != NULL) return search;
    search->host = allocate(length + 1);
    memcpy(search->host, bytes, length);
    return search;
}

static void release_addresses(void *value) {
    addresses_result *result = value;
    sigil_list_release(result->addresses);
    release_error(&result->error);
    free(result);
}

static void release_listener(void *value) {
    listener_result *result = value;
    sigil_listener_release(result->listener);
    release_error(&result->error);
    free(result);
}

sigil_task *sigil_net_resolve(const sigil_string *host, const sigil_type_ops *string_ops) {
    lookup *search = new_lookup(RESOLVE, host, 0);
    search->string_ops = string_ops;
    return sigil_task_new_native(start_lookup, stop_lookup, search, release_lookup, release_addresses);
}

sigil_task *sigil_net_connect_with(const sigil_string *host, int32_t port, tls_settings *tls) {
    lookup *search = new_lookup(CONNECT, host, port);
    search->tls = tls;
    return sigil_task_new_native(start_lookup, stop_lookup, search, release_lookup, sigil_stream_release_result);
}

sigil_task *sigil_net_listen_with(const sigil_string *host, int32_t port, uint8_t shared, tls_settings *tls) {
    lookup *search = new_lookup(LISTEN, host, port);
    search->shared = shared;
    search->tls = tls;
    return sigil_task_new_native(start_lookup, stop_lookup, search, release_lookup, release_listener);
}

/* The compiler takes these for a call that names no parameter of TLS. The defaults of those come too, and say nothing. */

sigil_task *sigil_net_connect(const sigil_string *host, int32_t port, uint8_t tls, const sigil_string *trust) {
    (void)tls, (void)trust;
    return sigil_net_connect_with(host, port, NULL);
}

sigil_task *sigil_net_listen(const sigil_string *host, int32_t port, uint8_t shared, const sigil_string *certificate,
                             const sigil_string *key) {
    (void)certificate, (void)key;
    return sigil_net_listen_with(host, port, shared, NULL);
}
