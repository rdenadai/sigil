#if defined(__GNUC__) && !defined(__clang__)
/* A program without --optimize has a runtime without optimizations, and the search loop is the cost of every match. */
#pragma GCC optimize("O2", "no-strict-aliasing", "wrapv")
#endif
#include "../portability.h"
#include "pattern.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Thompson's method with the places of the groups, a Pike VM: one pass over the text, which follows every way through
 * the pattern at the same time. At most one thread is at each step, so the time is that of the length of the text
 * times the number of steps, for every pattern and every text.
 *
 * A search for all matches keeps this promise, too. A match can be found while a thread that was there before still
 * looks for a longer or a better one, up to the end of the text. To look for the next match only after that would read
 * the rest of the text again for each match. So the search for the next match starts at once, with the lowest rank.
 * When the older thread finds its match after all, all that came later is dropped. A thread knows how many matches
 * are before it. */

#define END_OF_TEXT UINT32_MAX
#define NOWHERE UINT64_MAX

/* The threads at one place of the text, from the highest rank to the lowest. */
typedef struct {
    uint32_t *steps;
    uint32_t *index;  /* For each step, where its thread is. Valid if `steps` agrees. */
    uint64_t *before; /* The number of matches before the one of the thread */
    int64_t *slots;   /* `width` for each thread */
    uint32_t count;
    uint64_t *seen; /* For each step, the last `round` that passed it. There is no way back to a step in a round. */
} thread_list;

typedef struct {
    uint32_t step;
    int32_t slot; /* A slot to restore to `value`, or -1 for a step to go on at */
    int64_t value;
} pending;

typedef struct {
    const sigil_string *text;
    const regex_step *steps;
    const int32_t *program;
    size_t width;
    uint64_t round;
    pending *stack;
    int64_t *slots; /* Those of the thread that moves */
    /* The place, and the characters around it */
    uint64_t at;
    uint32_t previous, next;
} search;

static void *room(size_t count, size_t size) {
    void *made = calloc(count, size);
    if (made == NULL) sigil_abort_oom();
    return made;
}

static int is_word(uint32_t scalar) { return scalar != END_OF_TEXT && sigil_regex_is_word(scalar); }

static int holds(const search *state, int32_t kind) {
    switch (kind) {
    case STEP_TEXT_START: return state->previous == END_OF_TEXT;
    case STEP_TEXT_END: return state->next == END_OF_TEXT;
    case STEP_LINE_START: return state->previous == END_OF_TEXT || state->previous == '\n';
    case STEP_LINE_END: return state->next == END_OF_TEXT || state->next == '\n';
    default: return (is_word(state->previous) != is_word(state->next)) == (kind == STEP_WORD_EDGE);
    }
}

/* Add the thread with `state->slots` at `step`: at each step that takes a character and that it reaches without one,
 * in the order of the pattern. */
static void follow(search *state, thread_list *list, uint32_t step, uint64_t before) {
    pending *top = state->stack;
    *top++ = (pending){step, -1, 0};
    while (top > state->stack) {
        pending work = *--top;
        if (work.slot >= 0) {
            state->slots[work.slot] = work.value;
            continue;
        }
        uint32_t at = work.step;
        while (list->seen[at] != state->round) {
            const regex_step *now = &state->steps[at];
            list->seen[at] = state->round;
            if (now->kind == STEP_SPLIT) {
                *top++ = (pending){(uint32_t)now->y, -1, 0};
                at = (uint32_t)now->x;
            } else if (now->kind == STEP_JUMP) {
                at = (uint32_t)now->x;
            } else if (now->kind == STEP_SAVE) {
                if ((size_t)now->x < state->width) {
                    *top++ = (pending){0, now->x, state->slots[now->x]};
                    state->slots[now->x] = (int64_t)state->at;
                }
                ++at;
            } else if (now->kind > STEP_MATCH) {
                if (!holds(state, now->kind)) break;
                ++at;
            } else {
                uint32_t index = list->index[at];
                if (index >= list->count || list->steps[index] != at) {
                    index = list->count++;
                    list->index[at] = index;
                    list->steps[index] = at;
                    list->before[index] = before;
                    memcpy(list->slots + index * state->width, state->slots, state->width * sizeof(int64_t));
                }
                break;
            }
        }
    }
}

