"""`std.network.net` when the test decides what the resolver answers and how much the sockets hold.

The harness includes streams.c and net.c and replaces the C library functions that ask the
network, so every answer is the same on every machine. Coverage program:
docs/examples/04-expert/21-async-await.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.tasks.c_harness import EXECUTOR, FIBER, MODES, RUNTIME, UV_BACKEND, build_c, run_binary
from tests.e2e.tasks.tasks_c import PRELUDE

pytestmark = [pytest.mark.e2e, E2E_SKIP]

SCENARIOS = r"""
#undef _DEFAULT_SOURCE
#include "containers_internal.h"
#include "std/network/streams/streams.c"
#include "std/network/streams/reads.c"
#include "std/network/streams/writes.c"
#include "std/network/streams/secure.c"
#include "std/network/net.c"
int32_t sigil_listener_port(const sigil_listener *listener);
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include <unistd.h>

/* Each answer is a list of addresses; `-` stands for an address of an unusable family, and a first `!` for
 * a name that does not exist. */
static const char *answers[16];
static uint64_t lookup_ms;
static int lookups_started, lookups_freed, listening_port;

int getaddrinfo(const char *host, const char *service, const struct addrinfo *hints, struct addrinfo **found) {
    (void)host;
    (void)service;
    (void)hints;
    __atomic_add_fetch(&lookups_started, 1, __ATOMIC_SEQ_CST);
    usleep(lookup_ms * 1000);
    struct addrinfo **end = found;
    *found = NULL;
    if (answers[0] != NULL && answers[0][0] == '!') return EAI_NONAME;
    for (size_t index = 0; answers[index] != NULL; ++index) {
        struct addrinfo *item = calloc(1, sizeof(*item) + sizeof(struct sockaddr_un));
        item->ai_addr = (struct sockaddr *)(item + 1);
        item->ai_socktype = SOCK_STREAM;
        item->ai_family = answers[index][0] == '-' ? AF_UNIX : strchr(answers[index], ':') ? AF_INET6 : AF_INET;
        item->ai_addr->sa_family = item->ai_family;
        item->ai_addrlen = sizeof(struct sockaddr_un);
        if (item->ai_family == AF_INET) {
            assert(inet_pton(AF_INET, answers[index], &((struct sockaddr_in *)item->ai_addr)->sin_addr) == 1);
        } else if (item->ai_family == AF_INET6) {
            assert(inet_pton(AF_INET6, answers[index], &((struct sockaddr_in6 *)item->ai_addr)->sin6_addr) == 1);
        }
        *end = item;
        end = &item->ai_next;
    }
    return 0;
}

void freeaddrinfo(struct addrinfo *found) {
    __atomic_add_fetch(&lookups_freed, 1, __ATOMIC_SEQ_CST);
    while (found != NULL) {
        struct addrinfo *next = found->ai_next;
        free(found);
        found = next;
    }
}

static struct sockaddr_in full_queue;

static char tried[16][INET6_ADDRSTRLEN];
static int tries;

/* 127.0.0.9 and every IPv6 address stand for one without a route, and 127.0.0.8 for a server that never answers. */
int connect(int socket, const struct sockaddr *address, socklen_t length) {
    uv_ip_name(address, tried[tries++ % 16], INET6_ADDRSTRLEN);
    if (address->sa_family == AF_INET6) {
        errno = ENETUNREACH;
        return -1;
    }
    if (((const struct sockaddr_in *)address)->sin_addr.s_addr == inet_addr("127.0.0.9")) {
        errno = ENETUNREACH;
        return -1;
    }
    if (((const struct sockaddr_in *)address)->sin_addr.s_addr == inet_addr("127.0.0.8")) {
        address = (const struct sockaddr *)&full_queue;
    }
    return (int)syscall(SYS_connect, socket, address, length);
}

static void listen_here(void) {
    int listener = socket(AF_INET, SOCK_STREAM, 0), size = 4096;
    assert(setsockopt(listener, SOL_SOCKET, SO_RCVBUF, &size, sizeof(size)) == 0);
    struct sockaddr_in address = {.sin_family = AF_INET, .sin_addr.s_addr = inet_addr("127.0.0.1")};
    socklen_t length = sizeof(address);
    assert(bind(listener, (struct sockaddr *)&address, length) == 0 && listen(listener, 8) == 0);
    assert(getsockname(listener, (struct sockaddr *)&address, &length) == 0);
    listening_port = ntohs(address.sin_port);
}

