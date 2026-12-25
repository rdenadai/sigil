#include "pattern.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../unicode.h"

/* From a pattern to its program: a tree first, because `{2,5}` writes the steps of its part several times.
 *
 * src/analyzer/regex_patterns.py checks a pattern in the source of a program by the same rules and with the same
 * messages. A test compares the two. */

#define MOST_STEPS 10000
#define MOST_GROUPS 100
#define DEEPEST 100
#define NO_LIMIT -1
#define END_OF_PATTERN UINT32_MAX
#define LAST_CHARACTER 0x10FFFF

typedef enum { NODE_EMPTY, NODE_STEP, NODE_GROUP, NODE_SEQUENCE, NODE_CHOICE, NODE_REPEAT } node_kind;

/* A node without steps is NODE_EMPTY. Children are in a chain through `next`; the index 0 ends it. */
typedef struct {
    node_kind kind;
    regex_step step;   /* Of NODE_STEP. For NODE_GROUP, `x` is the number of the group. */
    int32_t low, high; /* Of NODE_REPEAT, with NO_LIMIT */
    uint8_t lazy;
    uint32_t child, next;
    int64_t size; /* How many steps it becomes */
} node;

typedef struct {
    int32_t *cells;
    size_t count, room;
} cell_buffer;

typedef struct {
    const sigil_string *text;
    uint64_t at; /* In bytes */
    int64_t position; /* In characters */
    node *nodes;
    size_t count, room;
    cell_buffer classes; /* A step has the place of its class in here until the program is written. */
    cell_buffer names;
    int32_t groups;
    int depth;
    uint8_t any_case, lines, any_line;
    const char *problem; /* The first one. After it, the pattern seems to be at its end. */
    int64_t problem_position;
} parser;

static void *grown(void *items, size_t *room, size_t wanted, size_t size) {
    if (wanted <= *room) return items;
    *room = wanted > 2 * *room ? wanted + 16 : 2 * *room;
    items = realloc(items, *room * size);
    if (items == NULL) sigil_abort_oom();
    return items;
}

static void put(cell_buffer *buffer, int32_t cell) {
    buffer->cells = grown(buffer->cells, &buffer->room, buffer->count + 1, sizeof(int32_t));
    buffer->cells[buffer->count++] = cell;
}

static uint32_t fail(parser *pattern, int64_t position, const char *problem) {
    if (pattern->problem == NULL) {
        pattern->problem = problem;
        pattern->problem_position = position;
    }
    pattern->at = pattern->text->byte_length;
    return 0;
}

static uint32_t peek(const parser *pattern) {
    uint32_t scalar;
    if (pattern->at >= pattern->text->byte_length) return END_OF_PATTERN;
    sigil_string_next_scalar(pattern->text, pattern->at, &scalar);
    return scalar;
}

static uint32_t take(parser *pattern) {
    uint32_t scalar;
    if (pattern->at >= pattern->text->byte_length) return END_OF_PATTERN;
    pattern->at = sigil_string_next_scalar(pattern->text, pattern->at, &scalar);
    ++pattern->position;
    return scalar;
}

static int accept(parser *pattern, uint32_t scalar) {
    if (peek(pattern) != scalar) return 0;
    take(pattern);
    return 1;
}

/* The byte that is `distance` behind the place, or zero. */
static uint8_t ahead(const parser *pattern, uint64_t distance) {
    uint64_t at = pattern->at + distance;
    return at < pattern->text->byte_length ? pattern->text->bytes[at] : 0;
}

static uint32_t new_node(parser *pattern, node_kind kind, int64_t size) {
    pattern->nodes = grown(pattern->nodes, &pattern->room, pattern->count + 1, sizeof(node));
    pattern->nodes[pattern->count] = (node){.kind = kind, .size = size};
    return (uint32_t)pattern->count++;
}

