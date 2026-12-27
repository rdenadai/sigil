"""Check module decorator evaluation, invocation, and ownership."""

from pathlib import Path

import pytest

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
