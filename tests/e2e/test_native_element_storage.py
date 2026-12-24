"""The functions that get and set the numbers of an array or a list, against the C runtime that they replace."""

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from llvmlite import binding, ir

from src.analyzer.types import BOOL, BYTE, CHAR, FLOAT32, FLOAT64, INT8, INT32, INT64
from src.codegen.element_access import FIELDS, HEADERS, PLAIN_ELEMENTS, access_function, length_function
from tests.e2e.native_harness import (
    ASAN_FLAGS,
    ASAN_OPTIONS,
    E2E_SKIP,
    HANG_SECONDS,
    NATIVE_RUNTIME_SOURCES,
    ROOT,
    _runtime_objects,
    require_asan,
)

pytestmark = [pytest.mark.e2e, E2E_SKIP]

C_TYPES = {
    BOOL: ("uint8_t", ir.IntType(8)),
    BYTE: ("uint8_t", ir.IntType(8)),
    INT8: ("int8_t", ir.IntType(8)),
    CHAR: ("int32_t", ir.IntType(32)),
    INT32: ("int32_t", ir.IntType(32)),
    INT64: ("int64_t", ir.IntType(64)),
    FLOAT32: ("float", ir.FloatType()),
    FLOAT64: ("double", ir.DoubleType()),
}

# The values are bytes, so that they include -0.0, infinity and several NaN. Two containers get the same operations, one
# through the runtime and one through the functions of the compiler, and must be the same after each of them.
DRIVER = """
#include "containers_internal.h"
#include <stdio.h>
#include <stdlib.h>

static uint64_t seed = 1;
static uint64_t next(void) { seed = seed * 6364136223846793005u + 1442695040888963407u; return seed >> 33; }

#define CHECK(condition) if (!(condition)) { fprintf(stderr, "%s, line %d: %s\\n", name, __LINE__, #condition); return 1; }

uint64_t array_length(const void *);
uint64_t list_length(const void *);

#define DIFFERENTIAL(owner, type, equal, get, set, make) \\
static uint8_t equal(const void *left, const void *right) { return *(const type *)left == *(const type *)right; } \\
uint8_t get(const void *, uint64_t, void *); \\
uint8_t set(void *, uint64_t, const void *); \\
static int check_##get(void) { \\
    const char *name = #get; \\
    const uint64_t length = 5; \\
    const uint64_t indices[] = {0, 1, 2, 3, 4, 5, 6, (uint64_t)-1, (uint64_t)1 << 63}; \\
    const sigil_type_ops ops = {.size = sizeof(type), .alignment = _Alignof(type), .equals = equal, .content_equals = equal, .shared = 1}; \\
    uint64_t pool[8] = {0, 0x8000000080000080u, 0x7ff0000000000000u, 0x7ff8000000000001u, 0x7fc00000u, 0x7fc00001u, 0x80000000u, 1}; \\
    type start[5] = {0}; \\
    sigil_##owner *expected = make, *actual = make; \\
    CHECK(expected != NULL && actual != NULL) \\
    type wanted, found; \\
    memset(&wanted, 0, sizeof wanted); \\
    memset(&found, 0, sizeof found); \\
    for (int round = 0; round < 20000; ++round) { \\
        uint64_t index = indices[next() % 9]; \\
        expected->frozen = actual->frozen = next() % 16 == 0; \\
        expected->held = actual->held = next() % 16 == 0 ? 2 : 0; \\
        uint64_t bits = next() % 2 ? pool[next() % 8] : next(); \\
        type value; \\
        memcpy(&value, &bits, sizeof value); \\
        if (next() % 2) { \\
            sigil_change_refused = 0; \\
            uint8_t status = sigil_##owner##_set(expected, index, &value); \\
            uint8_t refused = sigil_change_refused; \\
            sigil_change_refused = 0; \\
            CHECK(set(actual, index, &value) == status) \\
            CHECK(sigil_change_refused == refused) \\
        } else { \\
            CHECK(get(actual, index, &found) == sigil_##owner##_get(expected, index, &wanted)) \\
            CHECK(memcmp(&found, &wanted, sizeof found) == 0) \\
        } \\
        CHECK(memcmp(expected->data, actual->data, length * sizeof(type)) == 0) \\
        CHECK(expected->mutation_version == actual->mutation_version) \\
        CHECK(expected->length == actual->length && expected->refcount == actual->refcount) \\
    } \\
    CHECK(actual->mutation_version > 100) \\
    CHECK(owner##_length(actual) == length && owner##_length(NULL) == sigil_##owner##_len(NULL)) \\
    CHECK(get(NULL, 0, &found) == 0 && set(NULL, 0, &found) == 0) \\
    actual->frozen = actual->held = 0; \\
    expected->frozen = expected->held = 0; \\
    sigil_##owner##_release(expected); \\
    sigil_##owner##_release(actual); \\
    return 0; \\
}
"""