static uint32_t new_step(parser *pattern, regex_step_kind kind, int32_t x) {
    uint32_t step = new_node(pattern, NODE_STEP, 1);
    pattern->nodes[step].step = (regex_step){kind, x, 0};
    return step;
}

/* Escapes */

static uint32_t escaped_scalar(parser *pattern, int64_t start) {
    static const char expected[] = "expected one to six digits and a '}', such as \\u{e9}";
    uint32_t scalar = 0;
    if (!accept(pattern, '{')) return fail(pattern, start, expected);
    int digits = 0;
    for (;; ++digits) {
        uint32_t digit = take(pattern);
        uint32_t letter = digit | 0x20;
        if (digit == '}') break;
        if (digit - '0' < 10) scalar = scalar * 16 + digit - '0';
        else if (letter - 'a' < 6) scalar = scalar * 16 + letter - 'a' + 10;
        else return fail(pattern, start, expected);
        if (digits == 6) return fail(pattern, start, expected);
    }
    if (digits == 0) return fail(pattern, start, expected);
    if (scalar > LAST_CHARACTER || (scalar >= 0xD800 && scalar <= 0xDFFF)) {
        return fail(pattern, start, "there is no character with this number");
    }
    return scalar;
}

/* What the class of one letter, such as `\d`, adds to the cells of a class. */
static int add_named_class(parser *pattern, cell_buffer *class, uint32_t letter, int64_t start) {
    switch (letter) {
    case 'd':
        put(class, '0');
        put(class, '9');
        return 1;
    case 'D':
        put(class, 0);
        put(class, '0' - 1);
        put(class, '9' + 1);
        put(class, LAST_CHARACTER);
        return 1;
    case 'w': class->cells[CLASS_FLAGS] |= CLASS_WORD; return 1;
    case 'W': class->cells[CLASS_FLAGS] |= CLASS_NO_WORD; return 1;
    case 's': class->cells[CLASS_FLAGS] |= CLASS_SPACE; return 1;
    case 'S': class->cells[CLASS_FLAGS] |= CLASS_NO_SPACE; return 1;
    case 'p':
    case 'P': {
        int32_t bits = 0;
        if (accept(pattern, '{')) {
            const uint8_t *name = pattern->text->bytes + pattern->at;
            uint64_t length = 0;
            while (peek(pattern) != '}' && take(pattern) != END_OF_PATTERN) {}
            length = (uint64_t)(pattern->text->bytes + pattern->at - name);
            if (accept(pattern, '}')) bits = sigil_regex_categories(name, length);
        }
        if (bits == 0) {
            fail(pattern, start, "expected a general category of Unicode, such as \\p{L}, \\p{Lu}, or \\p{Nd}");
        }
        class->cells[CLASS_CATEGORIES] |= letter == 'p' ? bits : ~bits;
        return 1;
    }
    default: return 0;
    }
}

/* The character that `\` and this letter mean, outside and inside of `[...]`. */
static uint32_t escaped_character(parser *pattern, uint32_t letter, int64_t start) {
    switch (letter) {
    case 'n': return '\n';
    case 'r': return '\r';
    case 't': return '\t';
    case '0': return 0;
    case 'u': return escaped_scalar(pattern, start);
    case END_OF_PATTERN: return fail(pattern, start, "expected a character after the \\");
    default: break;
    }
    if (letter < 128 && !sigil_char_is_letter(letter) && !sigil_char_is_digit(letter)) return letter;
    return fail(pattern, start, "this \\ has no meaning here: write \\\\ for the character itself");
}

/* Classes. The cells grow in a buffer of their own, because `[...]` does not know its length before its end. */

static cell_buffer new_class(const parser *pattern) {
    cell_buffer class = {0};
    for (int cell = 0; cell < CLASS_RANGES; ++cell) put(&class, 0);
    if (pattern->any_case) class.cells[CLASS_FLAGS] = CLASS_ANY_CASE;
    return class;
}

