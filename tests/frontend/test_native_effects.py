"""Check short effect handlers and the native cleanup path on abort."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_resumes_effects_with_arguments_and_captures(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Add:
    fn step(value: int32) -> int32:
        ...

fn twice(start: int32) -> int32 & {Add}:
    let first = perform Add.step(start)
    return perform Add.step(first)

fn main():
    let amount: int32 = 4
    let result = handle twice(1):
        effect Add.step(value) => resume value + amount
    print(result)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "9\n", "")


@pytest.mark.e2e
def test_native_codegen_aborts_across_effectful_frames_and_runs_finally(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Choice:
    fn pick(prompt: string) -> int32:
        ...

fn leaf(prompt: string) -> int32 & {Choice}:
    try:
        let value = perform Choice.pick(prompt)
        print('continued')
        return value
    finally:
        print('leaf cleanup')

fn intermediate(prompt: string) -> string & {Choice}:
    try:
        return string(leaf(prompt))
    finally:
        print('intermediate cleanup')

fn main():
    let result = handle intermediate('cancelled'):
        effect Choice.pick(prompt) => abort prompt
    print(result)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "leaf cleanup\nintermediate cleanup\ncancelled\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_restores_outer_effect_handler_after_inner_handle(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Counter:
    fn next_value() -> int32:
        ...

fn mixed() -> int32 & {Counter}:
    let inner_value = handle perform Counter.next_value():
        effect Counter.next_value() => resume 2
    return inner_value + perform Counter.next_value()

fn main():
    let result = handle mixed():
        effect Counter.next_value() => resume 7
    print(result)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "9\n", "")


@pytest.mark.e2e
def test_native_effectful_protocol_witnesses_dispatch_bound_methods(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Choose:
    fn ask(value: int32) -> int32:
        ...

protocol Picker:
    fn pick(self, value: int32) -> int32 & {Choose}:
        ...

protocol SizedPicker(Picker):
    fn size(self) -> int32:
        ...

class Base:
    pub fn pick(self, value: int32) -> int32 & {Choose}:
        try:
            return perform Choose.ask(value)
        finally:
            print('cleanup')
    pub fn size(self) -> int32:
        return 20

class Pure(Base):
    pub override fn pick(self, value: int32) -> int32:
        return value + 50

fn box(value: Base) -> SizedPicker:
    return value

fn ask(picker: Picker, value: int32) -> int32 & {Choose}:
    return picker.pick(value)

fn main():
    let saved: Picker = box(Base())
    let direct = handle ask(saved, 2):
        effect Choose.ask(value) => resume value * 3
    print(direct)
    let bound = saved.pick
    let cancelled = handle bound(3):
        effect Choose.ask(value) => abort value + 90
    print(cancelled)
    let specialized: Picker = box(Pure())
    let quiet = specialized.pick
    let result = handle quiet(4):
        effect Choose.ask(value) => resume -value
    print(result)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "cleanup\n6\ncleanup\n93\n54\n", "")