/* A full accept queue drops new connections, so they stay pending. */
static void fill_queue(void) {
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    full_queue = (struct sockaddr_in){.sin_family = AF_INET, .sin_addr.s_addr = inet_addr("127.0.0.1")};
    socklen_t length = sizeof(full_queue);
    assert(bind(listener, (struct sockaddr *)&full_queue, length) == 0 && listen(listener, 0) == 0);
    assert(getsockname(listener, (struct sockaddr *)&full_queue, &length) == 0);
    for (int client = 0; client < 4; ++client) {
        connect(socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK, 0), (struct sockaddr *)&full_queue, length);
    }
}

static sigil_task *connect_to_name(void) {
    sigil_string *host = text("name");
    sigil_task *task = sigil_net_connect_with(host, listening_port, NULL);
    sigil_string_release(host);
    return task;
}

static void note_error(const std_error *error) {
    char copy[160] = {0};
    memcpy(copy, sigil_string_bytes(error->message), (size_t)sigil_string_byte_length(error->message));
    note(copy);
    static const char *const reasons[] = {
        [NET_INVALID_ARGUMENT] = "InvalidArgument", [NET_DNS_FAILED] = "DnsFailed",
        [NET_CONNECTION_REFUSED] = "ConnectionRefused", [NET_CONNECTION_RESET] = "ConnectionReset",
        [NET_NETWORK_UNREACHABLE] = "NetworkUnreachable", [NET_TIMED_OUT] = "TimedOut",
        [NET_CLOSED] = "Closed", [NET_BACKPRESSURE] = "Backpressure",
        [NET_ADDRESS_IN_USE] = "AddressInUse", [NET_PERMISSION_DENIED] = "PermissionDenied",
        [NET_OTHER] = "Other",
    };
    note(reasons[((const sigil_enum *)error->reason)->tag]);
}

static void *connect_main(void *env) {
    (void)env;
    sigil_task *connecting = connect_to_name();
    void *result;
    assert(sigil_task_await(connecting, &result) == 0);
    stream_result *outcome = result;
    if (outcome->ok) {
        note("connected");
    } else {
        note_error(&outcome->error);
    }
    sigil_task_release(connecting);
    return NULL;
}

static void *listen_main(void *env) {
    (void)env;
    sigil_string *host = text("name");
    sigil_task *listening = sigil_net_listen_with(host, 0, 0, NULL);
    sigil_string_release(host);
    void *result;
    assert(sigil_task_await(listening, &result) == 0);
    listener_result *outcome = result;
    if (outcome->ok) {
        note(sigil_listener_port(outcome->listener) > 0 ? "listens" : "no port");
    } else {
        note_error(&outcome->error);
    }
    sigil_task_release(listening);
    return NULL;
}

static void *resolve_main(void *env) {
    (void)env;
    sigil_string *host = text("name");
    static const sigil_type_ops unused_ops;
    sigil_task *resolving = sigil_net_resolve(host, &unused_ops);
    sigil_string_release(host);
    void *result;
    assert(sigil_task_await(resolving, &result) == 0);
    note_error(&((addresses_result *)result)->error);
    sigil_task_release(resolving);
    return NULL;
}

static void pause_ms(uint64_t milliseconds) {
    sigil_task *sleep = sigil_task_sleep(milliseconds, NULL);
    void *result;
    assert(sigil_task_await(sleep, &result) == 0);
    sigil_task_release(sleep);
}

/* libuv runs two lookups at once on its four workers; the others still wait when they are cancelled. */
static void *cancel_lookups_main(void *env) {
    (void)env;
    sigil_task *waiting[8];
    for (int index = 0; index < 8; ++index) sigil_task_spawn(waiting[index] = connect_to_name());
    while (__atomic_load_n(&lookups_started, __ATOMIC_SEQ_CST) < 2) pause_ms(1);
    for (int index = 0; index < 8; ++index) sigil_task_cancel(waiting[index]);
    pause_ms(1);
    for (int index = 0; index < 8; ++index) {
        assert(sigil_task_status(waiting[index]) == SIGIL_TASK_CANCELLED);
        sigil_task_release(waiting[index]);
    }
    note("cancelled-at-once");
    assert(lookups_freed == 0);
    return NULL;
}

static int open_sockets;

