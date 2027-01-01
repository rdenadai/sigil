"""Check generator suspension, cancellation and managed argument frames."""

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_runs_generator_functions_and_methods_lazily(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn names(values: list[string]) -> Iterator[string]:
    print('body')
    yield from values
    yield 'last'

class Batch:
    pub items: list[string]
    fn new(items: list[string]):
        self.items = items

    pub fn iterate(self) -> Iterator[string]:
        yield from names(self.items)

fn main() -> Result[None, PipelineError]:
    let cursor = Batch(['first', 'second']).iterate()
    print('ready')
    let _ = try next(cursor)
    let remaining = try to_list(cursor)
    print(remaining.get(0))
    print(remaining.get(1))
    for item in names(['only', 'skipped']):
        print(item)
        break
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(generators=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "ready\nbody\nsecond\nlast\nbody\nonly\n", "")


@pytest.mark.e2e
def test_native_codegen_propagates_source_mutation_from_paused_generator(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn read(values: list[string]) -> Iterator[string]:
    for value in values:
        yield value

fn main() -> Result[None, PipelineError]:
    let source = ['first']
    let cursor = read(source)
    print((try next(cursor)) ?? 'empty')
    source.append('invalidated')
    let _ = try next(cursor)
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(generators=True))
    assert (result.returncode, result.stdout) == (1, "first\n")
    assert "source_mutated" in result.stderr
    assert "source mutated during iteration" in result.stderr


@pytest.mark.e2e
def test_native_codegen_keeps_map_keys_and_values_across_suspension(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn entries(items: map[string, string]) -> Iterator[string]:
    for key, value in items:
        yield `{key}={value}`

fn keys(items: map[string, string]) -> Iterator[string]:
    for key in items:
        yield key

fn main() -> Result[None, PipelineError]:
    let items = {'name'.upper(): 'one'.upper()}
    let keys_only = try to_list(keys(items))
    print(keys_only.get(0))
    let cursor = entries(items)
    print((try next(cursor)) ?? 'empty')
    items.set('next', 'two')
    let _ = try next(cursor)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(generators=True))
    assert (result.returncode, result.stdout) == (1, "NAME\nNAME=ONE\n")
    assert "source mutated during iteration" in result.stderr


@pytest.mark.e2e
def test_native_codegen_imports_iterators_and_entries(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "rows.sl").write_text(
        """module rows

export fn entries(values: tuple[string, ...]) -> Iterator[Entry[int32, string]]:
    for value in values:
        yield (1, value)
"""
    )
    (tmp_path / "main.sl").write_text(
        """from rows import entries

fn main() -> Result[None, PipelineError]:
    let values: tuple[string, ...] = ('alpha', 'beta')
    for entry in entries(values):
        print(entry.key)
        print(entry.value)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(generators=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\nalpha\n1\nbeta\n", "")
