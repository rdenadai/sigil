#include "runtime_internal.h"
#include "hash.h"

#include <inttypes.h>
#include <stdio.h>

typedef struct {
    const sigil_type_ops *ops;
    const char *type_name;
    void *value;
    sigil_junction_print print;
} sigil_junction_member;

struct sigil_junction {
    uint64_t refcount;
    uint8_t mode;
    uint64_t length;
    sigil_junction_member *members;
};

static sigil_junction *sigil_junction_build(
    uint8_t mode, const sigil_junction_input *items, uint64_t length,
    void (*put)(const sigil_type_ops *ops, void *destination, const void *source)
) {
    if (mode > 1 || (length != 0 && items == NULL) || !sigil_allocation_fits(length, sizeof(sigil_junction_member))) {
        abort();
    }
    sigil_junction *junction = malloc(sizeof(*junction));
    if (junction == NULL) sigil_abort_oom();
    junction->refcount = 1;
    junction->mode = mode;
    junction->length = length;
    junction->members = length == 0 ? NULL : calloc((size_t)length, sizeof(*junction->members));
    if (length != 0 && junction->members == NULL) sigil_abort_oom();

    for (uint64_t index = 0; index < length; ++index) {
        const sigil_junction_input *input = &items[index];
        if (input->ops == NULL || input->type_name == NULL || input->value == NULL) abort();
        void *value = sigil_alloc_payload(1, (size_t)input->ops->size, input->ops->alignment);
        if (value == NULL) sigil_abort_oom();
        put(input->ops, value, input->value);
        junction->members[index] = (sigil_junction_member){input->ops, input->type_name, value, input->print};
    }
    return junction;
}

sigil_junction *sigil_junction_new(uint8_t mode, const sigil_junction_input *items, uint64_t length) {
    return sigil_junction_build(mode, items, length, sigil_value_snapshot);
}

/* A junction of the values themselves, for one operation: the code that runs for each member can change them. */
sigil_junction *sigil_junction_share(uint8_t mode, const sigil_junction_input *items, uint64_t length) {
    return sigil_junction_build(mode, items, length, sigil_value_copy);
}

sigil_junction *sigil_junction_retype(const sigil_junction *source, const sigil_junction_retype_case *cases,
                                     uint64_t case_count) {
    if (source == NULL || (case_count != 0 && cases == NULL) ||
        !sigil_allocation_fits(source->length, sizeof(sigil_junction_input)) ||
        !sigil_allocation_fits(source->length, sizeof(sigil_junction *)) ||
        !sigil_allocation_fits(source->length, sizeof(void *))) {
        abort();
    }
    uint64_t length = source->length;
    sigil_junction_input *items = length == 0 ? NULL : calloc((size_t)length, sizeof(*items));
    sigil_junction **nested = length == 0 ? NULL : calloc((size_t)length, sizeof(*nested));
    void **converted = length == 0 ? NULL : calloc((size_t)length, sizeof(*converted));
    if (length != 0 && (items == NULL || nested == NULL || converted == NULL)) sigil_abort_oom();
    for (uint64_t index = 0; index < length; ++index) {
        const sigil_junction_member *member = &source->members[index];
        const sigil_junction_retype_case *selected = NULL;
        for (uint64_t case_index = 0; case_index < case_count; ++case_index) {
            if (strcmp(member->type_name, cases[case_index].source_type) == 0) {
                selected = &cases[case_index];
                break;
            }
        }
        if (selected == NULL || selected->target_ops == NULL) abort();
        const void *value = member->value;
        if (selected->nested_count != 0) {
            nested[index] = sigil_junction_retype(*(sigil_junction *const *)value, selected->nested_cases,
                                                  selected->nested_count);
            value = &nested[index];
        } else if (selected->convert != NULL) {
            converted[index] = sigil_alloc_payload(1, (size_t)selected->target_ops->size,
                                                   selected->target_ops->alignment);
            if (converted[index] == NULL) sigil_abort_oom();
            selected->convert(value, converted[index]);
            value = converted[index];
        }
        items[index] = (sigil_junction_input){selected->target_ops, selected->target_type, value,
                                               selected->target_print};
    }
    sigil_junction *result = sigil_junction_new(source->mode, items, length);
    for (uint64_t index = 0; index < length; ++index) {
        sigil_junction_release(nested[index]);
        if (converted[index] != NULL) {
            const sigil_type_ops *ops = items[index].ops;
            if (ops->release != NULL) ops->release(converted[index]);
            free(converted[index]);
        }
    }
    free(converted);
    free(nested);
    free(items);
    return result;
}

