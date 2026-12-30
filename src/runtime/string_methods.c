#include "containers_internal.h"
#include "unicode.h"

#include <fenv.h>
#include <float.h>
#include <math.h>

/* The methods of a text that build a changed copy: another case, a part, or more characters. */

/* A byte in each of the eight places of a word. */
#define EACH(byte) ((byte) * 0x0101010101010101ULL)

static uint64_t ascii_length(const uint8_t *bytes, uint64_t length) {
    uint64_t index = 0;
    for (; length - index >= 8; index += 8) {
        uint64_t word;
        memcpy(&word, bytes + index, 8);
        if ((word & EACH(0x80)) != 0) break;
    }
    while (index < length && bytes[index] < 0x80) ++index;
    return index;
}

/* Copy bytes of ASCII, with the 26 letters from `first` on in the other case. */
static void map_ascii(uint8_t *out, const uint8_t *bytes, uint64_t length, uint8_t first) {
    for (uint64_t index = 0; index < length; index += 8) {
        size_t size = length - index < 8 ? (size_t)(length - index) : 8;
        uint64_t word = 0;
        memcpy(&word, bytes + index, size);
        /* No sum passes 0xFF. The highest bit of a byte tells whether it is at least `first`, and past the last one. */
        uint64_t reached = word + EACH((uint64_t)(0x80 - first));
        uint64_t passed = word + EACH((uint64_t)(0x80 - first - 26));
        word ^= (reached & ~passed & EACH(0x80)) >> 2;
        memcpy(out + index, &word, size);
    }
}

/* Whether the `Σ` between `before` and `after` is the last letter of a word, which has a form of its own. */
static int ends_word(const sigil_string *value, uint64_t before, uint64_t after) {
    uint32_t scalar = 0;
    int cased = 0;
    while (before != 0) {
        before = sigil_string_previous_scalar(value, before, &scalar);
        if (sigil_char_is_case_ignorable(scalar)) continue;
        cased = sigil_char_is_cased(scalar);
        break;
    }
    if (!cased) return 0;
    while ((after = sigil_string_next_scalar(value, after, &scalar)) != 0) {
        if (!sigil_char_is_case_ignorable(scalar)) return !sigil_char_is_cased(scalar);
    }
    return 1;
}

static sigil_string *mapped_case(const sigil_string *value, uint8_t first, int upper) {
    uint64_t length = value->byte_length;
    uint64_t offset = ascii_length(value->bytes, length);
    if (offset == length) {
        sigil_string *result = sigil_string_unwritten(length, length);
        map_ascii(result->bytes, value->bytes, length, first);
        return result;
    }
    /* No mapping has more than three times the bytes; make_tables.py checks it. */
    if (length > SIZE_MAX / 3) sigil_abort_oom();
    /* Most texts fit here: mapping them takes no heap memory of its own. */
    uint8_t small[512];
    uint8_t *bytes = length * 3 <= sizeof small ? small : malloc((size_t)length * 3);
    if (bytes == NULL) sigil_abort_oom();
    map_ascii(bytes, value->bytes, offset, first);
    uint8_t *out = bytes + offset;
    uint64_t scalars = offset;
    while (offset < length) {
        uint32_t scalar = value->bytes[offset];
        if (scalar < 0x80) {
            uint64_t size = ascii_length(value->bytes + offset, length - offset);
            map_ascii(out, value->bytes + offset, size, first);
            out += size;
            offset += size;
            scalars += size;
            continue;
        }
        uint64_t next = sigil_string_next_scalar(value, offset, &scalar);
        uint32_t mapped[3];
        int count = upper ? sigil_char_upper(scalar, mapped) : sigil_char_lower(scalar, mapped);
        if (!upper && scalar == 0x3A3 && ends_word(value, offset, next)) mapped[0] = 0x3C2;
        for (int index = 0; index < count; ++index) out = sigil_utf8_write(out, mapped[index]);
        scalars += (uint64_t)count;
        offset = next;
    }
    sigil_string *result = sigil_string_unwritten((uint64_t)(out - bytes), scalars);
    memcpy(result->bytes, bytes, (size_t)(out - bytes));
    if (bytes != small) free(bytes);
    return result;
}

sigil_string *sigil_string_lower(const sigil_string *value) { return mapped_case(value, 'A', 0); }

