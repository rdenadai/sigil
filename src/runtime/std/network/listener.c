#define _GNU_SOURCE
#include "listener.h"

#include "../../tasks/tasks.h"
#include "streams.h"

#include <errno.h>
#include <fcntl.h>
#include <unistd.h>

/* The listeners of std.network.net (SEP-064).
 *
 * The loop only tells that a client waits; the client is taken from the system when a Task asks for it.
 * uv_listen would take one before that, and would close the clients in the queue without a word when no
 * descriptor is free. */

enum { QUEUE_LENGTH = 128 };

/* A Task in accept. */
typedef struct acceptor {
    sigil_task *task;
    sigil_listener *listener;
    struct acceptor *previous;
    struct acceptor *next;
} acceptor;

/* The result of an accept. The rest is not part of the Sigil value: it finds the way back to the listener when
 * nobody gets the client. */
typedef struct accepted {
    stream_result result;
    sigil_task *task;
    sigil_listener *listener;
    struct accepted *next;
} accepted;

struct sigil_listener {
    uint64_t references; /* Sigil values and Tasks that did not finish; the socket closes with the last one */
    uint64_t holds;      /* results and native handles; the memory goes with the last one */
    int descriptor;      /* -1 once stopped */
    int spare;           /* a descriptor to give up when no other is free, or -1 */
    int32_t port;
    uint8_t polling;
    acceptor *first;
    acceptor *last;
    accepted *returned; /* clients that came back, oldest first */
    tls_settings *tls;  /* or NULL */
    uv_poll_t poll;
    uv_idle_t idle; /* runs while a client that came back can go to a Task */
};

static int open_spare(void) {
    return open("/dev/null", O_RDONLY | O_CLOEXEC);
}

/* A child process must not get the sockets: the port would stay busy after a stop. */
#ifdef __linux__
static int new_socket(int family) {
    return socket(family, SOCK_STREAM | SOCK_CLOEXEC, 0);
}

static int next_client(int descriptor, struct sockaddr_storage *address) {
    socklen_t size = sizeof(*address);
    return accept4(descriptor, (struct sockaddr *)address, &size, SOCK_CLOEXEC);
}
#else
static int private_socket(int descriptor) {
    if (descriptor >= 0) fcntl(descriptor, F_SETFD, FD_CLOEXEC);
    return descriptor;
}

static int new_socket(int family) {
    return private_socket(socket(family, SOCK_STREAM, 0));
}

static int next_client(int descriptor, struct sockaddr_storage *address) {
    socklen_t size = sizeof(*address);
    return private_socket(accept(descriptor, (struct sockaddr *)address, &size));
}
#endif

static failure listener_closed(void) {
    return failed(because(NET_CLOSED), "accept", "the listener is stopped");
}

static void complete_accept(acceptor *waiting, sigil_stream *client, const failure *error) {
    accepted *outcome = allocate(sizeof(*outcome));
    outcome->result.ok = error == NULL;
    outcome->task = waiting->task;
    outcome->listener = waiting->listener;
    ++waiting->listener->holds;
    if (error != NULL) {
        outcome->result.error = failure_error(error);
    } else {
        outcome->result.stream = client;
        sigil_stream_retain(client);
    }
    sigil_task_complete(waiting->task, outcome);
}

static void unlink_acceptor(acceptor *waiting) {
    sigil_listener *listener = waiting->listener;
    *(waiting->previous != NULL ? &waiting->previous->next : &listener->first) = waiting->next;
    *(waiting->next != NULL ? &waiting->next->previous : &listener->last) = waiting->previous;
}

static acceptor *take_first(sigil_listener *listener) {
    acceptor *waiting = listener->first;
    unlink_acceptor(waiting);
    return waiting;
}

static void fail_all(sigil_listener *listener, const failure *error) {
    while (listener->first != NULL) complete_accept(take_first(listener), NULL, error);
}

/* opening and closing */

static void drop_hold(sigil_listener *listener) {
    if (--listener->holds == 0 && listener->references == 0) free(listener);
}

static void handle_closed(uv_handle_t *handle) {
    drop_hold(handle->data);
}

static void free_accepted(accepted *outcome) {
    drop_hold(outcome->listener);
    sigil_stream_release_result(&outcome->result);
}

static accepted *take_returned(sigil_listener *listener) {
    accepted *outcome = listener->returned;
    listener->returned = outcome->next;
    return outcome;
}

/* Free the port. The memory stays until the callbacks of libuv. */
static void close_socket(sigil_listener *listener) {
    if (listener->descriptor < 0) return;
    uv_close((uv_handle_t *)&listener->poll, handle_closed);
    uv_close((uv_handle_t *)&listener->idle, handle_closed);
    close(listener->descriptor);
    if (listener->spare >= 0) close(listener->spare);
    listener->descriptor = listener->spare = -1;
    if (listener->tls != NULL) listener->tls->layer->free_settings(listener->tls);
    while (listener->returned != NULL) free_accepted(take_returned(listener));
}

