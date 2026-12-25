"""Random changes of a map and a set give what a plain array gives, also when a key reads them while they change.

Coverage program: docs/examples/02-intermediate/08g-map-methods.sl.
"""

import pytest

from tests.e2e.tasks.c_harness import RUNTIME, build_c, run_binary

PROGRAM = r"""
#include "containers_internal.h"

#include <stdio.h>
#include <string.h>

#define CHECK(condition) do { if (!(condition)) { \
    printf("seed %u, size %d, step %d, line %d: %s\n", seed, size, step, __LINE__, #condition); exit(1); } } while (0)

enum { KEYS = 200, STEPS = 1500 };

sigil_map *sigil_map_clone(const sigil_map *, void (*)(void *, const void *), void (*)(void *, const void *));
sigil_set *sigil_set_clone(const sigil_set *, void (*)(void *, const void *));

typedef struct { int64_t number; int64_t *owned; uint8_t rest[184]; } entry; /* A key uses the first `size` bytes. */
typedef struct { entry key; int64_t value; } pair;

static unsigned seed, state;
static int size, step, reads, depth;
static int64_t live;
static sigil_map *map;
static sigil_set *set;
/* The model: the keys and the values in their order. */
static int64_t keys[KEYS], values[KEYS];
static int length;

static unsigned draw(unsigned limit) {
    state = state * 1103515245u + 12345u;
    return (state >> 16) % limit;
}

static entry make(int64_t number) {
    entry key = {.number = number};
    memset(key.rest, (int)number, sizeof(key.rest));
    if (size > 8) {
        key.owned = malloc(2 * sizeof(int64_t));
        key.owned[0] = 1;
        key.owned[1] = number;
        ++live;
    }
    return key;
}

/* Every method checks that its key is whole. */
static int64_t number_of(const void *slot) {
    const entry *key = slot;
    CHECK(size == 8 || (key->owned[0] > 0 && key->owned[1] == key->number));
    CHECK(size <= 16 || ((const uint8_t *)slot)[size - 1] == (uint8_t)key->number);
    return key->number;
}

static void retain(void *slot) { if (size > 8) ++((entry *)slot)->owned[0]; }
static void release(void *slot) {
    number_of(slot);
    if (size > 8 && --((entry *)slot)->owned[0] == 0) { free(((entry *)slot)->owned); --live; }
}

/* What `equals` and `hash` of a program can do: read the collection that calls them. */
static void read_collections(void) {
    if (!reads || depth != 0 || draw(4) != 0) return;
    ++depth;
    unsigned kind = draw(4);
    if (kind == 0) sigil_list_release(sigil_map_keys(map));
    if (kind == 1) sigil_set_hash(set);
    if (kind == 2) {
        entry key = make(draw(KEYS));
        sigil_map_contains(map, &key);
        sigil_set_contains(set, &key);
        release(&key);
    }
    if (kind == 3 && sigil_set_len(set) != 0) {
        entry key;
        sigil_set_get(set, draw((unsigned)sigil_set_len(set)), &key);
        release(&key);
    }
    --depth;
}

static uint8_t equals(const void *left, const void *right) {
    int64_t first = number_of(left), second = number_of(right);
    read_collections();
    CHECK(number_of(left) == first && number_of(right) == second);
    return first == second;
}

static uint64_t hash(const void *slot) {
    int64_t number = number_of(slot);
    read_collections();
    CHECK(number_of(slot) == number);
    return (uint64_t)number % (seed % 2 ? 7 : KEYS);
}

/* Read some entries by their number, as a loop does. */
static void check_entries(const sigil_map *items, const sigil_set *members, int from, int to) {
    for (int index = from; index < to; ++index) {
        pair found;
        CHECK(sigil_map_iterator_get(items, (uint64_t)index, &found, 0, offsetof(pair, value)));
        CHECK(number_of(&found.key) == keys[index] && found.value == values[index]);
        release(&found.key);
        CHECK(sigil_set_get(members, (uint64_t)index, &found.key));
        CHECK(number_of(&found.key) == keys[index]);
        release(&found.key);
    }
}

static void remove_at(int index) {
    --length;
    memmove(keys + index, keys + index + 1, (size_t)(length - index) * sizeof(*keys));
    memmove(values + index, values + index + 1, (size_t)(length - index) * sizeof(*values));
}

static void change(int adds) {
    int64_t number = draw(KEYS);
    if (!adds && length != 0 && draw(2)) number = keys[draw(2) ? 0 : (unsigned)length - 1];
    int index = 0;
    while (index < length && keys[index] != number) ++index;
    uint8_t expected = (index < length) == adds ? SIGIL_MEMBER_UNCHANGED : SIGIL_MEMBER_CHANGED;
    entry key = make(number);
    int64_t value = step, removed;
    if (adds) {
        CHECK(sigil_map_set(map, &key, &value) && sigil_set_add(set, &key) == expected);
        keys[index] = number;
        values[index] = value;
        length += index == length;
    } else {
        CHECK(sigil_map_take(map, &key, &removed) == expected && sigil_set_discard(set, &key) == expected);
        CHECK(index == length || removed == values[index]);
        if (index < length) remove_at(index);
    }
    release(&key);
}

/* A loop over the set that removes the element that it reads, or another one. */
static void loop_and_remove(void) {
    for (int index = 0; index < length; ++index) {
        check_entries(map, set, index, index + 1);
        if (draw(3) != 0) continue;
        int other = draw(2) ? index : (int)draw((unsigned)length);
        entry key = make(keys[other]);
        int64_t value;
        CHECK(sigil_map_take(map, &key, &value) && sigil_set_discard(set, &key));
        release(&key);
        remove_at(other);
    }
}

static void run(void) {
    sigil_type_ops key_ops = {.size = (uint64_t)size, .alignment = 8, .retain = retain, .release = release,
                              .equals = equals, .hash = hash, .shared = 1};
    sigil_type_ops value_ops = {.size = 8, .alignment = 8, .shared = 1};
    map = sigil_map_new(&key_ops, &value_ops, NULL, NULL, 0);
    set = sigil_set_new(&key_ops, NULL, 0);
    length = 0;
    for (step = 0; step < STEPS; ++step) {
        reads = seed % 3 != 0;
        unsigned kind = draw(100);
        if (kind < 90) change(draw(10) < (step / 250 % 2 ? 2 : 7));
        else if (kind < 94) loop_and_remove();
        else if (kind < 98) {
            sigil_map *items = kind < 96 ? sigil_map_clone(map, NULL, NULL) : sigil_map_copy_frozen(map);
            sigil_set *members = kind < 96 ? sigil_set_clone(set, NULL) : sigil_set_copy_frozen(set);
            CHECK(sigil_map_equals(map, items) && sigil_set_equals(members, set));
            check_entries(items, members, 0, length);
            sigil_map_release(items);
            sigil_set_release(members);
        } else if (draw(8) == 0) {
            CHECK(sigil_map_clear(map) && sigil_set_clear(set));
            length = 0;
        }
        CHECK(sigil_map_len(map) == (uint64_t)length && sigil_set_len(set) == (uint64_t)length);
        int from = (int)draw((unsigned)length + 1), to = from + (int)draw(6);
        if (draw(3) == 0) check_entries(map, set, from, to < length ? to : length);
        if (draw(40) == 0) check_entries(map, set, 0, length);
    }
    sigil_map_release(map);
    sigil_set_release(set);
    CHECK(live == 0);
}

static uint8_t float_equal(const void *left, const void *right) {
    return *(const double *)left == *(const double *)right;
}

static void check_plain_replace(void) {
    size = 8;
    reads = 0;
    sigil_type_ops keys = {.size = 8, .alignment = 8, .equals = equals, .hash = hash, .shared = 1};
    sigil_type_ops values = {.size = sizeof(double), .alignment = _Alignof(double), .content_equals = float_equal};
    sigil_map *items = sigil_map_new(&keys, &values, NULL, NULL, 0);
    CHECK(items != NULL);
    entry key = make(3);
    double first = 0.0, equal = -0.0, changed = 1.0;
    CHECK(sigil_map_set(items, &key, &first));
    uint64_t version = items->mutation_version;
    CHECK(sigil_map_set(items, &key, items->values));
    CHECK(items->mutation_version == version);
    CHECK(sigil_map_set(items, &key, &equal));
    CHECK(items->mutation_version == version && memcmp(items->values, &equal, sizeof(equal)) == 0);
    CHECK(sigil_map_set(items, &key, &changed));
    CHECK(items->mutation_version == version + 1 && sigil_map_len(items) == 1);
    sigil_map_release(items);
}

int main(void) {
    check_plain_replace();
    static const int sizes[] = {8, 24, 72, 200};
    for (seed = 1; seed <= 48; ++seed) {
        state = seed;
        size = sizes[seed % 4];
        run();
    }
    return 0;
}
"""


@pytest.mark.e2e
def test_random_changes_match_a_plain_array(tmp_path) -> None:
    binary = build_c(tmp_path, PROGRAM, sorted(RUNTIME.glob("*.c")), asan=True)
    result = run_binary(binary)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
