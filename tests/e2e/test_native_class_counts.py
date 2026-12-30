"""The count of the references to an object in the generated code, against the C runtime that has the same functions."""

import re
import subprocess
from pathlib import Path

import pytest
from llvmlite import binding, ir

from src.codegen.class_counts import FLAGS, define_class_counts
from tests.e2e.native_harness import (
    ASAN_FLAGS,
    E2E_SKIP,
    HANG_SECONDS,
    NATIVE_RUNTIME_SOURCES,
    ROOT,
    _runtime_objects,
    require_asan,
    run_program,
)

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DRIVER = """
#include "runtime_internal.h"
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>

void generated_retain(void *);
void generated_release(void *);
static int destroyed;
static void destroy(void *object) { (void)object; ++destroyed; }
static void *vtable[] = {(void *)destroy, NULL};

static uint64_t ids[4][5000];
static void *take_ids(void *row) {
    for (int index = 0; index < 5000; ++index) ((uint64_t *)row)[index] = sigil_class_new_id();
    return NULL;
}
static int by_number(const void *left, const void *right) {
    uint64_t a = *(const uint64_t *)left, b = *(const uint64_t *)right;
    return (a > b) - (a < b);
}

int main(void) {
    const uint64_t counts[] = {1, 2, 3, UINT64_C(1) << 40};
    for (uint64_t flags = 0; flags < 4; ++flags) {
        if ((flags << 62 & ~FLAG_BITS) != 0) return 1;
        for (int index = 0; index < 4; ++index) {
            uint64_t expected[2] = {flags << 62 | counts[index]}, actual[2] = {expected[0]};
            sigil_class_retain(expected);
            generated_retain(actual);
            if (actual[0] != expected[0]) return 2;
            sigil_class_release(expected);
            generated_release(actual);
            if (actual[0] != expected[0] || actual[0] != (flags << 62 | counts[index])) return 3;
        }
    }
    generated_retain(NULL);
    generated_release(NULL);
    void **object = calloc(4, sizeof(*object));
    object[0] = (void *)2;
    object[1] = vtable;
    generated_release(object);
    if (destroyed != 0) return 4;
    generated_release(object);
    if (destroyed != 1) return 5;

    pthread_t threads[4];
    for (int index = 0; index < 4; ++index) pthread_create(&threads[index], NULL, take_ids, ids[index]);
    for (int index = 0; index < 4; ++index) pthread_join(threads[index], NULL);
    qsort(ids, 20000, sizeof(uint64_t), by_number);
    const uint64_t *sorted = (const uint64_t *)ids;
    for (int index = 1; index < 20000; ++index) if (sorted[index] == sorted[index - 1]) return 6;
    return sorted[0] == 0 ? 7 : 0;
}
"""


def test_the_counts_and_the_ids_are_those_of_the_runtime(tmp_path: Path) -> None:
    require_asan()
    module = ir.Module(name="counts")
    module.triple = binding.get_default_triple()
    kind = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
    for name in ("retain", "release"):
        wrapper = ir.Function(module, kind, name=f"generated_{name}")
        builder = ir.IRBuilder(wrapper.append_basic_block("entry"))
        builder.call(ir.Function(module, kind, name=f"sigil_class_{name}"), wrapper.args)
        builder.ret_void()
    define_class_counts(module)
    (tmp_path / "counts.ll").write_text(str(module))
    (tmp_path / "driver.c").write_text(DRIVER)
    objects = _runtime_objects(*ASAN_FLAGS)
    runtime = [str((objects / Path(source).name).with_suffix(".o")) for source in NATIVE_RUNTIME_SOURCES]
    options = [*ASAN_FLAGS, f"-DFLAG_BITS={FLAGS}u", f"-I{ROOT / 'src/runtime'}"]
    for command in (
        ["opt", "-O3", "-S", "counts.ll", "-o", "optimized.ll"],
        ["llc", "optimized.ll", "-filetype=obj", "-o", "counts.o"],
        ["cc", *options, "driver.c", "counts.o", *runtime, "-no-pie", "-pthread", "-lm", "-o", "counts"],
        ["./counts"],
    ):
        result = subprocess.run(
            command, cwd=tmp_path, capture_output=True, text=True, check=False, timeout=HANG_SECONDS
        )
        assert result.returncode == 0, (command[0], result.stderr[-2000:])


def test_a_new_object_that_a_function_reads_is_only_released_once(tmp_path: Path) -> None:
    source = """
        import std.system.env as env

        class Step:
            pub amount: int64

            fn new(amount: int64):
                self.amount = amount

        fn amount_of(step: Step) -> int64:
            return step.amount

        fn main() -> None:
            print(amount_of(Step(env.args().len() + 7)))
    """
    result = run_program(tmp_path, source, capture_native_output=True, optimize=True)
    assert (result.returncode, result.stdout) == (0, "7\n"), result.stderr
    optimized = (tmp_path / "build" / "program_opt.ll").read_text()
    # The native compiler may emit constructors after main. Count only the entry function.
    start = optimized.index("@main(")
    main = optimized[start : optimized.index("\n}", start)]
    assert "@sigil_class_retain" not in main
    assert len(re.findall(r"call void @sigil_class_release\w*\(", main)) == 1
