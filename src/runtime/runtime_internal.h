#ifndef SIGIL_RUNTIME_INTERNAL_H
#define SIGIL_RUNTIME_INTERNAL_H

#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "portability.h"

static inline int sigil_allocation_fits(uint64_t count, size_t element_size) {
    return element_size == 0 || count <= SIZE_MAX / element_size;
}

static inline int sigil_next_capacity(uint64_t capacity, uint64_t *next) {
    if (capacity > SIZE_MAX / 2) {
        return 0;
    }
    *next = capacity == 0 ? 4 : capacity * 2;
    return 1;
}

/* End the process, also from a worker: no memory is left to report the end of one. */
static inline SIGIL_NORETURN void sigil_abort_oom(void) {
    fflush(stdout);
    fputs("Runtime error: out of memory\n", stderr);
    fflush(stderr);
    abort();
}

/* What a program with workers adds to the runtime (src/runtime/workers). NULL in every other program, and
 * until the first worker starts. */
typedef struct {
    uint8_t (*in_worker)(void);
    /* Keep the message of a trap for `join`. */
    void (*report)(const char *message);
    /* End the worker that runs on this thread. */
    void (*trap)(void);
    /* Cancel the workers that this thread started, and return how many still run. */
    uint64_t (*cancel)(void);
    /* The process ends now, without waiting for the workers. */
    void (*leave)(void);
    /* A cancellation of the worker that runs on this thread waits in its event loop. */
    uint8_t (*cancel_waits)(void);
    /* Run `close` when the worker that runs on this thread traps. The same function again changes nothing. */
    void (*when_trapped)(void (*close)(void));
} sigil_worker_hooks;
extern const sigil_worker_hooks *sigil_workers;

static inline int sigil_in_worker(void) {
    return sigil_workers != NULL && sigil_workers->in_worker();
}

/* A failure of the program. Both run on the thread that failed: `sigil_report` prints a line that explains it,
 * and `sigil_stop` ends the process with an exit status, or like abort. In a worker they end only the worker. */
enum { SIGIL_ABORT = -1, SIGIL_TRAP = -2 };
void sigil_report(const char *format, ...);
SIGIL_NORETURN void sigil_stop(int status);
/* A position in the source: the name of the file, and the line and the column in the halves of a number. */
typedef uint64_t sigil_place;
void sigil_report_at(const char *file, sigil_place place, const char *format, ...);
/* What is wrong with the arguments of the operation that sigil_runtime_error reports. */
enum { SIGIL_EMPTY_SEPARATOR = 0, SIGIL_BAD_INDEX = 1, SIGIL_BAD_NUMBER = 2 };
/* A change of a frozen or a held value on this thread has printed its reason. */
extern SIGIL_THREAD_LOCAL uint8_t sigil_change_refused;
/* The clause of a contract that runs on this thread, for the report of a stop inside of it. Safe in a signal handler. */
void sigil_contract_report_clause(void);
/* The report of a stack overflow (stack.c): `main` starts it, and so does each thread that runs a fiber. */
void sigil_stack_watch(void);
void sigil_stack_watch_thread(void);
void sigil_stack_leave_thread(void);
/* Whether the fiber that runs overflowed its stack at an address; fiber.c sets it. */
extern uint8_t (*SIGIL_ATOMIC sigil_fiber_overflowed)(uintptr_t address);
/* End the report of a failed assertion of this thread, if it has one. */
void sigil_assert_return_stdout(void);

uint64_t sigil_hash_string(const char *value);

static inline void *sigil_alloc_payload(uint64_t count, size_t size, uint64_t alignment) {
    if (count == 0 || alignment == 0 || (alignment & (alignment - 1)) != 0 || !sigil_allocation_fits(count, size)) {
        return NULL;
    }
    size_t bytes = (size_t)(count * size);
    if (alignment <= SIGIL_MAX_ALIGNMENT) {
        return malloc(bytes);
    }
#ifdef _MSC_VER
    /* The compiler of Windows has no aligned_alloc in C, and its malloc aligns to 16 bytes on x86-64, which is the
       largest alignment that the ABI of that platform asks for. A greater alignment is not a storage that the
       runtime of Windows can give. */
    fputs("Runtime error: the runtime of Windows cannot align the storage of a value\n", stderr);
    abort();
#else
    if (bytes > SIZE_MAX - (size_t)alignment + 1) {
        return NULL;
    }
    size_t aligned_bytes = (bytes + (size_t)alignment - 1) & ~((size_t)alignment - 1);
    return aligned_alloc((size_t)alignment, aligned_bytes);
#endif
}

