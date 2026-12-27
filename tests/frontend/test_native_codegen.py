"""Exercise the in-process LLVM backend with source that needs several compiler stages."""

import os
from pathlib import Path
import subprocess

import pytest

from src import main as compiler
from src.cli.toolchain import LinkOptions
from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_builds_and_runs_control_flow(native_codegen: Path, tmp_path: Path) -> None:
    program = """fn choose(value: int32) -> int32:
    loop:
        for _ in 0..1:
            break
        if value < 0:
            return 0 - value
        else if value == 0:
            return 1
        else:
            return value
fn main() -> int32:
    let count = 0
    let total = 0
    loop count < 8:
        count := count + 1
        if count == 2:
            continue
        if count == 6:
            break
        total := total + choose(count)
    print(total)
    return total
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output],
        input=program,
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "PATH": ""},
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")
    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions())
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (13, "13\n", "")


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("fn main() -> int32:\n    return false\n", "Cannot return bool"),
        (
            "fn main():\n    let x = true ? Err(1) : Err(2)\n",
            "<stdin>:2:29 E0373: Cannot infer the success type of 'Err'",
        ),
        (
            "fn main():\n    let numbers = [1]\n    let words = ['a']\n    print(numbers is words)\n",
            "E0300: Cannot compare identity of list[int32] with list[string]",
        ),
        (
            "extern 'C' fn abs(value: int32) -> int32\nfn main():\n    print(abs(-1))\n",
            "needs an unsafe: block",
        ),
        ("import std.language.core\nfn main():\n    return\n", "every module sees the protocols"),
        ("import std.formats.document\nfn main():\n    return\n", "unknown standard module 'std.formats.document'"),
    ],
)
def test_native_codegen_rejects_invalid_or_unimplemented_programs(
    native_codegen: Path, tmp_path: Path, source: str, message: str
) -> None:
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=15
    )
    assert build.returncode == 2
    assert message in build.stdout
    assert not output.exists()


@pytest.mark.e2e
def test_native_codegen_links_a_source_project(native_codegen: Path, tmp_path: Path) -> None:
    entry = tmp_path / "main.sl"
    helper = tmp_path / "helper.sl"
    base = tmp_path / "base.sl"
    entry.write_text(
        """import helper as stage
from base import double
fn main():
    print(stage.answer())
    print(double(5))
    print('Sigil\\nLLVM \\u{1f642}')
"""
    )
    helper.write_text(
        "module helper\nfrom base import double as twice\nexport fn answer() -> int32:\n    return twice(21)\n"
    )
    base.write_text("module base\nexport fn double(value: int32) -> int32:\n    return value * 2\n")
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "compile-object", entry, output],
        text=True,
        capture_output=True,
        timeout=20,
        env={**os.environ, "PATH": ""},
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions())
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "42\n10\nSigil\nLLVM 🙂\n", "")


@pytest.mark.e2e
def test_native_codegen_loads_bundled_environment_module(native_codegen: Path, tmp_path: Path) -> None:
    entry = tmp_path / "main.sl"
    entry.write_text(
        """import std.system.env as environment
from std.system.env import get as lookup
fn main():
    let args = environment.args()
    print(len(args))
    print(args.get(0))
    print(lookup('SIGIL_NATIVE_TEST_PRESENT') ?? 'absent')
    print(lookup('SIGIL_NATIVE_TEST_MISSING') ?? 'absent')
"""
    )
    shadow = tmp_path / "std" / "system" / "env.sl"
    shadow.parent.mkdir(parents=True)
    shadow.write_text("fn args() -> int32:\n    return 999\n")
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "compile-object", entry, output],
        text=True,
        capture_output=True,
        timeout=20,
        env={**os.environ, "PATH": ""},
        cwd=tmp_path,
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), RuntimeParts(environment=True))
    env = {**os.environ, "SIGIL_NATIVE_TEST_PRESENT": "λ"}
    env.pop("SIGIL_NATIVE_TEST_MISSING", None)
    execution = subprocess.run([executable, "argument"], text=True, capture_output=True, timeout=15, env=env)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "1\nargument\nλ\nabsent\n", "")


@pytest.mark.e2e
@pytest.mark.parametrize("invalid_bounds", [False, True], ids=["result", "failed-assertion"])
def test_native_codegen_links_standard_math_functions_and_constants(
    native_codegen: Path, tmp_path: Path, invalid_bounds: bool
) -> None:
    source = """import std.numbers.math as math
