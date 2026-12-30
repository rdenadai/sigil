#include "unicode.h"

#include <stddef.h>

#include "unicode/tables.h"

#define COUNT(table) (sizeof(table) / sizeof((table)[0]))

static uint8_t is_in(const unicode_range *ranges, size_t count, uint32_t scalar) {
    size_t low = 0;
    while (low < count) {
        size_t middle = low + (count - low) / 2;
        if (scalar > ranges[middle].last) low = middle + 1;
        else if (scalar < ranges[middle].first) count = middle;
        else return 1;
    }
    return 0;
}

uint8_t sigil_char_is_letter(uint32_t scalar) {
    if (scalar < 0x80) return (scalar | 0x20) - 'a' < 26;
    /* The letters of Latin-1, which carry most of the accented text, need no search. */
    if (scalar < 0x100) {
        if (scalar >= 0xC0 && scalar <= 0xD6) return 1;
        if (scalar >= 0xD8 && scalar <= 0xF6) return 1;
        if (scalar >= 0xF8) return 1;
        return scalar == 0xAA || scalar == 0xB5 || scalar == 0xBA;
    }
    return is_in(ALPHABETIC, COUNT(ALPHABETIC), scalar);
}

uint8_t sigil_char_is_digit(uint32_t scalar) { return scalar - '0' < 10; }

uint8_t sigil_char_is_space(uint32_t scalar) {
    return (scalar >= 0x09 && scalar <= 0x0D) || scalar == 0x20 || scalar == 0x85 || scalar == 0xA0 ||
           scalar == 0x1680 || (scalar >= 0x2000 && scalar <= 0x200A) || scalar == 0x2028 || scalar == 0x2029 ||
           scalar == 0x202F || scalar == 0x205F || scalar == 0x3000;
}

uint8_t sigil_char_is_cased(uint32_t scalar) { return is_in(CASED, COUNT(CASED), scalar); }

uint8_t sigil_char_is_case_ignorable(uint32_t scalar) {
    return is_in(CASE_IGNORABLE, COUNT(CASE_IGNORABLE), scalar);
}

static int map_case(uint32_t scalar, uint32_t mapped[3], const case_run *runs, size_t count,
                    const uint32_t (*longer)[3]) {
    size_t low = 0;
    mapped[0] = scalar;
    while (low < count) {
        size_t middle = low + (count - low) / 2;
        const case_run *run = &runs[middle];
        if (scalar > run->last) low = middle + 1;
        else if (scalar < run->first) count = middle;
        else if (run->step == 0) {
            const uint32_t *text = longer[run->distance];
            for (int index = 0; index < 3; ++index) mapped[index] = text[index];
            return text[2] == 0 ? 2 : 3;
        } else {
            if ((scalar - run->first) % run->step == 0) mapped[0] = scalar + (uint32_t)run->distance;
            return 1;
        }
    }
    return 1;
}

int sigil_char_lower(uint32_t scalar, uint32_t mapped[3]) {
    return map_case(scalar, mapped, LOWER, COUNT(LOWER), LONGER_LOWER);
}

int sigil_char_upper(uint32_t scalar, uint32_t mapped[3]) {
    return map_case(scalar, mapped, UPPER, COUNT(UPPER), LONGER_UPPER);
}
