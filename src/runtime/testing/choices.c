#include "../portability.h"
#include "property.h"

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <signal.h>
#include <stdio.h>
#ifdef __linux__
#include <sys/prctl.h>
#endif
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

/* The cases of one property test: where their choices come from, and what the runner learns about them.
 *
 * The runner starts the test binary in one of three ways:
 *   <test> run <runner> <shown file> <status file> <seed> <first case> <count>
 *   <test> replay <runner> <shown file> <status file> <choices file>
 *   <test> try <runner> <shown file> <status file> <arguments file>
 * The last one runs a case with these numbers as its arguments, and records the choices that draw them.
 * <runner> is its process id, or 0 for a case that may outlive it. <shown file> gets the arguments of
 * the case as text, unless it is empty.
 * The status file, never the output of the program, carries the protocol: the index of the case that runs,
 * all bits set once every case has passed, then the choices of the case if only one runs. It stays
 * valid when the program crashes. */

/* The runner neither shrinks nor replays a case with more choices than it records; see runner.py. */
enum { LARGEST_SIZE = 100, MOST_RECORDED = 1 << 16 };
/* Less than the time that the runner gives a case, so that the report can say what is wrong. */
enum { MOST_REFUSING_SECONDS = 5 };

static uint64_t random_state[4];
static uint64_t case_size;
static uint64_t grown_size; /* see sigil_grow_values */
static uint64_t current_case;
static time_t first_refusal; /* of the case, 0 before it */
static const uint64_t *given; /* the choices to replay, NULL in a new case */
static uint64_t given_count;
static const uint64_t *suggested; /* the arguments to try, NULL without them */
static uint64_t suggested_count;
static uint64_t used_count;
static int status_file = -1;
static pid_t status_owner; /* a process that the program forks must not speak for the test */
static uint8_t records;
static FILE *shown_file;

/* xoshiro256** seeded with SplitMix64, both by Blackman and Vigna: the same numbers on every machine. */

