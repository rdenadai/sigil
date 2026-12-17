from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_retypes_nested_class_field_initializer(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))

class Holder:
    pub values: all[any[Counter]] = wide

fn main() -> None:
    let holder: Holder = Holder()
    let outer: any[all[any[Counter]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_field_in_explicit_constructor(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))

class Holder:
    pub values: all[any[Counter]] = wide

    fn new() -> Holder:
        return self

fn main() -> None:
    let holder: Holder = Holder()
    let outer: any[all[any[Counter]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_retypes_protocol_junction_field_initializer(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol HasValue:
    fn current(self) -> int32

class Counter:
    pub fn current(self) -> int32:
        return 7

let wide: all[any[Counter]] = all(any(Counter()))

class Holder:
    pub values: all[any[HasValue]] = wide

fn main() -> None:
    let holder: Holder = Holder()
    let outer: any[all[any[HasValue]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(7)))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_record_field_initializer(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))

record Holder:
    values: all[any[Counter]] = wide

fn main() -> None:
    let holder: Holder = Holder {}
    let outer: any[all[any[Counter]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_junction_written_to_class_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

class Holder:
    pub values: all[any[Counter]] = all(any(Counter()))

fn main() -> None:
    let holder: Holder = Holder()
    let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    holder.values := wide
    let outer: any[all[any[Counter]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_junction_written_through_protocol_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 1

protocol HasValues:
    values: all[any[Counter]]

class Holder:
    pub values: all[any[Counter]] = all(any(Counter()))

fn main() -> None:
    let holder: HasValues = Holder()
    let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
    holder.values := wide
    let outer: any[all[any[Counter]]] = any(holder.values)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"


@E2E_SKIP
def test_native_compiler_retypes_nested_junction_written_to_imported_global(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        """export class Counter:
    pub fn current(self) -> int32:
        return 1

export let narrow: all[any[Counter]] = all(any(Counter()))
export let wide: all[any[Counter, Counter]] = all(any(Counter(), Counter()))
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """import state
from state import Counter

fn main() -> None:
    state.narrow := state.wide
    let outer: any[all[any[Counter]]] = any(state.narrow)
    print(outer.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 1)))\n"
