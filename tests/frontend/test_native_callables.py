"""Exercise first-class function values and owned lambda captures."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_keeps_captured_values_alive(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn decorate(value: string) -> string:
    return `<{value}>`

fn apply(operation: Callable[string, string], value: string) -> string:
    return operation(value)

fn make_prefix(prefix: string) -> Callable[string, string]:
    let name = prefix
    let add: Callable[string, string] = lambda value => `{name}:{value}`
    name := 'changed'
    return add

fn wrap(operation: Callable[string, string]) -> Callable[string, string]:
    return lambda value => decorate(operation(value))

fn main():
    print(apply(decorate, 'one'))
    let retained = wrap(make_prefix(decorate('two')))
    print(apply(retained, 'three'))
    print(apply(lambda value => `{value}!`, 'four'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "<one>\n<<two>:three>\nfour!\n", "")
