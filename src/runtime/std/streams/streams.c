#define _DEFAULT_SOURCE
#include "internal.h"

#include <signal.h>

/* The byte streams of std.net and std.process (SEP-040, SEP-044): opening, sharing and closing them. */

cause sigil_net_cause(int status) {
    switch (status) {
        case UV_ECONNREFUSED: return because(NET_CONNECTION_REFUSED);
        case UV_ECONNRESET:
        case UV_ECONNABORTED:
        case UV_EPIPE: return because(NET_CONNECTION_RESET);
        case UV_ENETUNREACH:
        case UV_EHOSTUNREACH: return because(NET_NETWORK_UNREACHABLE);
        case UV_ETIMEDOUT: return because(NET_TIMED_OUT);
        case UV_EADDRINUSE: return because(NET_ADDRESS_IN_USE);
        case UV_EACCES: return because(NET_PERMISSION_DENIED);
        default: return because_other(NET_OTHER, system_number(status));
    }
}

static void handle_closed(uv_handle_t *handle) {
    sigil_stream *stream = handle->data;
    failure closed = stream_closed(stream, "read");
    stream->state = CLOSED;
    sigil_stream_end_reads(stream, &closed);
    while (stream->first_write != NULL) {
        if (stream->first_write->task != NULL) sigil_task_cancel(stream->first_write->task);
        sigil_stream_pop_write(stream);
    }
    if (stream->tls.session != NULL) stream->tls.session->layer->free_session(stream->tls.session);
    stream->tls.session = NULL;
    while (stream->closers != NULL) {
        closer *waiting = stream->closers;
        stream->closers = waiting->next;
        complete_none(waiting->task, &stream->outcome);
    }
    stream->has_handle = 0;
    if (stream->aliases == 0) free(stream);
}

void sigil_stream_close_handle(sigil_stream *stream) {
    stream->state = CLOSING;
    stream->tls.on_greeted = NULL;
    sigil_stream_end_farewell(stream);
    uv_close((uv_handle_t *)sigil_stream_handle(stream), handle_closed);
}

/* Close without draining: unfinished writes are cancelled, and no close reports a drain. */
void sigil_stream_abandon(sigil_stream *stream) {
    stream->outcome = stream_closed(stream, "close");
    if (stream->state != CLOSING) sigil_stream_close_handle(stream);
}

static void abandon_open_stream(uv_handle_t *handle, void *unused) {
    (void)unused;
    uv_handle_type type = uv_handle_get_type(handle);
    if ((type == UV_TCP || type == UV_NAMED_PIPE) && !uv_is_closing(handle)) sigil_stream_abandon(handle->data);
}

/* The program ends with streams in globals or in reference cycles. */
static void abandon_open_streams(void) {
    uv_walk(sigil_uv_loop(), abandon_open_stream, NULL);
}

static sigil_stream *new_stream(uint8_t pipe, uint8_t access) {
    sigil_stream *stream = allocate(sizeof(*stream));
    sigil_uv_before_close(abandon_open_streams);
    int status = pipe ? uv_pipe_init(sigil_uv_loop(), &stream->handle.pipe, 0)
                      : uv_tcp_init(sigil_uv_loop(), &stream->handle.tcp);
    if (status != 0) abort();
    stream->handle.tcp.data = stream;
    stream->pipe = pipe;
    stream->access = access;
    stream->has_handle = 1;
    /* Without this, writing to a connection that the peer closed kills the program. */
    struct sigaction action;
    if (sigaction(SIGPIPE, NULL, &action) == 0 && action.sa_handler == SIG_DFL) {
        action.sa_handler = SIG_IGN;
        sigaction(SIGPIPE, &action, NULL);
    }
    return stream;
}

sigil_stream *sigil_stream_new_tcp(void) {
    return new_stream(0, STREAM_READS | STREAM_WRITES);
}

sigil_stream *sigil_stream_new_pipe(uint8_t access) {
    return new_stream(1, access);
}

void sigil_stream_set_peer(sigil_stream *stream, const struct sockaddr *address) {
    memcpy(&stream->peer, address, address->sa_family == AF_INET ? sizeof(struct sockaddr_in) : sizeof(stream->peer));
}

