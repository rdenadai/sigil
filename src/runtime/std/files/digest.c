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
    uint8_t rest[2 * 128] = {0x80};
    size_t size = block - length % block;
    if (size < 1 + room) size += block;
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

sigil_list *sigil_digest_of(int32_t kind, const sigil_list *data, const sigil_type_ops *byte_ops) {
    state used;
    uint8_t digest[64];
    begin(&used, kind);
    add(&used, data->data, data->length);
    finish(&used, digest);
    return bytes_list(digest, DIGEST_SIZE[kind], byte_ops);
}

/* RFC 2104 */
sigil_list *sigil_digest_hmac_sha256(const sigil_list *key, const sigil_list *data, const sigil_type_ops *byte_ops) {
    state used;
    uint8_t digest[32], block[64] = {0};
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

/* The CRC-32 of ZIP, gzip and Ethernet */
int64_t sigil_digest_crc32(const sigil_list *data) {
    uint32_t table[256];
    for (uint32_t byte = 0; byte < 256; ++byte) {
        table[byte] = byte;
        for (int bit = 0; bit < 8; ++bit) table[byte] = table[byte] >> 1 ^ (table[byte] & 1 ? 0xedb88320 : 0);
    }
    uint32_t sum = UINT32_MAX;
    for (uint64_t at = 0; at < data->length; ++at) sum = sum >> 8 ^ table[(sum ^ data->data[at]) & 0xff];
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
