"""How the C runtime hands a value to another worker: as it is when nothing else refers to it, or as a deep copy."""

import pytest

from tests.e2e.tasks.c_harness import MODES, RUNTIME, build_c, run_binary

PRELUDE = """
#include "containers_internal.h"
#include "workers/transfer.h"

#include <stdio.h>
#include <string.h>

#define CHECK(condition) do { if (!(condition)) { printf("line %d: %s\\n", __LINE__, #condition); return 1; } } while (0)

static void retain_string(void *slot) { sigil_string_retain(*(sigil_string **)slot); }
static void release_string(void *slot) { sigil_string_release(*(sigil_string **)slot); }
static uint8_t equal_string(const void *left, const void *right) {
    return sigil_string_equals(*(sigil_string *const *)left, *(sigil_string *const *)right);
}
static uint64_t hash_string(const void *slot) { return sigil_string_hash(*(sigil_string *const *)slot); }
static void retain_list(void *slot) { sigil_list_retain(*(sigil_list **)slot); }
static void release_list(void *slot) { sigil_list_release(*(sigil_list **)slot); }
static uint8_t freeze_list(void *slot) { return sigil_list_freeze(*(sigil_list **)slot); }
static void release_set(void *slot) { sigil_set_release(*(sigil_set **)slot); }
static void release_map(void *slot) { sigil_map_release(*(sigil_map **)slot); }

static const sigil_type_ops integers = {.size = 8, .alignment = 8, .shared = 1};
static const sigil_type_ops strings = {.size = 8, .alignment = 8, .retain = retain_string, .release = release_string,
                                       .equals = equal_string, .hash = hash_string, .shared = 1};
static const sigil_type_ops lists = {.size = 8, .alignment = 8, .retain = retain_list, .release = release_list,
                                     .freeze = freeze_list, .shared = 1};
static const sigil_type_ops set_ops = {.size = 8, .alignment = 8, .release = release_set, .shared = 1};
static const sigil_type_ops map_ops = {.size = 8, .alignment = 8, .release = release_map, .shared = 1};

static const sigil_shape string_shape = {.kind = SHAPE_STRING};
static const sigil_shape_part string_part = {0, &string_shape};
static const sigil_shape_part plain_part = {0, NULL};
static const sigil_shape string_list = {.kind = SHAPE_LIST, .part_count = 1, .parts = &string_part};
static const sigil_shape plain_list = {.kind = SHAPE_LIST, .part_count = 1, .parts = &plain_part};
static const sigil_shape_part list_part = {0, &string_list};
static const sigil_shape nested_list = {.kind = SHAPE_LIST, .part_count = 1, .parts = &list_part};
static const sigil_shape string_set = {.kind = SHAPE_SET, .part_count = 1, .parts = &string_part};
static const sigil_shape_part map_parts[] = {{0, &string_shape}, {0, &string_list}};
static const sigil_shape string_map = {.kind = SHAPE_MAP, .part_count = 2, .parts = map_parts};

static const sigil_message_type message_strings = {&lists, &string_list, 0};
static const sigil_message_type message_integers = {&lists, &plain_list, 0};
static const sigil_message_type message_nested = {&lists, &nested_list, 0};
static const sigil_message_type message_set = {&set_ops, &string_set, 0};
static const sigil_message_type message_map = {&map_ops, &string_map, 0};

static sigil_string *text(const char *bytes) {
    return sigil_string_new((const uint8_t *)bytes, strlen(bytes), strlen(bytes));
}

/* A list that owns the references of its elements. */
static sigil_list *list_of(const sigil_type_ops *ops, void *first, void *second) {
    void *items[] = {first, second};
    sigil_list *list = sigil_list_new(ops, items, 2);
    ops->release(&items[0]);
    ops->release(&items[1]);
    return list;
}
"""

