"""Check native pulls, adapters and iterator cleanup."""

import json
from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.native_check import run_check
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_pulls_and_collects_built_in_iterators(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main() -> Result[None, PipelineError]:
    let cursor = iter(['one', 'two', 'three'])
    let first = try next(cursor)
    print(first ?? 'empty')
    let after_first = try to_list(take(cursor, 1))
    print(after_first.get(0))
    let final = try next(cursor)
    print(final ?? 'empty')
    let no_more = try next(cursor)
    print(no_more ?? 'empty')
    for index, value in skip(iter(6..=1), 2):
        if index == 1:
            continue
        print(index)
        print(value)
        if index == 2:
            break
    let flags = try to_list(iter([true, false]))
    print(flags.get(0))
    print(flags.get(1))
    for scalar in iter('𝄞é'):
        print(scalar)
    let fixed: array[int32, 2] = ![7, 8]
    for number in iter(fixed):
        print(number)
    let frozen: tuple[int32, ...] = (9, 10)
    for number in iter(frozen):
        print(number)
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "one\ntwo\nthree\nempty\n0\n4\n2\n2\ntrue\nfalse\n𝄞\né\n7\n8\n9\n10\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_reverses_built_in_iterables(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn nested() -> Iterator[int32]:
    for offset in reversed(range(0, 7, 3)):
        yield from reversed([offset, offset + 1])

fn main() -> Result[None, PipelineError]:
    for scalar in reversed('𝄞é'):
        print(scalar)
    let fixed: array[int32, 2] = ![7, 8]
    for number in reversed(fixed):
        print(number)
    let frozen: tuple[int32, ...] = (9, 10)
    for number in reversed(frozen):
        print(number)
    for number in reversed(5..=1):
        print(number)
    for number in nested():
        print(number)
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(generators=True))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "é\n𝄞\n8\n7\n10\n9\n1\n2\n3\n4\n5\n7\n6\n4\n3\n1\n0\n",
        "",
    )