/* An IPv4 client of a listener at '::' has its IPv4 address as the end of an IPv6 one; give the usual form. */
sigil_string *sigil_stream_peer_host(const sigil_stream *stream) {
    char name[INET6_ADDRSTRLEN];
    const struct sockaddr_in6 *peer = &stream->peer;
    int status;
    if (peer->sin6_family == AF_INET) {
        status = uv_ip4_name((const struct sockaddr_in *)peer, name, sizeof(name));
    } else if (IN6_IS_ADDR_V4MAPPED(&peer->sin6_addr)) {
        status = uv_inet_ntop(AF_INET, &peer->sin6_addr.s6_addr[12], name, sizeof(name));
    } else {
        status = uv_ip6_name(peer, name, sizeof(name));
    }
    if (status != 0) abort();
    return text(name);
}

/* The port has the same place in both kinds of address. */
int32_t sigil_stream_peer_port(const sigil_stream *stream) {
    return ntohs(stream->peer.sin6_port);
}

/* Whether the connection is open and no byte waits to be read. */
uint8_t sigil_stream_is_silent(const sigil_stream *stream) {
    int descriptor;
    uint8_t byte;
    if (stream->state != OPEN || stream->at_eof || stream->read_failure != 0) return 0;
    if (uv_fileno((const uv_handle_t *)&stream->handle, &descriptor) != 0) return 0;
    return recv(descriptor, &byte, 1, MSG_PEEK | MSG_DONTWAIT) < 0 && (errno == EAGAIN || errno == EWOULDBLOCK);
}

uv_stream_t *sigil_stream_handle(sigil_stream *stream) {
    return (uv_stream_t *)&stream->handle;
}

void sigil_stream_retain(sigil_stream *stream) {
    if (stream != NULL) ++stream->aliases;
}

void sigil_stream_release(sigil_stream *stream) {
    if (stream == NULL || --stream->aliases != 0) return;
    if (stream->busy != 0) {
        stream->dropped = 1;
        return;
    }
    if (stream->state == OPEN) sigil_stream_abandon(stream);
    if (!stream->has_handle) free(stream);
}

void sigil_stream_enter(sigil_stream *stream) {
    ++stream->busy;
}

void sigil_stream_leave(sigil_stream *stream) {
    if (--stream->busy != 0 || !stream->dropped) return;
    stream->dropped = 0;
    if (stream->aliases == 0 && stream->state == OPEN) sigil_stream_abandon(stream);
}

void sigil_stream_release_result(void *value) {
    stream_result *result = value;
    sigil_stream_release(result->stream);
    release_error(&result->error);
    free(result);
}

/* close */

static void start_close(sigil_task *task, void *env) {
    closer *waiting = env;
    sigil_stream *stream = waiting->stream;
    waiting->task = task;
    if (stream->state == CLOSED) {
        complete_none(task, &stream->outcome);
        return;
    }
    closer **end = &stream->closers;
    while (*end != NULL) end = &(*end)->next;
    *end = waiting;
    if (stream->state != OPEN) return;
    failure closed = stream_closed(stream, "read");
    sigil_stream_end_reads(stream, &closed);
    sigil_stream_update_reading(stream);
    stream->state = DRAINING;
    sigil_stream_send_next(stream);
}

static void stop_close(void *env) {
    closer *waiting = env;
    closer **link = &waiting->stream->closers;
    while (*link != waiting) link = &(*link)->next;
    *link = waiting->next;
    sigil_stream_abandon(waiting->stream);
}

static void release_closer(void *env) {
    closer *waiting = env;
    sigil_stream_release(waiting->stream);
    free(waiting);
}

sigil_task *sigil_stream_close(sigil_stream *stream) {
    closer *waiting = allocate(sizeof(*waiting));
    waiting->stream = stream;
    sigil_stream_retain(stream);
    sigil_task *task = sigil_task_new_native(start_close, stop_close, waiting, release_closer, release_none_result);
    /* `spawn(net.close(stream))` closes before the next statement, so nothing after it uses the stream. */
    sigil_task_set_eager(task);
    return task;
}