static void start_thread(search *state, thread_list *list, uint64_t before) {
    for (size_t slot = 0; slot < state->width; ++slot) state->slots[slot] = -1;
    state->slots[0] = (int64_t)state->at;
    follow(state, list, 0, before);
}

static int takes(const search *state, const regex_step *step, uint32_t scalar) {
    switch (step->kind) {
    case STEP_CHAR: return (uint32_t)step->x == scalar;
    case STEP_ANY: return 1;
    case STEP_ANY_IN_LINE: return scalar != '\n';
    default: return sigil_regex_class_has(state->program + step->x, scalar);
    }
}

/* Carve one thread list out of a zeroed block; the arrays of eight bytes come before the ones of four. */
static thread_list carve_threads(uint8_t **cursor, size_t steps, size_t width) {
    thread_list list = {0};
    list.before = (uint64_t *)*cursor;
    *cursor += steps * sizeof(uint64_t);
    list.seen = (uint64_t *)*cursor;
    *cursor += steps * sizeof(uint64_t);
    list.slots = (int64_t *)*cursor;
    *cursor += steps * width * sizeof(int64_t);
    list.steps = (uint32_t *)*cursor;
    *cursor += steps * sizeof(uint32_t);
    list.index = (uint32_t *)*cursor;
    *cursor += steps * sizeof(uint32_t);
    return list;
}

/* All the scratch of one search in one zeroed allocation: the two thread lists, the stack and the slots. */
static uint8_t *search_arena(size_t steps, size_t width, thread_list lists[2], pending **stack, int64_t **slots) {
    if (width > SIZE_MAX / sizeof(int64_t)) sigil_abort_oom();
    size_t per_slot = width * sizeof(int64_t);
    size_t per = 2 * sizeof(uint64_t) + 2 * sizeof(uint32_t) + per_slot;
    if (per < per_slot || (steps != 0 && per > SIZE_MAX / steps)) sigil_abort_oom();
    size_t lists_bytes = per * steps;
    if (lists_bytes > SIZE_MAX / 2) sigil_abort_oom();
    lists_bytes *= 2;
    if (steps > (SIZE_MAX - sizeof(pending)) / (2 * sizeof(pending))) sigil_abort_oom();
    size_t stack_bytes = (2 * steps + 1) * sizeof(pending);
    if (lists_bytes > SIZE_MAX - stack_bytes - per_slot) sigil_abort_oom();
    size_t total = lists_bytes + stack_bytes + per_slot;
    uint8_t *block = calloc(1, total);
    if (block == NULL) sigil_abort_oom();
    uint8_t *cursor = block;
    lists[0] = carve_threads(&cursor, steps, width);
    lists[1] = carve_threads(&cursor, steps, width);
    *stack = (pending *)cursor;
    cursor += stack_bytes;
    *slots = (int64_t *)cursor;
    return block;
}

/* Go to the first place from here on where the beginning that every match has is. */
static int skip_to_prefix(search *state) {
    const int32_t *prefix = state->program + state->program[REGEX_PREFIX];
    uint64_t length = (uint64_t)state->program[REGEX_PREFIX_LENGTH];
    const uint8_t *bytes = state->text->bytes;
    uint64_t end = state->text->byte_length;
    if (length == 0) return 1;
    for (uint64_t at = state->at; end - at >= length; ++at) {
        const uint8_t *found = memchr(bytes + at, prefix[0], end - at - length + 1);
        if (found == NULL) return 0;
        at = (uint64_t)(found - bytes);
        uint64_t same = 1;
        while (same < length && bytes[at + same] == prefix[same]) ++same;
        if (same < length) continue;
        if (at != state->at) {
            state->at = at;
            sigil_string_previous_scalar(state->text, at, &state->previous);
            sigil_string_next_scalar(state->text, at, &state->next);
        }
        return 1;
    }
    return 0;
}

typedef struct {
    int64_t *places;
    uint64_t count; /* Matches */
    size_t room;
} matches;

static void keep(matches *found, uint64_t before, const int64_t *slots, size_t width) {
    if ((before + 1) * width > found->room) {
        found->room = 2 * (before + 1) * width;
        found->places = realloc(found->places, found->room * sizeof(int64_t));
        if (found->places == NULL) sigil_abort_oom();
    }
    memcpy(found->places + before * width, slots, width * sizeof(int64_t));
    found->count = before + 1;
}