SCENARIOS = {
    "a value with one reference moves": """
        sigil_list *list = list_of(&strings, text("one"), text("two"));
        sigil_list *slot = list;
        sigil_transfer(&message_strings, &slot);
        CHECK(slot == list && slot->refcount == 1);
        sigil_message_release(&message_strings, &slot);
    """,
    "a list that somebody else holds is copied, and the original stays": """
        sigil_list *list = list_of(&strings, text("one"), text("two"));
        sigil_list *slot = list;
        sigil_list_retain(list);
        sigil_transfer(&message_strings, &slot);
        CHECK(slot != list && slot->refcount == 1 && list->refcount == 1);
        CHECK(sigil_list_equals(slot, list));
        sigil_string *ours = *(sigil_string **)sigil_list_at(list, 0);
        sigil_string *theirs = *(sigil_string **)sigil_list_at(slot, 0);
        CHECK(ours != theirs && ours->bytes != theirs->bytes);
        sigil_string *more = text("three");
        CHECK(sigil_list_append(slot, &more));
        CHECK(sigil_list_len(slot) == 3 && sigil_list_len(list) == 2);
        sigil_string_release(more);
        sigil_list_release(slot);
        sigil_list_release(list);
    """,
    "an element that somebody else holds makes a copy of the whole": """
        sigil_string *kept = text("kept");
        sigil_string_retain(kept);
        sigil_list *list = list_of(&strings, kept, text("two"));
        sigil_transfer(&message_strings, &list);
        CHECK(kept->refcount == 1);
        CHECK(*(sigil_string **)sigil_list_at(list, 0) != kept);
        sigil_list_release(list);
        sigil_string_release(kept);
    """,
    "one object that the message holds twice arrives as one object": """
        sigil_list *inner = list_of(&strings, text("one"), text("two"));
        sigil_list_retain(inner);
        sigil_list *outer = list_of(&lists, inner, inner);
        sigil_transfer(&message_nested, &outer);
        sigil_list *first = *(sigil_list **)sigil_list_at(outer, 0);
        CHECK(first == *(sigil_list **)sigil_list_at(outer, 1));
        CHECK(first->refcount == 2);
        sigil_list_release(outer);
    """,
    "frozen values stay frozen": """
        sigil_list *inner = list_of(&strings, text("one"), text("two"));
        CHECK(sigil_list_freeze(inner));
        sigil_list *outer = list_of(&lists, inner, list_of(&strings, text("three"), text("four")));
        sigil_list *kept = outer;
        sigil_list_retain(kept);
        sigil_transfer(&message_nested, &outer);
        CHECK(!outer->frozen);
        CHECK((*(sigil_list **)sigil_list_at(outer, 0))->frozen);
        CHECK(!(*(sigil_list **)sigil_list_at(outer, 1))->frozen);
        sigil_list_release(outer);
        sigil_list_release(kept);
    """,
    "a copied set finds its elements": """
        sigil_string *items[20];
        for (int index = 0; index < 20; ++index) {
            char name[] = {(char)('a' + index), 0};
            items[index] = text(name);
        }
        sigil_set *set = sigil_set_new(&strings, items, 20);
        sigil_set *slot = set;
        sigil_set_retain(set);
        sigil_transfer(&message_set, &slot);
        sigil_set_release(set);
        CHECK(slot != set && sigil_set_len(slot) == 20);
        for (int index = 0; index < 20; ++index) {
            CHECK(sigil_set_contains(slot, &items[index]));
            sigil_string_release(items[index]);
        }
        sigil_string *more = text("more");
        CHECK(!sigil_set_contains(slot, &more) && sigil_set_insert(slot, &more));
        sigil_string_release(more);
        sigil_set_release(slot);
    """,
    "a copied map keeps its order, finds its keys and can grow": """
        sigil_map *map = sigil_map_new(&strings, &lists, NULL, NULL, 0);
        for (int index = 0; index < 20; ++index) {
            char name[] = {(char)('a' + index), 0};
            sigil_string *key = text(name);
            sigil_list *value = list_of(&strings, text(name), text("x"));
            CHECK(sigil_map_set(map, &key, &value));
            sigil_string_release(key);
            sigil_list_release(value);
        }
        sigil_map *slot = map;
        sigil_map_retain(map);
        sigil_transfer(&message_map, &slot);
        sigil_map_release(map);
        CHECK(slot != map && slot->length == 20);
        sigil_string *key = text("c");
        CHECK(sigil_map_contains(slot, &key));
        CHECK(sigil_string_equals(*(sigil_string **)(slot->keys + 16), key));
        sigil_string *more = text("more");
        sigil_list *value = list_of(&strings, text("1"), text("2"));
        CHECK(sigil_map_set(slot, &more, &value));
        CHECK(slot->length == 21);
        sigil_string_release(more);
        sigil_string_release(key);
        sigil_list_release(value);
        sigil_map_release(slot);
    """,
    "an empty list and a list of plain values": """
        int64_t numbers[] = {1, 2, 3};
        sigil_list *list = sigil_list_new(&integers, numbers, 3);
        sigil_list *empty = sigil_list_new(&integers, NULL, 0);
        sigil_list *copy = list, *empty_copy = empty;
        sigil_list_retain(list);
        sigil_list_retain(empty);
        sigil_transfer(&message_integers, &copy);
        sigil_transfer(&message_integers, &empty_copy);
        CHECK(copy != list && memcmp(copy->data, numbers, sizeof(numbers)) == 0);
        int64_t four = 4;
        CHECK(sigil_list_append(empty_copy, &four) && sigil_list_append(copy, &four));
        CHECK(empty->length == 0 && list->length == 3);
        sigil_list_release(copy);
        sigil_list_release(list);
        sigil_list_release(empty);
        sigil_list_release(empty_copy);
    """,
    "a set and a map that lost entries": """
        const char *names[] = {"one", "two", "three", "four", "five"};
        sigil_set *set = sigil_set_new(&strings, NULL, 0);
        sigil_map *map = sigil_map_new(&strings, &lists, NULL, NULL, 0);
        for (int index = 0; index < 5; ++index) {
            sigil_string *key = text(names[index]);
            sigil_list *value = list_of(&strings, text("a"), text(names[index]));
            CHECK(sigil_set_insert(set, &key) && sigil_map_set(map, &key, &value));
            sigil_string_release(key);
            sigil_list_release(value);
        }
        for (int index = 0; index < 5; index += 3) {
            sigil_string *key = text(names[index]);
            sigil_list *removed = NULL;
            CHECK(sigil_set_discard(set, &key) == SIGIL_MEMBER_CHANGED);
            CHECK(sigil_map_take(map, &key, &removed) == SIGIL_MEMBER_CHANGED);
            sigil_string_release(key);
            sigil_list_release(removed);
        }
        CHECK(set->holes.count == 2 && map->holes.count == 2);
        sigil_set *set_copy = set;
        sigil_map *map_copy = map;
        sigil_set_retain(set);
        sigil_map_retain(map);
        sigil_transfer(&message_set, &set_copy);
        sigil_transfer(&message_map, &map_copy);
        CHECK(set_copy != set && map_copy != map);
        CHECK(sigil_set_len(set_copy) == 3 && sigil_map_len(map_copy) == 3);
        CHECK(sigil_set_equals(set, set_copy));
        sigil_string *kept = text("five");
        sigil_list *found = NULL;
        CHECK(sigil_set_contains(set_copy, &kept) && sigil_map_get(map_copy, &kept, &found));
        sigil_list_release(found);
        sigil_string_release(kept);
        /* Each has lost its first and its fourth entry, and loses another one alone. */
        sigil_string *middle = text("three");
        CHECK(sigil_set_discard(set_copy, &middle) == SIGIL_MEMBER_CHANGED);
        CHECK(sigil_set_contains(set, &middle) && !sigil_set_contains(set_copy, &middle));
        sigil_string_release(middle);
        sigil_set_release(set_copy);
        sigil_map_release(map_copy);
        sigil_message_release(&message_set, &set);
        sigil_message_release(&message_map, &map);
    """,
    "many shared objects": """
        void *items[1000];
        sigil_list *outer = sigil_list_new(&strings, NULL, 0);
        for (int index = 0; index < 1000; ++index) {
            char name[16];
            snprintf(name, sizeof(name), "%d", index);
            items[index] = text(name);
            CHECK(sigil_list_append(outer, &items[index]));
        }
        for (int index = 0; index < 1000; ++index) {
            CHECK(sigil_list_append(outer, &items[index]));
            sigil_string_release(items[index]);
        }
        sigil_transfer(&message_strings, &outer);
        for (int index = 0; index < 1000; ++index) {
            sigil_string *first = *(sigil_string **)sigil_list_at(outer, (uint64_t)index);
            CHECK(first == *(sigil_string **)sigil_list_at(outer, (uint64_t)index + 1000) && first->refcount == 2);
        }
        sigil_list_release(outer);
    """,
}


@pytest.fixture(scope="module", params=MODES)
def binary(request, tmp_path_factory):
    names = [f"scenario_{index}" for index in range(len(SCENARIOS))]
    functions = "".join(
        f"static int {name}(void) {{{body} return 0;\n}}\n"
        for name, body in zip(names, SCENARIOS.values(), strict=True)
    )
    table = f"static int (*const scenarios[])(void) = {{{', '.join(names)}}};\n"
    main = "int main(int argc, char **argv) { (void)argc; return scenarios[atoi(argv[1])](); }\n"
    sources = [RUNTIME / "workers/transfer.c", *sorted(RUNTIME.glob("*.c"))]
    directory = tmp_path_factory.mktemp("transfer")
    return build_c(directory, PRELUDE + functions + table + main, sources, asan=request.param)


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_transfer(binary, scenario):
    result = run_binary(binary, str(list(SCENARIOS).index(scenario)))
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
