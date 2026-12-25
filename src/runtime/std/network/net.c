#define _DEFAULT_SOURCE
#include "net.h"

#include "listener.h"
#include "streams.h"

#include "../../lists_internal.h"
#include "../../tasks/tasks.h"

/* Natives of std.network.net: DNS lookups, and what starts with one: a connection (SEP-040) or a listener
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

typedef struct attempt attempt;

typedef struct {
    sigil_task *task;  /* NULL once cancelled */
    char *host;        /* NULL when it is not a usable name */
    int32_t port;
    uint8_t shared; /* for listen */
    purpose purpose;
    const sigil_type_ops *string_ops; /* for the list of resolve */
    tls_settings *tls;                /* or NULL */
    uint8_t busy;                     /* the callback of `waiting` will still use this */
    uv_req_t *waiting;
    struct addrinfo *addresses;
    struct addrinfo *next[2]; /* the first address of each family that connect did not try, or NULL */
    uint8_t turn;             /* the family of the next attempt */
    attempt *attempts;        /* in progress */
    uv_timer_t *pause;        /* before the next attempt, or NULL */
    sigil_stream *stream;     /* the connection, once an address accepted it */
    int refusal;              /* why the addresses so far did not accept, or 0 */
    uv_work_t loading;
    uv_getaddrinfo_t request;
} lookup;

/* A connection to one address of the name. Its callback frees it. */
struct attempt {
    uv_connect_t request;
    lookup *search; /* NULL once nobody wants the connection */
    sigil_stream *stream;
    attempt *next;
};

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

/* Try the addresses as RFC 8305 does: IPv6 and IPv4 take turns, in the order of the resolver, and an address that
 * does not answer soon does not hold the next one. The first connection wins. */
enum { ATTEMPT_DELAY_MILLISECONDS = 250 };

static struct addrinfo *next_of_family(struct addrinfo *address, int family) {
    while (address != NULL && address->ai_family != family) address = address->ai_next;
    return address;
}

static struct addrinfo *take_address(lookup *search) {
    if (search->next[search->turn] == NULL) search->turn = !search->turn;
    struct addrinfo *address = search->next[search->turn];
    if (address == NULL) return NULL;
    search->next[search->turn] = next_of_family(address->ai_next, address->ai_family);
    search->turn = !search->turn;
    return address;
}

static void free_pause(uv_handle_t *timer) {
    free(timer);
}

static void end_pause(lookup *search) {
    if (search->pause != NULL) uv_close((uv_handle_t *)search->pause, free_pause);
    search->pause = NULL;
}

static void drop_attempts(lookup *search) {
    end_pause(search);
    while (search->attempts != NULL) {
        attempt *dropped = search->attempts;
        search->attempts = dropped->next;
        dropped->search = NULL;
        sigil_stream_abandon(dropped->stream);
    }
}

static void address_failed(lookup *search, sigil_stream *stream, int status) {
    sigil_stream_abandon(stream);
    if (search->refusal == 0 || is_unreachable(search->refusal)) search->refusal = status;
}

static void give_connection(lookup *search) {
    stream_result *result = allocate(sizeof(*result));
    result->ok = 1;
    result->stream = search->stream;
    sigil_stream_retain(result->stream);
    sigil_task_complete(search->task, result);
}

/* Another address would be the same server, so a failure of its check is the end. */
static void greeted(void *owner, const failure *error) {
    lookup *search = owner;
    if (!error->happened) {
        give_connection(search);
        return;
    }
    sigil_stream_abandon(search->stream);
    fail_lookup(search, error->why, error->message);
}

static void try_next(lookup *search);

static void connected(uv_connect_t *request, int status) {
    attempt *done = request->data;
    lookup *search = done->search;
    sigil_stream *stream = done->stream;
    if (search != NULL) {
        attempt **link = &search->attempts;
        while (*link != done) link = &(*link)->next;
        *link = done->next;
    }
    free(done);
    if (search == NULL) return;
    if (status != 0) {
        address_failed(search, stream, status);
        try_next(search);
        return;
    }
    drop_attempts(search);
    search->stream = stream;
    if (search->tls != NULL) {
        sigil_stream_secure(stream, search->tls->layer->open(search->tls, search->host));
        sigil_stream_greet(stream, greeted, search);
    } else {
        give_connection(search);
    }
}

static void pause_over(uv_timer_t *timer) {
    try_next(timer->data);
}

static void start_pause(lookup *search) {
    uv_timer_t *timer = search->pause = allocate(sizeof(*timer));
    if (uv_timer_init(sigil_uv_loop(), timer) != 0) abort();
    timer->data = search;
    uv_timer_start(timer, pause_over, ATTEMPT_DELAY_MILLISECONDS, 0);
}

/* Start an attempt at the next address. After the last one, fail when no attempt is left. */
static void try_next(lookup *search) {
    end_pause(search);
    struct addrinfo *address;
    while ((address = take_address(search)) != NULL) {
        set_port(address, search->port);
        attempt *started = allocate(sizeof(*started));
        started->search = search;
        started->stream = sigil_stream_new_tcp();
        sigil_stream_set_peer(started->stream, address->ai_addr);
        started->request.data = started;
        uv_tcp_t *socket = (uv_tcp_t *)sigil_stream_handle(started->stream);
        int status = uv_tcp_connect(&started->request, socket, address->ai_addr, connected);
        if (status == 0) {
            started->next = search->attempts;
            search->attempts = started;
            if (search->next[0] != NULL || search->next[1] != NULL) start_pause(search);
            return;
        }
        address_failed(search, started->stream, status);
        free(started);
    }
    if (search->attempts != NULL) return;
    if (search->refusal == 0) {
        fail_lookup(search, because(NET_DNS_FAILED), "no usable address");
    } else {
        fail_lookup(search, sigil_net_cause(search->refusal), uv_strerror(search->refusal));
    }
}

static void start_attempts(lookup *search) {
    struct addrinfo *first = search->addresses;
    while (first != NULL && !usable(first)) first = first->ai_next;
    search->next[0] = next_of_family(first, AF_INET6);
    search->next[1] = next_of_family(first, AF_INET);
    search->turn = first != NULL && first->ai_family == AF_INET;
    try_next(search);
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
    search->addresses = addresses;
    if (search->task == NULL) {
        free_lookup(search);
    } else if (status != 0) {
        fail_lookup(search, because(NET_DNS_FAILED), uv_strerror(status));
    } else if (search->purpose == RESOLVE) {
        finish_resolve(search);
    } else if (search->purpose == LISTEN) {
        finish_listen(search);
    } else {
        start_attempts(search);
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
    if (search->busy) {
        /* A worker that already runs cannot stop; its result is discarded. */
        uv_cancel(search->waiting);
        return;
    }
    drop_attempts(search);
    if (search->stream != NULL) sigil_stream_abandon(search->stream);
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