sigil_string *sigil_string_upper(const sigil_string *value) { return mapped_case(value, 'a', 1); }

static sigil_string *char_text(const uint32_t mapped[3], int count) {
    uint8_t bytes[12];
    uint8_t *end = bytes;
    for (int index = 0; index < count; ++index) end = sigil_utf8_write(end, mapped[index]);
    return sigil_string_new(bytes, (uint64_t)(end - bytes), (uint64_t)count);
}

sigil_string *sigil_char_lower_text(uint32_t scalar) {
    uint32_t mapped[3];
    int count = sigil_char_lower(scalar, mapped);
    return char_text(mapped, count);
}

sigil_string *sigil_char_upper_text(uint32_t scalar) {
    uint32_t mapped[3];
    int count = sigil_char_upper(scalar, mapped);
    return char_text(mapped, count);
}

/* The byte where a character starts, counted from the one at `offset`. */
static uint64_t skip_scalars(const sigil_string *value, uint64_t offset, uint64_t count) {
    if (value->byte_length == value->scalar_length) return offset + count;
    for (; count != 0; --count) {
        do ++offset;
        while (offset < value->byte_length && (value->bytes[offset] & 0xC0) == 0x80);
    }
    return offset;
}

/* A position in the text: one below zero counts from the end. */
static uint64_t position(int64_t index, uint64_t length) {
    if (index < 0) index = index < -(int64_t)length ? 0 : index + (int64_t)length;
    return (uint64_t)index > length ? length : (uint64_t)index;
}

sigil_string *sigil_string_slice(const sigil_string *value, int64_t start, int64_t end) {
    uint64_t first = position(start, value->scalar_length);
    uint64_t last = position(end, value->scalar_length);
    if (first >= last) return sigil_string_new(NULL, 0, 0);
    uint64_t from = skip_scalars(value, 0, first);
    uint64_t to = last == value->scalar_length ? value->byte_length : skip_scalars(value, from, last - first);
    return sigil_string_new(value->bytes + from, to - from, last - first);
}

/* Fill `length` bytes with copies of the `size` bytes at their start. */
static void spread(uint8_t *bytes, uint64_t size, uint64_t length) {
    while (size < length) {
        uint64_t part = size < length - size ? size : length - size;
        memcpy(bytes + size, bytes, (size_t)part);
        size += part;
    }
}

sigil_string *sigil_string_repeat(const sigil_string *value, int64_t count) {
    if (count < 0) return NULL;
    uint64_t size = value->byte_length;
    if (size == 0 || count == 0) return sigil_string_new(NULL, 0, 0);
    if ((uint64_t)count > SIZE_MAX / size) sigil_abort_oom();
    sigil_string *result = sigil_string_unwritten(size * (uint64_t)count, value->scalar_length * (uint64_t)count);
    memcpy(result->bytes, value->bytes, (size_t)size);
    spread(result->bytes, size, result->byte_length);
    return result;
}

static sigil_string *padded(sigil_string *value, int64_t width, uint32_t fill, int at_start) {
    if (width < 0) return NULL;
    uint64_t missing = (uint64_t)width > value->scalar_length ? (uint64_t)width - value->scalar_length : 0;
    if (missing == 0) {
        sigil_string_retain(value);
        return value;
    }
    uint8_t unit[4];
    uint64_t size = (uint64_t)(sigil_utf8_write(unit, fill) - unit);
    if (missing > (SIZE_MAX - value->byte_length) / size) sigil_abort_oom();
    sigil_string *result = sigil_string_unwritten(missing * size + value->byte_length, (uint64_t)width);
    uint8_t *filled = result->bytes + (at_start ? 0 : value->byte_length);
    memcpy(filled, unit, (size_t)size);
    spread(filled, size, missing * size);
    if (value->byte_length != 0) {
        memcpy(result->bytes + (at_start ? missing * size : 0), value->bytes, (size_t)value->byte_length);
    }
    return result;
}

sigil_string *sigil_string_pad_start(sigil_string *value, int64_t width, uint32_t fill) {
    return padded(value, width, fill, 1);
}

sigil_string *sigil_string_pad_end(sigil_string *value, int64_t width, uint32_t fill) {
    return padded(value, width, fill, 0);
}

