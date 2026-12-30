"""Check module decorator evaluation, invocation, and ownership."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_decorator_application_keeps_order_names_and_defaults(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn trace(prefix: string, delta: int32) -> Callable[Callable[int32, int32], Callable[int32, int32]]:
    print(`make {prefix}`)
    fn decorator(operation: Callable[int32, int32]) -> Callable[int32, int32]:
        print(`apply {prefix}`)
        fn decorated(value: int32) -> int32:
            print(`run {prefix}`)
            return operation(value) + delta
        return decorated
    return decorator

@trace('outer', 2)
@trace('inner', 3)
fn ordinary(value: int32 = 7) -> int32:
    print('run original')
    return value

fn main() -> None:
    print(ordinary())
    print(ordinary(value=12))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (
        0,
        "make outer\nmake inner\napply inner\napply outer\n"
        "run outer\nrun inner\nrun original\n12\n"
        "run outer\nrun inner\nrun original\n17\n",
        "",
    )


@pytest.mark.e2e
@pytest.mark.parametrize("decoration", ["@plain", "@plain\n@keep", "@alias"])
def test_native_decorator_cannot_hide_an_undeclared_effect(
    native_codegen: Path, tmp_path: Path, decoration: str
) -> None:
    source = """effect Read:
    fn next() -> int32:
        ...

fn plain(f: Callable[int32]) -> Callable[int32]:
    return f

fn keep(f: Callable[int32] & {Read}) -> (Callable[int32] & {Read}):
    return f

const alias = plain

DECORATION
fn read() -> int32 & {Read}:
    return perform Read.next()

fn main() -> None:
    print(0)
""".replace("DECORATION", decoration)
    (tmp_path / "main.sl").write_text(source)
    checked = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert diagnostics[0]["code"] == "E0384"
    assert "effect 'Read'" in diagnostics[0]["message"]
