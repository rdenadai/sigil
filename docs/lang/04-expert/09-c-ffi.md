# C Foreign Functions

**Status: implemented.** On Linux, Sigil calls C functions, passes Sigil
functions to C as callbacks, declares C structs, reads C memory, and exports functions to C in static or shared libraries. See
[SEP-038](../../proposals/038-ffi.md).

## Call a C Function

Declare the C function with `extern 'C'` and its signature, then call it in an
`unsafe:` block:

```sigil
extern 'C' fn strlen(text: string) -> int64
extern 'C' fn abs(value: int32) -> int32

fn main() -> int32:
    unsafe:
        print(strlen('Sigil'))
        print(abs(-42))
    return 0
```

The compiler cannot see what a C function does: it can free a pointer, keep it, or
write past its end. The block marks the calls that you answer for. A function with
the block inside is an ordinary function for its callers, so wrap each C function
once, and state what it needs with [`requires`](14-contracts.md):

```sigil
extern 'C' fn abs(value: int32) -> int32

fn magnitude(value: int32) -> int32:
    requires value > -2147483648      # C does not define abs of the smallest int32
    unsafe:
        return abs(value)

fn main():
    print(magnitude(-42))
```

A C function is not a value: you cannot store it or pass it as a `Callable`. Use a
function such as `magnitude` instead.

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
the same bits. Lists, maps, plain records, classes, and closures cannot
cross the boundary: their layout belongs to the compiler.

## Use C Pointers and C Strings

`ptr[T]` is a C pointer. You can pass it back to C, compare it with `==` and
`!=`, and check it with `.is_null()`:

```sigil
extern 'C' fn malloc(size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None

fn main() -> int32:
    unsafe:
        let buffer = malloc(64)
    if buffer.is_null():
        return 1
    unsafe:
        free(buffer)
    return 0
```

A `cstring` is a C string that Sigil borrows. It may be null. Copy it into a
Sigil string with `string(...)`:

```sigil
extern 'C' fn malloc(size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn getenv(name: ptr[byte]) -> cstring

fn main() -> int32:
    unsafe:
        let name = malloc(16)
        snprintf(name, 16, '%s', 'PATH')
        let path = getenv(name)
        free(name)
    if not path.is_null():
        print(len(string(path)) > 0)
    return 0
```

A C function that returns a pointer cannot take a `string` argument.
Functions such as `strchr` return a pointer into their argument, and the
temporary copy of a `string` is freed when the call returns. Pass a buffer
that C owns instead, as `getenv` does above.

Invalid UTF-8 becomes the replacement character, as with `input()`.
Converting a null `cstring` stops the program. Sigil never frees C memory:
call the C function that owns it.

`ptr[T]()` is the null pointer, and `ptr[T](pointer)` views another C
pointer as a `ptr[T]`, like a cast in C.

### Read and Write C Memory

Reading, writing, and moving a pointer also need the `unsafe:` block,
because the compiler cannot check that the pointer is valid:

```sigil
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None

fn main() -> int32:
    unsafe:
        let memory = calloc(4, 4)
        let numbers = ptr[int32](memory)
        numbers.write(7)
        numbers.offset(1).write(8)
        let second = numbers.offset(1).read()
    print(second)
    unsafe:
        free(memory)
    return 0
```

`read()` copies the value out, `write(value)` copies it in, and
`offset(count)` moves the pointer by `count` values of its type, as
`pointer + count` does in C. The pointer type must hold a C type: a number,
`bool`, `byte`, a pointer, `cstring`, or a `@repr(C)` record. A wrong pointer
is undefined behaviour, as in C.

The block opens no scope: `second` above stays visible after it. Code in a
lambda or a local function written inside the block counts as inside it; a
function called from the block does not.

Keep C pointers in locals, globals, parameters, and closures. A list, map,
`Option`, tuple, or record field cannot hold one, and neither can a generic
function or type: `ptr[T]` and `cstring` cannot be type arguments.

### Pitfalls

The compiler cannot see what C does with a pointer after the call. A
function that keeps its argument, such as `putenv`, must receive memory that
C owns, like the `malloc` buffer above, and that memory must stay allocated.
A `string` argument would dangle: its copy is freed when the call returns.
A borrowed `cstring` can also change or be freed by later C calls, so copy it
with `string(...)` while it is valid.

