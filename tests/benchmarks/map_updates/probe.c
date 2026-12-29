/* Private to this experiment. Only built-in string keys and plain int64 counts. */
#include "maps.c"
#include <assert.h>
#include <sys/resource.h>
#include <time.h>

/* A miss has value zero. Failure must leave the old count intact. */
static uint8_t increment(sigil_map *map, const void *key, int64_t *old) {
    sigil_map_hold(map);
    uint8_t found;
    uint64_t hash = sigil_index_hash(&map->key_ops, key);
    uint64_t slot = sigil_map_slot(map, hash, key, &found);
    uint8_t *value = found ? sigil_map_at(map->values, map->index[slot] - 1, &map->value_ops) : NULL;
    if (found) memcpy(old, value, sizeof(*old));
    else *old = 0;
    sigil_map_drop(map);
    if (*old == INT64_MAX || sigil_refuse_change(map->frozen, map->held, "map")) return 0;
    int64_t next = *old + 1;
    sigil_map_hold(map);
    uint8_t ok = found ? sigil_map_replace(map, value, &next) : sigil_map_add(map, hash, slot, key, &next);
    sigil_map_drop(map);
    return ok;
}

#ifdef WORD_COUNT
/* Only the first get/set pair of the word_count benchmark can call this. */
uint8_t count_word(sigil_map *map, const void *key, int64_t *old) {
    return increment(map, key, old);
}
#else
static uint64_t hashes, comparisons, misses, allocations, collision_hash;
static int collide;

#ifdef COUNTS
void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);
void *__wrap_malloc(size_t n) { ++allocations; return __real_malloc(n); }
void *__wrap_calloc(size_t n, size_t m) { ++allocations; return __real_calloc(n, m); }
void *__wrap_realloc(void *p, size_t n) { ++allocations; return __real_realloc(p, n); }
#endif

static sigil_string *word(const void *p) { return *(sigil_string *const *)p; }
static void retain(void *p) { sigil_string_retain(word(p)); }
static void release(void *p) { sigil_string_release(word(p)); }
static uint64_t hash(const void *p) {
#ifdef COUNTS
    ++hashes;
#endif
    return collide ? collision_hash : sigil_string_hash(word(p));
}
static uint8_t equal(const void *a, const void *b) {
#ifdef COUNTS
    ++comparisons;
#endif
    return sigil_string_equals(word(a), word(b));
}

static const sigil_type_ops keys = {.size = sizeof(void *), .alignment = _Alignof(void *), .shared = 1,
    .retain = retain, .release = release, .equals = equal, .hash = hash};
static const sigil_type_ops counts = {.size = sizeof(int64_t), .alignment = _Alignof(int64_t)};

static uint8_t ordinary(sigil_map *map, const void *key, int64_t *old) {
    *old = 0;
    sigil_map_get(map, key, old);
    if (*old == INT64_MAX) return 0;
    int64_t next = *old + 1;
    return sigil_map_set(map, key, &next);
}

static uint64_t nanos(clockid_t source) {
    struct timespec t;
    if (clock_gettime(source, &t)) abort();
    return t.tv_sec * UINT64_C(1000000000) + t.tv_nsec;
}

int main(int argc, char **argv) {
    assert(argc == 7);
    int single = atoi(argv[1]), size = atoi(argv[2]), distinct = atoi(argv[3]), width = atoi(argv[4]);
    int copies = atoi(argv[5]), remove_every = atoi(argv[6]);
    assert(size >= 0 && distinct > 0 && width >= 0 && width <= 128 && copies >= 1 && copies <= 2);
    /* Force every key to the last slot at each tested capacity, so probes must wrap. */
    collide = distinct == 31;
    if (collide) while (sigil_hash_slot(collision_hash, 64) != 63) ++collision_hash;
    sigil_string **pool = calloc((size_t)distinct * copies, sizeof(*pool));
    sigil_string **sequence = calloc(size, sizeof(*sequence));
    assert(pool && (size == 0 || sequence));
    for (int j = 0; j < copies; ++j) {
        for (int i = 0; i < distinct; ++i) {
            char buf[160];
            int n = snprintf(buf, sizeof(buf), "%*sword-%d", width, "", i);
            pool[(size_t)j * distinct + i] = sigil_string_new((uint8_t *)buf, n, n);
        }
    }
    uint64_t seed = 1;
    for (int i = 0; i < size; ++i) {
        seed = (seed * 1103515245 + 12345) % 2147483648;
        sequence[i] = pool[(size_t)(i % copies) * distinct + seed / 8 % distinct];
    }
    sigil_map *map = sigil_map_new(&keys, &counts, NULL, NULL, 0);
    uint64_t start_allocations = allocations;
    uint64_t wall = nanos(CLOCK_MONOTONIC), cpu = nanos(CLOCK_PROCESS_CPUTIME_ID);
    for (int i = 0; i < size; ++i) {
        sigil_string **key = sequence + i;
        int64_t old;
        if (remove_every && i % remove_every == 0) {
            sigil_string *removed;
            if (sigil_map_remove(map, key, &removed, &old)) sigil_string_release(removed);
        }
        if (!(single ? increment : ordinary)(map, key, &old)) abort();
        misses += old == 0;
    }
    cpu = nanos(CLOCK_PROCESS_CPUTIME_ID) - cpu;
    wall = nanos(CLOCK_MONOTONIC) - wall;
    uint64_t bytes = sizeof(*map) + map->capacity * (keys.size + counts.size)
                     + map->index_capacity * sizeof(uint64_t) + map->holes.room;
    struct rusage usage;
    getrusage(RUSAGE_SELF, &usage);
    printf("%lu %lu %ld %lu %lu %lu %lu %lu %lu\n", cpu, wall, usage.ru_maxrss, hashes, comparisons, misses,
           allocations - start_allocations, bytes, map->mutation_version);
    for (size_t i = 0; i < (size_t)distinct * copies; ++i) sigil_string_release(pool[i]);
    free(pool);
    free(sequence);
    /* The map now owns the only references. Print every key and count in insertion order. */
    for (uint64_t i = 0; i < sigil_map_len(map); ++i) {
        sigil_string *key;
        int64_t value;
        assert(sigil_map_entry_at(map, i, &key, &value));
        printf("%.*s %ld\n", (int)key->byte_length, key->bytes, value);
        sigil_string_release(key);
    }
    sigil_string *key = sigil_string_new((const uint8_t *)"limit", 5, 5);
    int64_t limit = INT64_MAX, old, check;
    assert(sigil_map_set(map, &key, &limit));
    uint64_t version = sigil_map_version(map);
    assert(!(single ? increment : ordinary)(map, &key, &old) && old == limit);
    assert(sigil_map_get(map, &key, &check) && check == limit && sigil_map_version(map) == version);
    if (collide) {
        int64_t zero = 0;
        assert(sigil_map_set(map, &key, &zero));
        version = sigil_map_version(map);
        sigil_map_hold(map);
        assert(!(single ? increment : ordinary)(map, &key, &old));
        sigil_map_drop(map);
        assert(sigil_map_freeze(map));
        assert(!(single ? increment : ordinary)(map, &key, &old));
        assert(sigil_map_get(map, &key, &check) && check == 0 && sigil_map_version(map) == version);
    }
    sigil_string_release(key);
    sigil_map_release(map);
}
#endif