extern const uint8_t sigil_vtable_marker;
void *sigil_vtable_lookup(void *const *vtable, const char *name, uint64_t legacy_index);
/* Where the class of `object` keeps a field that its static base class has at `base_offset`. */
uint64_t sigil_class_field_offset(const void *object, uint64_t entry, uint64_t base_offset);

typedef struct sigil_string sigil_string;
void sigil_report_secondary(const sigil_string *message);
/* A test binary releases its resource scopes when an assertion fails (testing/scopes.c). */
extern void (*sigil_assert_hook)(const char *message);
extern void (*sigil_secondary_hook)(const char *message, int length);
/* What the running Task of a test is inside (testing/scopes.c). The executor names the slot of the Task and copies it
 * to the Tasks that it starts. */
extern SIGIL_THREAD_LOCAL void *sigil_test_root;
extern SIGIL_THREAD_LOCAL void **sigil_test_slot;
extern void *(*sigil_test_context_clone)(const void *parent);
extern void (*sigil_test_context_free)(void *context);
/* The record PipelineError of src/std/language/core.sl. */
typedef struct {
    sigil_string *code;
    sigil_string *message;
} sigil_pipeline_error_value;
/* Room for the longest float text: 17 digits, sign, point, and a 5 character exponent. */
#define SIGIL_FLOAT_TEXT_SIZE 32
#define SIGIL_COMPLEX_TEXT_SIZE (2 * SIGIL_FLOAT_TEXT_SIZE + 2)
/* float64 needs up to 17 digits, float32 up to 9 */
#define SIGIL_FLOAT_DIGITS 17
int sigil_float_digits(char digits[SIGIL_FLOAT_DIGITS], double value, int is_float32, int *exponent);
int sigil_float_text(char *out, double value, int is_float32);
int sigil_complex_text(char *out, double real, double imag);
sigil_string *sigil_float_fixed(double value, int64_t decimals);
sigil_string *sigil_format_i32(int32_t value);
sigil_string *sigil_format_i64(int64_t value);
sigil_string *sigil_integer_piece(int64_t value, void *storage);
sigil_string *sigil_format_f32(float value);
sigil_string *sigil_format_f64(double value);
sigil_string *sigil_format_complex(double real, double imag);
sigil_string *sigil_format_bool(int value);
int32_t sigil_parse_i32_value(const sigil_string *input, const char *file, sigil_place place);
int64_t sigil_parse_i64_value(const sigil_string *input, const char *file, sigil_place place);
float sigil_parse_f32_value(const sigil_string *input, const char *file, sigil_place place);
double sigil_parse_f64_value(const sigil_string *input, const char *file, sigil_place place);
int sigil_parse_bool_value(const sigil_string *input, const char *file, sigil_place place);
sigil_string *sigil_string_new(const uint8_t *bytes, uint64_t byte_length, uint64_t scalar_length);
sigil_string *sigil_string_measured(const uint8_t *bytes, uint64_t byte_length);
sigil_string *sigil_string_unwritten(uint64_t byte_length, uint64_t scalar_length);
sigil_string *sigil_string_new_static(const uint8_t *bytes, uint64_t byte_length, uint64_t scalar_length);
sigil_string *sigil_string_literal(const sigil_string *constant);
sigil_string *sigil_string_from_input(const uint8_t *bytes, uint64_t byte_length);
sigil_string *sigil_string_from_utf8(const uint8_t *bytes, uint64_t byte_length, uint64_t *bad_offset);
sigil_string *sigil_string_from_scalar(uint32_t scalar);
uint8_t sigil_string_to_scalar(const sigil_string *value, uint32_t *scalar);
void sigil_string_retain(sigil_string *value);
void sigil_string_release(sigil_string *value);

typedef void (*sigil_effect_frame_action)(void *payload);
typedef struct sigil_effect_parked sigil_effect_parked;
void *sigil_effect_frame_new(const void *source, uint64_t size, sigil_effect_frame_action retain,
                             sigil_effect_frame_action release);
void *sigil_effect_frame_new_owned(const void *source, uint64_t size, sigil_effect_frame_action retain,
                                   sigil_effect_frame_action release);
