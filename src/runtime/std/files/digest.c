#if defined(__GNUC__) && !defined(__clang__)
/* A program without --optimize has a runtime without optimizations, and a digest would be ten times slower in it. */
#pragma GCC optimize("O2")
#endif
/* Without --optimize, the compiler puts no other function in place of its call. */
#define INLINE static inline __attribute__((always_inline))
#include "../../lists_internal.h"
#include "../results.h"

#include <string.h>

/* The digests of std.files.digest: MD5, SHA-1, SHA-256 and SHA-512, HMAC over SHA-256, and CRC-32.
 *
 * All four digests read blocks, and end with a mark and the length of the data. They differ in the size of a block and
 * of a word, in the order of the bytes of a word, and in the function that mixes a block in. */

/* In the order that src/std/files/digest.sl names them. */
enum { MD5, SHA1, SHA256, SHA512 };

typedef struct {
    uint64_t refcount;
    uint64_t words[8]; /* of 32 bits for all but SHA-512 */
    uint64_t length;   /* of the data so far, in bytes */
    uint8_t block[128];
    int32_t kind;
} sigil_digest_state;

typedef sigil_digest_state state;

static const uint8_t DIGEST_SIZE[] = {16, 20, 32, 64};

/* The first 64 bits of the fractions of the cube roots of the first 80 primes. SHA-256 uses the first half of 64 of
 * them, and the same is true for the start values below, which are square roots. */
static const uint64_t ROUNDS[80] = {
    0x428a2f98d728ae22, 0x7137449123ef65cd, 0xb5c0fbcfec4d3b2f, 0xe9b5dba58189dbbc, 0x3956c25bf348b538,
    0x59f111f1b605d019, 0x923f82a4af194f9b, 0xab1c5ed5da6d8118, 0xd807aa98a3030242, 0x12835b0145706fbe,
    0x243185be4ee4b28c, 0x550c7dc3d5ffb4e2, 0x72be5d74f27b896f, 0x80deb1fe3b1696b1, 0x9bdc06a725c71235,
    0xc19bf174cf692694, 0xe49b69c19ef14ad2, 0xefbe4786384f25e3, 0x0fc19dc68b8cd5b5, 0x240ca1cc77ac9c65,
    0x2de92c6f592b0275, 0x4a7484aa6ea6e483, 0x5cb0a9dcbd41fbd4, 0x76f988da831153b5, 0x983e5152ee66dfab,
    0xa831c66d2db43210, 0xb00327c898fb213f, 0xbf597fc7beef0ee4, 0xc6e00bf33da88fc2, 0xd5a79147930aa725,
    0x06ca6351e003826f, 0x142929670a0e6e70, 0x27b70a8546d22ffc, 0x2e1b21385c26c926, 0x4d2c6dfc5ac42aed,
    0x53380d139d95b3df, 0x650a73548baf63de, 0x766a0abb3c77b2a8, 0x81c2c92e47edaee6, 0x92722c851482353b,
    0xa2bfe8a14cf10364, 0xa81a664bbc423001, 0xc24b8b70d0f89791, 0xc76c51a30654be30, 0xd192e819d6ef5218,
    0xd69906245565a910, 0xf40e35855771202a, 0x106aa07032bbd1b8, 0x19a4c116b8d2d0c8, 0x1e376c085141ab53,
    0x2748774cdf8eeb99, 0x34b0bcb5e19b48a8, 0x391c0cb3c5c95a63, 0x4ed8aa4ae3418acb, 0x5b9cca4f7763e373,
    0x682e6ff3d6b2b8a3, 0x748f82ee5defb2fc, 0x78a5636f43172f60, 0x84c87814a1f0ab72, 0x8cc702081a6439ec,
    0x90befffa23631e28, 0xa4506cebde82bde9, 0xbef9a3f7b2c67915, 0xc67178f2e372532b, 0xca273eceea26619c,
    0xd186b8c721c0c207, 0xeada7dd6cde0eb1e, 0xf57d4f7fee6ed178, 0x06f067aa72176fba, 0x0a637dc5a2c898a6,
    0x113f9804bef90dae, 0x1b710b35131c471b, 0x28db77f523047d84, 0x32caab7b40c72493, 0x3c9ebe0a15c9bebc,
    0x431d67c49c100d4c, 0x4cc5d4becb3e42b6, 0x597f299cfc657e2a, 0x5fcb6fab3ad6faec, 0x6c44198c4a475817};
