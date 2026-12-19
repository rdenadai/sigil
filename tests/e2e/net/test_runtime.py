"""`std.net` when the test decides what the resolver answers and how much the sockets hold.

The harness includes net.c and replaces the C library functions that ask the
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
#include "std/net.c"
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include <unistd.h>

/* Each answer is a list of IPv4 addresses; `-` stands for an address of an unusable family. */
static const char *answers[8];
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
    for (size_t index = 0; answers[index] != NULL; ++index) {
        struct addrinfo *item = calloc(1, sizeof(*item) + sizeof(struct sockaddr_un));
        item->ai_addr = (struct sockaddr *)(item + 1);
        item->ai_socktype = SOCK_STREAM;
        item->ai_family = item->ai_addr->sa_family = answers[index][0] == '-' ? AF_UNIX : AF_INET;
        item->ai_addrlen = item->ai_family == AF_UNIX ? sizeof(struct sockaddr_un) : sizeof(struct sockaddr_in);
        if (item->ai_family == AF_INET) {
            assert(inet_pton(AF_INET, answers[index], &((struct sockaddr_in *)item->ai_addr)->sin_addr) == 1);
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

/* 127.0.0.9 stands for an address without a route. */
int connect(int socket, const struct sockaddr *address, socklen_t length) {
    if (((const struct sockaddr_in *)address)->sin_addr.s_addr == inet_addr("127.0.0.9")) {
        errno = ENETUNREACH;
        return -1;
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

static sigil_task *connect_to_name(void) {
    sigil_string *host = text("name");
    sigil_task *task = sigil_net_connect(host, listening_port);
    sigil_string_release(host);
    return task;
}

static void note_error(const std_error *error) {
    char copy[160] = {0};
    memcpy(copy, sigil_string_bytes(error->message), (size_t)sigil_string_byte_length(error->message));
    note(copy);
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

static sigil_task *spawn_write(sigil_net_stream *stream, size_t chunks) {
    static const sigil_type_ops byte_ops = {.size = 1, .alignment = 1};
    uint8_t *zeros = allocate(chunks * CHUNK);
    sigil_list *data = sigil_list_new(&byte_ops, zeros, chunks * CHUNK);
    free(zeros);
    sigil_task *task = sigil_net_write(stream, data);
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
    sigil_net_stream *stream = ((stream_result *)result)->stream;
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
    for (int index = 0; index < 4; ++index) sigil_task_release(writes[index]);
    sigil_task_release(connecting);
    return NULL;
}

int main(int argc, char **argv) {
    alarm(20);
    listen_here();
    for (int index = 2; index < argc; ++index) answers[index - 2] = argv[index];
    if (strcmp(argv[1], "connect") == 0) return run_main(connect_main);
    if (strcmp(argv[1], "resolve") == 0) return run_main(resolve_main);
    if (strcmp(argv[1], "writes") == 0) return run_main(cancel_writes_main);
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
    sources = [FIBER, EXECUTOR, UV_BACKEND, *sorted(RUNTIME.glob("*.c"))]
    return build_c(directory, PRELUDE + SCENARIOS, sources, asan=request.param, libuv=True)


# 127.0.0.2 refuses connections: the harness only listens on 127.0.0.1.
@pytest.mark.parametrize(
    ("operation", "answers", "outcome"),
    [
        ("connect", ["127.0.0.1"], "connected"),
        ("connect", ["127.0.0.2", "-", "127.0.0.9", "127.0.0.1"], "connected"),
        ("connect", ["127.0.0.9", "127.0.0.2"], "connection refused"),
        ("connect", ["127.0.0.2", "127.0.0.9"], "connection refused"),
        ("connect", ["127.0.0.9", "127.0.0.9"], "network is unreachable"),
        ("connect", ["-"], "no usable address"),
        ("connect", [], "no usable address"),
        ("resolve", ["-"], "no usable address"),
    ],
)
def test_connect_tries_each_address_and_reports_the_best_refusal(
    binary: Path, operation: str, answers: list[str], outcome: str
) -> None:
    result = run_binary(binary, operation, *answers)
    assert result.returncode == 0, result.stderr
    assert outcome in result.stdout


def test_a_cancelled_lookup_ends_at_once_and_its_worker_is_discarded(binary: Path) -> None:
    result = run_binary(binary, "cancel", "127.0.0.1")
    assert (result.returncode, result.stdout) == (0, "cancelled-at-once | done -1 env=0 results=0\n"), result.stderr


def test_a_cancelled_write_keeps_only_the_place_of_its_chunk_in_flight(binary: Path) -> None:
    result = run_binary(binary, "writes", "127.0.0.1")
    assert (result.returncode, result.stdout) == (
        0,
        "admitted admitted rejected | done -1 env=0 results=0\n",
    ), result.stderr