`sigil test --sanitize=address` finds many of these errors:
[Memory errors of C code](../02-intermediate/09-testing.md#memory-errors-of-c-code).

## Declare a C Struct

`@repr(C)` before a record lays it out as a C struct, field by field, with
C alignment and padding:

```sigil
@repr(C)
record Point:
    x: int32
    y: float64
    next: ptr[Point]
```

A field is a C scalar, `ptr[T]`, `cstring`, or another `@repr(C)` record.
The record cannot be generic, and its name and field names cannot be C
keywords. In Sigil it is an ordinary record. It crosses to C as `ptr[Point]`,
which C sees as `struct Point *`; passing it by value is not supported yet.
Read and write it through the pointer in an `unsafe:` block. See
[`28c-c-structs.sl`](../../examples/04-expert/28c-c-structs.sl).
`--emit=header` writes the `typedef struct Point { ... } Point;` that the
exports need.

A struct that holds a pointer is stored like a pointer: keep it in locals,
globals, parameters and closures, not in a list or `Option`.

## Call a Variadic Function

End the parameters with `...`:

```sigil
extern 'C' fn printf(format: string, ...) -> int32

fn main() -> int32:
    unsafe:
        printf('%s has %d letters; pi is %.2f\n', 'Sigil', 5, 3.14159)
    return 0
```

An extra argument must be `int32`, `int64`, `float64`, `ptr[T]`, `cstring`,
or `string`. Convert other values first, for example `int32(flag)`.

## Pass a Callback to C

A C function that takes a function pointer declares that parameter with
`cfn[...]`: the parameter types, then the return type, as in `Callable`.
Pass a top-level function, or a lambda that captures nothing:

```sigil
extern 'C' fn memcmp(left: ptr[byte], right: ptr[byte], count: int64) -> int32
extern 'C' fn qsort(base: ptr[byte], count: int64, size: int64, compare: cfn[ptr[byte], ptr[byte], int32]) -> None

fn ascending(left: ptr[byte], right: ptr[byte]) -> int32:
    unsafe:
        return memcmp(left, right, 1)

fn sort(letters: ptr[byte], count: int64) -> None:
    unsafe:
        qsort(letters, count, 1, ascending)
        qsort(letters, count, 1, lambda left, right => memcmp(right, left, 1))
```

The function must have exactly the types of the `cfn` type, and it cannot
perform effects or be `async`. A `cfn` type appears only as a parameter of
a C import. C may keep the
pointer and call it later, from the same thread, while the program runs. An
error inside the callback, such as a failed `assert`, ends the program.

See [`28b-c-callbacks.sl`](../../examples/04-expert/28b-c-callbacks.sl).

## Link a C Library

Pass the library to the linker:

```sh
bin/sigil build --link-lib=counter --link-search=./lib app.sl
```

`--link-arg=counter.c` compiles a C file with the program.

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
library cannot define `main`. A C program can link several Sigil libraries
built by the same compiler version; only their exports are visible to it. If a
library waits with `std.files.io` or `std.network.net`, the C program must link libuv itself:
add `-luv`. For [TLS](../std/network/net.md#tls), add `-lssl -lcrypto` too. If it uses `std.system.shared`, a C program on Linux with glibc before 2.34
must also add `-lrt`.

To use a C name that differs from the Sigil name, write it after `as`. This
works for imports too, for example a C function whose name is a Sigil
keyword:

```sigil
extern 'C' as 'abs' fn absolute(value: int32) -> int32

extern 'C' as 'mylib_add' fn add(left: int32, right: int32) -> int32:
    return left + right
```

C calls `mylib_add`; Sigil code calls `add`.

An export cannot use the name of a C library function that Sigil itself
calls, such as `printf`, `putchar` or `strlen`, because it would replace that
function for the whole program.

To build a shared library instead, use `--emit=shared`:

```sh
sigilc mathlib.sl --emit=header --emit=shared
cc -Ibuild main.c -Lbuild -lmathlib -o main
```

`build/libmathlib.so` (`.dylib` on macOS) holds its own copy of the Sigil
runtime and links libuv and OpenSSL itself when needed; only the exports are visible,
so a C program can also load it with `dlopen`. Several Sigil shared
libraries can live in one process, each with its own globals. Shared
libraries are not supported with cl.exe yet.

An export cannot perform effects. Call exports from one C thread at a time.
In a library that uses [`std.concurrent.worker`](16-workers.md), each C thread that calls an
export has its own module variables. They are not released when the thread ends.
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

[Previous: Generators](08-generators.md) | [Expert](README.md) | Next: [Child processes](10-processes.md)

Designed in: [SEP-038: Foreign Function Interface](../../proposals/038-ffi.md).