/* A junction of its own copies, which a tuple can freeze while the original stays free. */
sigil_junction *sigil_junction_copy(const sigil_junction *source) {
    if (source == NULL) return NULL;
    if (!sigil_allocation_fits(source->length, sizeof(sigil_junction_input))) sigil_abort_oom();
    sigil_junction_input *items = source->length == 0 ? NULL : malloc((size_t)source->length * sizeof(*items));
    if (source->length != 0 && items == NULL) sigil_abort_oom();
    for (uint64_t index = 0; index < source->length; ++index) {
        const sigil_junction_member *member = &source->members[index];
        items[index] = (sigil_junction_input){member->ops, member->type_name, member->value, member->print};
    }
    sigil_junction *copy = sigil_junction_new(source->mode, items, source->length);
    free(items);
    return copy;
}

void sigil_junction_retain(sigil_junction *junction) {
    if (junction != NULL) ++junction->refcount;
}

void sigil_junction_release(sigil_junction *junction) {
    if (junction == NULL || --junction->refcount != 0) return;
    for (uint64_t index = 0; index < junction->length; ++index) {
        sigil_junction_member *member = &junction->members[index];
        if (member->ops->release != NULL) member->ops->release(member->value);
        free(member->value);
    }
    free(junction->members);
    free(junction);
}

uint64_t sigil_junction_length(const sigil_junction *junction) {
    return junction == NULL ? 0 : junction->length;
}

uint8_t sigil_junction_mode(const sigil_junction *junction) {
    return junction == NULL ? 0 : junction->mode;
}

static uint8_t sigil_junction_member_bool(const sigil_junction_member *member) {
    if (strcmp(member->type_name, "bool") == 0) return *(const uint8_t *)member->value != 0;
    if (strncmp(member->type_name, "any[", 4) == 0 || strncmp(member->type_name, "all[", 4) == 0) {
        return sigil_junction_collapse_bool(*(sigil_junction *const *)member->value);
    }
    abort();
}

uint8_t sigil_junction_collapse_bool(const sigil_junction *junction) {
    if (junction == NULL) return 0;
    uint8_t result = junction->mode == 1;
    for (uint64_t index = 0; index < junction->length; ++index) {
        uint8_t value = sigil_junction_member_bool(&junction->members[index]);
        result = junction->mode == 1 ? (uint8_t)(result && value) : (uint8_t)(result || value);
    }
    return result;
}

uint8_t sigil_junction_freeze(const sigil_junction *junction) {
    if (junction == NULL) return 0;
    for (uint64_t index = 0; index < junction->length; ++index) {
        const sigil_junction_member *member = &junction->members[index];
        if (member->ops->freeze != NULL && !member->ops->freeze(member->value)) return 0;
    }
    return 1;
}

static const sigil_junction_member *sigil_junction_get(const sigil_junction *junction, uint64_t index) {
    return junction != NULL && index < junction->length ? &junction->members[index] : NULL;
}

const sigil_type_ops *sigil_junction_member_ops(const sigil_junction *junction, uint64_t index) {
    const sigil_junction_member *member = sigil_junction_get(junction, index);
    return member == NULL ? NULL : member->ops;
}

const char *sigil_junction_member_type(const sigil_junction *junction, uint64_t index) {
    const sigil_junction_member *member = sigil_junction_get(junction, index);
    return member == NULL ? NULL : member->type_name;
}

