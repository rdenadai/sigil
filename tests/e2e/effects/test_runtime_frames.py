"""Native ownership contract for cloned continuation frames."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from llvmlite import binding

from tests.e2e import native_harness
from tests.e2e.native_harness import E2E_SKIP, ROOT, instrument_asan_ir, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

REQUIRED_ASAN = (
    "tests/e2e/effects/test_cps.py::test_dynamic_cps_clones_parameterized_frame_for_each_resume",
    "tests/e2e/effects/test_ownership.py::test_multi_shot_finally_mutates_shared_heap_for_clones_and_original",
    "tests/e2e/effects/test_control_flow.py::test_sequential_performs_run_finally_per_branch_and_original",
    "tests/e2e/effects/cps/flow/clauses/try_finally/test_finally.py::test_clause_finally_runs_after_completed_resume",
)


def _required_asan_cases() -> str:
    entries = []
    for node_id in REQUIRED_ASAN:
        path, _, name = node_id.partition("::")
        classname = path.removesuffix(".py").replace("/", ".")
        entries.append(f'<testcase classname="{classname}" name="{name}"/>')
    return "".join(entries)


@pytest.mark.parametrize(("major", "expected"), [(14, "asan-pipeline"), (15, "asan-pipeline"), (16, "asan")])
def test_asan_pipeline_matches_llvm_version(monkeypatch: pytest.MonkeyPatch, major: int, expected: str) -> None:
    monkeypatch.setattr(
        native_harness.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, stdout=f"LLVM version {major}.0.0\n"),
    )
    native_harness._asan_pipeline.cache_clear()
    try:
        assert native_harness._asan_pipeline() == expected
    finally:
        native_harness._asan_pipeline.cache_clear()


@pytest.mark.parametrize(("cases", "expected"), [(1, 0), (0, 1), (2, 1)])
def test_asan_ci_gate_rejects_missing_or_skipped_tests(tmp_path: Path, cases: int, expected: int) -> None:
    # docs/examples/04-expert/20-effects.sl: CI must execute the effects suite without skips.
    workflow = (ROOT / ".forgejo/workflows/python-tests.yml").read_text()
    gate = workflow.split("- name: Verify effects test execution", 1)[1].split("- name:", 1)[0]
    script = re.sub(r"^ +", "", gate.split("run: |", 1)[1], flags=re.MULTILINE)
    report = tmp_path / "effects.xml"
    entry = '<testcase classname="tests.e2e.effects.test_example" name="test_example"'
    entries = "" if cases == 0 else _required_asan_cases()
    if cases == 2:
        entries += f"{entry}><skipped/></testcase>"
    entries += '<testcase classname="tests.cli.test_example"><skipped/></testcase>'
    report.write_text(f"<testsuites><testsuite>{entries}</testsuite></testsuites>")
    (tmp_path / "asan-runs.log").write_text("\n".join(REQUIRED_ASAN) + "\n")
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) == (expected == 0), result.stderr


def test_asan_ci_gate_rejects_report_without_asan_runs(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: an effects report without sanitizer runs is a failure.
    workflow = (ROOT / ".forgejo/workflows/python-tests.yml").read_text()
    gate = workflow.split("- name: Verify effects test execution", 1)[1].split("- name:", 1)[0]
    script = re.sub(r"^ +", "", gate.split("run: |", 1)[1], flags=re.MULTILINE)
    report = tmp_path / "effects.xml"
    report.write_text(
        '<testsuites><testsuite><testcase classname="tests.e2e.effects.test_example" name="test_example"/>'
        "</testsuite></testsuites>"
    )
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0, result.stdout
    assert "AddressSanitizer" in result.stderr, result.stderr


def test_asan_ci_gate_accepts_sanitized_non_effects_tests(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: other sanitized suites may run too.
    workflow = (ROOT / ".forgejo/workflows/python-tests.yml").read_text()
    gate = workflow.split("- name: Verify effects test execution", 1)[1].split("- name:", 1)[0]
    script = re.sub(r"^ +", "", gate.split("run: |", 1)[1], flags=re.MULTILINE)
    (tmp_path / "effects.xml").write_text(
        "<testsuite>"
        + _required_asan_cases()
        + '<testcase classname="tests.e2e.test_native_records" name="test_record"/></testsuite>'
    )
    (tmp_path / "asan-runs.log").write_text(
        "\n".join(REQUIRED_ASAN) + "\ntests/e2e/test_native_records.py::test_record\n"
    )
    result = subprocess.run(["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_asan_ci_gate_rejects_asan_run_outside_the_collected_effects(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: the gate only accepts sanitizer runs it collected.
    workflow = (ROOT / ".forgejo/workflows/python-tests.yml").read_text()
    gate = workflow.split("- name: Verify effects test execution", 1)[1].split("- name:", 1)[0]
    script = re.sub(r"^ +", "", gate.split("run: |", 1)[1], flags=re.MULTILINE)
    report = tmp_path / "effects.xml"
    report.write_text("<testsuites><testsuite>" + _required_asan_cases() + "</testsuite></testsuites>")
    (tmp_path / "asan-runs.log").write_text(
        "\n".join(REQUIRED_ASAN) + "\ntests/e2e/effects/test_other.py::test_other\n"
    )
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0, result.stdout
    assert "not collected effects tests" in result.stderr, result.stderr


def _write_fake_tool(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def _preflight_script() -> str:
    workflow = (ROOT / ".forgejo/workflows/python-tests.yml").read_text()
    preflight = workflow.split("- name: Verify native ASan prerequisites", 1)[1].split("- name:", 1)[0]
    return re.sub(r"^ +", "", preflight.split("run: |", 1)[1], flags=re.MULTILINE)


def _isolated_bin(tmp_path: Path, *tools: str) -> Path:
    """Build a PATH directory that exposes only the requested host tools."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for tool in tools:
        target = shutil.which(tool)
        assert target is not None, tool
        (bin_dir / tool).symlink_to(target)
    return bin_dir


