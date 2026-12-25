# Pass Sigil functions to C as callbacks.

extern 'C' fn malloc(size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn puts(text: ptr[byte]) -> int32
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn memcmp(left: ptr[byte], right: ptr[byte], count: int64) -> int32

# `cfn[P..., R]` is a C function pointer: the parameter types, then the
# return type. Only a parameter of an import has this type.
extern 'C' fn qsort(base: ptr[byte], count: int64, size: int64, compare: cfn[ptr[byte], ptr[byte], int32]) -> None

# A callback is a top-level function or a lambda that captures nothing, with
# exactly the types of its cfn type and no effects.
fn ascending(left: ptr[byte], right: ptr[byte]) -> int32:
    unsafe:
        return memcmp(left, right, 1)

fn main() -> int32:
    unsafe:
        let letters = malloc(16)
        if letters.is_null():
            return 1
        snprintf(letters, 16, '%s', 'callback')

        qsort(letters, 8, 1, ascending)
        puts(letters)

        # A lambda takes its parameter types from the cfn type.
        qsort(letters, 8, 1, lambda left, right => memcmp(right, left, 1))
        puts(letters)

        free(letters)
    return 0
