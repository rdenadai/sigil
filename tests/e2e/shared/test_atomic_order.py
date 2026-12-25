"""The atomic views of `std.system.shared` order what a thread writes before a store and reads after the load.

The memory between the threads is plain C memory, so ThreadSanitizer reports the race when an atomic gives no order.
On x86-64 the processor would hide it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.tasks.c_harness import EXECUTOR, FIBER, RUNTIME, build_c, run_binary

HARNESS = """
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>

typedef struct sigil_shared_buffer sigil_shared_buffer;
typedef struct { uint8_t ok; sigil_shared_buffer *buffer; void *error[8]; } buffer_result;

void sigil_shared_allocate(int64_t size, buffer_result *result);
void sigil_shared_buffer_release(sigil_shared_buffer *buffer);
int64_t sigil_shared_atomic_load_i64(const sigil_shared_buffer *buffer, int64_t offset);
void sigil_shared_atomic_store_i64(const sigil_shared_buffer *buffer, int64_t offset, int64_t value);
int64_t sigil_shared_atomic_add_i64(const sigil_shared_buffer *buffer, int64_t offset, int64_t delta);
int64_t sigil_shared_compare_exchange_i64(const sigil_shared_buffer *buffer, int64_t offset, int64_t expected,
                                          int64_t desired);

enum { ROUNDS = 1000 };
static sigil_shared_buffer *buffer;
static int64_t data; /* neither atomic nor under a lock */

static void *writer(void *unused) {
    (void)unused;
    for (int64_t round = 0; round < ROUNDS; ++round) {
        while (LOAD != 2 * round) {
        }
        data = round;
        STORE;
    }
    return NULL;
}

int main(void) {
    buffer_result made;
    sigil_shared_allocate(8, &made);
    if (!made.ok) return 1;
    buffer = made.buffer;
    pthread_t thread;
    if (pthread_create(&thread, NULL, writer, NULL) != 0) return 1;
    int64_t sum = 0;
    for (int64_t round = 0; round < ROUNDS; ++round) {
        while (LOAD != 2 * round + 1) {
        }
        sum += data;
        STORE;
    }
    pthread_join(thread, NULL);
    sigil_shared_buffer_release(buffer);
    printf("%lld\\n", (long long)sum);
    return 0;
}
"""
# How a thread sees the number of the turn, and how it gives the turn to the other one.
LOADS = {
    "load": "sigil_shared_atomic_load_i64(buffer, 0)",
    "failed exchange": "sigil_shared_compare_exchange_i64(buffer, 0, -1, -1)",
}
STORES = {
    "store": "sigil_shared_atomic_store_i64(buffer, 0, sigil_shared_atomic_load_i64(buffer, 0) + 1)",
    "add": "sigil_shared_atomic_add_i64(buffer, 0, 1)",
    "exchange": (
        "sigil_shared_compare_exchange_i64(buffer, 0, sigil_shared_atomic_load_i64(buffer, 0), "
        "sigil_shared_atomic_load_i64(buffer, 0) + 1)"
    ),
}


@pytest.mark.parametrize(("load", "store"), [("load", "store"), ("failed exchange", "add"), ("load", "exchange")])
def test_an_atomic_orders_the_memory_around_it(tmp_path: Path, load: str, store: str) -> None:
    source = f"#define LOAD {LOADS[load]}\n#define STORE {STORES[store]}\n{HARNESS}"
    sources = [RUNTIME / "std/system/shared.c", RUNTIME / "std/files/files.c", FIBER, EXECUTOR, *sorted(RUNTIME.glob("*.c"))]
    result = run_binary(build_c(tmp_path, source, sources, tsan=True))
    assert (result.returncode, result.stdout) == (0, "499500\n"), result.stderr