static void close_open_listener(uv_handle_t *handle, void *unused) {
    (void)unused;
    /* The poll handle of process.wait_for_stop has no data. */
    if (uv_handle_get_type(handle) == UV_POLL && handle->data != NULL && !uv_is_closing(handle)) {
        close_socket(handle->data);
    }
}

/* The program ends with listeners in globals or in reference cycles, or a worker traps. */
static void close_open_listeners(void) {
    uv_walk(sigil_uv_loop(), close_open_listener, NULL);
}

static uint8_t set_option(int descriptor, int level, int option, int value) {
    return setsockopt(descriptor, level, option, &value, sizeof(value)) == 0;
}

/* Returns 0, or -1 with errno. */
static int bind_and_listen(int descriptor, const struct sockaddr *address, uint8_t shared, int32_t *port) {
    socklen_t size = address->sa_family == AF_INET ? sizeof(struct sockaddr_in) : sizeof(struct sockaddr_in6);
    /* Connections of an earlier program that wind down do not keep the port. */
    if (!set_option(descriptor, SOL_SOCKET, SO_REUSEADDR, 1)) return -1;
    /* The system gives each new client to one of the listeners. */
    if (shared && !set_option(descriptor, SOL_SOCKET, SO_REUSEPORT, 1)) return -1;
    /* The settings of the system decide otherwise whether '::' takes IPv4 clients. */
    if (address->sa_family == AF_INET6 && !set_option(descriptor, IPPROTO_IPV6, IPV6_V6ONLY, 0)) return -1;
    if (bind(descriptor, address, size) != 0 || listen(descriptor, QUEUE_LENGTH) != 0) return -1;
    struct sockaddr_storage bound;
    size = sizeof(bound);
    if (getsockname(descriptor, (struct sockaddr *)&bound, &size) != 0) return -1;
    *port = ntohs(bound.ss_family == AF_INET ? ((struct sockaddr_in *)&bound)->sin_port
                                             : ((struct sockaddr_in6 *)&bound)->sin6_port);
    return 0;
}

sigil_listener *sigil_listener_open(const struct sockaddr *address, uint8_t shared, int *status) {
    int descriptor = new_socket(address->sa_family);
    int32_t port = 0;
    if (descriptor < 0 || bind_and_listen(descriptor, address, shared, &port) != 0) {
        *status = uv_translate_sys_error(errno);
        if (descriptor >= 0) close(descriptor);
        return NULL;
    }
    sigil_listener *listener = allocate(sizeof(*listener));
    listener->spare = open_spare();
    *status = listener->spare < 0 ? uv_translate_sys_error(errno)
                                  : uv_poll_init(sigil_uv_loop(), &listener->poll, descriptor);
    if (*status != 0) {
        if (listener->spare >= 0) close(listener->spare);
        close(descriptor);
        free(listener);
        return NULL;
    }
    sigil_uv_before_close(close_open_listeners);
    if (uv_idle_init(sigil_uv_loop(), &listener->idle) != 0) abort();
    listener->poll.data = listener->idle.data = listener;
    listener->references = 1;
    listener->holds = 2;
    listener->descriptor = descriptor;
    listener->port = port;
    return listener;
}

void sigil_listener_secure(sigil_listener *listener, tls_settings *tls) {
    listener->tls = tls;
}

void sigil_listener_retain(sigil_listener *listener) {
    if (listener != NULL) ++listener->references;
}

void sigil_listener_release(sigil_listener *listener) {
    if (sigil_release_tracer != NULL) return;
    if (listener == NULL || --listener->references != 0) return;
    ++listener->holds;
    close_socket(listener);
    drop_hold(listener);
}

int32_t sigil_listener_port(const sigil_listener *listener) {
    return listener->port;
}

uint8_t sigil_listener_is_open(const sigil_listener *listener) {
    return listener->descriptor >= 0;
}

void sigil_listener_stop(sigil_listener *listener) {
    failure error = listener_closed();
    close_socket(listener);
    fail_all(listener, &error);
}

/* accept */

/* Some errors of accept belong to the client that it took from the queue, as accept(2) says. */
static uint8_t client_is_gone(int error) {
    switch (error) {
        case EINTR:
        case EAGAIN:
        case ECONNABORTED:
        case ENETDOWN:
        case EPROTO:
        case ENOPROTOOPT:
        case EHOSTDOWN:
        case EHOSTUNREACH:
        case EOPNOTSUPP:
        case ENETUNREACH: return 1;
        default: return 0;
    }
}

/* A client that reset the connection while it was in the queue. The system still gives its socket. */
static uint8_t was_reset(int client) {
    int error = 0;
    socklen_t size = sizeof(error);
    return getsockopt(client, SOL_SOCKET, SO_ERROR, &error, &size) == 0 && error != 0;
}

/* No descriptor is free. The clients in the queue would wait for one that may never come, and every accept
 * would fail at once, so close them with the help of the spare. */