void *sigil_effect_frame_clone(const void *payload);
void *sigil_effect_frame_clone_inside(const void *payload, void *const *outer, uint64_t count);
void sigil_effect_frame_defer_clone(void **slot);
void sigil_effect_frame_defer_release(void *payload);
void sigil_effect_frame_defer_share(void **slot);
void sigil_effect_frame_retain(void *payload);
void *sigil_effect_frame_hold(void *payload);
void sigil_effect_frame_set_ancestor(void *payload, void *ancestor);
void sigil_effect_frame_set_cleanup(void *payload, sigil_effect_frame_action cleanup);
void sigil_effect_frame_clear_cleanup(void *payload);
void sigil_effect_frame_release(void *payload);
/* Park holds a frame reference; wake transfers it once, and release drops it if unwoken. */
sigil_effect_parked *sigil_effect_frame_park(void *payload);
void *sigil_effect_frame_wake(sigil_effect_parked *parked);
void sigil_effect_frame_park_release(sigil_effect_parked *parked);

uint64_t sigil_string_byte_length(const sigil_string *value);
const uint8_t *sigil_string_bytes(const sigil_string *value);
char *sigil_string_to_cstr(const sigil_string *value);
uint64_t sigil_string_scalar_length(const sigil_string *value);
/* Start at byte offset 0; a return value of 0 means no scalar was decoded. */
uint64_t sigil_string_next_scalar(const sigil_string *value, uint64_t byte_offset, uint32_t *scalar);
/* Read the scalar that ends at byte_offset, from the byte length down, and return where it starts. */
uint64_t sigil_string_previous_scalar(const sigil_string *value, uint64_t byte_offset, uint32_t *scalar);
uint8_t sigil_string_scalar_at(const sigil_string *value, uint64_t index, uint32_t *scalar);
uint8_t sigil_string_equals(const sigil_string *left, const sigil_string *right);
int32_t sigil_string_compare(const sigil_string *left, const sigil_string *right);
uint8_t sigil_string_contains(const sigil_string *text, const sigil_string *needle);
uint64_t sigil_string_hash(const sigil_string *value);
sigil_string *sigil_string_concat(const sigil_string *const *values, uint64_t count);

typedef void (*sigil_type_ops_copy)(void *destination, const void *source);
typedef void (*sigil_type_ops_retain)(void *value);
typedef void (*sigil_type_ops_release)(void *value);
typedef uint8_t (*sigil_type_ops_freeze)(void *value);
typedef uint8_t (*sigil_type_ops_equals)(const void *left, const void *right);
typedef uint64_t (*sigil_type_ops_hash)(const void *value);

typedef struct {
    uint64_t size;
    uint64_t alignment;
    uint8_t copy_owns;
    sigil_type_ops_copy copy;
    sigil_type_ops_retain retain;
    sigil_type_ops_release release;
    sigil_type_ops_freeze freeze;
    sigil_type_ops_equals equals;
    sigil_type_ops_hash hash;
    sigil_type_ops_equals content_equals;
    /* Set in every descriptor: a container stores and returns the value itself, so an
     * object or a nested collection stays one object. Code that builds a frozen
     * snapshot (tuples, records, copy_frozen) clears it to store frozen copies. */
    uint8_t shared;
} sigil_type_ops;

/* The enum values that the runtime makes itself (enums.c): a variant without fields, which is a constant and needs no
 * release, and one whose only field is an int32. The tag is the place of the variant in its enum. */
void *sigil_enum_unit(uint64_t tag);
void *sigil_enum_with_number(uint64_t tag, int32_t number);
void sigil_enum_release(void *object);

/* Put a value into or take it out of a container slot; the destination owns its reference or copy. */
static inline void sigil_value_copy(const sigil_type_ops *ops, void *destination, const void *source) {
    if (ops->copy != NULL && !ops->shared) {
        ops->copy(destination, source);
    } else {
        memcpy(destination, source, (size_t)ops->size);
    }
    if (ops->retain != NULL && (ops->shared || !ops->copy_owns)) {
        ops->retain(destination);
    }
}

static inline uint8_t sigil_value_equals(const sigil_type_ops *ops, const void *left, const void *right) {
    return ops->equals != NULL ? ops->equals(left, right) : memcmp(left, right, (size_t)ops->size) == 0;
}

/* Store a frozen snapshot, also of a type that containers share. */
static inline void sigil_value_snapshot(const sigil_type_ops *ops, void *destination, const void *source) {
    sigil_type_ops snapshot = *ops;
    snapshot.shared = 0;
    sigil_value_copy(&snapshot, destination, source);
}

typedef void (*sigil_junction_print)(const void *value);
typedef struct sigil_junction sigil_junction;

typedef struct {
    const sigil_type_ops *ops;
    const char *type_name;
    const void *value;
    sigil_junction_print print;
} sigil_junction_input;