const void *sigil_junction_member_value(const sigil_junction *junction, uint64_t index) {
    const sigil_junction_member *member = sigil_junction_get(junction, index);
    return member == NULL ? NULL : member->value;
}

sigil_junction *sigil_junction_single(const sigil_junction *junction, int64_t index, const char *file,
                                      sigil_place place) {
    if (index < 0 || (uint64_t)index >= sigil_junction_length(junction)) {
        sigil_report_at(file, place, "Runtime error: junction index %lld out of range for length %llu",
                        (long long)index, (unsigned long long)sigil_junction_length(junction));
        sigil_stop(1);
    }
    const sigil_junction_member *member = sigil_junction_get(junction, index);
    sigil_junction_input input = {member->ops, member->type_name, member->value, member->print};
    return sigil_junction_new(junction->mode, &input, 1);
}

sigil_junction *sigil_junction_filter(const sigil_junction *source, const sigil_junction *mask, uint8_t keep_true) {
    if (source == NULL || mask == NULL || source->length != mask->length || source->mode != mask->mode) abort();
    if (!sigil_allocation_fits(source->length, sizeof(sigil_junction_input))) sigil_abort_oom();
    sigil_junction_input *items =
        source->length == 0 ? NULL : calloc((size_t)source->length, sizeof(*items));
    if (source->length != 0 && items == NULL) sigil_abort_oom();
    uint64_t length = 0;
    for (uint64_t index = 0; index < source->length; ++index) {
        const sigil_junction_member *mask_member = &mask->members[index];
        if (strcmp(mask_member->type_name, "bool") != 0) abort();
        uint8_t matches = (*(const uint8_t *)mask_member->value != 0) == (keep_true != 0);
        if (!matches) continue;
        const sigil_junction_member *member = &source->members[index];
        items[length++] = (sigil_junction_input){member->ops, member->type_name, member->value, member->print};
    }
    sigil_junction *result = sigil_junction_new(source->mode, items, length);
    free(items);
    return result;
}

typedef struct {
    uint64_t hash;
    const char *first_type;
    const char *second_type;
    const void *value;
} sigil_junction_type_case_entry;

static uint64_t sigil_junction_type_case_hash(const char *first_type, const char *second_type) {
    uint64_t hash = sigil_hash_string(first_type);
    hash ^= second_type == NULL ? 0x9e3779b97f4a7c15ULL : sigil_hash_string(second_type);
    return hash * 1099511628211ULL;
}

static uint8_t sigil_junction_type_case_matches(
    const sigil_junction_type_case_entry *entry, const char *first_type, const char *second_type, uint64_t hash
) {
    return entry->value != NULL && entry->hash == hash && strcmp(entry->first_type, first_type) == 0 &&
           ((entry->second_type == NULL && second_type == NULL) ||
            (entry->second_type != NULL && second_type != NULL && strcmp(entry->second_type, second_type) == 0));
}

static sigil_junction_type_case_entry *sigil_junction_type_case_table(uint64_t case_count, uint64_t *capacity_out) {
    if (case_count > UINT64_MAX / 2) sigil_abort_oom();
    uint64_t minimum_capacity = case_count * 2;
    uint64_t capacity = 1;
    while (capacity < minimum_capacity) {
        if (capacity > UINT64_MAX / 2) sigil_abort_oom();
        capacity *= 2;
    }
    if (!sigil_allocation_fits(capacity, sizeof(sigil_junction_type_case_entry))) sigil_abort_oom();
    sigil_junction_type_case_entry *table = calloc((size_t)capacity, sizeof(*table));
    if (table == NULL) sigil_abort_oom();
    *capacity_out = capacity;
    return table;
}

static void sigil_junction_type_case_insert(
    sigil_junction_type_case_entry *table, uint64_t capacity, const char *first_type, const char *second_type,
    const void *value
) {
    uint64_t hash = sigil_junction_type_case_hash(first_type, second_type);
    uint64_t slot = hash & (capacity - 1);
    while (table[slot].value != NULL) {
        if (sigil_junction_type_case_matches(&table[slot], first_type, second_type, hash)) return;
        slot = (slot + 1) & (capacity - 1);
    }
    table[slot] = (sigil_junction_type_case_entry){hash, first_type, second_type, value};
}

