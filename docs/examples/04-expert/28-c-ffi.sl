# Call C library functions, and export a Sigil function to C.

# An import names the C function and its signature. A `string` argument
# reaches C as a temporary NUL-terminated copy that lives for the call.
extern 'C' fn strlen(text: string) -> int64
extern 'C' fn abs(value: int32) -> int32

# A returned `cstring` is borrowed from C and may be null. An import that
# returns a pointer cannot take a `string`: the pointer could point into the
# temporary copy, which is freed when the call returns.
extern 'C' fn getenv(name: ptr[byte]) -> cstring

# `ptr[T]` is an opaque C pointer: pass it, compare it, check it for null.
extern 'C' fn malloc(size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn puts(text: ptr[byte]) -> int32

# A variadic import ends with `...`. Extra arguments are int32, int64,
# float64, ptr[T], cstring, or string.
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32

# `as` gives the C name when the Sigil name differs.
extern 'C' as 'toupper' fn upper_code(letter: int32) -> int32

# A body makes an export: C code calls `scaled_sum` by this name.
# `sigilc --emit=header --emit=staticlib` builds its header and library.
extern 'C' fn scaled_sum(left: int32, right: int32) -> int64:
    return int64(left + right) * 10

# Copy a name into a buffer that C owns, look it up, then free the buffer.
fn env(name: string) -> cstring:
    let buffer = malloc(64)
    snprintf(buffer, 64, '%s', name)
    let value = getenv(buffer)
    free(buffer)
    return value

fn main() -> int32:
    print(strlen('Sigil'))
    print(abs(-42))

    let buffer = malloc(64)
    if buffer.is_null():
        return 1
    let written = snprintf(buffer, 64, '%s has %d letters; pi is %.2f', 'Sigil', 5, 3.14159)
    puts(buffer)
    free(buffer)
    print(written)

    print(env('SIGIL_EXAMPLE_UNSET').is_null())
    let path = env('PATH')
    if not path.is_null():
        # string(...) copies the C bytes into a Sigil string.
        print(len(string(path)) > 0)

    print(scaled_sum(3, 4))
    print(upper_code(int32(c'a')))
    return 0