static const uint64_t START[8] = {
    0x6a09e667f3bcc908, 0xbb67ae8584caa73b, 0x3c6ef372fe94f82b, 0xa54ff53a5f1d36f1,
    0x510e527fade682d1, 0x9b05688c2b3e6c1f, 0x1f83d9abfb41bd6b, 0x5be0cd19137e2179};
static const uint32_t OLD_START[5] = {0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0};
/* The first 32 bits of the fractions of the sines of 1 to 64 */
static const uint32_t SINES[64] = {
    0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee, 0xf57c0faf, 0x4787c62a, 0xa8304613, 0xfd469501,
    0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be, 0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821,
    0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa, 0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
    0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed, 0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a,
    0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c, 0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70,
    0x289b7ec6, 0xeaa127fa, 0xd4ef3085, 0x04881d05, 0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
    0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039, 0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
    0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1, 0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391};

INLINE uint32_t left(uint32_t value, int by) {
    return value << by | value >> (32 - by);
}

INLINE uint32_t right(uint32_t value, int by) {
    return value >> by | value << (32 - by);
}

INLINE uint64_t right_wide(uint64_t value, int by) {
    return value >> by | value << (64 - by);
}

INLINE uint64_t read_word(const uint8_t *from, int size) {
    uint64_t word = 0;
    for (int at = 0; at < size; ++at) word = word << 8 | from[at];
    return word;
}

static void mix_md5(uint64_t *words, const uint8_t *block) {
    static const uint8_t TURNS[4][4] = {{7, 12, 17, 22}, {5, 9, 14, 20}, {4, 11, 16, 23}, {6, 10, 15, 21}};
    uint32_t a = (uint32_t)words[0], b = (uint32_t)words[1], c = (uint32_t)words[2], d = (uint32_t)words[3];
    uint32_t data[16];
    for (int at = 0; at < 16; ++at) data[at] = __builtin_bswap32((uint32_t)read_word(block + 4 * at, 4));
    for (int round = 0; round < 64; ++round) {
        uint32_t mixed;
        int from;
        switch (round / 16) {
        case 0: mixed = (b & c) | (~b & d), from = round; break;
        case 1: mixed = (d & b) | (~d & c), from = 5 * round + 1; break;
        case 2: mixed = b ^ c ^ d, from = 3 * round + 5; break;
        default: mixed = c ^ (b | ~d), from = 7 * round;
        }
        uint32_t next = b + left(a + mixed + SINES[round] + data[from % 16], TURNS[round / 16][round % 4]);
        a = d, d = c, c = b, b = next;
    }
    words[0] = (uint32_t)words[0] + a, words[1] = (uint32_t)words[1] + b;
    words[2] = (uint32_t)words[2] + c, words[3] = (uint32_t)words[3] + d;
}