static const void *sigil_junction_type_case_find(
    const sigil_junction_type_case_entry *table, uint64_t capacity, const char *first_type,
    const char *second_type
) {
    uint64_t hash = sigil_junction_type_case_hash(first_type, second_type);
    uint64_t slot = hash & (capacity - 1);
    while (table[slot].value != NULL) {
        if (sigil_junction_type_case_matches(&table[slot], first_type, second_type, hash)) {
            return table[slot].value;
        }
        slot = (slot + 1) & (capacity - 1);
    }
    return NULL;
}

void sigil_junction_map_write(const sigil_junction *receiver, const void *value, const sigil_junction *previous,
                               const sigil_junction_write_case *cases, uint64_t case_count) {
    if (receiver == NULL || value == NULL || cases == NULL) abort();
    if (previous != NULL && (previous->mode != receiver->mode || previous->length != receiver->length)) abort();
    uint64_t table_capacity = 0;
    sigil_junction_type_case_entry *table = NULL;
    if (case_count >= 8) {
        table = sigil_junction_type_case_table(case_count, &table_capacity);
        for (uint64_t index = 0; index < case_count; ++index) {
            sigil_junction_type_case_insert(table, table_capacity, cases[index].member_type, NULL, &cases[index]);
        }
    }
    for (uint64_t index = 0; index < receiver->length; ++index) {
        const sigil_junction_member *member = &receiver->members[index];
        const sigil_junction_write_case *selected =
            table == NULL ? NULL : sigil_junction_type_case_find(table, table_capacity, member->type_name, NULL);
        if (table == NULL) {
            for (uint64_t case_index = 0; case_index < case_count; ++case_index) {
                if (strcmp(cases[case_index].member_type, member->type_name) == 0) {
                    selected = &cases[case_index];
                    break;
                }
            }
        }
        if (selected == NULL || selected->apply == NULL) abort();
        selected->apply(member->value, selected->value == NULL ? value : selected->value,
                        previous == NULL ? NULL : previous->members[index].value);
    }
    free(table);
}

sigil_junction *sigil_junction_map_binary(const sigil_junction *left, const sigil_junction *right, uint8_t mode,
                                          const sigil_junction_binary_case *cases, uint64_t case_count) {
    uint64_t left_length = sigil_junction_length(left);
    uint64_t right_length = sigil_junction_length(right);
    if (right_length != 0 && left_length > UINT64_MAX / right_length) sigil_abort_oom();
    uint64_t length = left_length * right_length;
    if (!sigil_allocation_fits(length, sizeof(sigil_junction_input)) ||
        !sigil_allocation_fits(length, sizeof(void *))) {
        sigil_abort_oom();
    }
    sigil_junction_input *items = length == 0 ? NULL : calloc((size_t)length, sizeof(*items));
    void **temporary_values = length == 0 ? NULL : calloc((size_t)length, sizeof(*temporary_values));
    if (length != 0 && (items == NULL || temporary_values == NULL)) sigil_abort_oom();
    uint64_t table_capacity = 0;
    sigil_junction_type_case_entry *table = NULL;
    if (case_count >= 8) {
        table = sigil_junction_type_case_table(case_count, &table_capacity);
        for (uint64_t index = 0; index < case_count; ++index) {
            sigil_junction_type_case_insert(
                table, table_capacity, cases[index].left_type, cases[index].right_type, &cases[index]
            );
        }
    }

    uint64_t output_index = 0;
    for (uint64_t left_index = 0; left_index < left_length; ++left_index) {
        const sigil_junction_member *left_member = sigil_junction_get(left, left_index);
        for (uint64_t right_index = 0; right_index < right_length; ++right_index) {
            const sigil_junction_member *right_member = sigil_junction_get(right, right_index);
            const sigil_junction_binary_case *selected =
                table == NULL ? NULL : sigil_junction_type_case_find(
                                           table, table_capacity, left_member->type_name, right_member->type_name
                                       );
            if (table == NULL) {
                for (uint64_t case_index = 0; case_index < case_count; ++case_index) {
                    const sigil_junction_binary_case *candidate = &cases[case_index];
                    if (strcmp(candidate->left_type, left_member->type_name) == 0 &&
                        strcmp(candidate->right_type, right_member->type_name) == 0) {
                        selected = candidate;
                        break;
                    }
                }
            }
            if (selected == NULL || selected->result_ops == NULL || selected->apply == NULL) abort();
            void *value = sigil_alloc_payload(1, (size_t)selected->result_ops->size, selected->result_ops->alignment);
            if (value == NULL) sigil_abort_oom();
            selected->apply(left_member->value, right_member->value, value);
            items[output_index] = (sigil_junction_input){
                selected->result_ops,
                selected->result_type,
                value,
                selected->result_print,
            };
            temporary_values[output_index] = value;
            output_index++;
        }
    }

    sigil_junction *result = sigil_junction_new(mode, items, length);
    for (uint64_t index = 0; index < length; ++index) {
        if (items[index].ops->release != NULL) items[index].ops->release(temporary_values[index]);
        free(temporary_values[index]);
    }
    free(temporary_values);
    free(items);
    free(table);
    return result;
}