def test_the_compiler_and_the_runtime_agree_on_the_storage(tmp_path: Path) -> None:
    binding.initialize_native_target()
    data = binding.Target.from_default_triple().create_target_machine().target_data
    lines = []
    for owner, header in HEADERS.items():
        lines.append(f"sizeof(struct sigil_{owner}) == {header.get_abi_size(data)}")
        for name, position in FIELDS[owner].items():
            offset = header.get_element_offset(data, position)
            size = header.elements[position].get_abi_size(data)
            lines.append(f"offsetof(struct sigil_{owner}, {name}) == {offset}")
            lines.append(f"sizeof(((struct sigil_{owner} *)0)->{name}) == {size}")
    source = tmp_path / "layout.c"
    asserts = "".join(f'_Static_assert({line}, "{line}");\n' for line in lines)
    source.write_text(f'#include "containers_internal.h"\n#include <stddef.h>\n{asserts}')
    command = ["cc", "-std=c11", "-fsyntax-only", f"-I{ROOT / 'src/runtime'}", str(source)]
    result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=HANG_SECONDS)
    assert result.returncode == 0, result.stderr


def test_every_operation_leaves_the_state_that_the_runtime_leaves(tmp_path: Path) -> None:
    require_asan()
    assert set(C_TYPES) == PLAIN_ELEMENTS
    module = ir.Module(name="access")
    module.triple = binding.get_default_triple()
    codegen = SimpleNamespace(module=module, _collection_element_llvm_type=lambda element: C_TYPES[element][1])
    driver = [DRIVER]
    checks = []
    for owner in HEADERS:
        make = "sigil_array_new(&ops, start, length)" if owner == "array" else "sigil_list_new(&ops, start, length)"
        for element, (c_type, _) in C_TYPES.items():
            names = [f"{operation}_{owner}_{element}" for operation in ("get", "set")]
            for operation, name in zip(("get", "set"), names, strict=True):
                function = access_function(codegen, owner, operation, element)
                wrapper = ir.Function(module, function.function_type, name=name)
                builder = ir.IRBuilder(wrapper.append_basic_block("entry"))
                builder.ret(builder.call(function, wrapper.args))
            driver.append(f"DIFFERENTIAL({owner}, {c_type}, equal_{owner}_{element}, {', '.join(names)}, {make})\n")
            checks.append(f"check_{names[0]}()")
    for owner in HEADERS:
        length = length_function(module, owner)
        wrapper = ir.Function(module, length.function_type, name=f"{owner}_length")
        builder = ir.IRBuilder(wrapper.append_basic_block("entry"))
        builder.ret(builder.call(length, wrapper.args))
    driver.append(f"int main(void) {{ return {' || '.join(checks)}; }}\n")

    (tmp_path / "access.ll").write_text(str(module))
    (tmp_path / "driver.c").write_text("".join(driver))
    objects = _runtime_objects(*ASAN_FLAGS)
    commands = [
        ["opt", "-O3", "-S", "access.ll", "-o", "optimized.ll"],
        ["llc", "optimized.ll", "-filetype=obj", "-o", "optimized.o"],
        ["llc", "access.ll", "-filetype=obj", "-o", "plain.o"],
    ]
    for name in ("plain", "optimized"):
        runtime = [str((objects / Path(source).name).with_suffix(".o")) for source in NATIVE_RUNTIME_SOURCES]
        include = f"-I{ROOT / 'src/runtime'}"
        commands.append(["cc", *ASAN_FLAGS, include, "driver.c", f"{name}.o", *runtime, "-no-pie", "-lm", "-o", name])
        commands.append([f"./{name}"])
    for command in commands:
        result = subprocess.run(
            command,
            cwd=tmp_path,
            env={**os.environ, "ASAN_OPTIONS": ASAN_OPTIONS},
            capture_output=True,
            text=True,
            check=False,
            timeout=HANG_SECONDS,
        )
        assert result.returncode == 0, (command[0], result.stderr[-2000:])
