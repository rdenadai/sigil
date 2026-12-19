# C Foreign Functions

**Status: partial.** Sigil calls C functions and exports functions to C.
Callbacks, `@repr(C)` records, pointer dereference, and shared libraries are
not available yet. See [SEP-038](../../proposals/038-ffi.md).

## Call a C Function

Declare the C function with `extern 'C'` and its signature, then call it like
any other function:

```sigil
extern 'C' fn strlen(text: string) -> int64
extern 'C' fn abs(value: int32) -> int32

fn main() -> int32:
    print(strlen('Sigil'))
    print(abs(-42))
    return 0
```

A `string` argument reaches C as a NUL-terminated copy that lives for the
call. A string that contains a NUL byte stops the program.

Use these types in a C signature:

| Sigil | C |
|---|---|
| `bool` | `bool` |
| `byte` | `uint8_t` |
| `int8` | `int8_t` |
| `int32` | `int32_t` or `uint32_t` |
| `int64` | `int64_t`, `uint64_t` or `size_t` |
| `float32` | `float` |
| `float64` | `double` |
| `ptr[T]` | `T *` |
| `cstring` | `const char *` |
| `None` | `void`, as a return type |

An unsigned C value arrives as the signed Sigil type of the same width, with
the same bits. Lists, maps, records, classes, and closures cannot cross the
boundary.

## Use C Pointers and C Strings

`ptr[T]` is an opaque pointer. You can pass it back to C, compare it with
`==` and `!=`, and check it with `.is_null()`:

```sigil
extern 'C' fn malloc(size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None

fn main() -> int32:
    let buffer = malloc(64)
    if buffer.is_null():
        return 1
    free(buffer)
    return 0
```

A `cstring` is a C string that Sigil borrows. It may be null. Copy it into a
Sigil string with `string(...)`:

```sigil
extern 'C' fn getenv(name: string) -> cstring

fn main() -> int32:
    let path = getenv('PATH')
    if not path.is_null():
        print(len(string(path)) > 0)
    return 0
```

Invalid UTF-8 becomes the replacement character, as with `input()`.
Converting a null `cstring` stops the program. Sigil never frees C memory:
call the C function that owns it.

Keep C pointers in locals, globals, parameters, and closures. A list, map,
`Option`, tuple, or record field cannot hold one.

## Call a Variadic Function

End the parameters with `...`:

```sigil
extern 'C' fn printf(format: string, ...) -> int32

fn main() -> int32:
    printf('%s has %d letters; pi is %.2f\n', 'Sigil', 5, 3.14159)
    return 0
```

An extra argument must be `int32`, `int64`, `float64`, `ptr[T]`, `cstring`,
or `string`. Convert other values first, for example `int32(flag)`. A
variadic function cannot be stored in a variable.

## Link a C Library

Pass the library to the linker:

```sh
bin/sigil build --link-lib=counter --link-search=./lib app.sl
```

A C function that the program never uses does not need to exist at link
time.

## Share Declarations Between Modules

`export extern` makes a C declaration available to other modules:

```sigil
module clib

export extern 'C' fn printf(format: string, ...) -> int32
```

Two modules that declare the same C function must use the same signature.

## Export a Function to C

Give the declaration a body. C calls it by its name:

```sigil
let offset: int32 = 100

extern 'C' fn add(left: int32, right: int32) -> int32:
    return left + right + offset
```

Build a header and a static library, then link them into a C program:

```sh
sigilc mathlib.sl --emit=header --emit=staticlib
cc -Ibuild main.c build/libmathlib.a -lm -o main
```

`build/mathlib.h` declares `int32_t add(int32_t left, int32_t right);`. The
first call into the library sets the module's globals, such as `offset`. A
library cannot define `main`.

An export cannot perform effects. Call exports from one C thread at a time.
An error inside Sigil code, such as a failed `assert`, ends the C program.

## Run the Example

Run [`28-c-ffi.sl`](../../examples/04-expert/28-c-ffi.sl):

```text
5
42
Sigil has 5 letters; pi is 3.14
31
true
true
70
```