static void turn_clients_away(sigil_listener *listener) {
    if (listener->spare < 0) return;
    close(listener->spare);
    int client;
    struct sockaddr_storage unused;
    while ((client = next_client(listener->descriptor, &unused)) >= 0 || client_is_gone(errno)) {
        if (client >= 0) {
            close(client);
        } else if (errno == EAGAIN) {
            break;
        }
    }
    listener->spare = open_spare();
}

static failure accept_failed(int status) {
    return failed(sigil_net_cause(status), "accept", uv_strerror(status));
}

/* Give the client to the Task that waits longest. */
static void hand_over(sigil_listener *listener, int client, const struct sockaddr *address) {
    sigil_stream *stream = sigil_stream_new_tcp();
    sigil_stream_set_peer(stream, address);
    int status = uv_tcp_open((uv_tcp_t *)sigil_stream_handle(stream), client);
    if (status == 0) {
        /* The greeting waits for the first read or write, or one slow client would hold all others. */
        if (listener->tls != NULL) sigil_stream_secure(stream, listener->tls->layer->open(listener->tls, NULL));
        complete_accept(take_first(listener), stream, NULL);
        return;
    }
    close(client);
    sigil_stream_abandon(stream);
    failure error = accept_failed(status);
    complete_accept(take_first(listener), NULL, &error);
}

/* Take a client from the queue of the system for the Task that waits longest. Returns whether more can be there. */
static uint8_t take_client(sigil_listener *listener) {
    /* Another thread can take the spare's descriptor while the spare is given up. */
    if (listener->spare < 0) listener->spare = open_spare();
    struct sockaddr_storage address;
    int client = next_client(listener->descriptor, &address);
    if (client >= 0) {
        if (was_reset(client)) {
            close(client);
        } else {
            hand_over(listener, client, (const struct sockaddr *)&address);
        }
        return 1;
    }
    if (client_is_gone(errno)) return errno != EAGAIN;
    int status = uv_translate_sys_error(errno);
    failure error = accept_failed(status);
    if (status == UV_EMFILE || status == UV_ENFILE) turn_clients_away(listener);
    complete_accept(take_first(listener), NULL, &error);
    return 0;
}

/* Each Task that waits gets a client in this turn of the loop. With one for all of them, new clients of a busy
 * program would wait for as many turns as there are clients before them. The loop calls this again while more wait. */
static void client_waits(uv_poll_t *poll, int status, int events) {
    (void)events;
    sigil_listener *listener = poll->data;
    if (status != 0 || listener->first == NULL) {
        uv_poll_stop(poll);
        listener->polling = 0;
        if (listener->first == NULL) return;
        failure error = accept_failed(status);
        fail_all(listener, &error);
        return;
    }
    while (listener->first != NULL && take_client(listener)) {}
}

/* A client came back while Tasks wait. A release returned it, where no Task can finish, so it goes on from here. */
static void give_returned(uv_idle_t *idle) {
    sigil_listener *listener = idle->data;
    while (listener->first != NULL && listener->returned != NULL) {
        accepted *outcome = take_returned(listener);
        complete_accept(take_first(listener), outcome->result.stream, NULL);
        free_accepted(outcome);
    }
    uv_idle_stop(idle);
}

/* The next accept gets a client that nobody received: its Task had finished, but the one that awaited it was
 * cancelled first. */
static void release_accepted(void *value) {
    accepted *outcome = value;
    sigil_listener *listener = outcome->listener;
    if (!outcome->result.ok || listener->descriptor < 0 || sigil_task_was_received(outcome->task)) {
        free_accepted(outcome);
        return;
    }
    accepted **end = &listener->returned;
    while (*end != NULL) end = &(*end)->next;
    *end = outcome;
    if (listener->first != NULL) uv_idle_start(&listener->idle, give_returned);
}

static void start_accept(sigil_task *task, void *env) {
    acceptor *waiting = env;
    sigil_listener *listener = waiting->listener;
    waiting->task = task;
    if (listener->descriptor < 0) {
        failure error = listener_closed();
        complete_accept(waiting, NULL, &error);
        return;
    }
    waiting->previous = listener->last;
    *(listener->last != NULL ? &listener->last->next : &listener->first) = waiting;
    listener->last = waiting;
    if (listener->returned != NULL) uv_idle_start(&listener->idle, give_returned);
    if (listener->polling) return;
    int status = uv_poll_start(&listener->poll, UV_READABLE, client_waits);
    listener->polling = status == 0;
    if (status != 0) {
        failure error = accept_failed(status);
        fail_all(listener, &error);
    }
}

/* The client that this Task waited for stays in the queue of the system. */
static void stop_accept(void *env) {
    unlink_acceptor(env);
}

static void release_acceptor(void *env) {
    acceptor *waiting = env;
    sigil_listener_release(waiting->listener);
    free(waiting);
}

sigil_task *sigil_listener_accept(sigil_listener *listener) {
    acceptor *waiting = allocate(sizeof(*waiting));
    waiting->listener = listener;
    sigil_listener_retain(listener);
    return sigil_task_new_native(start_accept, stop_accept, waiting, release_acceptor, release_accepted);
}
