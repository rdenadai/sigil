#define _DEFAULT_SOURCE
#include "streams.h"

#include "../lists_internal.h"
#include "../tasks/tasks.h"

/* Natives of std.net: DNS lookups and the TCP client (SEP-040). streams.c reads, writes and closes the
 * connections.
 *
 * Everything here runs on the loop thread. libuv resolves names on its workers, which only see the
 * C buffers of a `lookup`, never a Sigil value. */

/* Result[list[string], NetError] */
typedef struct {
    uint8_t ok;
    sigil_list *addresses;
    std_error error;
} addresses_result;

/* Result[TcpStream, NetError] */
typedef struct {
    uint8_t ok;
    sigil_stream *stream;
    std_error error;
} stream_result;

/* resolve and connect */

typedef struct {
    sigil_task *task;  /* NULL once cancelled */
    char *host;        /* NULL when it is not a usable name */
    int32_t port;
    const sigil_type_ops *string_ops; /* NULL for connect */
    uint8_t busy;                     /* a native callback will still use this */
    struct addrinfo *addresses;
    struct addrinfo *next;
    sigil_stream *stream; /* the connection in progress */
    int refusal; /* why the last addresses did not accept, or 0 */
    uv_getaddrinfo_t request;
    uv_connect_t connection;
} lookup;

static void free_lookup(lookup *search) {
    uv_freeaddrinfo(search->addresses);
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
    if (search->string_ops != NULL) {
        snprintf(operation, sizeof(operation), "resolve '%s'", host);
    } else {
        snprintf(operation, sizeof(operation), "connect '%s' port %d", host, (int)search->port);
    }
    failure error = failed(why, operation, reason);
    if (search->string_ops != NULL) {
        addresses_result *result = allocate(sizeof(*result));
        result->error = failure_error(&error);
        sigil_task_complete(search->task, result);
    } else {
        stream_result *result = allocate(sizeof(*result));
        result->error = failure_error(&error);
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

static void connect_next(lookup *search);

static void connection_failed(lookup *search, int status) {
    sigil_stream_abandon(search->stream);
    search->stream = NULL;
    if (search->refusal == 0 || is_unreachable(search->refusal)) search->refusal = status;
}

static void connected(uv_connect_t *connection, int status) {
    lookup *search = connection->data;
    search->busy = 0;
    if (search->task == NULL) {
        free_lookup(search);
    } else if (status != 0) {
        connection_failed(search, status);
        connect_next(search);
    } else {
        stream_result *result = allocate(sizeof(*result));
        result->ok = 1;
        result->stream = search->stream;
        sigil_stream_retain(result->stream);
        sigil_task_complete(search->task, result);
    }
}

/* Try the addresses in the order of the resolver until one accepts the connection. */
static void connect_next(lookup *search) {
    while (search->next != NULL) {
        struct addrinfo *item = search->next;
        search->next = item->ai_next;
        if (!usable(item)) continue;
        if (item->ai_family == AF_INET) {
            ((struct sockaddr_in *)item->ai_addr)->sin_port = htons((uint16_t)search->port);
        } else {
            ((struct sockaddr_in6 *)item->ai_addr)->sin6_port = htons((uint16_t)search->port);
        }
        search->stream = sigil_stream_new_tcp();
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

static void looked_up(uv_getaddrinfo_t *request, int status, struct addrinfo *addresses) {
    lookup *search = request->data;
    search->busy = 0;
    search->addresses = search->next = addresses;
    if (search->task == NULL) {
        free_lookup(search);
    } else if (status != 0) {
        fail_lookup(search, because(NET_DNS_FAILED), uv_strerror(status));
    } else if (search->string_ops != NULL) {
        finish_resolve(search);
    } else {
        connect_next(search);
    }
}

static void start_lookup(sigil_task *task, void *env) {
    lookup *search = env;
    search->task = task;
    if (search->host == NULL) {
        fail_lookup(search, because(NET_INVALID_ARGUMENT), "the host must be a name without NUL characters");
        return;
    }
    if (search->string_ops == NULL && (search->port < 1 || search->port > 65535)) {
        fail_lookup(search, because(NET_INVALID_ARGUMENT), "the port must be between 1 and 65535");
        return;
    }
    search->request.data = search;
    struct addrinfo hints = {.ai_family = AF_UNSPEC, .ai_socktype = SOCK_STREAM};
    int status = uv_getaddrinfo(sigil_uv_loop(), &search->request, looked_up, search->host, NULL, &hints);
    if (status == 0) {
        search->busy = 1;
    } else {
        /* libuv rejects a name that is too long or cannot be encoded before any lookup. */
        fail_lookup(search, because(NET_INVALID_ARGUMENT), uv_strerror(status));
    }
}

static void stop_lookup(void *env) {
    lookup *search = env;
    search->task = NULL;
    if (search->stream != NULL) {
        sigil_stream_abandon(search->stream);
    } else {
        /* A worker that already runs cannot stop; its result is discarded. */
        uv_cancel((uv_req_t *)&search->request);
    }
}

static lookup *new_lookup(const sigil_string *host) {
    lookup *search = allocate(sizeof(*search));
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

static void release_stream(void *value) {
    stream_result *result = value;
    sigil_stream_release(result->stream);
    release_error(&result->error);
    free(result);
}

sigil_task *sigil_net_resolve(const sigil_string *host, const sigil_type_ops *string_ops) {
    lookup *search = new_lookup(host);
    search->string_ops = string_ops;
    return sigil_task_new_native(start_lookup, stop_lookup, search, release_lookup, release_addresses);
}

sigil_task *sigil_net_connect(const sigil_string *host, int32_t port) {
    lookup *search = new_lookup(host);
    search->port = port;
    return sigil_task_new_native(start_lookup, stop_lookup, search, release_lookup, release_stream);
}
