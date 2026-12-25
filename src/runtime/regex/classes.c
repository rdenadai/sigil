#include "pattern.h"

#include <stdlib.h>
#include <string.h>

#include "../unicode.h"
#include "../unicode/categories.h"

static uint32_t category_bit(uint32_t scalar) {
    size_t low = 0, high = sizeof(CATEGORY_RUNS) / sizeof(CATEGORY_RUNS[0]);
    while (high - low > 1) {
        size_t middle = low + (high - low) / 2;
        if (CATEGORY_RUNS[middle] >> 5 <= scalar) low = middle;
        else high = middle;
    }
    return 1u << (CATEGORY_RUNS[low] & 31);
}

int32_t sigil_regex_categories(const uint8_t *name, uint64_t length) {
    int32_t bits = 0;
    if (length != 1 && length != 2) return 0;
    for (int index = 0; index < CATEGORY_COUNT; ++index) {
        if (memcmp(CATEGORY_NAMES[index], name, length) == 0) bits |= 1 << index;
    }
    return bits;
}

int sigil_regex_is_word(uint32_t scalar) {
    if (scalar < 128) return sigil_char_is_letter(scalar) || sigil_char_is_digit(scalar) || scalar == '_';
    return sigil_char_is_letter(scalar) || (category_bit(scalar) & (CATEGORY_MARKS | CATEGORY_DIGITS)) != 0;
}

uint32_t sigil_regex_next_case(uint32_t scalar) {
    size_t low = 0, high = sizeof(CASE_CIRCLES) / sizeof(CASE_CIRCLES[0]);
    while (low < high) {
        size_t middle = low + (high - low) / 2;
        if (CASE_CIRCLES[middle][0] == scalar) return CASE_CIRCLES[middle][1];
        if (CASE_CIRCLES[middle][0] < scalar) low = middle + 1;
        else high = middle;
    }
    uint32_t mapped[3];
    if (sigil_char_lower(scalar, mapped) == 1 && mapped[0] != scalar) return mapped[0];
    return sigil_char_upper(scalar, mapped) == 1 ? mapped[0] : scalar;
}

static int listed(const int32_t *cells, uint32_t scalar) {
    int32_t flags = cells[CLASS_FLAGS];
    const int32_t *ranges = cells + CLASS_RANGES;
    int32_t low = 0, high = cells[CLASS_COUNT];
    while (low < high) {
        int32_t middle = low + (high - low) / 2;
        if ((int32_t)scalar > ranges[2 * middle + 1]) low = middle + 1;
        else if ((int32_t)scalar < ranges[2 * middle]) high = middle;
        else return 1;
    }
    if ((flags & (CLASS_WORD | CLASS_NO_WORD)) != 0 &&
        (flags & (sigil_regex_is_word(scalar) ? CLASS_WORD : CLASS_NO_WORD)) != 0) {
        return 1;
    }
    if ((flags & (sigil_char_is_space(scalar) ? CLASS_SPACE : CLASS_NO_SPACE)) != 0) return 1;
    return cells[CLASS_CATEGORIES] != 0 && ((uint32_t)cells[CLASS_CATEGORIES] & category_bit(scalar)) != 0;
}

int sigil_regex_class_has_wide(const int32_t *cells, uint32_t scalar) {
    int found = listed(cells, scalar);
    if (!found && (cells[CLASS_FLAGS] & CLASS_ANY_CASE) != 0) {
        uint32_t other = sigil_regex_next_case(scalar);
        for (; !found && other != scalar; other = sigil_regex_next_case(other)) found = listed(cells, other);
    }
    return found != ((cells[CLASS_FLAGS] & CLASS_NEGATED) != 0);
}

static int by_start(const void *left, const void *right) {
    int32_t first = *(const int32_t *)left, second = *(const int32_t *)right;
    return (first > second) - (first < second);
}

void sigil_regex_finish_class(int32_t *cells) {
    int32_t *ranges = cells + CLASS_RANGES;
    int32_t count = cells[CLASS_COUNT], kept = 0;
    qsort(ranges, (size_t)count, 2 * sizeof(int32_t), by_start);
    for (int32_t index = 0; index < count; ++index) {
        int32_t first = ranges[2 * index], last = ranges[2 * index + 1];
        if (kept > 0 && first <= ranges[2 * kept - 1]) {
            if (last > ranges[2 * kept - 1]) ranges[2 * kept - 1] = last;
            continue;
        }
        ranges[2 * kept] = first;
        ranges[2 * kept + 1] = last;
        ++kept;
    }
    cells[CLASS_COUNT] = kept;
    uint32_t ascii[4] = {0};
    for (uint32_t scalar = 0; scalar < 128; ++scalar) {
        if (sigil_regex_class_has_wide(cells, scalar)) ascii[scalar / 32] |= 1u << (scalar % 32);
    }
    memcpy(cells + CLASS_ASCII, ascii, sizeof(ascii));
}