static void mix_sha1(uint64_t *words, const uint8_t *block) {
    static const uint32_t ADDED[4] = {0x5a827999, 0x6ed9eba1, 0x8f1bbcdc, 0xca62c1d6};
    uint32_t a = (uint32_t)words[0], b = (uint32_t)words[1], c = (uint32_t)words[2], d = (uint32_t)words[3];
    uint32_t e = (uint32_t)words[4];
    uint32_t data[80];
    for (int at = 0; at < 16; ++at) data[at] = (uint32_t)read_word(block + 4 * at, 4);
    for (int at = 16; at < 80; ++at) data[at] = left(data[at - 3] ^ data[at - 8] ^ data[at - 14] ^ data[at - 16], 1);
    for (int round = 0; round < 80; ++round) {
        int part = round / 20;
        uint32_t mixed = part == 0 ? (b & c) | (~b & d) : part == 2 ? (b & c) | (b & d) | (c & d) : b ^ c ^ d;
        uint32_t next = left(a, 5) + mixed + e + ADDED[part] + data[round];
        e = d, d = c, c = left(b, 30), b = a, a = next;
    }
    uint32_t mixed[5] = {a, b, c, d, e};
    for (int at = 0; at < 5; ++at) words[at] = (uint32_t)words[at] + mixed[at];
}