static uint64_t split_mix(uint64_t *state) {
    uint64_t mixed = (*state += UINT64_C(0x9e3779b97f4a7c15));
    mixed = (mixed ^ (mixed >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
    mixed = (mixed ^ (mixed >> 27)) * UINT64_C(0x94d049bb133111eb);
    return mixed ^ (mixed >> 31);
}

static uint64_t rotate_left(uint64_t value, int by) {
    return (value << by) | (value >> (64 - by));
}

uint64_t sigil_random(void) {
    uint64_t *state = random_state;
    uint64_t result = rotate_left(state[1] * 5, 7) * 9;
    uint64_t shifted = state[1] << 17;
    state[2] ^= state[0];
    state[3] ^= state[1];
    state[1] ^= state[2];
    state[0] ^= state[3];
    state[2] ^= shifted;
    state[3] = rotate_left(state[3], 45);
    return result;
}

uint64_t sigil_random_up_to(uint64_t last) {
    if (last == UINT64_MAX) return sigil_random();
    /* Skip the numbers below 2^64 mod count, so that each remainder is equally likely. */
    uint64_t count = last + 1;
    uint64_t skipped = -count % count;
    uint64_t number;
    do {
        number = sigil_random();
    } while (number < skipped);
    return number % count;
}

static void start_case(uint64_t seed, uint64_t index) {
    uint64_t state = index;
    state = seed ^ split_mix(&state);
    for (int word = 0; word < 4; ++word) random_state[word] = split_mix(&state);
    case_size = index % LARGEST_SIZE;
}

/* Choices */

static void write_status(const void *bytes, size_t length, off_t offset) {
    if (getpid() != status_owner) return;
    ssize_t written;
    do {
        written = pwrite(status_file, bytes, length, offset);
    } while (written < 0 && errno == EINTR);
    if (written != (ssize_t)length) {
        fputs("cannot write the status of the test\n", stderr);
        _exit(2);
    }
}

/* A program that ends early with status 0 has not written this. */
static void finish_run(void) {
    const uint64_t passed = UINT64_MAX;
    write_status(&passed, sizeof(passed), 0);
}

uint8_t sigil_choices_are_fresh(void) {
    return given == NULL;
}

uint64_t sigil_case_size(void) {
    return case_size > grown_size ? case_size : grown_size;
}

/* Values that a condition refuses */

uint64_t sigil_choices_mark(void) {
    return used_count;
}

void sigil_choices_reject(uint64_t mark) {
    if (given != NULL) {
        /* The shrinker turned a valid value into one that no test gets: the case counts as passed. */
        finish_run();
        _exit(0);
    }
    used_count = mark;
    if (records && mark < MOST_RECORDED && ftruncate(status_file, (off_t)(8 + mark * 8)) != 0) _exit(2);
}

uint64_t sigil_grow_values(uint64_t size) {
    uint64_t previous = grown_size;
    grown_size = size < LARGEST_SIZE ? size : LARGEST_SIZE;
    return previous;
}

uint8_t sigil_refused_too_long(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    if (first_refusal == 0) first_refusal = now.tv_sec;
    return now.tv_sec - first_refusal > MOST_REFUSING_SECONDS;
}

SIGIL_NORETURN void sigil_no_valid_value(const char *type, const char *condition, uint64_t attempts) {
    const uint64_t status[] = {UINT64_MAX - 1, current_case};
    if (status_file >= 0) write_status(status, sizeof(status), 0);
    if (attempts == 0) fprintf(stderr, "Runtime error: %s has no valid value: requires %s\n", type, condition);
    else
        fprintf(stderr, "Runtime error: no valid value of %s after %" PRIu64 " attempts: requires %s\n", type, attempts,
                condition);
    exit(1);
}

uint64_t sigil_choice(uint64_t last, uint64_t fresh) {
    if (status_file < 0) {
        fputs("Runtime error: std.language.testing: a draw outside the generator of a test\n", stderr);
        exit(1);
    }
    uint64_t choice = fresh;
    if (given != NULL) {
        if (used_count == given_count) {
            /* A case with more choices than the one it came from is not simpler: it counts as passed. */
            finish_run();
            _exit(0);
        }
        choice = given[used_count] < last ? given[used_count] : last;
    }
    if (records && used_count < MOST_RECORDED) write_status(&choice, sizeof(choice), (off_t)(8 + used_count * 8));
    ++used_count;
    return choice;
}

/* The operations of std.language.testing.Draw */

/* The numbers from `low` to `high` in order of simplicity: the one nearest to 0 comes first, then its
 * neighbors on both sides in turn, the higher one first, then what is left on the longer side. */
static int64_t nearest_to_zero(int64_t low, int64_t high) {
    return low > 0 ? low : high < 0 ? high : 0;
}

static uint64_t integer_to_choice(int64_t value, int64_t low, int64_t high) {
    int64_t middle = nearest_to_zero(low, high);
    uint64_t above = (uint64_t)high - (uint64_t)middle, below = (uint64_t)middle - (uint64_t)low;
    uint64_t both = above < below ? above : below;
    uint64_t distance = value >= middle ? (uint64_t)value - (uint64_t)middle : (uint64_t)middle - (uint64_t)value;
    if (distance == 0) return 0;
    if (distance > both) return distance + both;
    return value > middle ? 2 * distance - 1 : 2 * distance;
}

static int64_t choice_to_integer(uint64_t choice, int64_t low, int64_t high) {
    int64_t middle = nearest_to_zero(low, high);
    uint64_t above = (uint64_t)high - (uint64_t)middle, below = (uint64_t)middle - (uint64_t)low;
    uint64_t both = above < below ? above : below;
    uint8_t is_above = above > below;
    uint64_t distance = choice - both;
    if (choice <= 2 * both) {
        is_above = choice % 2 == 1;
        distance = choice / 2 + choice % 2;
    }
    return (int64_t)(is_above ? (uint64_t)middle + distance : (uint64_t)middle - distance);
}

/* Small numbers and the ends of the range find more bugs than a random one, so they come up more often. */
static int64_t random_integer(int64_t low, int64_t high) {
    uint64_t span = (uint64_t)high - (uint64_t)low;
    uint64_t kind = sigil_random_up_to(7);
    if (kind == 0) {
        const int64_t edges[] = {low, high, low + (span > 0), high - (span > 0), -1, 1, 0};
        int64_t edge = edges[sigil_random_up_to(sizeof(edges) / sizeof(*edges) - 1)];
        return edge < low ? low : edge > high ? high : edge;
    }
    if (kind < 5) {
        uint64_t near = 2 * (sigil_case_size() + 5);
        return choice_to_integer(sigil_random_up_to(near < span ? near : span), low, high);
    }
    /* Any length in bits is equally likely, so that numbers of every magnitude come up. */
    uint64_t choice = sigil_random() >> sigil_random_up_to(63);
    return choice_to_integer(choice <= span ? choice : sigil_random_up_to(span), low, high);
}

int64_t sigil_choose_integer(int64_t low, int64_t high) {
    uint64_t span = (uint64_t)high - (uint64_t)low;
    uint64_t fresh = given == NULL ? integer_to_choice(random_integer(low, high), low, high) : 0;
    return choice_to_integer(sigil_choice(span, fresh), low, high);
}

uint8_t sigil_next_suggestion(int64_t *number) {
    if (suggested_count == 0) return 0;
    --suggested_count;
    *number = (int64_t)*suggested++;
    return 1;
}

int64_t sigil_choose_given_integer(int64_t number, int64_t low, int64_t high) {
    int64_t nearest = number < low ? low : number > high ? high : number;
    uint64_t span = (uint64_t)high - (uint64_t)low;
    return choice_to_integer(sigil_choice(span, integer_to_choice(nearest, low, high)), low, high);
}

static void check_range(const char *operation, uint8_t is_valid) {
    if (is_valid) return;
    fprintf(stderr, "Runtime error: Draw.%s: low is above high, or not a finite number\n", operation);
    exit(1);
}

int32_t sigil_draw_int32(int32_t low, int32_t high) {
    check_range("int32", low <= high);
    return (int32_t)sigil_choose_integer(low, high);
}

int64_t sigil_draw_int64(int64_t low, int64_t high) {
    check_range("int64", low <= high);
    return sigil_choose_integer(low, high);
}

double sigil_draw_float64(double low, double high) {
    static const int64_t exact = INT64_C(1) << 53; /* every whole number up to it is a float64 */
    double span = high - low;
    check_range("float64", low <= high && span - span == 0);
    /* Whole numbers first: the ones in the range, unless there are none or too many. */
    uint8_t has_whole = low >= (double)-exact && high <= (double)exact;
    int64_t first = 0, last = -1;
    if (has_whole) {
        first = (int64_t)low + ((double)(int64_t)low < low);
        last = (int64_t)high - ((double)(int64_t)high > high);
        has_whole = first <= last;
    }
    if (has_whole && sigil_choice(1, sigil_random_up_to(3) != 0) == 0) return (double)sigil_choose_integer(first, last);
    double part = (double)sigil_choice((uint64_t)exact, sigil_random_up_to((uint64_t)exact)) / (double)exact;
    double value = low + part * span;
    return value > high ? high : value;
}

uint8_t sigil_draw_bool(void) {
    return (uint8_t)sigil_choice(1, sigil_random_up_to(1));
}

int32_t sigil_draw_size(void) {
    return (int32_t)sigil_choice(LARGEST_SIZE, sigil_random_up_to(case_size));
}

int32_t sigil_draw_choice(int32_t count) {
    if (count < 1) {
        fprintf(stderr, "Runtime error: Draw.choice: nothing to choose from: count is %d\n", (int)count);
        exit(1);
    }
    return (int32_t)sigil_choice((uint64_t)count - 1, sigil_random_up_to((uint64_t)count - 1));
}

/* Cases */

/* In objects.c. */
void sigil_test_finish(void);

/* Called for each argument of a case, once it has its value. */
void sigil_property_argument(const char *name, const shape *shape, const void *value) {
    if (shown_file == NULL || getpid() != status_owner) return;
    text_buffer text = {0};
    sigil_show(shape, value, &text);
    /* No value holds a NUL as it is shown, so NUL separates names and values. */
    fprintf(shown_file, "%s%c", name, '\0');
    fwrite(text.bytes, 1, text.length, shown_file);
    fputc('\0', shown_file);
    fflush(shown_file);
    free(text.bytes);
}

static int read_numbers(const char *path, const uint64_t **numbers, uint64_t *count) {
    FILE *file = fopen(path, "rbe");
    if (file == NULL) return 0;
    size_t capacity = 0;
    uint64_t *read = NULL;
    for (;;) {
        if (*count == capacity) {
            capacity = capacity == 0 ? 256 : capacity * 2;
            uint64_t *grown = realloc(read, capacity * sizeof(*read));
            if (grown == NULL) sigil_abort_oom();
            read = grown;
        }
        if (fread(&read[*count], sizeof(*read), 1, file) != 1) break;
        ++*count;
    }
    fclose(file);
    *numbers = read;
    return 1;
}

/* End with the runner, however it ends: nobody else would stop an endless case. */
static void follow(pid_t runner) {
    if (runner == 0) return;
#ifdef __linux__
    prctl(PR_SET_PDEATHSIG, SIGKILL);
#endif
    if (getppid() != runner) _exit(1);
}

int32_t sigil_property_run(int32_t argument_count, char **arguments, void (*run_case)(void)) {
    uint8_t replays = argument_count == 7 && strcmp(arguments[2], "replay") == 0;
    uint8_t tries = argument_count == 7 && strcmp(arguments[2], "try") == 0;
    if (!replays && !tries && (argument_count != 9 || strcmp(arguments[2], "run") != 0)) return 2;
    follow((pid_t)strtoull(arguments[3], NULL, 10));
    if (arguments[4][0] != '\0' && (shown_file = fopen(arguments[4], "wbe")) == NULL) return 2;
    status_owner = getpid();
    status_file = open(arguments[5], O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (status_file < 0) return 2;
    if (replays) {
        if (!read_numbers(arguments[6], &given, &given_count)) return 2;
        /* Nothing is made up, but the generators may still ask for random numbers. */
        start_case(0, 0);
        case_size = LARGEST_SIZE;
    }
    if (tries && !read_numbers(arguments[6], &suggested, &suggested_count)) return 2;
    uint8_t is_alone = replays || tries;
    uint64_t seed = is_alone ? 0 : strtoull(arguments[6], NULL, 10);
    uint64_t index = is_alone ? 0 : strtoull(arguments[7], NULL, 10);
    uint64_t end = index + (is_alone ? 1 : strtoull(arguments[8], NULL, 10));
    records = end - index == 1;
    for (; index < end; ++index) {
        write_status(&index, sizeof(index), 0);
        used_count = 0;
        current_case = index;
        first_refusal = 0;
        if (!replays) start_case(seed, index);
        run_case();
        sigil_test_finish();
    }
    finish_run();
    return 0;
}