static void count_open_socket(uv_handle_t *handle, void *unused) {
    (void)unused;
    if (uv_handle_get_type(handle) == UV_TCP && !uv_is_closing(handle)) ++open_sockets;
}

static int count_open_sockets(void) {
    open_sockets = 0;
    uv_walk(sigil_uv_loop(), count_open_socket, NULL);
    return open_sockets;
}

static void *cancel_connect_main(void *env) {
    (void)env;
    fill_queue();
    sigil_task *connecting = connect_to_name();
    sigil_task_spawn(connecting);
    int attempts = 0;
    while (answers[attempts] != NULL) ++attempts;
    while (count_open_sockets() < attempts) pause_ms(1);
    assert(sigil_task_status(connecting) == SIGIL_TASK_WAITING);
    sigil_task_cancel(connecting);
    assert(sigil_task_status(connecting) == SIGIL_TASK_CANCELLED);
    note(count_open_sockets() == 0 ? "closed" : "open");
    sigil_task_release(connecting);
    return NULL;
}

/* The first address never answers. The one that does must not wait for it, and it must not stay open. */
static void *silent_main(void *env) {
    fill_queue();
    connect_main(env);
    note(count_open_sockets() == 0 ? "closed" : "open");
    return NULL;
}

static void *order_main(void *env) {
    connect_main(env);
    for (int index = 0; index < tries; ++index) note(tried[index]);
    return NULL;
}

/* Each address refuses, so no attempt waits for the pause of the one before. */
static void *refused_main(void *env) {
    uint64_t start = uv_hrtime();
    connect_main(env);
    note(uv_hrtime() - start < 2000000000 ? "at once" : "slowly");
    return NULL;
}

static sigil_task *spawn_write(sigil_stream *stream, size_t chunks) {
    static const sigil_type_ops byte_ops = {.size = 1, .alignment = 1};
    uint8_t *zeros = allocate(chunks * CHUNK);
    sigil_list *data = sigil_list_new(&byte_ops, zeros, chunks * CHUNK);
    free(zeros);
    sigil_task *task = sigil_stream_write(stream, data);
    sigil_list_release(data);
    sigil_task_spawn(task);
    return task;
}

/* Nobody reads, and the sockets hold less than three chunks: every write stays unfinished. */
static void *cancel_writes_main(void *env) {
    (void)env;
    sigil_task *connecting = connect_to_name();
    void *result;
    assert(sigil_task_await(connecting, &result) == 0);
    sigil_stream *stream = ((stream_result *)result)->stream;
    int size = 4096;
    assert(uv_send_buffer_size((uv_handle_t *)&stream->handle, &size) == 0);
    sigil_task *writes[4] = {spawn_write(stream, 16)};
    pause_ms(50);
    assert(stream->first_write->size - stream->first_write->offset > 4 * CHUNK);
    sigil_task_cancel(writes[0]);
    /* Only its chunk in flight still takes a place, so 14 chunks and one more fit. */
    writes[1] = spawn_write(stream, 14);
    writes[2] = spawn_write(stream, 1);
    writes[3] = spawn_write(stream, 1);
    for (int index = 1; index < 4; ++index) {
        note(sigil_task_status(writes[index]) == SIGIL_TASK_WAITING ? "admitted" : "rejected");
    }
    for (int index = 0; index < 4; ++index) {
        sigil_task_cancel(writes[index]); /* or it would keep the stream, and wait for a reader */
        sigil_task_release(writes[index]);
    }
    sigil_task_release(connecting);
    return NULL;
}