static void mix_sha256(uint64_t *words, const uint8_t *block) {
    uint32_t data[64];
    uint32_t a = (uint32_t)words[0], b = (uint32_t)words[1], c = (uint32_t)words[2], d = (uint32_t)words[3];
    uint32_t e = (uint32_t)words[4], f = (uint32_t)words[5], g = (uint32_t)words[6], h = (uint32_t)words[7];
    for (int at = 0; at < 16; ++at) data[at] = (uint32_t)read_word(block + 4 * at, 4);
    for (int at = 16; at < 64; ++at) {
        uint32_t early = data[at - 15], late = data[at - 2];
        data[at] = data[at - 16] + data[at - 7] + (right(early, 7) ^ right(early, 18) ^ early >> 3) +
                   (right(late, 17) ^ right(late, 19) ^ late >> 10);
    }
    for (int round = 0; round < 64; ++round) {
        uint32_t first = h + (right(e, 6) ^ right(e, 11) ^ right(e, 25)) + ((e & f) ^ (~e & g)) +
                         (uint32_t)(ROUNDS[round] >> 32) + data[round];
        uint32_t second = (right(a, 2) ^ right(a, 13) ^ right(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
        h = g, g = f, f = e, e = d + first, d = c, c = b, b = a, a = first + second;
    }
    uint32_t mixed[8] = {a, b, c, d, e, f, g, h};
    for (int at = 0; at < 8; ++at) words[at] = (uint32_t)words[at] + mixed[at];
}

static void mix_sha512(uint64_t *words, const uint8_t *block) {
    uint64_t data[80];
    uint64_t a = words[0], b = words[1], c = words[2], d = words[3];
    uint64_t e = words[4], f = words[5], g = words[6], h = words[7];
    for (int at = 0; at < 16; ++at) data[at] = read_word(block + 8 * at, 8);
    for (int at = 16; at < 80; ++at) {
        uint64_t early = data[at - 15], late = data[at - 2];
        data[at] = data[at - 16] + data[at - 7] + (right_wide(early, 1) ^ right_wide(early, 8) ^ early >> 7) +
                   (right_wide(late, 19) ^ right_wide(late, 61) ^ late >> 6);
    }
    for (int round = 0; round < 80; ++round) {
        uint64_t first = h + (right_wide(e, 14) ^ right_wide(e, 18) ^ right_wide(e, 41)) + ((e & f) ^ (~e & g)) +
                         ROUNDS[round] + data[round];
        uint64_t second = (right_wide(a, 28) ^ right_wide(a, 34) ^ right_wide(a, 39)) + ((a & b) ^ (a & c) ^ (b & c));
        h = g, g = f, f = e, e = d + first, d = c, c = b, b = a, a = first + second;
    }
    uint64_t mixed[8] = {a, b, c, d, e, f, g, h};
    for (int at = 0; at < 8; ++at) words[at] += mixed[at];
}

static size_t block_size(const state *used) {
    return used->kind == SHA512 ? 128 : 64;
}

static void begin(state *made, int32_t kind) {
    made->kind = kind;
    made->length = 0;
    for (int at = 0; at < 8; ++at) {
        made->words[at] = kind == SHA512 ? START[at] : kind == SHA256 ? START[at] >> 32 : at < 5 ? OLD_START[at] : 0;
    }
}

static void add(state *used, const uint8_t *data, uint64_t size) {
    static void (*const MIX[])(uint64_t *, const uint8_t *) = {mix_md5, mix_sha1, mix_sha256, mix_sha512};
    size_t block = block_size(used);
    size_t waiting = used->length % block;
    used->length += size;
    if (waiting > 0 && size >= block - waiting) {
        memcpy(used->block + waiting, data, block - waiting);
        MIX[used->kind](used->words, used->block);
        data += block - waiting;
        size -= block - waiting;
        waiting = 0;
    }
    if (waiting == 0) {
        for (; size >= block; data += block, size -= block) MIX[used->kind](used->words, data);
    }
    if (size > 0) memcpy(used->block + waiting, data, size);
}

/* Write the digest. The state is of no use after it. */
static void finish(state *used, uint8_t *digest) {
    size_t block = block_size(used);
    size_t room = block / 8; /* for the length in bits, at the end of the last block */
    uint64_t length = used->length;
    uint8_t rest[2 * 128];
    size_t size = block - length % block;
    if (size < 1 + room) size += block;
    rest[0] = 0x80;
    memset(rest + 1, 0, size - 1);
    int word = used->kind == SHA512 ? 8 : 4;
    for (int at = 0; at < 9; ++at) {
        /* The length has 61 bits of bytes, so 64 of bits need 67. */
        uint8_t part = at == 8 ? (uint8_t)(length >> 61) : (uint8_t)(length << 3 >> 8 * at);
        if (at == 8 && room == 8) break; /* These lengths wrap, as their RFCs say. */
        rest[used->kind == MD5 ? size - 8 + (size_t)at : size - 1 - (size_t)at] = part;
    }
    add(used, rest, size);
    for (int at = 0; at < DIGEST_SIZE[used->kind]; ++at) {
        int place = used->kind == MD5 ? at % word : word - 1 - at % word;
        digest[at] = (uint8_t)(used->words[at / word] >> 8 * place);
    }
}

static sigil_list *bytes_list(const uint8_t *bytes, size_t size, const sigil_type_ops *byte_ops) {
    sigil_list *made = sigil_list_new(byte_ops, bytes, size);
    if (made == NULL) sigil_abort_oom();
    return made;
}

/* One block of a digest, with the mark and the length of the data. */
static void one_block(uint8_t block[64], const uint8_t *data, uint64_t length, uint64_t total) {
    if (length > 0) memcpy(block, data, (size_t)length);
    block[length] = 0x80;
    memset(block + length + 1, 0, (size_t)(55 - length));
    uint64_t bits = total * 8;
    for (int at = 0; at < 8; ++at) block[56 + at] = (uint8_t)(bits >> (56 - 8 * at));
}

static void words_to_bytes(const uint64_t *words, int count, uint8_t *digest) {
    for (int at = 0; at < count; ++at) digest[at] = (uint8_t)(words[at / 4] >> (8 * (3 - at % 4)));
}

sigil_list *sigil_digest_of(int32_t kind, const sigil_list *data, const sigil_type_ops *byte_ops) {
    uint8_t digest[64];
    /* A short text is one block: no state, no second copy of the padding. */
    if (kind == SHA256 && data->length <= 55) {
        uint8_t block[64];
        one_block(block, data->data, data->length, data->length);
        uint64_t words[8];
        for (int at = 0; at < 8; ++at) words[at] = START[at] >> 32;
        mix_sha256(words, block);
        words_to_bytes(words, 32, digest);
        return bytes_list(digest, 32, byte_ops);
    }
    if (kind == SHA1 && data->length <= 55) {
        uint8_t block[64];
        one_block(block, data->data, data->length, data->length);
        uint64_t words[5];
        for (int at = 0; at < 5; ++at) words[at] = OLD_START[at];
        mix_sha1(words, block);
        words_to_bytes(words, 20, digest);
        return bytes_list(digest, 20, byte_ops);
    }
    state used;
    begin(&used, kind);
    add(&used, data->data, data->length);
    finish(&used, digest);
    return bytes_list(digest, DIGEST_SIZE[kind], byte_ops);
}

/* RFC 2104 */
sigil_list *sigil_digest_hmac_sha256(const sigil_list *key, const sigil_list *data, const sigil_type_ops *byte_ops) {
    state used;
    uint8_t digest[32], block[64] = {0};
    /* For a key of at most one block and a short text, hash two blocks directly. */
    if (key->length <= sizeof(block) && data->length <= 55) {
        uint8_t pad[64], inner_block[64], outer_block[64];
        uint64_t words[8];
        if (key->length > 0) memcpy(block, key->data, (size_t)key->length);
        for (int at = 0; at < 64; ++at) pad[at] = block[at] ^ 0x36;
        for (int at = 0; at < 8; ++at) words[at] = START[at] >> 32;
        mix_sha256(words, pad);
        if (data->length > 0) memcpy(inner_block, data->data, (size_t)data->length);
        inner_block[data->length] = 0x80;
        memset(inner_block + data->length + 1, 0, (size_t)(55 - data->length));
        uint64_t bits = (64 + data->length) * 8;
        for (int at = 0; at < 8; ++at) inner_block[56 + at] = (uint8_t)(bits >> (56 - 8 * at));
        mix_sha256(words, inner_block);
        words_to_bytes(words, 32, digest);
        for (int at = 0; at < 64; ++at) pad[at] = block[at] ^ 0x5c;
        for (int at = 0; at < 8; ++at) words[at] = START[at] >> 32;
        mix_sha256(words, pad);
        memcpy(outer_block, digest, 32);
        outer_block[32] = 0x80;
        memset(outer_block + 33, 0, 55 - 32);
        bits = (64 + 32) * 8;
        for (int at = 0; at < 8; ++at) outer_block[56 + at] = (uint8_t)(bits >> (56 - 8 * at));
        mix_sha256(words, outer_block);
        words_to_bytes(words, 32, digest);
        return bytes_list(digest, 32, byte_ops);
    }
    begin(&used, SHA256);
    if (key->length > sizeof(block)) {
        add(&used, key->data, key->length);
        finish(&used, block);
        begin(&used, SHA256);
    } else if (key->length > 0) {
        memcpy(block, key->data, key->length);
    }
    for (size_t at = 0; at < sizeof(block); ++at) block[at] ^= 0x36;
    add(&used, block, sizeof(block));
    add(&used, data->data, data->length);
    finish(&used, digest);
    for (size_t at = 0; at < sizeof(block); ++at) block[at] ^= 0x36 ^ 0x5c;
    begin(&used, SHA256);
    add(&used, block, sizeof(block));
    add(&used, digest, sizeof(digest));
    finish(&used, digest);
    return bytes_list(digest, sizeof(digest), byte_ops);
}

/* The time depends on the length and not on the place of a difference, so it tells nobody how much of a guess was
 * right. `volatile` keeps the compiler from an early end. */
uint8_t sigil_digest_same(const sigil_list *first, const sigil_list *second) {
    if (first->length != second->length) return 0;
    volatile uint8_t difference = 0;
    for (uint64_t at = 0; at < first->length; ++at) difference |= first->data[at] ^ second->data[at];
    return difference == 0;
}

/* The CRC-32 of ZIP, gzip and Ethernet: the table of the reversed polynomial 0xedb88320. */
static const uint32_t CRC32_TABLE[256] = {
    0x00000000u, 0x77073096u, 0xee0e612cu, 0x990951bau, 0x076dc419u, 0x706af48fu, 0xe963a535u, 0x9e6495a3u,
    0x0edb8832u, 0x79dcb8a4u, 0xe0d5e91eu, 0x97d2d988u, 0x09b64c2bu, 0x7eb17cbdu, 0xe7b82d07u, 0x90bf1d91u,
    0x1db71064u, 0x6ab020f2u, 0xf3b97148u, 0x84be41deu, 0x1adad47du, 0x6ddde4ebu, 0xf4d4b551u, 0x83d385c7u,
    0x136c9856u, 0x646ba8c0u, 0xfd62f97au, 0x8a65c9ecu, 0x14015c4fu, 0x63066cd9u, 0xfa0f3d63u, 0x8d080df5u,
    0x3b6e20c8u, 0x4c69105eu, 0xd56041e4u, 0xa2677172u, 0x3c03e4d1u, 0x4b04d447u, 0xd20d85fdu, 0xa50ab56bu,
    0x35b5a8fau, 0x42b2986cu, 0xdbbbc9d6u, 0xacbcf940u, 0x32d86ce3u, 0x45df5c75u, 0xdcd60dcfu, 0xabd13d59u,
    0x26d930acu, 0x51de003au, 0xc8d75180u, 0xbfd06116u, 0x21b4f4b5u, 0x56b3c423u, 0xcfba9599u, 0xb8bda50fu,
    0x2802b89eu, 0x5f058808u, 0xc60cd9b2u, 0xb10be924u, 0x2f6f7c87u, 0x58684c11u, 0xc1611dabu, 0xb6662d3du,
    0x76dc4190u, 0x01db7106u, 0x98d220bcu, 0xefd5102au, 0x71b18589u, 0x06b6b51fu, 0x9fbfe4a5u, 0xe8b8d433u,
    0x7807c9a2u, 0x0f00f934u, 0x9609a88eu, 0xe10e9818u, 0x7f6a0dbbu, 0x086d3d2du, 0x91646c97u, 0xe6635c01u,
    0x6b6b51f4u, 0x1c6c6162u, 0x856530d8u, 0xf262004eu, 0x6c0695edu, 0x1b01a57bu, 0x8208f4c1u, 0xf50fc457u,
    0x65b0d9c6u, 0x12b7e950u, 0x8bbeb8eau, 0xfcb9887cu, 0x62dd1ddfu, 0x15da2d49u, 0x8cd37cf3u, 0xfbd44c65u,
    0x4db26158u, 0x3ab551ceu, 0xa3bc0074u, 0xd4bb30e2u, 0x4adfa541u, 0x3dd895d7u, 0xa4d1c46du, 0xd3d6f4fbu,
    0x4369e96au, 0x346ed9fcu, 0xad678846u, 0xda60b8d0u, 0x44042d73u, 0x33031de5u, 0xaa0a4c5fu, 0xdd0d7cc9u,
    0x5005713cu, 0x270241aau, 0xbe0b1010u, 0xc90c2086u, 0x5768b525u, 0x206f85b3u, 0xb966d409u, 0xce61e49fu,
    0x5edef90eu, 0x29d9c998u, 0xb0d09822u, 0xc7d7a8b4u, 0x59b33d17u, 0x2eb40d81u, 0xb7bd5c3bu, 0xc0ba6cadu,
    0xedb88320u, 0x9abfb3b6u, 0x03b6e20cu, 0x74b1d29au, 0xead54739u, 0x9dd277afu, 0x04db2615u, 0x73dc1683u,
    0xe3630b12u, 0x94643b84u, 0x0d6d6a3eu, 0x7a6a5aa8u, 0xe40ecf0bu, 0x9309ff9du, 0x0a00ae27u, 0x7d079eb1u,
    0xf00f9344u, 0x8708a3d2u, 0x1e01f268u, 0x6906c2feu, 0xf762575du, 0x806567cbu, 0x196c3671u, 0x6e6b06e7u,
    0xfed41b76u, 0x89d32be0u, 0x10da7a5au, 0x67dd4accu, 0xf9b9df6fu, 0x8ebeeff9u, 0x17b7be43u, 0x60b08ed5u,
    0xd6d6a3e8u, 0xa1d1937eu, 0x38d8c2c4u, 0x4fdff252u, 0xd1bb67f1u, 0xa6bc5767u, 0x3fb506ddu, 0x48b2364bu,
    0xd80d2bdau, 0xaf0a1b4cu, 0x36034af6u, 0x41047a60u, 0xdf60efc3u, 0xa867df55u, 0x316e8eefu, 0x4669be79u,
    0xcb61b38cu, 0xbc66831au, 0x256fd2a0u, 0x5268e236u, 0xcc0c7795u, 0xbb0b4703u, 0x220216b9u, 0x5505262fu,
    0xc5ba3bbeu, 0xb2bd0b28u, 0x2bb45a92u, 0x5cb36a04u, 0xc2d7ffa7u, 0xb5d0cf31u, 0x2cd99e8bu, 0x5bdeae1du,
    0x9b64c2b0u, 0xec63f226u, 0x756aa39cu, 0x026d930au, 0x9c0906a9u, 0xeb0e363fu, 0x72076785u, 0x05005713u,
    0x95bf4a82u, 0xe2b87a14u, 0x7bb12baeu, 0x0cb61b38u, 0x92d28e9bu, 0xe5d5be0du, 0x7cdcefb7u, 0x0bdbdf21u,
    0x86d3d2d4u, 0xf1d4e242u, 0x68ddb3f8u, 0x1fda836eu, 0x81be16cdu, 0xf6b9265bu, 0x6fb077e1u, 0x18b74777u,
    0x88085ae6u, 0xff0f6a70u, 0x66063bcau, 0x11010b5cu, 0x8f659effu, 0xf862ae69u, 0x616bffd3u, 0x166ccf45u,
    0xa00ae278u, 0xd70dd2eeu, 0x4e048354u, 0x3903b3c2u, 0xa7672661u, 0xd06016f7u, 0x4969474du, 0x3e6e77dbu,
    0xaed16a4au, 0xd9d65adcu, 0x40df0b66u, 0x37d83bf0u, 0xa9bcae53u, 0xdebb9ec5u, 0x47b2cf7fu, 0x30b5ffe9u,
    0xbdbdf21cu, 0xcabac28au, 0x53b39330u, 0x24b4a3a6u, 0xbad03605u, 0xcdd70693u, 0x54de5729u, 0x23d967bfu,
    0xb3667a2eu, 0xc4614ab8u, 0x5d681b02u, 0x2a6f2b94u, 0xb40bbe37u, 0xc30c8ea1u, 0x5a05df1bu, 0x2d02ef8du,
};

int64_t sigil_digest_crc32(const sigil_list *data) {
    uint32_t sum = UINT32_MAX;
    const uint8_t *bytes = data->data;
    uint64_t length = data->length;
    for (uint64_t at = 0; at < length; ++at) sum = sum >> 8 ^ CRC32_TABLE[(sum ^ bytes[at]) & 0xff];
    return ~sum;
}

/* Data in pieces */

state *sigil_digest_state_new(int32_t kind) {
    state *made = allocate(sizeof(*made));
    made->refcount = 1;
    begin(made, kind);
    return made;
}

void sigil_digest_state_retain(state *kept) {
    if (kept != NULL) kept->refcount++;
}

void sigil_digest_state_release(state *dropped) {
    if (dropped != NULL && --dropped->refcount == 0) free(dropped);
}

void sigil_digest_add(state *used, const sigil_list *data) {
    add(used, data->data, data->length);
}

sigil_list *sigil_digest_finish(state *used, const sigil_type_ops *byte_ops) {
    uint8_t digest[64];
    finish(used, digest);
    return bytes_list(digest, DIGEST_SIZE[used->kind], byte_ops);
}
