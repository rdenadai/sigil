#include "../../../portability.h"
#include "internal.h"

/* TLS between a stream and its socket (SEP-072): the greeting, the bytes that go out, and the end of a connection
 * that nobody can trust any more. reads.c takes what comes in, and writes.c gives the data to send. */

/* Bytes of TLS on their way to the peer. */
typedef struct {
    uv_write_t request;
    wire_kind kind;
    char bytes[];
} wire;

/* farewell */

/* A server sends tickets for a later greeting, which a client that only writes never reads. A system that closes a
 * connection with unread bytes drops it, and what the server did not read yet is lost with it. So such a client reads
 * until the server has ended too. */
enum { FAREWELL_MILLISECONDS = 1000 };

static void free_timer(uv_handle_t *timer) {
    free(timer);
}

void sigil_stream_end_farewell(sigil_stream *stream) {
    if (stream->tls.farewell != NULL) uv_close((uv_handle_t *)stream->tls.farewell, free_timer);
    stream->tls.farewell = NULL;
}

static void farewell_took_too_long(uv_timer_t *timer) {
    sigil_stream_close_handle(timer->data);
}

static void offer_waste(uv_handle_t *handle, size_t suggested, uv_buf_t *buffer) {
    static SIGIL_THREAD_LOCAL char waste[4096];
    (void)handle, (void)suggested;
    *buffer = uv_buf_init(waste, sizeof(waste));
}

static void waste_arrived(uv_stream_t *handle, ssize_t count, const uv_buf_t *buffer) {
    (void)buffer;
    if (count < 0) sigil_stream_close_handle(handle->data);
}

static void said_goodbye(sigil_stream *stream) {
    const security *tls = &stream->tls;
    if (!tls->is_client || tls->has_read || stream->at_eof ||
        uv_read_start(sigil_stream_handle(stream), offer_waste, waste_arrived) != 0) {
        sigil_stream_close_handle(stream);
        return;
    }
    uv_timer_t *timer = stream->tls.farewell = allocate(sizeof(*timer));
    if (uv_timer_init(sigil_uv_loop(), timer) != 0) abort();
    timer->data = stream;
    uv_timer_start(timer, farewell_took_too_long, FAREWELL_MILLISECONDS, 0);
}

/* sending */

static void wire_sent(uv_write_t *request, int status) {
    sigil_stream *stream = request->handle->data;
    wire_kind kind = ((wire *)request)->kind;
    free(request);
    sigil_stream_enter(stream);
    if (kind == WIRE_DATA) sigil_stream_chunk_sent(stream, status);
    if (kind == WIRE_GOODBYE && stream->state == DRAINING) said_goodbye(stream);
    sigil_stream_leave(stream);
}

int sigil_stream_send_wire(sigil_stream *stream, wire_kind kind) {
    tls_session *session = stream->tls.session;
    size_t size;
    const void *bytes = session->layer->outgoing(session, &size);
    if (size == 0) return 0;
    wire *packet = allocate(sizeof(*packet) + size);
    packet->kind = kind;
    memcpy(packet->bytes, bytes, size);
    session->layer->sent(session);
    uv_buf_t buffer = uv_buf_init(packet->bytes, (unsigned)size);
    int status = uv_write(&packet->request, sigil_stream_handle(stream), &buffer, 1, wire_sent);
    if (status == 0) return 1;
    free(packet);
    return status;
}

/* the greeting */

void sigil_stream_break(sigil_stream *stream, cause why, const char *reason) {
    void (*on_greeted)(void *, const failure *) = stream->tls.on_greeted;
    stream->tls.on_greeted = NULL;
    stream->tls.broken.happened = 1;
    stream->tls.broken.why = why;
    snprintf(stream->tls.broken.message, sizeof(stream->tls.broken.message), "%s", reason);
    failure error = broken_connection(stream, "read");
    sigil_stream_end_reads(stream, &error);
    sigil_stream_send_next(stream);
    if (on_greeted != NULL) on_greeted(stream->tls.owner, &stream->tls.broken);
}

uint8_t sigil_stream_can_exchange(sigil_stream *stream) {
    security *tls = &stream->tls;
    if (tls->broken.happened) return 0;
    if (tls->greeted) return 1;
    tls_problem problem;
    tls_step step = tls->session->layer->greet(tls->session, &problem);
    /* After a failure this tells the other side why. */
    sigil_stream_send_wire(stream, WIRE_PROTOCOL);
    if (step == TLS_FAILED) sigil_stream_break(stream, because(NET_TLS_FAILED), problem.text);
    if (step != TLS_DONE) return 0;
    tls->greeted = 1;
    void (*on_greeted)(void *, const failure *) = tls->on_greeted;
    tls->on_greeted = NULL;
    if (on_greeted != NULL) on_greeted(tls->owner, &tls->broken);
    return 1;
}

uint8_t sigil_stream_send_secure(sigil_stream *stream, const uint8_t *bytes, size_t size) {
    tls_session *session = stream->tls.session;
    tls_problem problem = {"TLS failed: nothing more can be sent"};
    if (session->layer->write(session, bytes, size, &problem) != TLS_DONE) {
        sigil_stream_break(stream, because(NET_TLS_FAILED), problem.text);
        return 0;
    }
    int status = sigil_stream_send_wire(stream, WIRE_DATA);
    if (status == 1) return 1;
    sigil_stream_break(stream, sigil_net_cause(status), uv_strerror(status));
    return 0;
}

void sigil_stream_secure(sigil_stream *stream, tls_session *session) {
    stream->tls.session = session;
}

void sigil_stream_greet(sigil_stream *stream, void (*greeted)(void *owner, const failure *error), void *owner) {
    stream->tls.is_client = 1;
    stream->tls.on_greeted = greeted;
    stream->tls.owner = owner;
    sigil_stream_can_exchange(stream);
    sigil_stream_update_reading(stream);
}