typedef void (*sigil_junction_apply_binary)(const void *left, const void *right, void *result);

typedef struct {
    const char *left_type;
    const char *right_type;
    const sigil_type_ops *result_ops;
    const char *result_type;
    sigil_junction_print result_print;
    sigil_junction_apply_binary apply;
} sigil_junction_binary_case;

typedef void (*sigil_junction_apply_unary)(const void *value, void *result);

typedef struct {
    const char *input_type;
    const sigil_type_ops *result_ops;
    const char *result_type;
    sigil_junction_print result_print;
    sigil_junction_apply_unary apply;
} sigil_junction_unary_case;

typedef void (*sigil_junction_apply_write)(const void *receiver, const void *value, const void *previous);

typedef struct {
    const char *member_type;
    sigil_junction_apply_write apply;
    const void *value;
} sigil_junction_write_case;

typedef void (*sigil_junction_apply_call)(const void *const *arguments, void *result);

typedef struct {
    const sigil_junction *junction;
    const sigil_type_ops *ops;
    const char *type_name;
    const void *value;
} sigil_junction_call_argument;

typedef struct {
    uint64_t argument_count;
    const char *const *argument_types;
    const sigil_type_ops *result_ops;
    const char *result_type;
    sigil_junction_print result_print;
    sigil_junction_apply_call apply;
} sigil_junction_call_case;

typedef struct sigil_junction_retype_case {
    const char *source_type;
    const sigil_type_ops *target_ops;
    const char *target_type;
    sigil_junction_print target_print;
    const struct sigil_junction_retype_case *nested_cases;
    uint64_t nested_count;
    void (*convert)(const void *source, void *target);
} sigil_junction_retype_case;

sigil_junction *sigil_junction_new(uint8_t mode, const sigil_junction_input *items, uint64_t length);
sigil_junction *sigil_junction_share(uint8_t mode, const sigil_junction_input *items, uint64_t length);
sigil_junction *sigil_junction_retype(const sigil_junction *source, const sigil_junction_retype_case *cases,
                                     uint64_t case_count);
uint8_t sigil_junction_collapse_bool(const sigil_junction *junction);
uint8_t sigil_junction_freeze(const sigil_junction *junction);
sigil_junction *sigil_junction_copy(const sigil_junction *source);
void sigil_junction_retain(sigil_junction *junction);
void sigil_junction_release(sigil_junction *junction);
uint64_t sigil_junction_length(const sigil_junction *junction);
uint8_t sigil_junction_mode(const sigil_junction *junction);
const sigil_type_ops *sigil_junction_member_ops(const sigil_junction *junction, uint64_t index);
const char *sigil_junction_member_type(const sigil_junction *junction, uint64_t index);
const void *sigil_junction_member_value(const sigil_junction *junction, uint64_t index);
sigil_junction *sigil_junction_single(const sigil_junction *junction, int64_t index, const char *file, sigil_place place);
sigil_junction *sigil_junction_filter(const sigil_junction *source, const sigil_junction *mask, uint8_t keep_true);
sigil_junction *sigil_junction_map_binary(const sigil_junction *left, const sigil_junction *right, uint8_t mode,
                                          const sigil_junction_binary_case *cases, uint64_t case_count);
sigil_junction *sigil_junction_map_unary(const sigil_junction *operand, uint8_t mode,
                                         const sigil_junction_unary_case *cases, uint64_t case_count);
void sigil_junction_map_write(const sigil_junction *receiver, const void *value, const sigil_junction *previous,
                               const sigil_junction_write_case *cases, uint64_t case_count);
sigil_junction *sigil_junction_map_call(uint64_t argument_count, const sigil_junction_call_argument *arguments,
                                       uint8_t mode, const sigil_junction_call_case *cases, uint64_t case_count);
void sigil_junction_print_value(const sigil_junction *junction, uint8_t newline);
void sigil_junction_print_nested(const void *value);
void sigil_junction_print_none(const void *value);
void sigil_junction_print_bool(const void *value);
void sigil_junction_print_byte(const void *value);
void sigil_junction_print_i8(const void *value);
void sigil_junction_print_i32(const void *value);
void sigil_junction_print_i64(const void *value);
void sigil_junction_print_char(const void *value);
void sigil_junction_print_f32(const void *value);
void sigil_junction_print_f64(const void *value);
void sigil_junction_print_complex(const void *value);
void sigil_junction_print_string(const void *value);
uint8_t sigil_junction_equals(const sigil_junction *left, const sigil_junction *right);
uint64_t sigil_junction_hash(const sigil_junction *junction);

