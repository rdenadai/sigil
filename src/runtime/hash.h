#ifndef SIGIL_HASH_H
#define SIGIL_HASH_H

#include <stddef.h>
#include <stdint.h>
#ifdef _MSC_VER
#include <intrin.h>
#endif

#include "portability.h"

/* Each value has two hashes.
 *
 * The one that a program sees, as `hash(x)` and as the order of a persistent map, is the same in every run. Anybody
 * can compute it, and also many keys that share it.
 *
 * The one that chooses the slots of a map and a set depends on a secret of the process, so that nobody outside can
 * send keys that all share a slot. While `sigil_hash_secret_on` is set, the hash of a type gives this one. */

/* Drawn once, before main. The first two are the key of the strings. */
extern uint64_t sigil_hash_secret[6];
extern SIGIL_THREAD_LOCAL uint8_t sigil_hash_secret_on;

/* SipHash-1-3 */
uint64_t sigil_hash_bytes(const void *bytes, size_t length);

/* The hash of a record or a tuple with one field more. The compiler calls it. */
uint64_t sigil_hash_field(uint64_t hash, uint64_t field);

/* Both halves of the product, so that every bit of the number and of the secret takes part. */
static inline uint64_t sigil_hash_mix(uint64_t value, uint64_t mask, uint64_t factor) {
#ifdef _MSC_VER
    uint64_t high, low = _umul128(value ^ mask, factor, &high);
    return low ^ high;
#else
    __extension__ typedef unsigned __int128 wide;
    wide product = (wide)(value ^ mask) * factor;
    return (uint64_t)product ^ (uint64_t)(product >> 64);
#endif
}

/* The hash of a sequence with one value more. */
static inline uint64_t sigil_hash_combine(uint64_t hash, uint64_t value) {
    if (sigil_hash_secret_on) return sigil_hash_mix(hash ^ value, sigil_hash_secret[2], sigil_hash_secret[3]);
    return (hash ^ value) * 1099511628211ULL;
}

#endif
