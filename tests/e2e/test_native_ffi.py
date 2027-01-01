"""C foreign function calls, C libraries, and Sigil exports linked into C programs.

Coverage program: docs/examples/04-expert/28-c-ffi.sl
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.analyzer.c_symbols import RUNTIME_C_SYMBOLS
from src.cli.toolchain import archive_command
from src.main import c_compiler
from src.runtime_sources import (
    async_runtime_inputs,
    env_runtime_inputs,
    event_loop_inputs,
    file_runtime_inputs,
    digest_runtime_inputs,
    gzip_runtime_inputs,
    password_runtime_inputs,
    runtime_inputs,
    property_runtime_inputs,
    regex_runtime_inputs,
    matrix_runtime_inputs,
    platform_runtime_inputs,
    shared_memory_inputs,
    sqlite_runtime_inputs,
    tls_runtime_inputs,
    worker_runtime_inputs,
)
from tests.e2e.native_harness import compiler_command, ROOT, E2E_SKIP, compile_program, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]
needs_ar = pytest.mark.skipif(shutil.which("ar") is None, reason="ar is not installed")
# --emit=staticlib runs ar, libtool or lib.exe, whichever the toolchain uses.
needs_archiver = pytest.mark.skipif(
    shutil.which(archive_command(c_compiler(), [], "library")[0]) is None, reason="the archiver is not installed"
)

LIBC = """extern 'C' fn strlen(text: string) -> int64
extern 'C' fn abs(value: int32) -> int32
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn malloc(size: int64) -> ptr[byte]
extern 'C' fn free(pointer: ptr[byte]) -> None
extern 'C' fn puts(text: ptr[byte]) -> int32
extern 'C' fn getenv(name: ptr[byte]) -> cstring

# An import that returns a pointer cannot take a string, so the name goes in a C-owned buffer.
fn env(name: string) -> cstring:
    unsafe:
        let buffer = malloc(64)
        snprintf(buffer, 64, '%s', name)
        let value = getenv(buffer)
        free(buffer)
    return value
"""


def run(tmp_path: Path, source: str, **environment: bytes) -> subprocess.CompletedProcess[str]:
    result = run_program(tmp_path, source, capture_native_output=True)
    if result.returncode != 0 or not environment:
        return result
    return subprocess.run(
        [str(tmp_path / "build/program")],
        capture_output=True,
        text=True,
        env={**os.environb, **{name.encode(): value for name, value in environment.items()}},
        check=False,
        timeout=30,
    )


def test_libc_calls(tmp_path: Path) -> None:
    result = run(
        tmp_path,
        LIBC
        + """
fn main() -> int32:
    unsafe:
        print(strlen('héllo'))
        print(abs(-42))
    unsafe:
        let measure = lambda text: string => strlen(text)
    print(measure('abc'))
    unsafe:
        let buffer = malloc(64)
        let written = snprintf(buffer, 64, '%d|%ld|%.2f|%s|%s', -7, int64(5000000000), 1.5, 'text', 'é')
        puts(buffer)
        free(buffer)
    print(written)
    print(env('SIGIL_FFI_SET').is_null())
    print(env('SIGIL_FFI_UNSET').is_null())
    let value = env('SIGIL_FFI_SET')
    if not value.is_null():
        print(string(value))
    let first = env('SIGIL_FFI_SET')
    print(first == env('SIGIL_FFI_SET'))
    print(first != env('SIGIL_FFI_UNSET'))
    return 0
""",
        SIGIL_FFI_SET=b"ab\xe9",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "6\n42\n3\n-7|5000000000|1.50|text|é\n26\nfalse\ntrue\nab�\ntrue\ntrue\n"


def test_string_conversion_has_no_leaks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGIL_FFI_SET", "in hay")
    run_with_asan(
        tmp_path,
        LIBC
        + """
fn piece(index: int32) -> string:
    return `part {index}`

fn main() -> int32:
    unsafe:
        let total = strlen(`{piece(1)}{piece(2)}`) + strlen('static')
    let found = env(`SIGIL_FFI_{'SET'}`)
    print(string(found))
    for index in range(3):
        unsafe:
            print(strlen(piece(index)))
    print(total)
    return 0