typedef struct sigil_list sigil_list;
typedef struct sigil_tuple sigil_tuple;
typedef struct sigil_set sigil_set;
typedef struct sigil_map sigil_map;
typedef struct sigil_array sigil_array;

sigil_list *sigil_list_new(const sigil_type_ops *ops, const void *values, uint64_t length);
sigil_list *sigil_list_new_frozen(const sigil_type_ops *ops, const void *values, uint64_t length);
sigil_list *sigil_list_copy_frozen(const sigil_list *source);
sigil_list *sigil_list_tail(const sigil_list *source, uint64_t start);
sigil_list *sigil_list_retype(const sigil_list *source, const sigil_type_ops *target_ops,
                              void (*convert)(const void *source, void *target));
sigil_list *sigil_list_retype_preserving(const sigil_list *source, const sigil_type_ops *target_ops,
                                         void (*convert)(const void *source, void *target));
uint8_t sigil_list_equals(const sigil_list *left, const sigil_list *right);
uint8_t sigil_list_content_equals(const sigil_list *left, const sigil_list *right);
uint64_t sigil_list_hash(const sigil_list *list);
void sigil_list_retain(sigil_list *list);
void sigil_list_release(sigil_list *list);
uint64_t sigil_list_len(const sigil_list *list);
uint64_t sigil_list_version(const sigil_list *list);
uint8_t sigil_list_get(const sigil_list *list, uint64_t index, void *destination);
uint8_t sigil_list_get_or(const sigil_list *list, uint64_t index, void *slot);
uint8_t sigil_list_contains(const sigil_list *list, const void *value);
uint8_t sigil_list_pop(sigil_list *list, uint64_t index, void *destination);
uint8_t sigil_list_append(sigil_list *list, const void *value);
uint8_t sigil_list_extend(sigil_list *list, const sigil_list *source);
uint8_t sigil_list_freeze(sigil_list *list);
/* Returns `frozen`; when it is set, explains on stderr why the program is about to trap. */
/* The same for a collection that the runtime is reading while a method of an element runs; see sigil_list_hold. */
uint8_t sigil_object_held_once(const void *object);
uint8_t sigil_refuse_change(uint8_t frozen, uint32_t held, const char *kind);

/* What a method did when its caller must tell "nothing to do" from a failure, which traps. */
enum { SIGIL_MEMBER_FAILED = 0, SIGIL_MEMBER_CHANGED = 1, SIGIL_MEMBER_UNCHANGED = 2 };

uint8_t sigil_list_set(sigil_list *list, uint64_t index, const void *value);
uint8_t sigil_list_insert(sigil_list *list, uint64_t index, const void *value);
uint8_t sigil_list_pop_last(sigil_list *list, void *destination);
uint8_t sigil_list_pop_first(sigil_list *list, void *destination);
uint8_t sigil_list_sort(sigil_list *list, uint8_t element, uint8_t descending);
uint8_t sigil_list_reverse(sigil_list *list);
uint8_t sigil_list_clear(sigil_list *list);

uint8_t sigil_string_starts_with(const sigil_string *value, const sigil_string *text);
uint8_t sigil_string_ends_with(const sigil_string *value, const sigil_string *text);
int64_t sigil_string_find(const sigil_string *value, const sigil_string *text);
sigil_list *sigil_string_split(const sigil_string *value, const sigil_string *separator, const sigil_type_ops *ops);
sigil_string *sigil_string_replace(const sigil_string *value, const sigil_string *old, const sigil_string *replacement);
sigil_string *sigil_string_trim(sigil_string *value);
sigil_string *sigil_string_trim_start(sigil_string *value);
sigil_string *sigil_string_trim_end(sigil_string *value);
int64_t sigil_string_find_last(const sigil_string *value, const sigil_string *text);
uint8_t sigil_string_split_once(const sigil_string *value, const sigil_string *separator, sigil_string *parts[2]);
sigil_list *sigil_string_lines(const sigil_string *value, const sigil_type_ops *ops);
sigil_string *sigil_string_lower(const sigil_string *value);
sigil_string *sigil_string_upper(const sigil_string *value);
sigil_string *sigil_string_slice(const sigil_string *value, int64_t start, int64_t end);
/* These return NULL for a negative count or width. */
sigil_string *sigil_string_repeat(const sigil_string *value, int64_t count);
sigil_string *sigil_string_pad_start(sigil_string *value, int64_t width, uint32_t fill);
sigil_string *sigil_string_pad_end(sigil_string *value, int64_t width, uint32_t fill);
sigil_string *sigil_string_join(const sigil_string *separator, const sigil_list *parts);
sigil_string *sigil_string_decode_utf8(const sigil_list *bytes);
sigil_string *sigil_string_decode_part(const sigil_list *bytes, int64_t start, int64_t end);
sigil_list *sigil_string_encode_utf8(const sigil_string *value, const sigil_type_ops *ops);