int main(int argc, char **argv) {
    alarm(20);
    listen_here();
    for (int index = 2; index < argc; ++index) answers[index - 2] = argv[index];
    if (strcmp(argv[1], "connect") == 0) return run_main(connect_main);
    if (strcmp(argv[1], "silent") == 0) return run_main(silent_main);
    if (strcmp(argv[1], "order") == 0) return run_main(order_main);
    if (strcmp(argv[1], "refused") == 0) return run_main(refused_main);
    if (strcmp(argv[1], "listen") == 0) return run_main(listen_main);
    if (strcmp(argv[1], "resolve") == 0) return run_main(resolve_main);
    if (strcmp(argv[1], "writes") == 0) return run_main(cancel_writes_main);
    if (strcmp(argv[1], "cancel-connect") == 0) return run_main(cancel_connect_main);
    lookup_ms = 200;
    run_main(cancel_lookups_main);
    /* The exit waited for the workers and dropped what they found. */
    assert(lookups_started == 2 && lookups_freed == 2);
    return 0;
}
"""


@pytest.fixture(scope="module", params=MODES)
def binary(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("lookups")
    sources = [FIBER, EXECUTOR, UV_BACKEND, RUNTIME / "std/network/listener.c", *sorted(RUNTIME.glob("*.c"))]
    return build_c(directory, PRELUDE + SCENARIOS, sources, asan=request.param, libuv=True)


# 127.0.0.2 refuses connections: the harness only listens on 127.0.0.1.
@pytest.mark.parametrize(
    ("operation", "answers", "outcome"),
    [
        ("connect", ["127.0.0.1"], "connected"),
        ("connect", ["127.0.0.2", "-", "127.0.0.9", "127.0.0.1"], "connected"),
        ("connect", ["127.0.0.9", "127.0.0.2"], "connection refused ConnectionRefused"),
        ("connect", ["127.0.0.2", "127.0.0.9"], "connection refused ConnectionRefused"),
        ("connect", ["127.0.0.9", "127.0.0.9"], "network is unreachable NetworkUnreachable"),
        ("connect", ["-"], "no usable address DnsFailed"),
        ("connect", [], "no usable address DnsFailed"),
        ("connect", ["!"], "unknown node or service DnsFailed"),
        ("resolve", ["-"], "no usable address DnsFailed"),
        ("resolve", ["!"], "unknown node or service DnsFailed"),
        # A listener has one address, the first. The second of these is not on this machine.
        ("listen", ["-", "127.0.0.1", "192.0.2.1"], "listens"),
        ("listen", ["192.0.2.1", "127.0.0.1"], "address not available Other"),
        ("listen", ["-"], "no usable address DnsFailed"),
        ("listen", ["!"], "unknown node or service DnsFailed"),
    ],
)
def test_the_addresses_of_a_name_and_the_error_when_none_works(
    binary: Path, operation: str, answers: list[str], outcome: str
) -> None:
    result = run_binary(binary, operation, *answers)
    assert result.returncode == 0, result.stderr
    assert outcome in result.stdout


def test_a_cancelled_lookup_ends_at_once_and_its_worker_is_discarded(binary: Path) -> None:
    result = run_binary(binary, "cancel", "127.0.0.1")
    assert (result.returncode, result.stdout) == (0, "cancelled-at-once | done -1 env=0 results=0\n"), result.stderr


def test_an_address_that_never_answers_does_not_hold_the_next_one(binary: Path) -> None:
    result = run_binary(binary, "silent", "127.0.0.8", "127.0.0.8", "127.0.0.1")
    assert (result.returncode, result.stdout) == (0, "connected closed | done -1 env=0 results=0\n"), result.stderr


def test_ipv6_and_ipv4_take_turns_from_the_first_address_on(binary: Path) -> None:
    result = run_binary(binary, "order", "-", "::a", "::b", "::c", "127.0.0.9", "127.0.0.1", "127.0.0.2")
    assert "connected ::a 127.0.0.9 ::b 127.0.0.1 |" in result.stdout, result.stderr
    result = run_binary(binary, "order", "127.0.0.9", "127.0.0.9", "::a", "127.0.0.1")
    assert "connected 127.0.0.9 ::a 127.0.0.9 127.0.0.1 |" in result.stdout, result.stderr


def test_an_address_that_refuses_starts_the_next_attempt_at_once(binary: Path) -> None:
    result = run_binary(binary, "refused", *["127.0.0.2"] * 13, "127.0.0.1")
    assert "connected at once |" in result.stdout, result.stderr


@pytest.mark.parametrize("attempts", [1, 2])
def test_a_cancelled_connection_closes_its_sockets_at_once(binary: Path, attempts: int) -> None:
    result = run_binary(binary, "cancel-connect", *["127.0.0.8"] * attempts)
    assert (result.returncode, result.stdout) == (0, "closed | done -1 env=0 results=0\n"), result.stderr


def test_a_cancelled_write_keeps_only_the_place_of_its_chunk_in_flight(binary: Path) -> None:
    result = run_binary(binary, "writes", "127.0.0.1")
    assert (result.returncode, result.stdout) == (
        0,
        "admitted admitted rejected | done -1 env=0 results=0\n",
    ), result.stderr