sigil_junction *sigil_junction_map_unary(const sigil_junction *operand, uint8_t mode,
                                         const sigil_junction_unary_case *cases, uint64_t case_count) {
    uint64_t length = sigil_junction_length(operand);
    if (!sigil_allocation_fits(length, sizeof(sigil_junction_input)) ||
        !sigil_allocation_fits(length, sizeof(void *))) {
        sigil_abort_oom();
    }
    sigil_junction_input *items = length == 0 ? NULL : calloc((size_t)length, sizeof(*items));
    void **temporary_values = length == 0 ? NULL : calloc((size_t)length, sizeof(*temporary_values));
    if (length != 0 && (items == NULL || temporary_values == NULL)) sigil_abort_oom();
    uint64_t table_capacity = 0;
    sigil_junction_type_case_entry *table = NULL;
    if (case_count >= 8) {
        table = sigil_junction_type_case_table(case_count, &table_capacity);
        for (uint64_t index = 0; index < case_count; ++index) {
            sigil_junction_type_case_insert(table, table_capacity, cases[index].input_type, NULL, &cases[index]);
        }
    }

    for (uint64_t index = 0; index < length; ++index) {
        const sigil_junction_member *member = sigil_junction_get(operand, index);
        const sigil_junction_unary_case *selected =
            table == NULL ? NULL : sigil_junction_type_case_find(table, table_capacity, member->type_name, NULL);
        if (table == NULL) {
            for (uint64_t case_index = 0; case_index < case_count; ++case_index) {
                if (strcmp(cases[case_index].input_type, member->type_name) == 0) {
                    selected = &cases[case_index];
                    break;
                }
            }
        }
        if (selected == NULL || selected->result_ops == NULL || selected->apply == NULL) abort();
        void *value = sigil_alloc_payload(1, (size_t)selected->result_ops->size, selected->result_ops->alignment);
        if (value == NULL) sigil_abort_oom();
        selected->apply(member->value, value);
        items[index] = (sigil_junction_input){
            selected->result_ops,
            selected->result_type,
            value,
            selected->result_print,
        };
        temporary_values[index] = value;
    }

    sigil_junction *result = sigil_junction_new(mode, items, length);
    for (uint64_t index = 0; index < length; ++index) {
        if (items[index].ops->release != NULL) items[index].ops->release(temporary_values[index]);
        free(temporary_values[index]);
    }
    free(temporary_values);
    free(items);
    free(table);
    return result;
}

