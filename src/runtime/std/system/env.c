#include "../../runtime_internal.h"

/* Natives of std.system.env. They read the process state and never block. Text that is
 * not UTF-8 becomes U+FFFD, as for input(). */

extern char **environ;

/* main hands its arguments over before module initialization. A C program that
 * links a Sigil library never does, so there args() is empty. */
static int32_t argument_count;
static char **argument_values;

/* Option[string] */
typedef struct {
    uint8_t present;
    sigil_string *value;
} text_option;

void sigil_env_start(int32_t argc, char **argv) {
    argument_count = argc;
    argument_values = argv;
}

static sigil_string *decode(const char *value, size_t length) {
    return sigil_string_from_input((const uint8_t *)value, length);
}

/* A list that takes the strings over. */
static sigil_list *string_list(sigil_string **items, size_t count, const sigil_type_ops *string_ops) {
    sigil_list *list = sigil_list_new(string_ops, items, count);
    if (list == NULL) sigil_abort_oom();
    for (size_t index = 0; index < count; ++index) sigil_string_release(items[index]);
    free(items);
    return list;
}

static sigil_string **string_array(size_t count) {
    if (count == 0) return NULL;
    sigil_string **items = calloc(count, sizeof(*items));
    if (items == NULL) sigil_abort_oom();
    return items;
}

/* The arguments after the program name. */
sigil_list *sigil_env_args(const sigil_type_ops *string_ops) {
    size_t count = argument_count > 1 ? (size_t)argument_count - 1 : 0;
    sigil_string **items = string_array(count);
    for (size_t index = 0; index < count; ++index) {
        const char *argument = argument_values[index + 1];
        items[index] = decode(argument, strlen(argument));
    }
    return string_list(items, count, string_ops);
}

void sigil_env_get(const sigil_string *name, text_option *result) {
    *result = (text_option){0};
    size_t length = (size_t)sigil_string_byte_length(name);
    const uint8_t *bytes = sigil_string_bytes(name);
    /* No variable has such a name, and getenv would match a part of an entry. */
    if (length == 0 || memchr(bytes, '=', length) != NULL || memchr(bytes, '\0', length) != NULL) return;
    char *key = sigil_string_to_cstr(name);
    const char *value = getenv(key);
    free(key);
    if (value == NULL) return;
    result->present = 1;
    result->value = decode(value, strlen(value));
}

/* The first of a repeated name wins, as for getenv. */
sigil_map *sigil_env_vars(const sigil_type_ops *name_ops, const sigil_type_ops *value_ops) {
    sigil_map *found = sigil_map_new(name_ops, value_ops, NULL, NULL, 0);
    if (found == NULL) sigil_abort_oom();
    for (char **entry = environ; entry != NULL && *entry != NULL; ++entry) {
        const char *separator = strchr(*entry, '=');
        if (separator == NULL || separator == *entry) continue;
        sigil_string *name = decode(*entry, (size_t)(separator - *entry));
        if (!sigil_map_contains(found, &name)) {
            sigil_string *value = decode(separator + 1, strlen(separator + 1));
            if (!sigil_map_set(found, &name, &value)) sigil_abort_oom();
            sigil_string_release(value);
        }
        sigil_string_release(name);
    }
    return found;
}