sigil_tuple *sigil_tuple_new(const sigil_type_ops *ops, const void *values, uint64_t length);
sigil_tuple *sigil_tuple_tail(const sigil_tuple *tuple);
sigil_tuple *sigil_tuple_retype_preserving(const sigil_tuple *source, const sigil_type_ops *target_ops,
                                           void (*convert)(const void *source, void *target));
sigil_tuple *sigil_tuple_copy_frozen(const sigil_tuple *tuple);
uint8_t sigil_tuple_equals(const sigil_tuple *left, const sigil_tuple *right);
uint8_t sigil_tuple_content_equals(const sigil_tuple *left, const sigil_tuple *right);
uint64_t sigil_tuple_hash(const sigil_tuple *tuple);
void sigil_tuple_retain(sigil_tuple *tuple);
void sigil_tuple_release(sigil_tuple *tuple);
uint64_t sigil_tuple_len(const sigil_tuple *tuple);
uint8_t sigil_tuple_contains(const sigil_tuple *tuple, const void *value);
uint8_t sigil_tuple_get(const sigil_tuple *tuple, uint64_t index, void *destination);
uint8_t sigil_tuple_freeze(sigil_tuple *tuple);
void *sigil_tuple_iterator_new(sigil_tuple *tuple, const sigil_type_ops *ops);
void *sigil_list_iterator_new(sigil_list *list, const sigil_type_ops *ops);
void *sigil_array_iterator_new(sigil_array *array, const sigil_type_ops *ops);
void *sigil_set_iterator_new(sigil_set *set, const sigil_type_ops *ops);
void *sigil_range_iterator_new(int32_t start, int32_t stop, int32_t step, uint8_t inclusive);
void *sigil_range_new(int32_t start, int32_t stop, int32_t step, uint8_t inclusive);
void *sigil_range_new_i64(int64_t start, int64_t stop, int64_t step, uint8_t inclusive);
void *sigil_range_iterator_new_i64(int64_t start, int64_t stop, int64_t step, uint8_t inclusive);
void *sigil_range_iterator_new_i8(int32_t start, int32_t stop, int32_t step, uint8_t inclusive);
void *sigil_range_iterator_new_byte(int32_t start, int32_t stop, int32_t step, uint8_t inclusive);
void sigil_range_retain(void *value);
void sigil_range_release(void *value);
uint8_t sigil_range_equals(const void *left, const void *right);
uint8_t sigil_range_equals_i64(const void *left, const void *right);
uint64_t sigil_range_hash(const void *value);
uint64_t sigil_range_hash_i64(const void *value);
uint8_t sigil_iterator_next(void *value, void *output);
/* Turn a new iterator over a list, tuple, array, string or range, so that it starts at the last element. */
void sigil_iterator_reverse(void *value);
/* Collect a new iterator of a built-in value, which cannot fail, and release it. */
sigil_list *sigil_iterator_to_list(void *value, const sigil_type_ops *ops);
void sigil_iterator_retain(void *value);
void sigil_iterator_release(void *value);
/* An iterator over a source that produces its own values, such as a generator.
 * pull returns 0 at the end, 1 with a value in output, or 2 with a new error in
 * *error, which the iterator keeps. release frees the source. */
enum { SIGIL_PULL_DONE, SIGIL_PULL_VALUE, SIGIL_PULL_ERROR };
typedef uint8_t (*sigil_iterator_pull)(void *source, void *output, sigil_pipeline_error_value *error);
void *sigil_pull_iterator_new(void *source, const sigil_type_ops *ops, sigil_iterator_pull pull,
                              void (*release)(void *source));

sigil_set *sigil_set_new(const sigil_type_ops *ops, const void *values, uint64_t length);
sigil_set *sigil_set_copy_frozen(const sigil_set *source);
sigil_set *sigil_set_retype(const sigil_set *source, const sigil_type_ops *target_ops,
                            void (*convert)(const void *source, void *target));