static uint32_t finish_class(parser *pattern, cell_buffer *class) {
    class->cells[CLASS_COUNT] = (int32_t)((class->count - CLASS_RANGES) / 2);
    sigil_regex_finish_class(class->cells);
    int32_t place = (int32_t)pattern->classes.count;
    size_t length = CLASS_RANGES + 2 * (size_t)class->cells[CLASS_COUNT];
    for (size_t cell = 0; cell < length; ++cell) put(&pattern->classes, class->cells[cell]);
    free(class->cells);
    return new_step(pattern, STEP_CLASS, place);
}

/* One character of `[...]`, or -1 after a class of its own, such as `\d`. */
static int64_t class_item(parser *pattern, cell_buffer *class) {
    int64_t start = pattern->position;
    uint32_t scalar = take(pattern);
    if (scalar == '[' && peek(pattern) == ':') {
        return fail(pattern, start, "a class such as [:alpha:] is written \\p{L} here; write \\[ for the character");
    }
    if (scalar != '\\') return scalar;
    uint32_t letter = take(pattern);
    if (add_named_class(pattern, class, letter, start)) return -1;
    return escaped_character(pattern, letter, start);
}

static uint32_t parse_class(parser *pattern, int64_t start) {
    cell_buffer class = new_class(pattern);
    if (accept(pattern, '^')) class.cells[CLASS_FLAGS] |= CLASS_NEGATED;
    if (peek(pattern) == ']') fail(pattern, start, "this [...] is empty: write \\] for the character");
    while (peek(pattern) != ']') {
        int64_t item = pattern->position;
        if (peek(pattern) == END_OF_PATTERN) {
            fail(pattern, start, "expected a ']' for this '['");
            break;
        }
        int64_t first = class_item(pattern, &class), last = first;
        if (peek(pattern) == '-' && ahead(pattern, 1) != ']' && pattern->at + 1 < pattern->text->byte_length) {
            take(pattern);
            last = class_item(pattern, &class);
            if (first < 0 || last < 0) {
                fail(pattern, item, "a range goes from a character to a character: write \\- for the character");
            } else if (first > last) {
                fail(pattern, item, "the first character of this range comes after the last one");
            }
        }
        if (first >= 0) {
            put(&class, (int32_t)first);
            put(&class, (int32_t)last);
        }
    }
    accept(pattern, ']');
    return finish_class(pattern, &class);
}

/* The rest */

static uint32_t parse_choice(parser *pattern);

static uint32_t parse_character(parser *pattern, uint32_t scalar) {
    if (!pattern->any_case || sigil_regex_next_case(scalar) == scalar) {
        return new_step(pattern, STEP_CHAR, (int32_t)scalar);
    }
    cell_buffer class = new_class(pattern);
    put(&class, (int32_t)scalar);
    put(&class, (int32_t)scalar);
    return finish_class(pattern, &class);
}

static uint32_t parse_escape(parser *pattern, int64_t start) {
    uint32_t letter = take(pattern);
    if (letter == 'b') return new_step(pattern, STEP_WORD_EDGE, 0);
    if (letter == 'B') return new_step(pattern, STEP_NO_WORD_EDGE, 0);
    if (letter - '1' < 9 || letter == 'k') {
        return fail(pattern, start, "a pattern cannot go back to a group, because that can take forever");
    }
    cell_buffer class = new_class(pattern);
    if (add_named_class(pattern, &class, letter, start)) return finish_class(pattern, &class);
    free(class.cells);
    return parse_character(pattern, escaped_character(pattern, letter, start));
}

static int is_name_byte(uint8_t byte, int first) {
    return byte == '_' || (byte | 0x20) - 'a' < 26u || (!first && byte - '0' < 10u);
}

