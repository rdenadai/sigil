#ifdef _WIN32
#define _CRT_RAND_S
#else
#define _GNU_SOURCE
#endif
#include "hash.h"

#include <stdlib.h>
#include <string.h>
#ifndef _WIN32
#include <sys/random.h>
#endif
#ifdef __linux__
#include <sys/auxv.h>
#endif

uint64_t sigil_hash_secret[6];
SIGIL_THREAD_LOCAL uint8_t sigil_hash_secret_on;

static uint64_t rotate(uint64_t value, int count) { return value << count | value >> (64 - count); }

static inline void sip_round(uint64_t v[4]) {
    v[0] += v[1];
    v[2] += v[3];
    v[1] = rotate(v[1], 13) ^ v[0];
    v[3] = rotate(v[3], 16) ^ v[2];
    v[0] = rotate(v[0], 32);
    v[2] += v[1];
    v[0] += v[3];
    v[1] = rotate(v[1], 17) ^ v[2];
    v[3] = rotate(v[3], 21) ^ v[0];
    v[2] = rotate(v[2], 32);
}

static uint64_t sip_hash(const uint64_t key[2], const uint8_t *bytes, size_t length) {
    uint64_t v[] = {
        key[0] ^ UINT64_C(0x736f6d6570736575), key[1] ^ UINT64_C(0x646f72616e646f6d),
        key[0] ^ UINT64_C(0x6c7967656e657261), key[1] ^ UINT64_C(0x7465646279746573),
    };
    uint64_t word;
    size_t left = length;
    for (; left >= sizeof(word); left -= sizeof(word), bytes += sizeof(word)) {
        memcpy(&word, bytes, sizeof(word));
        v[3] ^= word;
        sip_round(v);
        v[0] ^= word;
    }
    word = (uint64_t)length << 56;
    if (left >= 4) {
        uint32_t first, last;
        memcpy(&first, bytes, sizeof(first));
        memcpy(&last, bytes + left - sizeof(last), sizeof(last));
        word |= first | (uint64_t)last << (8 * (left - sizeof(last)));
    } else if (left > 0) {
        word |= bytes[0] | (uint64_t)bytes[left / 2] << (8 * (left / 2)) | (uint64_t)bytes[left - 1] << (8 * (left - 1));
    }
    v[3] ^= word;
    sip_round(v);
    v[0] ^= word;
    v[2] ^= 0xff;
    for (int round = 0; round < 3; ++round) sip_round(v);
    return v[0] ^ v[1] ^ v[2] ^ v[3];
}

uint64_t sigil_hash_bytes(const void *bytes, size_t length) { return sip_hash(sigil_hash_secret, bytes, length); }

static int draw(void *bytes, size_t length) {
#if defined(__linux__)
    if (getrandom(bytes, length, GRND_NONBLOCK) == (ssize_t)length) return 1;
    /* An old kernel or a filter can refuse. The kernel has still given 16 random bytes to the program, and this
     * makes the others from them. */
    const void *random = (const void *)getauxval(AT_RANDOM);
    if (random == NULL) return 0;
    uint64_t key[2];
    memcpy(key, random, sizeof(key));
    for (uint8_t index = 0; index < length / sizeof(uint64_t); ++index) {
        ((uint64_t *)bytes)[index] = sip_hash(key, &index, 1);
    }
    return 1;
#elif defined(_WIN32)
    for (size_t index = 0; index < length / sizeof(unsigned); ++index) {
        if (rand_s((unsigned *)bytes + index) != 0) return 0;
    }
    return 1;
#else
    return getentropy(bytes, length) == 0;
#endif
}

#ifndef _MSC_VER
__attribute__((constructor))
#endif
static void draw_secret(void) {
    if (!draw(sigil_hash_secret, sizeof(sigil_hash_secret))) abort();
    /* An even factor would lose a bit. */
    sigil_hash_secret[3] |= 1;
    sigil_hash_secret[5] |= 1;
}

#ifdef _MSC_VER
#pragma section(".CRT$XCU", read)
__declspec(allocate(".CRT$XCU")) void (*const sigil_hash_start)(void) = draw_secret;
#endif

uint64_t sigil_hash_field(uint64_t hash, uint64_t field) {
    return sigil_hash_secret_on ? sigil_hash_combine(hash, field) : hash * 1099511628211ULL ^ field;
}

/* A method of the program can keep the hash that it computes, so it always sees the one that does not change. */
uint8_t sigil_hash_leave(void) {
    uint8_t before = sigil_hash_secret_on;
    sigil_hash_secret_on = 0;
    return before;
}

void sigil_hash_return(uint8_t before) { sigil_hash_secret_on = before; }