sigil_set *sigil_set_retype_preserving(const sigil_set *source, const sigil_type_ops *target_ops,
                                       void (*convert)(const void *source, void *target));
uint8_t sigil_set_equals(const sigil_set *left, const sigil_set *right);
uint8_t sigil_set_content_equals(const sigil_set *left, const sigil_set *right);
uint64_t sigil_set_hash(const sigil_set *set);
void sigil_set_retain(sigil_set *set);
void sigil_set_release(sigil_set *set);
uint64_t sigil_set_len(const sigil_set *set);
uint64_t sigil_set_version(const sigil_set *set);
uint8_t sigil_set_get(const sigil_set *set, uint64_t index, void *destination);
uint8_t sigil_set_contains(const sigil_set *set, const void *value);
uint8_t sigil_set_remove(sigil_set *set, const void *value, void *destination);
uint8_t sigil_set_insert(sigil_set *set, const void *value);
uint8_t sigil_set_freeze(sigil_set *set);
uint8_t sigil_set_add(sigil_set *set, const void *value);
uint8_t sigil_set_discard(sigil_set *set, const void *value);
uint8_t sigil_set_clear(sigil_set *set);

sigil_map *sigil_map_new(const sigil_type_ops *key_ops, const sigil_type_ops *value_ops, const void *keys,
                         const void *values, uint64_t length);
sigil_map *sigil_map_copy_frozen(const sigil_map *source);
sigil_map *sigil_map_retype(const sigil_map *source, const sigil_type_ops *key_ops, const sigil_type_ops *value_ops,
                            void (*convert_key)(const void *source, void *target),
                            void (*convert_value)(const void *source, void *target));
sigil_map *sigil_map_retype_preserving(const sigil_map *source, const sigil_type_ops *key_ops, const sigil_type_ops *value_ops,
                                       void (*convert_key)(const void *source, void *target),
                                       void (*convert_value)(const void *source, void *target));
uint8_t sigil_map_equals(const sigil_map *left, const sigil_map *right);
uint8_t sigil_map_content_equals(const sigil_map *left, const sigil_map *right);
uint64_t sigil_map_hash(const sigil_map *map);
void sigil_map_retain(sigil_map *map);
void sigil_map_release(sigil_map *map);
uint64_t sigil_map_len(const sigil_map *map);
uint64_t sigil_map_version(const sigil_map *map);
uint8_t sigil_map_get(const sigil_map *map, const void *key, void *value_destination);
uint8_t sigil_map_key_contains(const sigil_map *map, const void *key);
uint8_t sigil_map_value_contains(const sigil_map *map, const void *value);
uint8_t sigil_map_remove(sigil_map *map, const void *key, void *key_destination, void *value_destination);
uint8_t sigil_map_increment_i64(sigil_map *map, const void *key);
uint8_t sigil_map_set(sigil_map *map, const void *key, const void *value);
uint8_t sigil_map_freeze(sigil_map *map);
uint8_t sigil_map_contains(const sigil_map *map, const void *key);
uint8_t sigil_map_take(sigil_map *map, const void *key, void *value_destination);
uint8_t sigil_map_clear(sigil_map *map);
sigil_list *sigil_map_keys(const sigil_map *map);
sigil_list *sigil_map_values(const sigil_map *map);
sigil_array *sigil_array_new(const sigil_type_ops *ops, const void *values, uint64_t length);
sigil_array *sigil_array_copy_frozen(const sigil_array *source);
sigil_array *sigil_array_retype(const sigil_array *source, const sigil_type_ops *target_ops,
                                void (*convert)(const void *source, void *target));
sigil_array *sigil_array_retype_preserving(const sigil_array *source, const sigil_type_ops *target_ops,
                                           void (*convert)(const void *source, void *target));