static uint64_t sigil_junction_call_signature_hash(uint64_t argument_count, const char *const *argument_types) {
    uint64_t hash = 1469598103934665603ULL;
    for (uint64_t index = 0; index < argument_count; ++index) {
        hash ^= sigil_hash_string(argument_types[index]);
        hash *= 1099511628211ULL;
    }
    return hash ^ argument_count;
}

static uint8_t sigil_junction_call_signatures_equal(
    uint64_t argument_count, const char *const *left, const char *const *right
) {
    for (uint64_t index = 0; index < argument_count; ++index) {
        if (strcmp(left[index], right[index]) != 0) return 0;
    }
    return 1;
}

static const sigil_junction_call_case **sigil_junction_build_call_lookup(
    uint64_t argument_count, const sigil_junction_call_case *cases, uint64_t case_count, uint64_t *capacity_out
) {
    if (case_count > UINT64_MAX / 2) sigil_abort_oom();
    uint64_t capacity = 1;
    uint64_t minimum_capacity = case_count * 2;
    while (capacity < minimum_capacity) {
        if (capacity > UINT64_MAX / 2) sigil_abort_oom();
        capacity *= 2;
    }
    if (!sigil_allocation_fits(capacity, sizeof(const sigil_junction_call_case *))) sigil_abort_oom();
    const sigil_junction_call_case **lookup = calloc((size_t)capacity, sizeof(*lookup));
    if (lookup == NULL) sigil_abort_oom();

    for (uint64_t index = 0; index < case_count; ++index) {
        const sigil_junction_call_case *candidate = &cases[index];
        if (candidate->argument_count != argument_count ||
            (argument_count != 0 && candidate->argument_types == NULL)) {
            abort();
        }
        uint64_t hash = sigil_junction_call_signature_hash(argument_count, candidate->argument_types);
        uint64_t slot = hash & (capacity - 1);
        while (lookup[slot] != NULL) {
            const sigil_junction_call_case *existing = lookup[slot];
            if (sigil_junction_call_signature_hash(argument_count, existing->argument_types) == hash &&
                sigil_junction_call_signatures_equal(argument_count, existing->argument_types,
                                                     candidate->argument_types)) {
                break;
            }
            slot = (slot + 1) & (capacity - 1);
        }
        if (lookup[slot] == NULL) lookup[slot] = candidate;
    }
    *capacity_out = capacity;
    return lookup;
}

static const sigil_junction_call_case *sigil_junction_find_call_case(
    uint64_t argument_count, const char *const *argument_types, const sigil_junction_call_case **lookup,
    uint64_t capacity
) {
    uint64_t hash = sigil_junction_call_signature_hash(argument_count, argument_types);
    uint64_t slot = hash & (capacity - 1);
    while (lookup[slot] != NULL) {
        const sigil_junction_call_case *candidate = lookup[slot];
        if (sigil_junction_call_signature_hash(argument_count, candidate->argument_types) == hash &&
            sigil_junction_call_signatures_equal(argument_count, candidate->argument_types, argument_types)) {
            return candidate;
        }
        slot = (slot + 1) & (capacity - 1);
    }
    return NULL;
}

static const sigil_junction_call_case *sigil_junction_find_call_case_linear(
    uint64_t argument_count, const char *const *argument_types, const sigil_junction_call_case *cases,
    uint64_t case_count
) {
    for (uint64_t case_index = 0; case_index < case_count; ++case_index) {
        const sigil_junction_call_case *candidate = &cases[case_index];
        if (candidate->argument_count == argument_count &&
            (argument_count == 0 || sigil_junction_call_signatures_equal(
                                        argument_count, candidate->argument_types, argument_types))) {
            return candidate;
        }
    }
    return NULL;
}

