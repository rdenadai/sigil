#ifndef SIGIL_REGEX_PATTERN_H
#define SIGIL_REGEX_PATTERN_H

#include "../containers_internal.h"

/* A compiled pattern is a list[int32], so it needs no memory management of its own: a header, the steps, the
 * classes, the bytes that every match starts with, and the names of the groups. */
enum {
    REGEX_SLOTS, /* Two for each group and two for the whole match: where it starts and where it ends. */
    REGEX_STEPS, /* How many */
    REGEX_PREFIX, /* Where the bytes are, and how many: one in each element */
    REGEX_PREFIX_LENGTH,
    REGEX_NAMES, /* Where the names are, up to the end. Each is the number of its group, its length, and its bytes. */
    REGEX_HEADER,
};

typedef enum {
    STEP_CHAR, /* x: the character */
    STEP_ANY,
    STEP_ANY_IN_LINE,
    STEP_CLASS, /* x: where the class is in the program */
    STEP_MATCH,
    /* The steps from here on take no character. */
    STEP_SPLIT, /* Go on at x; if this fails, at y. */
    STEP_JUMP,  /* x */
    STEP_SAVE,  /* x: the slot that takes the place */
    STEP_TEXT_START,
    STEP_TEXT_END,
    STEP_LINE_START,
    STEP_LINE_END,
    STEP_WORD_EDGE,
    STEP_NO_WORD_EDGE,
} regex_step_kind;

typedef struct {
    int32_t kind, x, y;
} regex_step;

/* A class in the program: these cells, then `CLASS_COUNT` pairs with the first and the last character of a range, in
 * order. */
enum {
    CLASS_FLAGS,
    CLASS_CATEGORIES, /* One bit for each general category of Unicode */
    CLASS_ASCII,      /* Four cells: one bit for each of the first 128 characters, with every flag applied */
    CLASS_COUNT = CLASS_ASCII + 4,
    CLASS_RANGES,
};
enum {
    CLASS_NEGATED = 1,
    CLASS_ANY_CASE = 2,
    CLASS_WORD = 4,
    CLASS_NO_WORD = 8,
    CLASS_SPACE = 16,
    CLASS_NO_SPACE = 32,
};

/* The bits of the general category with this name, such as `Lu`, or of all that start with it, such as `L`. Zero for
 * an unknown name. */
int32_t sigil_regex_categories(const uint8_t *name, uint64_t length);
/* Whether the character is part of a word: a letter, a mark, a digit of any script, or `_`. */
int sigil_regex_is_word(uint32_t scalar);
/* The next character that differs only in its case. After the last one, the first follows. */
uint32_t sigil_regex_next_case(uint32_t scalar);
/* Put the ranges in order, and fill the cells for ASCII. */
void sigil_regex_finish_class(int32_t *cells);
int sigil_regex_class_has_wide(const int32_t *cells, uint32_t scalar);

static inline int sigil_regex_class_has(const int32_t *cells, uint32_t scalar) {
    if (scalar < 128) return (uint32_t)cells[CLASS_ASCII + scalar / 32] >> (scalar % 32) & 1;
    return sigil_regex_class_has_wide(cells, scalar);
}

/* The number of the group with this name, or -1. `length` is that of all names together, in cells. */
int64_t sigil_regex_find_name(const int32_t *names, uint64_t length, const uint8_t *name, uint64_t name_length);

#endif