@pytest.mark.e2e
def test_native_for_calls_virtual_iter_and_splits_entries(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Values:
    pub fn iter(self) -> Iterator[int32]:
        return iter([0])

class MoreValues(Values):
    pub override fn iter(self) -> Iterator[int32]:
        return iter([3, 4])

class Entries:
    pub fn iter(self) -> Iterator[Entry[string, int32]]:
        return iter({'ANON'.lower(): 7})

fn main() -> Result[None, PipelineError]:
    let values: Values = MoreValues()
    for index, number in values:
        print(`{index}: {number}`)
    let entries = Entries()
    for key, associated in entries:
        print(`{key}: {associated}`)
    for only_key in entries:
        print(only_key)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0: 3\n1: 4\nanon: 7\nanon\n", "")


@pytest.mark.e2e
def test_native_iter_and_reversed_accept_class_receivers(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Values:
    pub fn iter(self) -> Iterator[int32]:
        return iter([1, 2])

    pub fn reversed(self) -> Iterator[int32]:
        return reversed([1, 2])

fn main() -> Result[None, PipelineError]:
    let values = Values()
    for number in iter(values):
        print(number)
    for number in reversed(values):
        print(number)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n2\n2\n1\n", "")


@pytest.mark.e2e
@pytest.mark.parametrize(
    "consumer",
    [
        "let _ = try next(cursor)",
        "let _ = try to_list(cursor)",
        "for item in cursor:\n        print(item)",
    ],
)
def test_native_codegen_propagates_failed_iterator(native_codegen: Path, tmp_path: Path, consumer: str) -> None:
    (tmp_path / "main.sl").write_text(
        f"""fn main() -> Result[None, PipelineError]:
    let values = ['before']
    let cursor = iter(values)
    values.append('after')
    {consumer}
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout) == (1, "")
    assert "source_mutated" in result.stderr
    assert "source mutated during iteration" in result.stderr


@pytest.mark.e2e
def test_native_codegen_lazily_runs_named_pipeline_callbacks(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "words.sl").write_text(
        """module words

export fn longer(value: string) -> bool:
    return len(value) > 1

export fn warn(value: string) -> string:
    print(`converting {value}`)
    return `!{value}`
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """from words import longer, warn

fn main() -> Result[None, PipelineError]:
    let names = ['A', 'Bia', 'Caio']
    let pipeline = names |> filter(longer) |> transform(warn) |> take(1)
    print('ready')
    let converted = try pipeline |> to_list()
    print(converted.get(0))
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "ready\nconverting Bia\n!Bia\n", "")


@pytest.mark.e2e
def test_native_codegen_keeps_pipeline_closure_captures_alive(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn selected(prefix: string) -> Iterator[string]:
    let cutoff: int32 = 1
    return [1, 2, 3] |> filter(lambda value => value > cutoff) |> transform(lambda value => `{prefix}{value}`)

fn main() -> Result[None, PipelineError]:
    let labelled = try to_list(selected('row-'))
    print(labelled.get(0))
    print(labelled.get(1))
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "row-2\nrow-3\n", "")


@pytest.mark.e2e
def test_native_codegen_retypes_collection_elements_and_lazy_iterators(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.formats.json import Json
fn rows(stream: Iterator[map[string, Json]]) -> Result[None, PipelineError]:
    for row in stream:
        print(row)
    return Ok(None)
fn adult(row: map[string, string]) -> bool:
    return 'Ana' in row
fn main() -> Result[None, PipelineError]:
    let plain = [1, 2]
    let wide: list[int64] = plain
    wide.set(0, 5000000000)
    print(plain)
    print(wide)
    let records = [{'Ana': 'adult'}, {'Caio': 'child'}]
    try rows(iter(records) |> filter(adult))
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stderr) == (0, "")
    assert (
        result.stdout
        == """[1, 2]
[5000000000, 2]
{Ana: adult}
"""
    )


@pytest.mark.e2e
def test_native_pipeline_terminals_keep_accumulators_and_report_iterator_failures(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """fn keep(total: list[int32], value: int32) -> list[int32]:
    total.append(value)
    return total

fn main() -> Result[None, PipelineError]:
    let source = [1, 2, 3]
    print(try reduce(source, [0], keep))
    print(try source |> reduce(0, lambda sum, value => sum + value))
    try 'hé' |> each(lambda letter => print(letter))

    let moving = [1, 2]
    fn change(total: list[int32], value: int32) -> list[int32]:
        moving.append(value)
        total.append(value)
        return total
    match reduce(moving, [0], change):
        Ok(total) => print(total)
        Err(error) => print(error.message)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "[0, 1, 2, 3]\n6\nh\né\nsource mutated during iteration\n",
        "",
    )


@pytest.mark.e2e
def test_native_pipeline_terminals_propagate_callback_effects(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Choose:
    fn ask(word: string) -> string:
        ...

fn append(value: string, word: string) -> string & {Choose}:
    try:
        let chosen = perform Choose.ask(word)
        return `{value}{chosen}`
    finally:
        print(`released {word}`)

class Lines:
    pub fn observe(self, word: string) -> None & {Choose}:
        print(perform Choose.ask(word))

fn main():
    let completed = handle ['a', 'b'] |> reduce('', append):
        effect Choose.ask(word) => resume `<{word}>`
    print(completed)
    let stopped = handle ['one', 'two'] |> reduce('start', append):
        effect Choose.ask(word) => abort Ok(word)
    print(stopped)
    let result = handle ['three', 'four'] |> each(Lines().observe):
        effect Choose.ask(word) => resume `<{word}>`
    print(result)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "released a\nreleased b\nOk(<a><b>)\nreleased one\nOk(one)\n<three>\n<four>\nOk(None)\n",
        "",
    )


@pytest.mark.e2e
@pytest.mark.parametrize("name", ["range", "take", "skip"])
@pytest.mark.parametrize("spread", [True, False])
@pytest.mark.parametrize("valid", [True, False])
def test_native_count_snapshot_precedes_empty_spread(
    native_codegen: Path, tmp_path: Path, name: str, spread: bool, valid: bool
) -> None:
    invalid = 0 if name == "range" else -1
    before, after = (1, invalid) if valid else (invalid, 1)
    arguments = "0, 9, value" if name == "range" else "[1, 2], value"
    if spread:
        arguments = f"...({arguments})"
    line = f"    let result = {name}({arguments}, ...(((value := {after}) == 0) ? () : ()))"
    (tmp_path / "main.sl").write_text(f"fn main() -> None:\n    let value = {before}\n{line}\n")
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    errors = json.loads(result.stdout)["diagnostics"]
    if valid:
        assert errors == []
    else:
        (error,) = errors
        message = "range step cannot be zero" if name == "range" else f"{name} count cannot be negative"
        assert (error["code"], error["message"]) == ("E0380", message)
        assert (error["line"], error["column"]) == (3, line.index("..." if spread else "value") + 1)


@pytest.mark.e2e
def test_builtin_sequence_witnesses_and_class_membership_junctions(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Bag:
    pub fn contains(self, number: int32) -> bool:
        return number == 3

fn accept[T: Sequence[int32]](row: T) -> int32:
    return 10

fn main() -> Result[None, PipelineError]:
    let row: tuple[int32, ...] = (1, 2, 3)
    print(accept(row))
    print(try to_list(row.reversed()))
    print(try to_list([1, 2].iter()))
    let span = 1..4
    print(try to_list(span.reversed()))
    let text = 'ab'
    print(try to_list(text.iter()))
    print(any(1, 3) in Bag())
    print(3 not in any(Bag(), Bag()))
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "10\n[3, 2, 1]\n[1, 2]\n[3, 2, 1]\n['a', 'b']\nany(false, true)\nany(false, false)\n",
        "",
    )


@pytest.mark.e2e
def test_iterator_loop_and_spread_allow_pipeline_error_in_union(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Wrong:
    message: string

fn f(values: list[int32]) -> Result[int32, Union[PipelineError, Wrong]]:
    for value in iter(values):
        print(value)
    let items = [...iter(values)]
    print(items)
    return Ok(1)

fn main():
    print(f([1, 2]))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n2\n[1, 2]\nOk(1)\n", "")


@pytest.mark.e2e
def test_local_generator_keeps_escaped_closure_until_exhaustion_or_break(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn make(prefix: string) -> Iterator[string]:
    fn twice(value: string) -> Iterator[string]:
        yield `{prefix}{value}`
        yield `{value}{prefix}`
    return twice(`v{2}`)

fn main() -> Result[None, PipelineError]:
    let values = make(`p{1}`)
    for value in values:
        print(value)
    for first in make('early'):
        print(first)
        break
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(generators=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "p1v2\nv2p1\nearlyv2\n", "")


@pytest.mark.e2e
def test_inner_yield_uses_inner_return_type(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn outer() -> Iterator[int32]:
    fn helper() -> int32:
        yield 1
        return 1
    yield 2
""",
        encoding="utf-8",
    )
    checked = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    [issue] = json.loads(checked.stdout)["diagnostics"]
    assert (issue["code"], issue["line"], issue["message"]) == (
        "E0326",
        3,
        "A function containing yield must return Iterator[T], not int32",
    )