sigil_junction *sigil_junction_map_call(uint64_t argument_count, const sigil_junction_call_argument *arguments,
                                       uint8_t mode, const sigil_junction_call_case *cases, uint64_t case_count) {
    if (argument_count != 0 && arguments == NULL) abort();
    uint64_t length = 1;
    for (uint64_t index = 0; index < argument_count; ++index) {
        uint64_t count = arguments[index].junction == NULL ? 1 : sigil_junction_length(arguments[index].junction);
        if (count != 0 && length > UINT64_MAX / count) sigil_abort_oom();
        length *= count;
    }
    if (!sigil_allocation_fits(length, sizeof(sigil_junction_input)) ||
        !sigil_allocation_fits(length, sizeof(void *)) ||
        !sigil_allocation_fits(argument_count, sizeof(void *)) ||
        !sigil_allocation_fits(argument_count, sizeof(char *))) {
        sigil_abort_oom();
    }
    sigil_junction_input *items = length == 0 ? NULL : calloc((size_t)length, sizeof(*items));
    void **temporary_values = length == 0 ? NULL : calloc((size_t)length, sizeof(*temporary_values));
    const void **values = argument_count == 0 ? NULL : calloc((size_t)argument_count, sizeof(*values));
    const char **types = argument_count == 0 ? NULL : calloc((size_t)argument_count, sizeof(*types));
    if ((length != 0 && (items == NULL || temporary_values == NULL)) ||
        (argument_count != 0 && (values == NULL || types == NULL))) {
        sigil_abort_oom();
    }
    uint64_t case_capacity = 0;
    const sigil_junction_call_case **case_lookup = NULL;
    if (case_count >= 8) {
        case_lookup = sigil_junction_build_call_lookup(argument_count, cases, case_count, &case_capacity);
    }

    for (uint64_t output_index = 0; output_index < length; ++output_index) {
        uint64_t remainder = output_index;
        for (uint64_t reverse_index = argument_count; reverse_index > 0; --reverse_index) {
            uint64_t index = reverse_index - 1;
            const sigil_junction_call_argument *argument = &arguments[index];
            if (argument->junction == NULL) {
                values[index] = argument->value;
                types[index] = argument->type_name;
                continue;
            }
            uint64_t count = sigil_junction_length(argument->junction);
            uint64_t member_index = remainder % count;
            remainder /= count;
            const sigil_junction_member *member = sigil_junction_get(argument->junction, member_index);
            values[index] = member->value;
            types[index] = member->type_name;
        }
        const sigil_junction_call_case *selected =
            case_lookup == NULL
                ? sigil_junction_find_call_case_linear(argument_count, types, cases, case_count)
                : sigil_junction_find_call_case(argument_count, types, case_lookup, case_capacity);
        if (selected == NULL || selected->result_ops == NULL || selected->apply == NULL) abort();
        void *value = sigil_alloc_payload(1, (size_t)selected->result_ops->size, selected->result_ops->alignment);
        if (value == NULL) sigil_abort_oom();
        selected->apply(values, value);
        items[output_index] = (sigil_junction_input){
            selected->result_ops,
            selected->result_type,
            value,
            selected->result_print,
        };
        temporary_values[output_index] = value;
    }

    sigil_junction *result = sigil_junction_new(mode, items, length);
    for (uint64_t index = 0; index < length; ++index) {
        if (items[index].ops->release != NULL) items[index].ops->release(temporary_values[index]);
        free(temporary_values[index]);
    }
    free(types);
    free(values);
    free(case_lookup);
    free(temporary_values);
    free(items);
    return result;
}

void sigil_junction_print_value(const sigil_junction *junction, uint8_t newline) {
    if (newline && sigil_workers != NULL) {
        /* One write for the whole text: the output of another worker must not come between its parts. */
        sigil_text_begin();
        sigil_junction_print_value(junction, 0);
        sigil_string *text = sigil_text_end();
        sigil_print_string(text);
        sigil_string_release(text);
        return;
    }
    sigil_put(junction != NULL && junction->mode == 1 ? "all(" : "any(");
    if (junction != NULL) {
        for (uint64_t index = 0; index < junction->length; ++index) {
            if (index != 0) sigil_put(", ");
            const sigil_junction_member *member = &junction->members[index];
            if (member->print == NULL) {
                sigil_put("<unprintable>");
            } else {
                member->print(member->value);
            }
        }
    }
    sigil_put_char(')');
    if (newline) sigil_put_char('\n');
}

