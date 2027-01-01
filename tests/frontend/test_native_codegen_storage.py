"""Exercise ownership, aggregate storage and checked arithmetic in native LLVM lowering."""

import os
from pathlib import Path
import subprocess

import pytest

from src import main as compiler
from src.cli.toolchain import LinkOptions
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_owns_text_across_function_and_loop_boundaries(native_codegen: Path, tmp_path: Path) -> None:
    source = """fn greet(value: string, count: int32) -> string:
    return `start {value}: {count}`
fn main():
    let text = 'Sigil'
    let index = 0
    loop index < 3:
        index := index + 1
        let rendered = greet(text, index)
        if index == 1:
            continue
        print(rendered)
        text := rendered
        if index == 2:
            break
    print(text == 'start Sigil: 2')
    print(text)
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions())
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (
        0,
        "start Sigil: 2\ntrue\nstart Sigil: 2\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_owns_nested_record_fields(native_codegen: Path, tmp_path: Path) -> None:
    source = """record Parcel:
    name: string
    count: int32
record Box:
    item: Parcel
fn make(label: string) -> Box:
    return Box { item: Parcel { name: label, count: 41 } }
fn main():
    print(make('temporary').item.name)
    let box = make('stored')
    print(box.item.name)
    print(box.item.count + 1)
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "temporary\nstored\n42\n", "")


@pytest.mark.e2e
def test_native_choice_joins_values_with_distinct_types(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn choose(by_list: bool) -> Union[list[int32], string]:
    return match by_list:
        true => [7, 8]
        false => 'branch'.upper()

fn describe(value: Union[list[int32], string]) -> string:
    return match value:
        items: list[int32] => string(items.get(0))
        text: string => text

fn main():
    print(describe(choose(true)))
    print(describe(choose(false)))
    let number = true ? 9 : 'unused'
    print(match number:
        value: int32 => string(value)
        text: string => text)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "7\nBRANCH\n9\n", "")


@pytest.mark.e2e
def test_native_codegen_branches_on_options_and_results(native_codegen: Path, tmp_path: Path) -> None:
    source = """fn halve(x: int32) -> Result[int32, string]:
    if x < 0:
        return Err('invalid')
    return Ok(x // 2)
fn take(x: int32) -> Result[int32, string]:
    let answer = try halve(x)
    print(answer + 1)
    return Ok(answer + 1)
fn text(flag: bool) -> Option[string]:
    return flag ? 'present' : None
fn fallback() -> string:
    print('used fallback')
    return 'absent'
fn main():
    let good = take(6)
    let bad = take(-2)
    print(text(true) ?? fallback())
    print(text(false) ?? fallback())
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (
        0,
        "4\npresent\nused fallback\nabsent\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_calls_c_and_accesses_typed_pointers(native_codegen: Path, tmp_path: Path) -> None:
    source = """extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn strlen(text: string) -> int64
fn main() -> int32:
    print(ptr[int32]().is_null())
    unsafe:
        let bytes = calloc(2, 4)
        if bytes.is_null():
            return 1
        let first = ptr[int32](bytes)
        let second = first.offset(1)
        first.write(19)
        second.write(23)
        print(first.read() + second.read())
        free(bytes)
        let length = strlen('Sigil λ')
    print(length)
    return 0
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "true\n42\n8\n", "")


@pytest.mark.e2e
def test_native_codegen_list_aliases_and_record_snapshots(native_codegen: Path, tmp_path: Path) -> None:
    source = """record Snapshot:
    rows: list[list[string]]
fn first() -> string:
    return \'anchor\'
fn main():
    let inner = [first()]
    let rows = [inner]
    let snapshot = Snapshot { rows: rows }
    inner.append('new')
    let alias = rows.get(0)
    let original = alias.get(0)
    alias.set(0, 'changed')
    print(original)
    print(alias.contains('changed'))
    print(len(inner))
    print(snapshot.rows.get(0).get(0))
    print(alias.pop_first() ?? 'empty')
    print(inner.get(-1, 'fallback'))
    print(snapshot.rows.get(0).len())
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (
        0,
        "anchor\ntrue\n2\nanchor\nchanged\nfallback\n1\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_list_and_range_loops_keep_their_sources(native_codegen: Path, tmp_path: Path) -> None:
    source = """fn main():
    let rows = ['start', 'skip', 'stop']
    for index, item in rows:
        if index == 0:
            rows := ['other']
        if item == 'skip':
            continue
        print(item)
        if item == 'stop':
            break
    for n in 3..=1:
        print(n)
    for n in range(2, 8, 2):
        print(n)
    for n in 9223372036854775806..=9223372036854775807:
        print(n)
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (
        0,
        "start\nstop\n3\n2\n1\n2\n4\n6\n9223372036854775806\n9223372036854775807\n",
        "",
    )


@pytest.mark.e2e
@pytest.mark.parametrize("overflow", [False, True])
def test_native_codegen_compound_assignments_use_checked_arithmetic(
    native_codegen: Path, tmp_path: Path, overflow: bool
) -> None:
    source = """fn increment(value: int32) -> int32:
    let total = value
    return (total += 1)
fn main():
    let total: int64 = -13
    total //= 4
    total *= 3
    total -= 2
    print(total)
    total %= -3
    print(total)
    let real = 3.0
    real *= 2.0
    print(real)
    let changed = (total += (total := 12))
    print(changed)
    print(total)
"""
    source += "    print(increment(2147483647))\n" if overflow else "    print(increment(5))\n"
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions())
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    if overflow:
        assert execution.returncode != 0
        assert "integer overflow" in execution.stderr
    else:
        assert (execution.returncode, execution.stdout, execution.stderr) == (0, "-14\n-2\n6\n10\n10\n6\n", "")


@pytest.mark.e2e
def test_native_codegen_list_index_failure_reports_index_and_length(native_codegen: Path, tmp_path: Path) -> None:
    source = "fn main():\n    let rows = [7]\n    print(rows.get(-1))\n"
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions())
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout) == (1, "")
    assert execution.stderr == "Runtime error: list.get: index -1 out of range for length 1\n  --> <stdin>:3:11\n"


@pytest.mark.e2e
def test_native_codegen_releases_partial_values_when_try_returns_early(native_codegen: Path, tmp_path: Path) -> None:
    source = """extern 'C' fn strcmp(left: string, right: string) -> int32
record Payload:
    first: list[string]
    next: string
fn text(value: int32) -> string:
    return `value {value}`
fn failed() -> Result[string, string]:
    return Err('error')
fn in_list() -> Result[list[string], string]:
    return Ok([text(1), try failed()])
fn in_record() -> Result[Payload, string]:
    return Ok(Payload { first: [text(2)], next: try failed() })
fn in_call() -> Result[int32, string]:
    unsafe:
        return Ok(strcmp(text(3), try failed()))
fn main():
    let a = in_list()
    let b = in_record()
    let c = in_call()
    print('caught')
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    execution = subprocess.run(
        [executable],
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:exitcode=99"},
    )
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "caught\n", "")