/* Find up to `most` matches, with `width` slots for each. With a width of one, find only whether there is a match. */
static matches run(const int32_t *program, const sigil_string *text, uint64_t most, size_t width) {
    size_t steps = (size_t)program[REGEX_STEPS];
    search state = {.text = text,
                    .program = program,
                    .steps = (const regex_step *)(program + REGEX_HEADER),
                    .width = width,
                    .previous = END_OF_TEXT};
    matches found = {0};
    if (text->byte_length == 0) state.next = END_OF_TEXT;
    else if (text->bytes[0] < 0x80) state.next = text->bytes[0];
    else sigil_string_next_scalar(text, 0, &state.next);
    if (!skip_to_prefix(&state)) return found;

    thread_list lists[2];
    uint8_t *arena = search_arena(steps, width, lists, &state.stack, &state.slots);
    thread_list *current = &lists[0], *following = &lists[1];
    int searching = 1;
    uint64_t no_empty_at = NOWHERE; /* An empty match here would be the same one again. */
    uint64_t rounds = 1; /* One for each time that the threads of a place are followed */
    state.round = rounds;
    for (;;) {
        if (current->count == 0 && (!searching || !skip_to_prefix(&state))) break;
        if (searching) start_thread(&state, current, found.count);

        uint32_t scalar = state.next;
        uint64_t place = state.at;
        uint64_t after = place;
        uint32_t beyond = END_OF_TEXT;
        if (scalar != END_OF_TEXT) {
            after = scalar < 128 ? place + 1 : sigil_string_next_scalar(text, place, &scalar);
            if (after < text->byte_length) {
                beyond = text->bytes[after];
                if (beyond >= 128) sigil_string_next_scalar(text, after, &beyond);
            }
        }
        uint32_t previous = state.previous;
        uint64_t round = ++rounds;
        state.round = round;
        for (uint32_t index = 0; index < current->count; ++index) {
            const regex_step *step = &state.steps[current->steps[index]];
            int64_t *slots = current->slots + index * width;
            uint64_t before = current->before[index];
            if (step->kind == STEP_MATCH) {
                if (slots[0] == (int64_t)place && place == no_empty_at) continue;
                if (width == 1) {
                    found.count = 1;
                    goto done;
                }
                slots[1] = (int64_t)place;
                keep(&found, before, slots, width);
                /* The threads of a lower rank lose, and with them the place in the list where this one was. */
                current->count = index;
                searching = found.count < most;
                if (searching) {
                    no_empty_at = slots[0] == (int64_t)place ? place : NOWHERE;
                    state.at = place;
                    state.previous = previous;
                    state.next = scalar;
                    state.round = ++rounds;
                    start_thread(&state, current, found.count);
                    state.round = round;
                }
                --index;
                continue;
            }
            if (scalar == END_OF_TEXT || !takes(&state, step, scalar)) continue;
            memcpy(state.slots, slots, width * sizeof(int64_t));
            state.at = after;
            state.previous = scalar;
            state.next = beyond;
            follow(&state, following, current->steps[index] + 1, before);
        }
        if (scalar == END_OF_TEXT) break;
        thread_list *done = current;
        current = following;
        following = done;
        following->count = 0;
        state.at = after;
        state.previous = scalar;
        state.next = beyond;
    }
done:
    free(arena);
    return found;
}

uint8_t sigil_regex_match(const sigil_list *program, const sigil_string *text) {
    return run((const int32_t *)program->data, text, 1, 1).count > 0;
}

/* The number of characters from one byte of the text to another. */
static int64_t characters(const sigil_string *text, int64_t from, int64_t to) {
    int64_t count = 0;
    if (text->byte_length == text->scalar_length) return to - from;
    for (int64_t at = from; at < to; ++at) count += (text->bytes[at] & 0xC0) != 0x80;
    return count;
}

/* The matches, as many cells for each: where it starts and ends in characters, and then in bytes the start and the end
 * of the match and of each group. A group that took no part has -1. */