void sigil_junction_print_nested(const void *value) {
    const sigil_junction *junction = *(sigil_junction *const *)value;
    sigil_junction_print_value(junction, 0);
}

void sigil_junction_print_none(const void *value) {
    (void)value;
    sigil_put("none");
}

void sigil_junction_print_bool(const void *value) {
    sigil_put(*(const uint8_t *)value ? "true" : "false");
}

void sigil_junction_print_byte(const void *value) {
    sigil_put_format("%" PRIu8, *(const uint8_t *)value);
}

void sigil_junction_print_i8(const void *value) {
    sigil_put_format("%" PRId8, *(const int8_t *)value);
}

void sigil_junction_print_i32(const void *value) {
    sigil_put_format("%" PRId32, *(const int32_t *)value);
}

void sigil_junction_print_i64(const void *value) {
    sigil_put_format("%" PRId64, *(const int64_t *)value);
}

void sigil_junction_print_char(const void *value) {
    sigil_put_format("U+%04" PRIX32, *(const uint32_t *)value);
}

void sigil_junction_print_f32(const void *value) {
    char text[SIGIL_FLOAT_TEXT_SIZE];
    sigil_float_text(text, *(const float *)value, 1);
    sigil_put(text);
}

void sigil_junction_print_f64(const void *value) {
    char text[SIGIL_FLOAT_TEXT_SIZE];
    sigil_float_text(text, *(const double *)value, 0);
    sigil_put(text);
}

void sigil_junction_print_complex(const void *value) {
    const struct {
        double real;
        double imag;
    } *complex = *(const void *const *)value;
    if (complex == NULL) abort();
    char text[SIGIL_COMPLEX_TEXT_SIZE];
    sigil_complex_text(text, complex->real, complex->imag);
    sigil_put(text);
}

void sigil_junction_print_string(const void *value) {
    const sigil_string *string = *(sigil_string *const *)value;
    if (string == NULL) {
        sigil_put("null");
        return;
    }
    const uint8_t *bytes = sigil_string_bytes(string);
    uint64_t length = sigil_string_byte_length(string);
    sigil_put_char('\'');
    for (uint64_t index = 0; index < length; ++index) {
        uint8_t byte = bytes[index];
        if (byte == '\\' || byte == '\'') {
            sigil_put_char('\\');
            sigil_put_char((char)byte);
        } else if (byte == '\n') {
            sigil_put("\\n");
        } else if (byte == '\r') {
            sigil_put("\\r");
        } else if (byte == '\t') {
            sigil_put("\\t");
        } else if (byte < 0x20) {
            sigil_put_format("\\x%02" PRIX8, byte);
        } else {
            sigil_put_char((char)byte);
        }
    }
    sigil_put_char('\'');
}

uint8_t sigil_junction_equals(const sigil_junction *left, const sigil_junction *right) {
    if (left == right) return 1;
    if (left == NULL || right == NULL || left->mode != right->mode || left->length != right->length) return 0;
    for (uint64_t index = 0; index < left->length; ++index) {
        const sigil_junction_member *left_member = &left->members[index];
        const sigil_junction_member *right_member = &right->members[index];
        if (strcmp(left_member->type_name, right_member->type_name) != 0 || left_member->ops->equals == NULL ||
            !left_member->ops->equals(left_member->value, right_member->value)) {
            return 0;
        }
    }
    return 1;
}

uint64_t sigil_junction_hash(const sigil_junction *junction) {
    if (junction == NULL) return 0;
    uint64_t hash = 1469598103934665603ULL ^ junction->mode;
    for (uint64_t index = 0; index < junction->length; ++index) {
        const sigil_junction_member *member = &junction->members[index];
        hash = sigil_hash_combine(hash, sigil_hash_string(member->type_name));
        hash = sigil_hash_combine(hash, member->ops->hash == NULL ? 0 : member->ops->hash(member->value));
    }
    return hash ^ junction->length;
}