from std.numbers.math import PI as circle
fn main():
    print(math.sqrt(81.0))
    print(math.clamp(12.0, 0.0, 10.0))
    print(math.radians(180.0) > 3.14)
    print(circle == math.PI)
    print(math.is_finite(math.INFINITY))
    let base: float64 = 2.0
    print(base ** 3.0)
    print(math.pow(base, 4.0))
"""
    if invalid_bounds:
        source += "    print(math.clamp(0.0, 2.0, 1.0))\n"
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions())
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert execution.stdout == "9\n10\ntrue\ntrue\nfalse\n8\n16\n"
    if invalid_bounds:
        assert execution.returncode != 0
        assert execution.stderr == "assertion failed: assert(low <= high)\n  --> <std>/numbers/math.sl:17:5\n"
    else:
        assert (execution.returncode, execution.stderr) == (0, "")


@pytest.mark.e2e
def test_native_codegen_tests_and_narrows_named_option_payload(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text("export record Entry:\n    text: string\n")
    source = tmp_path / "main.sl"
    source.write_text(
        """import model as model
from model import Entry
fn make(label: string) -> Option[model.Entry]:
    return Entry { text: `{label}!` }
fn choose(use_existing: bool, existing: Option[model.Entry]) -> Option[model.Entry]:
    let result = use_existing ? existing : Entry { text: 'new' }
    return result
fn inspect(item: Option[model.Entry]) -> string:
    if item is not model.Entry:
        return 'absent'
    return item.text
fn main():
    print(make('temporary') is model.Entry)
    print(inspect(choose(true, make('present'))))
    print(inspect(choose(true, None)))
    print(inspect(choose(false, None)))
"""
    )
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "compile-object", source, output], text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "true\npresent!\nabsent\nnew\n", "")


@pytest.mark.e2e
def test_native_codegen_sorts_scalars_and_records_by_key(native_codegen: Path, tmp_path: Path) -> None:
    source = """record Entry:
    category: string
    label: string
fn category_of(entry: Entry) -> string:
    return entry.category
fn main():
    let names = ['b', 'a', 'c']
    names.sort()
    print(names.get(0))
    names.sort(descending=true)
    print(names.get(0))
    let entries = [Entry { category: 'x', label: 'first' }, Entry { category: 'z', label: 'before' }, Entry { category: 'x', label: 'last' }]
    entries.sort(descending=true, by=category_of)
    for entry in entries:
        print(entry.label)
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    result = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (result.returncode, result.stdout, result.stderr) == (0, "a\nc\nbefore\nfirst\nlast\n", "")


@pytest.mark.e2e
@pytest.mark.parametrize("invalid", ["", "byte", "separator"], ids=["values", "invalid-byte", "empty-separator"])
def test_native_codegen_converts_text_with_runtime_checks(native_codegen: Path, tmp_path: Path, invalid: str) -> None:
    source = """fn main():
    print(int64('9223372036854775807'))
    print(int32('-42'))
    print(float32('1.25'))
    print(float64('2.5'))
    print(bool('TRUE'))
    print(char('λ'))
    print(int32(byte('255')))
    print(int32(int8('-128')))
    print(int64(73).to_string())
    print(float32('2.5').to_string(decimals=2))
    print(c'é'.upper())
    let words = ' maçã : pear '.trim().split(' : ')
    print('-'.join(words))
    print(words.get(0).slice(2))
    print(words.get(0).find('ã') ?? -1)
    print('x'.pad_start(3))
"""
    if invalid == "byte":
        source += "    print(byte('256'))\n"
    elif invalid == "separator":
        source += "    print('segment'.split('').len())\n"
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    result = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    if invalid == "byte":
        assert result.returncode != 0
        assert "the parsed value does not fit the integer type" in result.stderr
    elif invalid == "separator":
        assert result.returncode != 0
        assert "string.split: separator must not be empty" in result.stderr
    else:
        assert (result.returncode, result.stdout, result.stderr) == (
            0,
            "9223372036854775807\n-42\n1.25\n2.5\ntrue\nλ\n255\n-128\n73\n2.50\nÉ\nmaçã-pear\nçã\n3\n  x\n",
            "",
        )


@pytest.mark.e2e
def test_native_codegen_infers_empty_collection_arms(native_codegen: Path, tmp_path: Path) -> None:
    source = """fn offsets(empty: bool) -> list[int64]:
    return empty ? [] : [0]
fn main():
    let before = true ? [] : ['value']
    let after = true ? ['value'] : []
    let nested = true ? (false ? [] : []) : ['value']
    print(before.len())
    print(after.get(0))
    print(nested.len())
    print(offsets(true).len())
    print(offsets(false).get(0))
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    result = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0\nvalue\n0\n0\n0\n", "")


@pytest.mark.e2e
def test_native_codegen_compares_identity_and_option_presence(native_codegen: Path, tmp_path: Path) -> None:
    source = """fn fresh() -> list[int32]:
    return [1, 2]