/* The scaled value of a finite float: the value is exactly m * 2^e, and the scaled value m * 10^d * 2^e is a
 * division with a remainder, in integers of 128 bits. The remainder decides the rounding, the same way printf
 * rounds the exact value. When the numbers do not fit, the printf remains. */
#if defined(__SIZEOF_INT128__) && FLT_RADIX == 2 && DBL_MANT_DIG == 53 && DBL_MAX_EXP == 1024
static int fixed_scaled(double value, int64_t decimals, uint64_t *out) {
    if (decimals < 0 || decimals > 19) return 0;
    uint64_t bits;
    memcpy(&bits, &value, sizeof bits);
    uint64_t fraction = bits & 0xFFFFFFFFFFFFFull;
    int biased = (int)(bits >> 52 & 0x7FF);
    if (biased == 0x7FF) return 0; /* not finite */
    uint64_t mantissa;
    int exponent;
    if (biased == 0) {
        if (fraction == 0) {
            *out = 0;
            return 1;
        }
        mantissa = fraction; /* a subnormal has no hidden bit */
        exponent = -1074;
    } else {
        mantissa = fraction | (1ull << 52);
        exponent = biased - 1075;
    }
    unsigned __int128 power = 1;
    for (int64_t index = 0; index < decimals; ++index) power *= 10;
    unsigned __int128 numerator = (unsigned __int128)mantissa * power;
    unsigned __int128 scaled;
    if (exponent == 0) {
        scaled = numerator;
    } else if (exponent > 0) {
        if (exponent >= 128 || (numerator >> (128 - exponent)) != 0) return 0;
        scaled = numerator << exponent;
    } else {
        int shift = -exponent;
        if (shift >= 128) {
            scaled = 0; /* the value is smaller than one decimal */
        } else {
            scaled = numerator >> shift;
            unsigned __int128 remainder = numerator - (scaled << shift);
            unsigned __int128 half = (unsigned __int128)1 << (shift - 1);
            if (remainder > half || (remainder == half && (scaled & 1) != 0)) ++scaled;
        }
    }
    if (scaled >> 64) return 0; /* too many digits for the text */
    *out = (uint64_t)scaled;
    return 1;
}

/* Fill the buffer backwards to share the digit loop for both parts. */
static int fixed_text(double value, int64_t decimals, char *out) {
    uint64_t scaled;
    if (!fixed_scaled(value, decimals, &scaled)) return -1;
    char digits[24];
    char *const end = digits + sizeof digits;
    char *start = end;
    for (int64_t index = 0; index < decimals; ++index) {
        *--start = (char)('0' + scaled % 10);
        scaled /= 10;
    }
    if (decimals != 0) *--start = '.';
    do {
        *--start = (char)('0' + scaled % 10);
        scaled /= 10;
    } while (scaled != 0);
    if (signbit(value)) *--start = '-';
    size_t length = (size_t)(end - start);
    memcpy(out, start, length);
    return (int)length;
}
#endif

/* A float with a fixed number of digits after the point, or NULL when there cannot be so many. printf rounds the
 * exact value, but takes the point from the locale, which a C library of the program can change. */
sigil_string *sigil_float_fixed(double value, int64_t decimals) {
    char text[512]; /* The largest float has 309 digits before the point. */
    if (decimals < 0 || decimals > 100) return NULL;
    int finite = isfinite(value);
    int length = -1;
#if defined(__SIZEOF_INT128__) && FLT_RADIX == 2 && DBL_MANT_DIG == 53 && DBL_MAX_EXP == 1024
    /* Honor rounding modes selected by C callers as the snprintf path does. */
    if (finite && sizeof(double) == sizeof(uint64_t) && fegetround() == FE_TONEAREST) {
        length = fixed_text(value, decimals, text);
    }
#endif
    if (length < 0) {
        length = finite ? snprintf(text, sizeof text, "%.*f", (int)decimals, value) : sigil_float_text(text, value, 0);
        int whole = text[0] == '-';
        while (text[whole] >= '0' && text[whole] <= '9') ++whole;
        if (finite && decimals != 0) {
            text[whole] = '.';
            memmove(text + whole + 1, text + length - decimals, (size_t)decimals);
            length = whole + 1 + (int)decimals;
        }
    }
    return sigil_string_new((const uint8_t *)text, (uint64_t)length, (uint64_t)length);
}