sigil_list *sigil_regex_places(const sigil_list *program, const sigil_string *text, int64_t most,
                               const sigil_type_ops *ops) {
    const int32_t *cells = (const int32_t *)program->data;
    size_t width = (size_t)cells[REGEX_SLOTS];
    matches found = run(cells, text, (uint64_t)most, width);
    if (found.count > SIZE_MAX / sizeof(int64_t) / (width + 2)) sigil_abort_oom();
    size_t length = (size_t)found.count * (width + 2);
    int64_t *out = found.places;
    if (length != 0 && found.room != length) {
        int64_t *resized = realloc(out, length * sizeof(*out));
        if (resized != NULL) out = resized;
        else if (length > found.room) sigil_abort_oom();
    }
    /* Make room for two scalar offsets per record, starting with the last record so the source is intact. */
    for (uint64_t index = found.count; index-- > 0;) {
        memmove(out + index * (width + 2) + 2, out + index * width, width * sizeof(*out));
    }
    int64_t byte = 0, character = 0;
    for (uint64_t index = 0; index < found.count; ++index) {
        int64_t *place = out + index * (width + 2);
        const int64_t *slots = place + 2;
        place[0] = character + characters(text, byte, slots[0]);
        place[1] = character = place[0] + characters(text, slots[0], slots[1]);
        byte = slots[1];
        for (size_t slot = 0; slot < width; slot += 2) {
            int whole = slots[slot] >= 0 && slots[slot + 1] >= 0;
            place[slot + 2] = whole ? slots[slot] : -1;
            place[slot + 3] = whole ? slots[slot + 1] : -1;
        }
    }
    /* The compiler uses list[int64]. Its offsets already have their final representation. */
    if (ops->size != sizeof(int64_t) || ops->alignment > SIGIL_ALIGNOF(int64_t) ||
        ops->retain != NULL || ops->release != NULL || ops->copy != NULL) abort();
    return sigil_list_adopt(ops, out, length, length);
}

/* The text between two bytes that are the first ones of a character. An end of -1 is that of the text. */
sigil_string *sigil_regex_part(const sigil_string *text, int64_t start, int64_t end) {
    if (end < 0) end = (int64_t)text->byte_length;
    uint64_t length = (uint64_t)(end - start);
    return sigil_string_new(text->bytes + start, length, (uint64_t)characters(text, start, end));
}

SIGIL_NORETURN static void no_group(const char *method, const uint8_t *name, uint64_t length) {
    fprintf(stderr, "Runtime error: %s: the pattern has no group '", method);
    fwrite(name, 1, (size_t)length, stderr);
    fputs("'\n", stderr);
    exit(1);
}

static int64_t named_group(const sigil_list *program, const uint8_t *name, uint64_t length) {
    const int32_t *cells = (const int32_t *)program->data;
    uint64_t names = (uint64_t)cells[REGEX_NAMES];
    return sigil_regex_find_name(cells + names, program->length - names, name, length);
}

int64_t sigil_regex_group_named(const sigil_list *program, const sigil_string *name) {
    int64_t group = named_group(program, name->bytes, name->byte_length);
    if (group < 0) no_group("Match.get", name->bytes, name->byte_length);
    return group;
}

int64_t sigil_regex_group_numbered(const sigil_list *program, int64_t number) {
    if (number < 0 || number >= ((const int32_t *)program->data)[REGEX_SLOTS] / 2) {
        char digits[32];
        int length = snprintf(digits, sizeof(digits), "%lld", (long long)number);
        no_group("Match.get", (const uint8_t *)digits, (uint64_t)length);
    }
    return number;
}

/* A part of the text that `replace` puts in: plain bytes, or a group. */
typedef struct {
    const uint8_t *bytes;
    uint64_t length;
    int64_t group; /* -1 for plain bytes */
} piece;

/* The number of the group with this name or number. */
static int64_t template_group(const sigil_list *program, const uint8_t *name, uint64_t length) {
    int64_t groups = ((const int32_t *)program->data)[REGEX_SLOTS] / 2, number = 0;
    uint64_t at = 0;
    for (; at < length && name[at] - '0' < 10u; ++at) {
        if (number < groups) number = number * 10 + (name[at] - '0');
    }
    if (at < length) number = named_group(program, name, length);
    if (length == 0 || number < 0 || number >= groups) no_group("Regex.replace", name, length);
    return number;
}