fn text(n: int32) -> string:
    return `item {n}`
fn main():
    let values = fresh()
    let alias = values
    print(values is alias)
    print(values is not fresh())
    print(values is not (values := fresh()))
    print(text(4) is text(4))
    print(None is None)
    let maybe: Option[list[int32]] = None
    print(maybe is None)
    maybe := values
    print(None is not maybe)
    print(float64(1) is 1)
    print(1 is not None)
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    result = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\n" * 9, "")


@pytest.mark.e2e
def test_native_codegen_matches_payloads_and_infers_empty_arms(native_codegen: Path, tmp_path: Path) -> None:
    source = """record Item:
    id: int32
    name: string
fn value(ok: bool) -> Result[string, string]:
    return ok ? Ok(`item {4}`) : Err(`error {7}`)
fn from_result(result: Result[string, string]) -> string:
    return match result:
        Ok(name) if name == 'missing' => 'guarded'
        Ok(name) => name
        Err(error) => error
fn offsets(written: Option[list[int64]]) -> list[int64]:
    return match written:
        lengths: list[int64] => lengths
        None => []
fn main():
    print(from_result(value(true)))
    print(from_result(value(false)))
    print(from_result(Ok('missing')))
    let forward = false ? value(true) : Err('other')
    let reverse = false ? Err('other') : value(true)
    let inferred = true ? Ok('inferred') : Err('other')
    let matched = match false:
        true => value(true)
        false => Err('next')
    print(from_result(forward))
    print(from_result(reverse))
    print(from_result(inferred))
    print(from_result(matched))
    print(offsets(None).len())
    let collected = match true:
        true => []
        false => [0]
    print(collected.len())
    let item = Item { id: 3, name: 'ready' }
    let label = match item:
        Item { id: 2..=5, name } => name
        _ => 'other'
    print(label)
    match 5:
        3 or 5 => print('selected')
        _ => print('missed')
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    result = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "item 4\nerror 7\nguarded\nother\nitem 4\ninferred\nnext\n0\n0\nready\nselected\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_widens_numeric_ternary_arms(native_codegen: Path, tmp_path: Path) -> None:
    source = """fn choose(first: bool, wide: int64) -> int64:
    let value = first ? 1 : wide
    return value
fn main():
    print(choose(true, 3000000000))
    print(choose(false, 3000000000))
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions())
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "1\n3000000000\n", "")


@pytest.mark.e2e
def test_native_codegen_widens_options_and_preserves_absence(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn fallback(value: Option[int64]) -> int64:
    return value ?? 3000000000
fn main():
    for choice in [true, false]:
        let narrow: Option[int32] = choice ? -17 : None
        let wide: Option[int64] = narrow
        print(fallback(choice ? -3 : None))
        print(fallback(wide))
        print(fallback(narrow))
"""
    )
    execution = build_and_run(native_codegen, tmp_path)
    assert (execution.returncode, execution.stdout, execution.stderr) == (
        0,
        "-3\n-17\n-17\n3000000000\n3000000000\n3000000000\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_propagates_discarded_results(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn allocate() -> Result[list[string], string]:
    return Ok(['owned'])
fn check(ok: bool) -> Result[None, string]:
    if not ok:
        return Err(`error {42}`)
    return Ok(None)
fn run(ok: bool) -> Result[int32, string]:
    try allocate()
    try check(ok)
    print('continued')
    return Ok(7)
fn main():
    let failure = run(false)
    let success = run(true)
    print(match failure:
        Ok(_) => 'unexpected'
        Err(message) => message
    )
    print(match success:
        Ok(value) => value
        Err(_) => -1
    )
"""
    )
    execution = build_and_run(native_codegen, tmp_path)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "continued\nerror 42\n7\n", "")


@pytest.mark.e2e
def test_native_codegen_compiles_scalar_casts_and_floor_division(native_codegen: Path, tmp_path: Path) -> None:
    source = """fn halve(value: float64) -> float64:
    return value * 0.5
fn main():
    let negative = -7
    print(negative // 3)
    print(negative % 3)
    print(negative // 4)
    print(negative % 4)
    print(halve(7) / 2)
    print(bool(2))
    print(int32(-2.9))
    print(false and (1 // negative == 0))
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
        "-3\n2\n-2\n1\n1.75\ntrue\n-2\nfalse\n",
        "",
    )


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