""",
        "in hay\n6\n6\n6\n18\n",
    )


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("unsafe:\n        print(strlen('a\\0b'))", "string passed to C contains a NUL byte"),
        ("print(string(env('SIGIL_FFI_UNSET')))", "cannot convert a null cstring to string"),
    ],
)
def test_boundary_conversions_trap(tmp_path: Path, statement: str, message: str) -> None:
    result = run(tmp_path, LIBC + f"\nfn main() -> int32:\n    {statement}\n    return 0\n")
    assert result.returncode != 0
    assert message in result.stderr


def test_c_function_that_keeps_its_argument_gets_a_c_owned_buffer(tmp_path: Path) -> None:
    # putenv keeps the pointer, so a temporary C string from a string argument would dangle.
    result = run(
        tmp_path,
        LIBC
        + """extern 'C' fn putenv(text: ptr[byte]) -> int32

fn main() -> int32:
    unsafe:
        let setting = malloc(32)
        snprintf(setting, 32, '%s=%d', 'SIGIL_FFI_KEPT', 42)
        print(putenv(setting))
    print(string(env('SIGIL_FFI_KEPT')))
    return 0
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n42\n"


def test_unused_import_needs_no_c_function(tmp_path: Path) -> None:
    result = run(
        tmp_path, "extern 'C' fn missing_c_function() -> int32\n\nfn main() -> int32:\n    print(1)\n    return 0\n"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_extern_from_another_module(tmp_path: Path) -> None:
    (tmp_path / "clib.sl").write_text(
        "module clib\nexport extern 'C' fn labs(value: int64) -> int64\n"
        "export extern 'C' fn printf(format: string, ...) -> int32\n"
    )
    result = run(
        tmp_path,
        "import clib\nfrom clib import labs, printf\n\nfn main() -> int32:\n"
        "    unsafe:\n        print(clib.labs(-3) + labs(-4))\n"
        "    unsafe:\n        clib.printf('%d %s\\n', 1, 'module')\n"
        "        printf('%d %s\\n', 2, 'import')\n"
        "    return 0\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n1 module\n2 import\n"


@needs_ar
def test_c_library_linked_with_link_flags(tmp_path: Path) -> None:
    library = tmp_path / "lib"
    library.mkdir()
    (library / "counter.c").write_text(
        "#include <stdint.h>\n#include <stdbool.h>\n"
        "static int64_t total;\n"
        "int64_t counter_add(int32_t value) { total += value; return total; }\n"
        "bool counter_is_odd(int64_t value) { return value % 2 != 0; }\n"
        "signed char counter_negate(signed char value) { return (signed char)-value; }\n"
        "unsigned char counter_high(unsigned char value) { return (unsigned char)(value | 0x80); }\n"
        "double counter_half(float value) { return value / 2.0; }\n"
    )
    subprocess.run(["cc", "-c", "counter.c", "-o", "counter.o"], cwd=library, check=True, timeout=60)
    subprocess.run(["ar", "rcs", "libcounter.a", "counter.o"], cwd=library, check=True, timeout=60)
    program = tmp_path / "program.sl"
    program.write_text(
        "extern 'C' fn counter_add(value: int32) -> int64\n"
        "extern 'C' fn counter_is_odd(value: int64) -> bool\n"
        "extern 'C' fn counter_negate(value: int8) -> int8\n"
        "extern 'C' fn counter_high(value: byte) -> byte\n"
        "extern 'C' fn counter_half(value: float32) -> float64\n\n"
        "fn main() -> int32:\n"
        "    unsafe:\n        counter_add(5)\n"
        "        let total = counter_add(-2)\n"
        "    print(total)\n"
        "    unsafe:\n        print(counter_is_odd(total))\n"
        "        print(counter_negate(int8(-100)))\n"
        "        print(counter_high(byte(1)))\n"
        "        print(counter_half(float32(3.0)))\n"
        "    return 0\n"
    )
    result = compile_program(program, tmp_path / "build", "--link-lib=counter", f"--link-search={library}", "--run")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\ntrue\n100\n129\n1.5\n"


EXPORTS = """let offset: int32 = 100
let label: string = 'sigil'

extern 'C' fn add(left: int32, right: int32) -> int32:
    return left + right + offset

extern 'C' fn is_even(value: int64) -> bool:
    return value % 2 == 0

extern 'C' fn scale(value: float64, small: int8, wide: byte) -> float64:
    return value * float64(small) + float64(wide)

extern 'C' fn announce() -> None:
    print(`hello from {label}`)
"""

DRIVER = """#include <stdio.h>
#include "mathlib.h"

int main(void) {
    printf("%d\\n", add(2, 3));
    printf("%d %d\\n", is_even(4), is_even(7));
    printf("%.1f\\n", scale(1.5, -2, 200));
    fflush(stdout);
    announce();
    return 0;
}
"""


@needs_archiver
def test_exports_link_into_a_c_program(tmp_path: Path) -> None:
    library = tmp_path / "mathlib.sl"
    library.write_text(EXPORTS)
    build = tmp_path / "build"
    result = compile_program(library, build, "--emit=staticlib", "--emit=header")
    assert result.returncode == 0, result.stderr
    header = (build / "mathlib.h").read_text()
    assert "int32_t add(int32_t left, int32_t right);" in header
    assert "bool is_even(int64_t value);" in header
    assert "double scale(double value, int8_t small, uint8_t wide);" in header
    assert "void announce(void);" in header
    assert not (build / "mathlib").exists()
    (tmp_path / "driver.c").write_text(DRIVER)
    subprocess.run(
        ["cc", f"-I{build}", "driver.c", str(build / "libmathlib.a"), "-lm", "-o", "driver"],
        cwd=tmp_path,
        check=True,
        timeout=60,
    )
    driver = subprocess.run([str(tmp_path / "driver")], capture_output=True, text=True, check=False, timeout=30)
    assert driver.returncode == 0, driver.stderr
    assert driver.stdout == "105\n1 0\n197.0\nhello from sigil\n"


@needs_archiver
def test_two_sigil_libraries_link_into_one_c_program(tmp_path: Path) -> None:
    # Both libraries define a helper, a global and the same module initializers; only exports stay external.
    build = tmp_path / "build"
    for name, operation in (("alpha", "+"), ("beta", "*")):
        (tmp_path / f"{name}.sl").write_text(
            f"let base: int32 = {len(name)}\n\n"
            f"fn helper(value: int32) -> int32:\n    return value {operation} base\n\n"
            f"extern 'C' fn {name}_apply(value: int32) -> int32:\n    return helper(value)\n"
        )
        result = compile_program(tmp_path / f"{name}.sl", build, "--emit=staticlib", "--emit=header")
        assert result.returncode == 0, result.stderr
    (tmp_path / "driver.c").write_text(
        '#include <stdio.h>\n#include "alpha.h"\n#include "beta.h"\n'
        'int main(void) { printf("%d %d\\n", alpha_apply(1), beta_apply(2)); return 0; }\n'
    )
    archives = [str(build / "libalpha.a"), str(build / "libbeta.a")]
    linked = subprocess.run(
        ["cc", f"-I{build}", "driver.c", *archives, "-lm", "-o", "driver"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert linked.returncode == 0, linked.stderr
    driver = subprocess.run([str(tmp_path / "driver")], capture_output=True, text=True, check=False, timeout=30)
    assert driver.stdout == "6 8\n"


def test_header_compiles_as_strict_c(tmp_path: Path) -> None:
    library = tmp_path / "words.sl"
    library.write_text(
        "extern 'C' fn scaled(long: int32, register: float32, default: bool, unsigned: ptr[ptr[int32]], "
        "int32_t: cstring, small: int8, wide: byte) -> float64:\n    return 1.0\n\n"
        "extern 'C' fn nothing() -> None:\n    return\n\n"
        "extern 'C' fn echo(text: cstring) -> cstring:\n    return text\n\n"
        "@repr(C)\nrecord Inner:\n    flag: bool\n    small: int8\n\n"
        "@repr(C)\nrecord Node:\n    inner: Inner\n    label: cstring\n    next: ptr[Node]\n    weight: float32\n\n"
        "extern 'C' fn follow(node: ptr[Node]) -> ptr[Node]:\n    return node\n"
    )
    build = tmp_path / "build"
    result = compile_program(library, build, "--emit=header")
    assert result.returncode == 0, result.stderr
    assert "typedef struct Inner {\n    bool flag;\n    int8_t small;\n} Inner;" in (build / "words.h").read_text()
    (tmp_path / "use.c").write_text(
        '#include "words.h"\n'
        "int main(void) { Node node = {{true, -1}, 0, &node, 1.5f}; nothing(); return follow(&node) != &node; }\n"
    )
    strict = ["-std=c11", "-Wall", "-Wextra", "-pedantic", "-Werror", "-fsyntax-only", f"-I{build}"]
    compiled = subprocess.run(["cc", *strict, "use.c"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert compiled.returncode == 0, compiled.stderr


def test_exports_still_run_in_a_sigil_program(tmp_path: Path) -> None:
    result = run(tmp_path, EXPORTS + "\nfn main() -> int32:\n    announce()\n    print(add(1, 1))\n    return 0\n")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "hello from sigil\n102\n"


def test_staticlib_rejects_main(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text("fn main() -> int32:\n    return 0\n")
    result = compile_program(program, tmp_path / "build", "--emit=staticlib")
    assert result.returncode == 1
    assert "remove main" in result.stderr


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="symbol names differ on other platforms")
def test_reserved_runtime_symbols_match_the_runtime(tmp_path: Path) -> None:
    # Rebuild the runtime and list the C library symbols it needs; an export must not replace any of them.
    sources = [
        *runtime_inputs(),
        *file_runtime_inputs(),
        *env_runtime_inputs(),
        *shared_memory_inputs(),
        *matrix_runtime_inputs(),
        *property_runtime_inputs(),
        *regex_runtime_inputs(),
        *async_runtime_inputs(),
        *event_loop_inputs(),
        *tls_runtime_inputs(),
        *worker_runtime_inputs(),
        *digest_runtime_inputs(),
        *password_runtime_inputs(),
        *gzip_runtime_inputs(),
        *sqlite_runtime_inputs(),
        *platform_runtime_inputs(),
    ]
    compiled = subprocess.run(["cc", "-c", *sources], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    if compiled.returncode != 0:
        pytest.skip(f"the runtime needs the headers of libuv, zlib, and SQLite: {compiled.stderr[:200]}")
    objects = sorted(str(path) for path in tmp_path.glob("*.o"))

    def symbols(*flags: str) -> set[str]:
        listing = subprocess.run(["nm", *flags, *objects], capture_output=True, text=True, check=True, timeout=60)
        return {line.split()[-1] for line in listing.stdout.splitlines() if line.strip() and not line.endswith(":")}

    undefined = symbols("-u") - symbols("--defined-only")
    names = {re.sub(r"^__isoc\d+_", "", name) for name in undefined}
    assert {name for name in names if not name.startswith("_")} == RUNTIME_C_SYMBOLS


QSORT = """extern 'C' fn malloc(size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn puts(text: ptr[byte]) -> int32
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn memcmp(left: ptr[byte], right: ptr[byte], count: int64) -> int32
extern 'C' fn qsort(base: ptr[byte], count: int64, size: int64, compare: cfn[ptr[byte], ptr[byte], int32]) -> None
"""


def test_qsort_calls_back_into_sigil(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        QSORT
        + """
let calls: list[int32] = []

fn ascending(left: ptr[byte], right: ptr[byte]) -> int32:
    # Managed values inside a callback are released as in any other call.
    let label = `{len(calls)}`
    calls.append(int32(len(label)))
    unsafe:
        return memcmp(left, right, 1)

fn main() -> int32:
    unsafe:
        let buffer = malloc(16)
        snprintf(buffer, 16, '%s', 'sigil')
        qsort(buffer, 5, 1, ascending)
        puts(buffer)
        qsort(buffer, 5, 1, lambda left, right => memcmp(right, left, 1))
        puts(buffer)
        qsort(buffer, 5, 1, compare=lambda left: ptr[byte], right: ptr[byte] -> int32 => memcmp(left, right, 1))
        puts(buffer)
        free(buffer)
    print(len(calls) > 0)
    return 0
""",
        "giils\nsliig\ngiils\ntrue\n",
    )


def test_trap_in_a_callback_ends_the_program(tmp_path: Path) -> None:
    result = run(
        tmp_path,
        QSORT
        + """
fn refuse(left: ptr[byte], right: ptr[byte]) -> int32:
    assert(left == right)
    return 0

fn main() -> int32:
    unsafe:
        let buffer = malloc(16)
        snprintf(buffer, 16, '%s', 'ab')
        qsort(buffer, 2, 1, refuse)
    print('unreachable')
    return 0
""",
    )
    assert result.returncode != 0
    assert "left == right" in result.stderr
    assert "unreachable" not in result.stdout


def test_callback_from_another_module(tmp_path: Path) -> None:
    (tmp_path / "clib.sl").write_text("module clib\n" + QSORT.replace("extern 'C'", "export extern 'C'"))
    (tmp_path / "order.sl").write_text(
        "module order\nfrom clib import memcmp\n\n"
        "export fn descending(left: ptr[byte], right: ptr[byte]) -> int32:\n    unsafe:\n        return memcmp(right, left, 1)\n"
    )
    result = run(
        tmp_path,
        "import clib\nfrom order import descending\n\nfn main() -> int32:\n"
        "    unsafe:\n        let buffer = clib.malloc(16)\n"
        "        clib.snprintf(buffer, 16, '%s', 'abc')\n"
        "        clib.qsort(buffer, 3, 1, descending)\n"
        "        clib.puts(buffer)\n"
        "        clib.free(buffer)\n"
        "    return 0\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "cba\n"


@needs_ar
def test_c_library_calls_back_with_each_boundary_type(tmp_path: Path) -> None:
    library = tmp_path / "lib"
    library.mkdir()
    (library / "each.c").write_text(
        "#include <stdint.h>\n#include <stdbool.h>\n"
        "int64_t each_sum(int32_t count, int64_t (*step)(int32_t, double)) {\n"
        "    int64_t total = 0;\n    for (int32_t i = 0; i < count; i++) total += step(i, i / 2.0);\n"
        "    return total;\n}\n"
        "void each_visit(int32_t count, void (*visit)(int32_t)) { for (int32_t i = 0; i < count; i++) visit(i); }\n"
        "int32_t each_count(int32_t count, bool (*keep)(int8_t, uint8_t)) {\n"
        "    int32_t kept = 0;\n"
        "    for (int32_t i = 0; i < count; i++) kept += keep((int8_t)-i, (uint8_t)(200 + i));\n"
        "    return kept;\n}\n"
        "float each_scale(float (*scale)(float)) { return scale(1.5f); }\n"
    )
    subprocess.run(["cc", "-c", "each.c", "-o", "each.o"], cwd=library, check=True, timeout=60)
    subprocess.run(["ar", "rcs", "libeach.a", "each.o"], cwd=library, check=True, timeout=60)
    program = tmp_path / "program.sl"
    program.write_text(
        "extern 'C' fn each_sum(count: int32, step: cfn[int32, float64, int64]) -> int64\n"
        "extern 'C' fn each_visit(count: int32, visit: cfn[int32, None]) -> None\n"
        "extern 'C' fn each_count(count: int32, keep: cfn[int8, byte, bool]) -> int32\n"
        "extern 'C' fn each_scale(scale: cfn[float32, float32]) -> float32\n\n"
        "fn step(index: int32, half: float64) -> int64:\n    return int64(index) * 10 + int64(half * 2.0)\n\n"
        "fn visit(index: int32) -> None:\n    print(`visit {index}`)\n\n"
        "fn main() -> int32:\n"
        "    unsafe:\n        print(each_sum(4, step))\n"
        "        each_visit(2, visit)\n"
        "        print(each_count(4, lambda small, wide => small > int8(-2) and wide < byte(203)))\n"
        "        print(each_scale(lambda value => value * float32(2.0)))\n"
        "    return 0\n"
    )
    result = compile_program(program, tmp_path / "build", "--link-lib=each", f"--link-search={library}", "--run")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "66\nvisit 0\nvisit 1\n2\n3\n"


@needs_archiver
def test_explicit_c_names_link_both_ways(tmp_path: Path) -> None:
    library = tmp_path / "named.sl"
    library.write_text(
        "extern 'C' as 'abs' fn absolute(value: int32) -> int32\n\n"
        "extern 'C' as 'named_distance' fn distance(left: int32, right: int32) -> int32:\n"
        "    unsafe:\n        return absolute(left - right)\n"
    )
    build = tmp_path / "build"
    result = compile_program(library, build, "--emit=staticlib", "--emit=header")
    assert result.returncode == 0, result.stderr
    assert "int32_t named_distance(int32_t left, int32_t right);" in (build / "named.h").read_text()
    (tmp_path / "driver.c").write_text(
        '#include <stdio.h>\n#include "named.h"\nint main(void) { printf("%d\\n", named_distance(3, 10)); return 0; }\n'
    )
    subprocess.run(
        ["cc", f"-I{build}", "driver.c", str(build / "libnamed.a"), "-lm", "-o", "driver"],
        cwd=tmp_path,
        check=True,
        timeout=60,
    )
    symbols = subprocess.run(["nm", str(build / "libnamed.a")], capture_output=True, text=True, timeout=60).stdout
    assert " T distance\n" not in symbols
    driver = subprocess.run([str(tmp_path / "driver")], capture_output=True, text=True, check=False, timeout=30)
    assert driver.stdout == "7\n"


def test_unsafe_pointers_sort_and_hold_structs(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """extern 'C' fn malloc(size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn qsort(base: ptr[int32], count: int64, size: int64, compare: cfn[ptr[int32], ptr[int32], int32]) -> None

@repr(C)
record Sample:
    id: int32
    weight: float64
    valid: bool

fn ascending(left: ptr[int32], right: ptr[int32]) -> int32:
    unsafe:
        return left.read() - right.read()

fn main() -> int32:
    unsafe:
        let memory = malloc(64)
    let numbers = ptr[int32](memory)
    let values = [5, -3, 9, 1]
    unsafe:
        for index in range(4):
            numbers.offset(int64(index)).write(values.get(int64(index)))
    unsafe:
        qsort(numbers, 4, 4, ascending)
    unsafe:
        for index in range(4):
            print(numbers.offset(int64(index)).read())
    let samples = ptr[Sample](memory)
    unsafe:
        samples.write(Sample{id: 1, weight: 0.5, valid: true})
        samples.offset(1).write(Sample{id: 2, weight: 1.5, valid: false})
        let second = samples.offset(1).read()
    print(`{second.id} {second.weight} {second.valid}`)
    print(ptr[Sample]().is_null())
    print(ptr[byte](samples) == memory)
    unsafe:
        free(memory)
    return 0
""",
        "-3\n1\n5\n9\n2 1.5 false\ntrue\ntrue\n",
    )


SHAPES_C = """#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include "shapes.h"

Node *shape_make(void) {
    Node *nodes = calloc(2, sizeof(Node));
    nodes[0] = (Node){-3, 2.5, {true, -7}, 40, "first", &nodes[1], 0.5f, 200};
    nodes[1] = (Node){4, -1.0, {false, 8}, 41, "second", NULL, 1.5f, 7};
    return nodes;
}

int32_t shape_check(const Node *node) {
    return node->tag == 5 && node->weight == 1.25 && node->inner.flag && node->inner.small == -2
        && node->count == 77 && node->next == node && node->ratio == 0.25f && node->wide == 255;
}
"""

SHAPES = """@repr(C)
record Inner:
    flag: bool
    small: int8

@repr(C)
record Node:
    tag: int8
    weight: float64
    inner: Inner
    count: int32
    label: cstring
    next: ptr[Node]
    ratio: float32
    wide: byte

extern 'C' fn shape_make() -> ptr[Node]
extern 'C' fn shape_check(node: ptr[Node]) -> int32
extern 'C' fn free(memory: ptr[Node]) -> None

extern 'C' fn shape_label(node: ptr[Node]) -> cstring:
    unsafe:
        return node.read().label

fn main() -> int32:
    unsafe:
        let nodes = shape_make()
    unsafe:
        let first = nodes.read()
        let following = nodes.offset(1)
        let second = following.read()
    print(`{first.tag} {first.weight} {first.inner.flag} {first.inner.small} {first.count}`)
    print(`{string(first.label)} {first.ratio} {first.wide} {string(shape_label(first.next))}`)
    print(`{second.tag} {second.count} {second.next.is_null()} {first.next == following}`)
    unsafe:
        nodes.write(Node{tag: 5, weight: 1.25, inner: Inner{flag: true, small: -2}, count: 77,
            label: second.label, next: nodes, ratio: 0.25, wide: byte(255)})
    unsafe:
        print(shape_check(nodes))
        free(nodes)
    return 0
"""


@needs_ar
def test_c_struct_layout_matches_c(tmp_path: Path) -> None:
    # C fills the structs and checks the one Sigil writes: every offset and the struct size must agree.
    program = tmp_path / "shapes.sl"
    program.write_text(SHAPES)
    build = tmp_path / "build"
    header = compile_program(program, build, "--emit=header")
    assert header.returncode == 0, header.stderr
    library = tmp_path / "lib"
    library.mkdir()
    (library / "shapes.c").write_text(SHAPES_C)
    subprocess.run(
        ["cc", "-Wall", "-Werror", f"-I{build}", "-c", "shapes.c", "-o", "shapes.o"],
        cwd=library,
        check=True,
        timeout=60,
    )
    subprocess.run(["ar", "rcs", "libshapes.a", "shapes.o"], cwd=library, check=True, timeout=60)
    result = compile_program(program, build, "--link-lib=shapes", f"--link-search={library}", "--run")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "-3 2.5 true -7 40\nfirst 0.5 200 second\n4 41 true true\n1\n"


SHARED_HOST = """#include <dlfcn.h>
#include <stdio.h>
#include <stdint.h>

typedef int32_t (*apply_fn)(int32_t);

static apply_fn load(const char *path, const char *name) {
    void *library = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (library == NULL) { fprintf(stderr, "%s\\n", dlerror()); return NULL; }
    if (dlsym(library, "sigil_list_new") != NULL) { fprintf(stderr, "runtime symbol is visible\\n"); return NULL; }
    return (apply_fn)dlsym(library, name);
}

int main(int argc, char **argv) {
    apply_fn alpha = load(argv[1], "alpha_apply");
    apply_fn beta = load(argv[2], "beta_apply");
    if (alpha == NULL || beta == NULL) return 1;
    int32_t first = alpha(1), second = beta(2), third = alpha(3);
    printf("%d %d %d\\n", first, second, third);
    return 0;
}
"""


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="shared libraries are tested on Linux")
def test_shared_libraries_load_into_a_c_host(tmp_path: Path) -> None:
    # Each library carries its own hidden runtime and globals; only exports are visible.
    build = tmp_path / "build"
    for name, operation in (("alpha", "+"), ("beta", "*")):
        (tmp_path / f"{name}.sl").write_text(
            f"let base: int32 = {len(name)}\nlet seen: list[int32] = []\n\n"
            f"fn helper(value: int32) -> int32:\n    seen.append(value)\n    return value {operation} base\n\n"
            f"extern 'C' as '{name}_apply' fn apply(value: int32) -> int32:\n"
            "    return helper(value) + int32(len(seen))\n"
        )
        # The harness links a prebuilt runtime that is not position independent; sigilc compiles one that is.
        result = subprocess.run(
            [*compiler_command(legacy=True), str(tmp_path / f"{name}.sl"), "--build-dir", str(build)]
            + ["--emit=shared", "--emit=header"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert result.returncode == 0, result.stderr
        exported = subprocess.run(
            ["nm", "-D", "--defined-only", str(build / f"lib{name}.so")], capture_output=True, text=True, timeout=60
        )
        assert [line.split()[-1] for line in exported.stdout.splitlines()] == [f"{name}_apply"]
    (tmp_path / "linked.c").write_text(
        '#include <stdio.h>\n#include "alpha.h"\nint main(void) { printf("%d\\n", alpha_apply(10)); return 0; }\n'
    )
    subprocess.run(
        ["cc", f"-I{build}", "linked.c", f"-L{build}", "-lalpha", "-o", "linked"], cwd=tmp_path, check=True, timeout=60
    )
    linked = subprocess.run(
        [str(tmp_path / "linked")],
        capture_output=True,
        text=True,
        env={**os.environ, "LD_LIBRARY_PATH": str(build)},
        timeout=30,
    )
    assert linked.stdout == "16\n", linked.stderr
    (tmp_path / "host.c").write_text(SHARED_HOST)
    subprocess.run(["cc", "host.c", "-ldl", "-o", "host"], cwd=tmp_path, check=True, timeout=60)
    host = subprocess.run(
        [str(tmp_path / "host"), str(build / "libalpha.so"), str(build / "libbeta.so")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert host.returncode == 0, host.stderr
    assert host.stdout == "7 9 10\n"
