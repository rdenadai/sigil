"""Exercise fixed and rest list patterns through the Sigil LLVM backend."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_list_patterns_borrow_inputs_and_own_named_tails(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn tail_of(values: list[string]) -> list[string]:
    return match values:
        [] => []
        ['a', 'b'] => ['pair']
        ['a', ...tail] if len(tail) == 0 => ['solo']
        ['a', ...tail] => tail
        _ => ['other']

fn main() -> None:
    let values = ['a', 'b', 'c']
    let tail = tail_of(values)
    tail.append('d')
    print(values)
    print(tail)
    print(tail_of([]))
    print(tail_of(['a']))
    print(tail_of(['a', 'b']))
    print(tail_of(['c']))
    let rejected: string = match [['a', 'b'], ['bad']]:
        [['a', ...tail], ['yes']] => tail.get(0)
        _ => 'fallback'
    print(rejected)
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "[a, b, c]\n[b, c, d]\n[]\n[solo]\n[pair]\n[other]\nfallback\n",
        "",
    )