static void parse_name(parser *pattern, int64_t start) {
    const uint8_t *name = pattern->text->bytes + pattern->at;
    uint64_t length = 0;
    while (is_name_byte(ahead(pattern, 0), length == 0)) {
        take(pattern);
        ++length;
    }
    if (length == 0 || !accept(pattern, '>')) {
        fail(pattern, start, "expected a name of letters, digits, and '_', and a '>'");
        return;
    }
    if (sigil_regex_find_name(pattern->names.cells, pattern->names.count, name, length) >= 0) {
        fail(pattern, start, "another group has this name");
        return;
    }
    put(&pattern->names, pattern->groups);
    put(&pattern->names, (int32_t)length);
    for (uint64_t index = 0; index < length; ++index) put(&pattern->names, name[index]);
}

static uint32_t parse_group(parser *pattern, int64_t start) {
    int32_t number = 0;
    if (!accept(pattern, '?')) {
        number = ++pattern->groups;
    } else if (!accept(pattern, ':')) {
        uint32_t kind = take(pattern);
        uint8_t after = ahead(pattern, 0);
        if (kind == '=' || kind == '!' || (kind == '<' && (after == '=' || after == '!'))) {
            return fail(pattern, start, "a pattern cannot look around, because that can take forever");
        }
        if (kind == 'P') return fail(pattern, start, "a group with a name is written (?<name>...)");
        if (kind != '<') {
            return fail(pattern, start,
                        "expected (...), (?:...), or (?<name>...); the switches (?i), (?m), and (?s) stand at the start");
        }
        number = ++pattern->groups;
        parse_name(pattern, start);
    }
    if (pattern->groups > MOST_GROUPS) return fail(pattern, start, "a pattern has at most 100 groups");
    if (++pattern->depth > DEEPEST) return fail(pattern, start, "the groups are more than 100 deep");
    uint32_t child = parse_choice(pattern);
    --pattern->depth;
    if (!accept(pattern, ')')) return fail(pattern, start, "expected a ')' for this '('");
    if (number == 0) return child;
    uint32_t group = new_node(pattern, NODE_GROUP, pattern->nodes[child].size + 2);
    pattern->nodes[group].step.x = number;
    pattern->nodes[group].child = child;
    return group;
}

/* `can_repeat` is zero for a place, such as `^`. */
static uint32_t parse_part(parser *pattern, int *can_repeat) {
    int64_t start = pattern->position;
    uint32_t scalar = take(pattern);
    *can_repeat = 0;
    if (scalar == '^') return new_step(pattern, pattern->lines ? STEP_LINE_START : STEP_TEXT_START, 0);
    if (scalar == '$') return new_step(pattern, pattern->lines ? STEP_LINE_END : STEP_TEXT_END, 0);
    if (scalar == '\\' && (peek(pattern) | 0x20) == 'b') return parse_escape(pattern, start);
    *can_repeat = 1;
    if (scalar == '.') return new_step(pattern, pattern->any_line ? STEP_ANY : STEP_ANY_IN_LINE, 0);
    if (scalar == '\\') return parse_escape(pattern, start);
    if (scalar == '[') return parse_class(pattern, start);
    if (scalar == '(') return parse_group(pattern, start);
    return parse_character(pattern, scalar);
}

/* The digits at `distance`, up to one million. */
static int32_t number_ahead(const parser *pattern, uint64_t *distance) {
    int32_t value = NO_LIMIT;
    for (; ahead(pattern, *distance) - '0' < 10u; ++*distance) {
        value = (value == NO_LIMIT ? 0 : value) * 10 + (ahead(pattern, *distance) - '0');
        if (value > 1000000) value = 1000000;
    }
    return value;
}