/* Split the text at its `$1`, `${year}`, and `$$`. Any other `$` is plain. */
static uint64_t read_template(const sigil_list *program, const sigil_string *text, piece *pieces) {
    const uint8_t *bytes = text->bytes;
    uint64_t end = text->byte_length, count = 0, plain = 0, at = 0;
    while (at < end) {
        uint64_t name = at + 1, after = name;
        if (bytes[at] != '$' || name == end) {
            ++at;
            continue;
        }
        piece found = {0};
        if (bytes[name] == '$') {
            found = (piece){bytes + at, 1, -1};
            after = name + 1;
        } else if (bytes[name] == '{') {
            const uint8_t *close = memchr(bytes + name, '}', end - name);
            uint64_t length = close == NULL ? end - name - 1 : (uint64_t)(close - bytes) - name - 1;
            if (close == NULL) no_group("Regex.replace", bytes + name + 1, length);
            found.group = template_group(program, bytes + name + 1, length);
            after = name + length + 2;
        } else {
            while (after < end && bytes[after] - '0' < 10u) ++after;
            if (after == name) {
                ++at;
                continue;
            }
            found.group = template_group(program, bytes + name, after - name);
        }
        if (at > plain) pieces[count++] = (piece){bytes + plain, at - plain, -1};
        pieces[count++] = found;
        plain = at = after;
    }
    if (end > plain) pieces[count++] = (piece){bytes + plain, end - plain, -1};
    return count;
}

static uint8_t *copy_out(uint8_t *out, const uint8_t *bytes, uint64_t length) {
    if (out == NULL) return NULL;
    memcpy(out, bytes, (size_t)length);
    return out + length;
}

/* The text with each match replaced by the pieces. Without `out`, only count the bytes. */
static uint64_t put_together(const sigil_string *text, const matches *found, size_t width, const piece *pieces,
                             uint64_t count, uint8_t *out) {
    uint64_t length = 0, byte = 0;
    for (uint64_t index = 0; index < found->count; ++index) {
        const int64_t *slots = found->places + index * width;
        out = copy_out(out, text->bytes + byte, (uint64_t)slots[0] - byte);
        length += (uint64_t)slots[0] - byte;
        for (uint64_t at = 0; at < count; ++at) {
            piece now = pieces[at];
            if (now.group >= 0) {
                const int64_t *group = slots + 2 * now.group;
                if (group[0] < 0 || group[1] < 0) continue;
                now.bytes = text->bytes + group[0];
                now.length = (uint64_t)(group[1] - group[0]);
            }
            out = copy_out(out, now.bytes, now.length);
            if (length > SIZE_MAX / 4 || now.length > SIZE_MAX / 4) sigil_abort_oom();
            length += now.length;
        }
        byte = (uint64_t)slots[1];
    }
    copy_out(out, text->bytes + byte, text->byte_length - byte);
    return length + text->byte_length - byte;
}

sigil_string *sigil_regex_replace(const sigil_list *program, const sigil_string *text, const sigil_string *with) {
    size_t dollars = 0;
    for (uint64_t i = 0; i < with->byte_length; ++i) dollars += with->bytes[i] == '$';
    if (dollars > (SIZE_MAX - 1) / 2) sigil_abort_oom();
    size_t max_pieces = 2 * dollars < with->byte_length ? 2 * dollars : (size_t)with->byte_length;
    piece *pieces = room(max_pieces + 1, sizeof(piece));
    uint64_t count = read_template(program, with, pieces);
    int32_t slots = ((const int32_t *)program->data)[REGEX_SLOTS];
    matches found = run((const int32_t *)program->data, text, UINT64_MAX, (size_t)slots);
    if (found.count == 0) {
        free(found.places);
        free(pieces);
        sigil_string_retain((sigil_string *)text);
        return (sigil_string *)text;
    }
    uint64_t length = put_together(text, &found, (size_t)slots, pieces, count, NULL);
    uint8_t *bytes = room((size_t)length + 1, 1);
    put_together(text, &found, (size_t)slots, pieces, count, bytes);
    sigil_string *made = sigil_string_new(bytes, length, UINT64_MAX);
    free(bytes);
    free(found.places);
    free(pieces);
    return made;
}
