#ifndef SIGIL_UNICODE_H
#define SIGIL_UNICODE_H

#include <stdint.h>

/* What the runtime knows about characters. unicode/tables.h has the data, and names its version of Unicode. */

/* The property Alphabetic. */
uint8_t sigil_char_is_letter(uint32_t scalar);
/* `0` to `9` only, the digits that a cast to a number reads. */
uint8_t sigil_char_is_digit(uint32_t scalar);
/* The property White_Space. */
uint8_t sigil_char_is_space(uint32_t scalar);

/* The full mappings, without the rules of any language: one to three characters. Returns how many. */
int sigil_char_lower(uint32_t scalar, uint32_t mapped[3]);
int sigil_char_upper(uint32_t scalar, uint32_t mapped[3]);

/* Whether a `Σ` ends a word, between a character with a case and one without; see sigil_string_lower. */
uint8_t sigil_char_is_cased(uint32_t scalar);
uint8_t sigil_char_is_case_ignorable(uint32_t scalar);

/* Write a character as UTF-8 and return the end. */
static inline uint8_t *sigil_utf8_write(uint8_t *out, uint32_t scalar) {
    if (scalar <= 0x7F) {
        *out++ = (uint8_t)scalar;
        return out;
    }
    if (scalar <= 0x7FF) {
        *out++ = (uint8_t)(0xC0 | (scalar >> 6));
    } else {
        if (scalar <= 0xFFFF) {
            *out++ = (uint8_t)(0xE0 | (scalar >> 12));
        } else {
            *out++ = (uint8_t)(0xF0 | (scalar >> 18));
            *out++ = (uint8_t)(0x80 | ((scalar >> 12) & 0x3F));
        }
        *out++ = (uint8_t)(0x80 | ((scalar >> 6) & 0x3F));
    }
    *out++ = (uint8_t)(0x80 | (scalar & 0x3F));
    return out;
}

#endif