/* Take `*`, `+`, `?`, or `{...}`. A `{` that does not count, as in `{id}`, is a plain character. */
static int accept_count(parser *pattern, int32_t *low, int32_t *high) {
    int64_t start = pattern->position;
    switch (peek(pattern)) {
    case '*':
    case '+':
    case '?':
        *low = peek(pattern) == '+';
        *high = peek(pattern) == '?' ? 1 : NO_LIMIT;
        take(pattern);
        return 1;
    case '{': break;
    default: return 0;
    }
    uint64_t distance = 1;
    *low = *high = number_ahead(pattern, &distance);
    if (ahead(pattern, distance) == ',') {
        ++distance;
        *high = number_ahead(pattern, &distance);
        if (*low == NO_LIMIT && *high == NO_LIMIT) return 0;
    } else if (*low == NO_LIMIT) {
        return 0;
    }
    if (ahead(pattern, distance) != '}') return 0;
    if (*low == NO_LIMIT) {
        fail(pattern, start, "write {0,5} for up to five times");
        return 0;
    }
    if (*high != NO_LIMIT && *high < *low) {
        fail(pattern, start, "the first number of this {...} is larger than the second");
        return 0;
    }
    for (; distance > 0; --distance) take(pattern);
    take(pattern);
    return 1;
}

static int64_t repeated_size(int64_t size, int32_t low, int32_t high) {
    int64_t most = MOST_STEPS + 1;
    int64_t steps;
    if (size == 0) return 0;
    if (high == NO_LIMIT) steps = low == 0 ? size + 2 : size * low + 1;
    else steps = size * low + (size + 1) * (high - low);
    return steps < most ? steps : most;
}

static uint32_t parse_repeat(parser *pattern) {
    int32_t low, high;
    int can_repeat;
    int64_t start = pattern->position;
    if (accept_count(pattern, &low, &high)) {
        return fail(pattern, start, "there is nothing to repeat before this");
    }
    uint32_t part = parse_part(pattern, &can_repeat);
    start = pattern->position;
    if (!accept_count(pattern, &low, &high)) return part;
    if (!can_repeat) return fail(pattern, start, "there is nothing to repeat before this");
    int64_t size = repeated_size(pattern->nodes[part].size, low, high);
    uint32_t repeat = new_node(pattern, size == 0 ? NODE_EMPTY : NODE_REPEAT, size);
    node *made = &pattern->nodes[repeat];
    made->low = low;
    made->high = high;
    made->child = part;
    made->lazy = (uint8_t)accept(pattern, '?');
    start = pattern->position;
    if (accept_count(pattern, &low, &high)) {
        return fail(pattern, start, "this repeats a repeat: write (?:...) around the first one");
    }
    return repeat;
}

/* Put `child` behind `last` in the chain of `parent`, and count its steps. */
static void adopt(parser *pattern, uint32_t parent, uint32_t *last, uint32_t child) {
    if (*last == 0) pattern->nodes[parent].child = child;
    else pattern->nodes[*last].next = child;
    *last = child;
    int64_t size = pattern->nodes[parent].size + pattern->nodes[child].size;
    pattern->nodes[parent].size = size <= MOST_STEPS ? size : MOST_STEPS + 1;
}

static uint32_t parse_sequence(parser *pattern) {
    uint32_t sequence = new_node(pattern, NODE_SEQUENCE, 0), last = 0;
    for (;;) {
        uint32_t next = peek(pattern);
        if (next == END_OF_PATTERN || next == '|' || next == ')') break;
        uint32_t part = parse_repeat(pattern);
        if (pattern->nodes[part].size > 0) adopt(pattern, sequence, &last, part);
    }
    return sequence;
}

static uint32_t parse_choice(parser *pattern) {
    uint32_t first = parse_sequence(pattern);
    if (peek(pattern) != '|') return first;
    uint32_t choice = new_node(pattern, NODE_CHOICE, 0), last = 0;
    adopt(pattern, choice, &last, first);
    while (accept(pattern, '|')) {
        adopt(pattern, choice, &last, parse_sequence(pattern));
        pattern->nodes[choice].size += 2;
    }
    return choice;
}