/* An array whose elements `sigil_array_put` gives before any other use. */
sigil_array *sigil_array_new_unset(const sigil_type_ops *ops, uint64_t length);
void sigil_array_put(sigil_array *array, uint64_t index, const void *value);
void sigil_array_retain(sigil_array *array);
void sigil_array_release(sigil_array *array);
uint64_t sigil_array_len(const sigil_array *array);
const uint8_t *sigil_array_data(const sigil_array *array);
uint64_t sigil_array_version(const sigil_array *array);
uint8_t sigil_array_get(const sigil_array *array, uint64_t index, void *destination);
uint8_t sigil_array_get_or(const sigil_array *array, uint64_t index, void *slot);
uint8_t sigil_array_set(sigil_array *array, uint64_t index, const void *value);
uint8_t sigil_array_contains(const sigil_array *array, const void *value);
uint8_t sigil_array_equals(const sigil_array *left, const sigil_array *right);
uint8_t sigil_array_content_equals(const sigil_array *left, const sigil_array *right);
uint64_t sigil_array_hash(const sigil_array *array);
uint8_t sigil_array_freeze(sigil_array *array);
sigil_pipeline_error_value sigil_pipeline_error_new(const char *code, const char *message);
void sigil_pipeline_error_release(sigil_pipeline_error_value *error);
/* Store the error of an iterator, with references for the caller. */
void sigil_pipeline_error(const void *iterator, sigil_pipeline_error_value *error);
void sigil_pipeline_error_report(const sigil_string *code, const sigil_string *message);
void *sigil_string_iterator_new(sigil_string *string, const sigil_type_ops *ops);
void *sigil_map_iterator_new(sigil_map *map, const sigil_type_ops *ops, uint64_t key_offset, uint64_t value_offset);
uint8_t sigil_map_entry_at(const sigil_map *map, uint64_t index, void *key, void *value);
uint8_t sigil_map_iterator_get(const sigil_map *map, uint64_t index, void *destination, uint64_t key_offset,
                               uint64_t value_offset);
void *sigil_take_iterator_new(void *source, const sigil_type_ops *ops, int64_t count);
void *sigil_skip_iterator_new(void *source, const sigil_type_ops *ops, int64_t count);
void *sigil_transform_iterator_new(void *source, const sigil_type_ops *source_ops, const sigil_type_ops *output_ops,
                                    void *callback, void *callback_target, void *environment);
void *sigil_filter_iterator_new(void *source, const sigil_type_ops *ops, void *callback, void *callback_target,
                                void *environment);
void sigil_closure_retain(void *environment);
void sigil_closure_release(void *environment);
uint64_t sigil_class_new_id(void);
void *sigil_snapshot_enter(const void *source);
void sigil_snapshot_leave(void *token);
typedef struct {
    void *pending;
    uint8_t destroying;
} sigil_release_state;

/* Program code that runs inside a destructor releases its own objects at once. */
void sigil_class_retain(void *object);
/* A flag in the count of an object: a Weak refers to it (weak.c). */
#define SIGIL_CLASS_WATCHED (UINT64_C(1) << 62)
void sigil_weak_clear(void *object);
void sigil_class_release(void *object);
void sigil_class_release_last(void *object);
/* Set in the process that looks for unreachable objects of a test (testing/objects.c). It gets each object that would be
 * destroyed inside the release of another one, and returns whether the object must stay.
 *
 * The program goes on in another process. So where it is set, nothing may be released that reaches outside of the memory
 * of this process, or that runs code of the program: a file, a child process, a thread, a Task. What such a value holds
 * then counts as in use. tests/e2e/test_native_search_isolation.py knows the releases that need no check. */
extern uint8_t (*sigil_release_tracer)(void *object);
sigil_release_state sigil_class_release_suspend(void);
void sigil_class_release_restore(sigil_release_state state);
void sigil_class_refuse_frozen(const char *file, sigil_place place);
void sigil_print_char(uint32_t value);
void sigil_print_string(const sigil_string *value);
/* The printers called between the two write to the string that the second one returns. */
void sigil_text_begin(void);
sigil_string *sigil_text_end(void);
void sigil_print_string_value(const sigil_string *value);
void sigil_put_bytes(const void *bytes, uint64_t length);
void sigil_put(const char *text);
void sigil_put_char(char character);
void sigil_put_format(const char *format, ...);
typedef void (*sigil_value_printer)(const void *value);
/* A negative number, zero or a positive number: the first value comes before, with or after the second. */
typedef int32_t (*sigil_compare)(const void *left, const void *right);
sigil_compare sigil_list_order(uint8_t element);
void sigil_print_items(char open, char close, const void *values, uint64_t length, uint64_t size,
                       sigil_value_printer print);
void sigil_print_char_item(const void *item);
void sigil_print_string_item(const void *item);
/* A bounded item in the report of a failed assertion. */
void sigil_assert_item(const sigil_string *value);
void sigil_print_list(const sigil_list *list, sigil_value_printer print);
void sigil_print_tuple(const sigil_tuple *tuple, sigil_value_printer print);
void sigil_print_set(const sigil_set *set, sigil_value_printer print);
void sigil_print_array(const sigil_array *array, sigil_value_printer print);
void sigil_print_map(const sigil_map *map, sigil_value_printer print_key, sigil_value_printer print_value);

#endif