def test_asan_ci_preflight_links_versioned_llvm_tools(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: versioned LLVM tools are selected together.
    script = _preflight_script()
    prefix = tmp_path / "lib"
    binaries = prefix / "llvm-14" / "bin"
    binaries.mkdir(parents=True)
    _write_fake_tool(binaries / "opt", 'touch "$MARKER_OPT"\nprintf "LLVM version 14.0.0\\n"')
    _write_fake_tool(binaries / "llc", 'touch "$MARKER_LLC"\nprintf "LLVM version 14.0.0\\n"')
    runtime = tmp_path / "libasan.so"
    runtime.touch()
    compiler = tmp_path / "cc"
    _write_fake_tool(compiler, 'printf "%s\\n" "$ASAN_RUNTIME"')
    bin_dir = _isolated_bin(tmp_path, "sed", "head", "touch")
    (bin_dir / "cc").symlink_to(compiler)
    result = subprocess.run(
        ["/bin/bash", "-c", script],
        env={
            **os.environ,
            "ASAN_RUNTIME": str(runtime),
            "LLVM_PREFIX": str(prefix),
            "PATH": str(bin_dir),
            "MARKER_OPT": str(tmp_path / "opt-called"),
            "MARKER_LLC": str(tmp_path / "llc-called"),
            "GITHUB_PATH": str(tmp_path / "github-path"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "opt-called").exists(), "the preflight did not use the versioned opt"
    assert (tmp_path / "llc-called").exists(), "the preflight did not use the versioned llc"
    assert (tmp_path / "github-path").read_text().splitlines() == [str(binaries)]


def test_asan_ci_preflight_replaces_mixed_llvm_versions(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: mismatched tools are replaced by one matched pair.
    script = _preflight_script()
    prefix = tmp_path / "lib"
    binaries = prefix / "llvm-14" / "bin"
    binaries.mkdir(parents=True)
    _write_fake_tool(binaries / "opt", 'printf "LLVM version 14.0.0\\n"')
    _write_fake_tool(binaries / "llc", 'printf "LLVM version 14.0.0\\n"')
    runtime = tmp_path / "libasan.so"
    runtime.touch()
    compiler = tmp_path / "cc"
    _write_fake_tool(compiler, 'printf "%s\\n" "$ASAN_RUNTIME"')
    bin_dir = _isolated_bin(tmp_path, "sed", "head")
    (bin_dir / "cc").symlink_to(compiler)
    _write_fake_tool(bin_dir / "opt", 'printf "LLVM version 16.0.0\\n"')
    result = subprocess.run(
        ["/bin/bash", "-c", script],
        env={
            **os.environ,
            "ASAN_RUNTIME": str(runtime),
            "LLVM_PREFIX": str(prefix),
            "PATH": str(bin_dir),
            "GITHUB_PATH": str(tmp_path / "github-path"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_asan_ci_preflight_replaces_old_llvm_pair(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: select a supported installed pair.
    binaries = tmp_path / "lib" / "llvm-16" / "bin"
    binaries.mkdir(parents=True)
    for tool in ("opt", "llc"):
        _write_fake_tool(binaries / tool, 'printf "LLVM version 16.0.0\\n"')
    bin_dir = _isolated_bin(tmp_path, "sed", "head")
    for tool in ("opt", "llc"):
        _write_fake_tool(bin_dir / tool, 'printf "LLVM version 13.0.0\\n"')
    runtime = tmp_path / "libasan.so"
    runtime.touch()
    _write_fake_tool(bin_dir / "cc", f'printf "%s\\n" "{runtime}"')
    path_file = tmp_path / "github-path"
    result = subprocess.run(
        ["/bin/bash", "-c", _preflight_script()],
        env={**os.environ, "PATH": str(bin_dir), "LLVM_PREFIX": str(tmp_path / "lib"), "GITHUB_PATH": str(path_file)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert path_file.read_text().splitlines() == [str(binaries)]


def test_asan_ci_preflight_rejects_incompatible_llvm(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: sanitizer and codegen use matching LLVM tools.
    workflow = (ROOT / ".forgejo/workflows/python-tests.yml").read_text()
    preflight = workflow.split("- name: Verify native ASan prerequisites", 1)[1].split("- name:", 1)[0]
    script = re.sub(r"^ +", "", preflight.split("run: |", 1)[1], flags=re.MULTILINE)
    runtime = tmp_path / "libasan.so"
    runtime.touch()
    for name, body in {
        "opt": 'printf "LLVM version %s.0.0\\n" "$OPT_VERSION"',
        "llc": 'printf "LLVM version %s.0.0\\n" "$LLC_VERSION"',
        "cc": 'printf "%s\\n" "$ASAN_RUNTIME"',
    }.items():
        executable = tmp_path / name
        executable.write_text(f"#!/bin/sh\n{body}\n")
        executable.chmod(0o755)
    script = f'PATH="{tmp_path}:$PATH"\n' + script
    for opt, llc, succeeds in (("14", "14", True), ("13", "13", False), ("15", "14", False)):
        result = subprocess.run(
            ["bash", "-l", "-c", script],
            env={
                **os.environ,
                "ASAN_RUNTIME": str(runtime),
                "OPT_VERSION": opt,
                "LLC_VERSION": llc,
                "LLVM_PREFIX": str(tmp_path / "empty"),
                "GITHUB_PATH": str(tmp_path / "github-path"),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert (result.returncode == 0) == succeeds, result.stderr


def test_asan_ci_preflight_fails_when_runtime_is_missing(tmp_path: Path) -> None:
    workflow = (ROOT / ".forgejo/workflows/python-tests.yml").read_text()
    preflight = workflow.split("- name: Verify native ASan prerequisites", 1)[1].split("- name:", 1)[0]
    script = preflight.split("run: |", 1)[1]
    script = re.sub(r"^ +", "", script, flags=re.MULTILINE)
    for name, body in {
        "opt": "printf 'LLVM version 14.0.0\\n'",
        "llc": "printf 'LLVM version 14.0.0\\n'",
        "cc": 'printf "%s\\n" "$ASAN_RUNTIME"',
    }.items():
        executable = tmp_path / name
        executable.write_text(f"#!/bin/sh\n{body}\n")
        executable.chmod(0o755)
    runtime = tmp_path / "libasan.so"
    runtime.touch()
    script = f'PATH="{tmp_path}:$PATH"\n' + script
    for path, expected in ((runtime, 0), (tmp_path / "missing", 1)):
        result = subprocess.run(
            ["bash", "-l", "-c", script],
            env={**os.environ, "ASAN_RUNTIME": str(path), "GITHUB_PATH": str(tmp_path / "github-path")},
            capture_output=True,
            text=True,
            check=False,
        )
        assert (result.returncode == 0) == (expected == 0), result.stderr


def test_asan_instruments_generated_sigil_code(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let values: list[int32] = [1, 2]
    print(len(values))
""",
        "2\n",
    )
    symbols = subprocess.run(["nm", "-u", str(tmp_path / "effect-asan.o")], capture_output=True, text=True, check=True)
    assert "__asan_" in symbols.stdout


def test_asan_instruments_generated_continuation_frame_access(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: resumed frames are instrumented.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: int32) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    return picked + value

fn main() -> None:
    let result: int32 = handle choose(5):
        effect Choice.pick() => resume 2
    print(result)
""",
        "7\n",
    )
    instrumented = (tmp_path / "effect-asan.ll").read_text()
    continuations = re.findall(r"^define[^\n]*\.effect\.stage[^\n]*\{(.*?)^\}", instrumented, re.MULTILINE | re.DOTALL)
    assert any(re.search(r"call void @__asan_report_(?:load|store)", body) for body in continuations)


def test_asan_detects_invalid_access_in_instrumented_ir(tmp_path: Path) -> None:
    if sys.platform != "linux" or shutil.which("opt") is None:
        pytest.skip("LLVM AddressSanitizer instrumentation requires Linux and opt")
    asan = subprocess.run(["cc", "-print-file-name=libasan.so"], capture_output=True, text=True, check=True)
    if not Path(asan.stdout.strip()).is_file():
        pytest.skip("AddressSanitizer runtime is unavailable")
    source = tmp_path / "invalid.ll"
    source.write_text(
        f'target triple = "{binding.get_default_triple()}"\n'
        + """declare i8* @malloc(i64)
declare void @free(i8*)

define i32 @main() {
entry:
  %memory = call i8* @malloc(i64 8)
  call void @free(i8* %memory)
  %value = load i8, i8* %memory
  %result = zext i8 %value to i32
  ret i32 %result
}
"""
    )
    obj = instrument_asan_ir(source, tmp_path)
    executable = tmp_path / "invalid"
    linked = subprocess.run(
        ["cc", "-fsanitize=address", "-no-pie", str(obj), "-o", str(executable)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert linked.returncode == 0, linked.stderr
    checked = subprocess.run([str(executable)], capture_output=True, text=True, check=False)
    assert checked.returncode != 0
    assert "heap-use-after-free" in checked.stderr


def test_cloned_frames_own_independent_slots_and_shared_heap(tmp_path: Path) -> None:
    if sys.platform != "linux":
        pytest.skip("AddressSanitizer link flags are Linux-specific")
    asan = subprocess.run(["cc", "-print-file-name=libasan.so"], capture_output=True, text=True, check=True)
    if not Path(asan.stdout.strip()).is_file():
        pytest.skip("AddressSanitizer runtime is unavailable")

    source = tmp_path / "frame_test.c"
    source.write_text("""#include "runtime_internal.h"
#include <assert.h>

typedef struct { int local; int *shared; } payload;

static int retains;
static int releases;

static void retain(void *data) {
    (void)data;
    ++retains;
}

static void release(void *data) {
    (void)data;
    ++releases;
}

int main(void) {
    int shared = 1;
    payload initial = { .local = 3, .shared = &shared };
    payload *original = sigil_effect_frame_new(&initial, sizeof(initial), retain, release);
    payload *first = sigil_effect_frame_clone(original);
    payload *second = sigil_effect_frame_clone(original);
    assert(retains == 3);
    payload *held = sigil_effect_frame_hold(original);
    sigil_effect_frame_release(original);
    assert(releases == 0);
    first->local = 12;
    ++*first->shared;
    assert(held->local == 3 && second->local == 3);
    assert(*held->shared == 2 && *second->shared == 2);
    sigil_effect_frame_release(first);
    sigil_effect_frame_release(second);
    sigil_effect_frame_release(held);
    assert(releases == 3);
    return 0;
}
""")
    output = tmp_path / "frame_test"
    linked = subprocess.run(
        [
            "cc",
            "-fsanitize=address",
            "-fno-omit-frame-pointer",
            "-I",
            str(ROOT / "src/runtime"),
            str(source),
            str(ROOT / "src/runtime/effects.c"),
            "-no-pie",
            "-o",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert linked.returncode == 0, linked.stderr
    checked = subprocess.run(
        [str(output)],
        capture_output=True,
        text=True,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
        check=False,
        timeout=30,
    )
    assert checked.returncode == 0, checked.stderr


def test_cloned_frame_graph_preserves_aliases_per_branch(tmp_path: Path) -> None:
    if sys.platform != "linux":
        pytest.skip("AddressSanitizer link flags are Linux-specific")
    asan = subprocess.run(["cc", "-print-file-name=libasan.so"], capture_output=True, text=True, check=True)
    if not Path(asan.stdout.strip()).is_file():
        pytest.skip("AddressSanitizer runtime is unavailable")
    source = tmp_path / "frame_graph.c"
    source.write_text("""#include "runtime_internal.h"
#include <assert.h>

typedef struct { int value; } state;
typedef struct { state *handler; state *continuation; } graph;

static void clone_graph(void *data) {
    graph *item = data;
    item->handler = sigil_effect_frame_clone(item->handler);
    item->continuation = sigil_effect_frame_clone(item->continuation);
}

static void release_graph(void *data) {
    graph *item = data;
    sigil_effect_frame_release(item->handler);
    sigil_effect_frame_release(item->continuation);
}

static void cleanup(void *data) {
    state *item = data;
    item->value += 1;
}

int main(void) {
    state initial = { .value = 1 };
    state *shared = sigil_effect_frame_new_owned(&initial, sizeof(initial), NULL, NULL);
    graph original_values = { sigil_effect_frame_hold(shared), sigil_effect_frame_hold(shared) };
    graph *original = sigil_effect_frame_new_owned(&original_values, sizeof(original_values), clone_graph, release_graph);
    sigil_effect_frame_set_cleanup_context(original, cleanup, sigil_effect_frame_hold(shared));
    graph *first = sigil_effect_frame_clone(original);
    graph *second = sigil_effect_frame_clone(original);
    assert(first->handler == first->continuation);
    assert(second->handler == second->continuation);
    assert(first->handler != second->handler && first->handler != shared);
    first->handler->value = 7;
    assert(first->continuation->value == 7);
    assert(second->handler->value == 1 && shared->value == 1);
    state *first_state = sigil_effect_frame_hold(first->handler);
    sigil_effect_frame_release(first);
    assert(first_state->value == 8 && second->handler->value == 1 && shared->value == 1);
    sigil_effect_frame_release(first_state);
    sigil_effect_frame_release(second);
    sigil_effect_frame_release(original);
    sigil_effect_frame_release(shared);
    return 0;
}
""")
    output = tmp_path / "frame_graph"
    linked = subprocess.run(
        [
            "cc",
            "-fsanitize=address",
            "-fno-omit-frame-pointer",
            "-I",
            str(ROOT / "src/runtime"),
            str(source),
            str(ROOT / "src/runtime/effects.c"),
            "-no-pie",
            "-o",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert linked.returncode == 0, linked.stderr
    checked = subprocess.run(
        [str(output)],
        capture_output=True,
        text=True,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
        check=False,
        timeout=30,
    )
    assert checked.returncode == 0, checked.stderr


def test_parked_frame_wakes_once_or_runs_cleanup_when_dropped(tmp_path: Path) -> None:
    if sys.platform != "linux":
        pytest.skip("AddressSanitizer link flags are Linux-specific")
    asan = subprocess.run(["cc", "-print-file-name=libasan.so"], capture_output=True, text=True, check=True)
    if not Path(asan.stdout.strip()).is_file():
        pytest.skip("AddressSanitizer runtime is unavailable")

    source = tmp_path / "park_test.c"
    source.write_text("""#include "runtime_internal.h"
#include <assert.h>

static int cleanups;
static int releases;

static void cleanup(void *data) { (void)data; ++cleanups; }
static void release(void *data) { (void)data; ++releases; }

int main(void) {
    int value = 7;
    void *frame = sigil_effect_frame_new_owned(&value, sizeof(value), NULL, release);
    sigil_effect_frame_set_cleanup(frame, cleanup);
    sigil_effect_parked *parked = sigil_effect_frame_park(frame);
    sigil_effect_frame_release(frame);
    assert(cleanups == 0 && releases == 0);
    void *woken = sigil_effect_frame_wake(parked);
    assert(woken != NULL && *(int *)woken == 7);
    assert(sigil_effect_frame_wake(parked) == NULL);
    sigil_effect_frame_park_release(parked);
    assert(cleanups == 0 && releases == 0);
    sigil_effect_frame_release(woken);
    assert(cleanups == 1 && releases == 1);

    frame = sigil_effect_frame_new_owned(&value, sizeof(value), NULL, release);
    sigil_effect_frame_set_cleanup(frame, cleanup);
    parked = sigil_effect_frame_park(frame);
    sigil_effect_frame_release(frame);
    sigil_effect_frame_park_release(parked);
    assert(cleanups == 2 && releases == 2);
    assert(sigil_effect_frame_park(NULL) == NULL);
    assert(sigil_effect_frame_wake(NULL) == NULL);
    sigil_effect_frame_park_release(NULL);
    return 0;
}
""")
    output = tmp_path / "park_test"
    linked = subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fsanitize=address",
            "-fno-omit-frame-pointer",
            "-I",
            str(ROOT / "src/runtime"),
            str(source),
            str(ROOT / "src/runtime/effects.c"),
            "-no-pie",
            "-o",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert linked.returncode == 0, linked.stderr
    checked = subprocess.run(
        [str(output)],
        capture_output=True,
        text=True,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
        check=False,
        timeout=30,
    )
    assert checked.returncode == 0, checked.stderr


def test_cleanup_context_follows_resumed_frame_without_running_early(tmp_path: Path) -> None:
    if sys.platform != "linux":
        pytest.skip("AddressSanitizer link flags are Linux-specific")
    asan = subprocess.run(["cc", "-print-file-name=libasan.so"], capture_output=True, text=True, check=True)
    if not Path(asan.stdout.strip()).is_file():
        pytest.skip("AddressSanitizer runtime is unavailable")

    source = tmp_path / "cleanup_context_test.c"
    source.write_text("""#include "runtime_internal.h"
#include <assert.h>

static int frame_cleanups;
static int clause_cleanups;
static int context_releases;

static void frame_cleanup(void *data) { (void)data; ++frame_cleanups; }
static void clause_cleanup(void *data) { assert(*(int *)data == 7); ++clause_cleanups; }
static void context_release(void *data) { (void)data; ++context_releases; }

int main(void) {
    int value = 7;
    void *original = sigil_effect_frame_new_owned(&value, sizeof(value), NULL, NULL);
    void *context = sigil_effect_frame_new_owned(&value, sizeof(value), NULL, context_release);
    sigil_effect_frame_set_cleanup(original, frame_cleanup);
    sigil_effect_frame_set_cleanup_context(original, clause_cleanup, context);
    void *first = sigil_effect_frame_clone(original);
    void *second = sigil_effect_frame_clone(original);
    void *continued = sigil_effect_frame_new_owned(&value, sizeof(value), NULL, NULL);
    sigil_effect_frame_transfer_cleanup_context(first, continued);
    sigil_effect_frame_release(first);
    assert(frame_cleanups == 1 && clause_cleanups == 0 && context_releases == 0);
    sigil_effect_frame_release(continued);
    sigil_effect_frame_release(second);
    sigil_effect_frame_release(original);
    assert(frame_cleanups == 3 && clause_cleanups == 3 && context_releases == 3);
    return 0;
}
""")
    output = tmp_path / "cleanup_context_test"
    linked = subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fsanitize=address",
            "-fno-omit-frame-pointer",
            "-I",
            str(ROOT / "src/runtime"),
            str(source),
            str(ROOT / "src/runtime/effects.c"),
            "-no-pie",
            "-o",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert linked.returncode == 0, linked.stderr
    checked = subprocess.run(
        [str(output)],
        capture_output=True,
        text=True,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1"},
        check=False,
        timeout=30,
    )
    assert checked.returncode == 0, checked.stderr


def test_cleanup_runs_multishot_handler_while_frames_are_released(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a cleanup clones its own frames independently.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

effect Inner:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn low() -> int32 & {Inner}:
    let left: int32 = perform Inner.first()
    let right: int32 = perform Inner.second()
    print(left * 10 + right)
    return left * 10 + right

fn high() -> int32 & {Inner}:
    let value: int32 = low()
    return value + 100

fn cleanup() -> int32:
    return handle high():
        effect Inner.first():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
        effect Inner.second():
            let left: int32 = resume 3
            let right: int32 = resume 4
            return left + right

fn leaf() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        print(cleanup())

fn middle() -> int32 & {Choice}:
    let value: int32 = leaf()
    return value + 1

fn top() -> int32 & {Choice}:
    let value: int32 = middle()
    return value + 1

fn main() -> None:
    let result: int32 = handle top():
        effect Choice.pick() => abort 9
    print(result)
""",
        "13\n14\n23\n24\n474\n9\n",
    )