static void parse_switches(parser *pattern) {
    while (ahead(pattern, 0) == '(' && ahead(pattern, 1) == '?' &&
           (ahead(pattern, 2) == 'i' || ahead(pattern, 2) == 'm' || ahead(pattern, 2) == 's')) {
        int64_t start = pattern->position;
        take(pattern);
        take(pattern);
        do {
            switch (take(pattern)) {
            case 'i': pattern->any_case = 1; break;
            case 'm': pattern->lines = 1; break;
            case 's': pattern->any_line = 1; break;
            default:
                fail(pattern, start, "expected switches for the whole pattern, such as (?i) or (?ims)");
                return;
            }
        } while (!accept(pattern, ')'));
    }
}

/* The program. The size of a node says where its steps end, so no step has to be corrected later. */

typedef struct {
    const node *nodes;
    regex_step *steps;
    int32_t count;
    int32_t classes; /* Where they are in the program */
} writer;

static void write_step(writer *program, regex_step_kind kind, int32_t x, int32_t y) {
    program->steps[program->count++] = (regex_step){kind, x, y};
}

static void write_split(writer *program, int32_t inside, int32_t outside, int lazy) {
    write_step(program, STEP_SPLIT, lazy ? outside : inside, lazy ? inside : outside);
}

static void write_node(writer *program, uint32_t index) {
    const node *written = &program->nodes[index];
    int32_t end = program->count + (int32_t)written->size;
    switch (written->kind) {
    case NODE_EMPTY: break;
    case NODE_STEP:
        write_step(program, written->step.kind,
                   written->step.x + (written->step.kind == STEP_CLASS ? program->classes : 0), 0);
        break;
    case NODE_GROUP:
        write_step(program, STEP_SAVE, 2 * written->step.x, 0);
        write_node(program, written->child);
        write_step(program, STEP_SAVE, 2 * written->step.x + 1, 0);
        break;
    case NODE_SEQUENCE:
        for (uint32_t child = written->child; child != 0; child = program->nodes[child].next) {
            write_node(program, child);
        }
        break;
    case NODE_CHOICE:
        for (uint32_t child = written->child; child != 0; child = program->nodes[child].next) {
            const node *branch = &program->nodes[child];
            if (branch->next == 0) {
                write_node(program, child);
                break;
            }
            write_split(program, program->count + 1, program->count + (int32_t)branch->size + 2, 0);
            write_node(program, child);
            write_step(program, STEP_JUMP, end, 0);
        }
        break;
    case NODE_REPEAT: {
        if (written->high == NO_LIMIT) {
            /* The part, and a step that goes back to it. Without a first time, another one before it goes around. */
            if (written->low == 0) write_split(program, program->count + 1, end, written->lazy);
            for (int32_t time = 1; time < written->low; ++time) write_node(program, written->child);
            int32_t start = program->count;
            write_node(program, written->child);
            write_split(program, start, end, written->lazy);
            break;
        }
        for (int32_t time = 0; time < written->low; ++time) write_node(program, written->child);
        for (int32_t time = written->low; time < written->high; ++time) {
            write_split(program, program->count + 1, end, written->lazy);
            write_node(program, written->child);
        }
        break;
    }
    }
}

int64_t sigil_regex_find_name(const int32_t *names, uint64_t length, const uint8_t *name, uint64_t name_length) {
    for (uint64_t at = 0; at < length; at += 2 + (uint64_t)names[at + 1]) {
        uint64_t index = 0;
        if ((uint64_t)names[at + 1] != name_length) continue;
        while (index < name_length && names[at + 2 + index] == name[index]) ++index;
        if (index == name_length) return names[at];
    }
    return -1;
}

/* The bytes of the characters that every match starts with. */
static void write_prefix(cell_buffer *prefix, const regex_step *steps) {
    for (; steps->kind == STEP_CHAR || steps->kind == STEP_SAVE; ++steps) {
        uint8_t bytes[4];
        if (steps->kind == STEP_SAVE) continue;
        const uint8_t *end = sigil_utf8_write(bytes, (uint32_t)steps->x);
        for (const uint8_t *byte = bytes; byte < end; ++byte) put(prefix, *byte);
    }
}

static void append(int32_t **out, const cell_buffer *buffer) {
    if (buffer->count > 0) memcpy(*out, buffer->cells, buffer->count * sizeof(int32_t));
    *out += buffer->count;
}

static sigil_list *write_program(const parser *pattern, uint32_t root, const sigil_type_ops *ops) {
    int32_t count = (int32_t)pattern->nodes[root].size + 1;
    size_t start_of_classes = REGEX_HEADER + 3 * (size_t)count;
    regex_step *steps = calloc((size_t)count, sizeof(regex_step));
    if (steps == NULL) sigil_abort_oom();
    writer program = {pattern->nodes, steps, 0, (int32_t)start_of_classes};
    write_node(&program, root);
    write_step(&program, STEP_MATCH, 0, 0);

    cell_buffer prefix = {0};
    write_prefix(&prefix, steps);
    size_t start_of_prefix = start_of_classes + pattern->classes.count;
    size_t length = start_of_prefix + prefix.count + pattern->names.count;
    int32_t *cells = malloc(length * sizeof(int32_t));
    if (cells == NULL) sigil_abort_oom();
    cells[REGEX_SLOTS] = 2 * pattern->groups + 2;
    cells[REGEX_STEPS] = count;
    cells[REGEX_PREFIX] = (int32_t)start_of_prefix;
    cells[REGEX_PREFIX_LENGTH] = (int32_t)prefix.count;
    cells[REGEX_NAMES] = (int32_t)(start_of_prefix + prefix.count);
    memcpy(cells + REGEX_HEADER, steps, (size_t)count * sizeof(regex_step));
    int32_t *out = cells + start_of_classes;
    append(&out, &pattern->classes);
    append(&out, &prefix);
    append(&out, &pattern->names);

    sigil_list *made = sigil_list_new(ops, cells, length);
    if (made == NULL) sigil_abort_oom();
    free(cells);
    free(prefix.cells);
    free(steps);
    return made;
}

/* The program, or NULL with the problem. */
static sigil_list *compile(const sigil_string *text, const sigil_type_ops *ops, const char **problem,
                           int64_t *position) {
    parser pattern = {.text = text};
    new_node(&pattern, NODE_EMPTY, 0); /* The index 0 is no child. */
    parse_switches(&pattern);
    uint32_t root = parse_choice(&pattern);
    if (peek(&pattern) == ')') fail(&pattern, pattern.position, "this ')' has no '('");
    if (pattern.problem == NULL && pattern.nodes[root].size > MOST_STEPS) {
        fail(&pattern, 0, "the pattern has more than 10,000 steps when each {...} is written out");
    }
    sigil_list *program = pattern.problem == NULL ? write_program(&pattern, root, ops) : NULL;
    *problem = pattern.problem;
    *position = pattern.problem_position;
    free(pattern.nodes);
    free(pattern.classes.cells);
    free(pattern.names.cells);
    return program;
}

/* Result[list[int32], RegexError] */
typedef struct {
    uint8_t ok;
    sigil_list *program;
    struct {
        sigil_string *message;
        int64_t position;
    } error;
} parse_result;

void sigil_regex_parse(const sigil_string *pattern, const sigil_type_ops *ops, parse_result *result) {
    const char *problem;
    *result = (parse_result){0};
    result->program = compile(pattern, ops, &problem, &result->error.position);
    if (result->program != NULL) {
        result->ok = 1;
        return;
    }
    result->error.message = sigil_string_new((const uint8_t *)problem, strlen(problem), UINT64_MAX);
}

sigil_list *sigil_regex_compile(const sigil_string *pattern, const sigil_type_ops *ops) {
    const char *problem;
    int64_t position;
    sigil_list *program = compile(pattern, ops, &problem, &position);
    if (program == NULL) {
        fprintf(stderr, "Runtime error: regex.compile: %s (position %lld)\n", problem, (long long)position);
        exit(1);
    }
    return program;
}
