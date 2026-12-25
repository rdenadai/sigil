from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
def test_len_evaluates_and_releases_temporary_array_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn next_value() -> int32:
    print('evaluated')
    return 7

fn main() -> None:
    print(len(![next_value()]))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "evaluated\n1\n"
    ir_text = (tmp_path / "build" / "program.ll").read_text()
    assert re.search(r'call void @"?sigil_array_release"?\(', ir_text)


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
def test_len_does_not_release_borrowed_array_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: array[int32, 1] = ![7]
    print(len(values))
    print(values.get(0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n7\n"
    ir_text = (tmp_path / "build" / "program.ll").read_text()
    assert len(re.findall(r'call void @"?sigil_array_release"?\(', ir_text)) == 1


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
def test_len_releases_temporary_list_and_string_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(len([1]))
    print(len('abc'))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n3\n"
    ir_text = (tmp_path / "build" / "program.ll").read_text()
    assert re.search(r'call void @"?sigil_list_release"?\(', ir_text)
    assert re.search(r'call void @"?sigil_string_release"?\(', ir_text)


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
def test_len_returns_int64_for_every_value_with_a_length(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """import std.files.io as io

fn main() -> None:
    let fixed: array[int32, 3] = ![1, 2, 3]
    let pair: tuple[int32, string] = (1, `one {1}`)
    let many: tuple[int32, ...] = (1, 2, 3, 4)
    let lengths: list[int64] = [
        len(`héllo {1}`),
        `héllo {2}`.len(),
        len([1, 2]),
        len(fixed),
        len({1: `a {1}`}),
        len({1, 2, 3}),
        len(pair),
        len(many),
        len(io.buffer('héllo')),
    ]
    print(lengths)
""",
        "[7, 7, 2, 3, 1, 3, 2, 4, 6]\n",
    )


# Coverage: docs/examples/01-basics/08-builtins-and-casts.sl
def test_len_calls_the_len_method_of_a_class(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Sized:
    fn len(self) -> int64:
        ...

class Bag:
    items: list[string]

    fn new(items: list[string]) -> Bag:
        self.items = items
        return self

    pub fn len(self) -> int64:
        return self.items.len()

class Big(Bag):
    fn new(items: list[string]) -> Big:
        super(items)
        return self

    override pub fn len(self) -> int64:
        return 100

class Holder:
    pub bag: Bag

    fn new(bag: Bag) -> Holder:
        self.bag = bag
        return self

    pub fn len(self) -> int64:
        return 7

    pub fn size(self) -> int64:
        return len(self.bag) + len(self)

fn make() -> Bag:
    return Bag([`a {1}`, `b {2}`])

fn measure(value: Sized) -> int64:
    return len(value)

fn length_of[T: Sized](value: T) -> int64:
    return len(value)

fn main() -> None:
    let holder = Holder(Bag([`x {1}`]))
    let bag: Bag = Big([])
    print(len(holder.bag))
    print(holder.size())
    print(len(make()))
    print(len(bag))
    print(measure(make()))
    print(length_of(Holder(make())))
""",
        "1\n8\n2\n100\n2\n7\n",
    )


# Coverage: docs/examples/02-intermediate/09-ranges.sl
def test_range_over_len_loops_and_tests_membership_with_int64_bounds(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn walk(values: list[string]) -> int64 & {Choice}:
    let total: int64 = 0
    for i in range(len(values)):
        total += i + int64(perform Choice.pick())
    return total

fn main() -> None:
    let xs: list[string] = [`a{1}`, `b{2}`, `c{3}`, `d{4}`, `e{5}`]
    for i in range(len(xs)):
        print(xs.get(i))
    for i in range(0, len(xs), 2):
        print(i)
    let n: int32 = 1
    for i in range(n, len(xs)):
        print(i)
    for i in range(len(xs) - 1, -1, -2):
        print(i)
    print(3 in range(len(xs)))
    print(int64(7) in range(len(xs)))
    let r = range(len(xs))
    match r |> transform(lambda i: int64 -> int64 => i * 10) |> to_list():
        Ok(values) => print(values)
        Err(_) => print('error')
    for i in range(3):
        print(i)
    let result: int64 = handle walk(xs):
        effect Choice.pick() => resume 1
    print(result)
    for i, x in xs:
        print(i)
""",
        "a1\nb2\nc3\nd4\ne5\n0\n2\n4\n1\n2\n3\n4\n4\n2\n0\ntrue\nfalse\n[0, 10, 20, 30, 40]\n0\n1\n2\n15\n0\n1\n2\n3\n4\n",
    )


def test_a_class_with_a_core_bound_needs_no_other_use_of_the_protocol(tmp_path: Path) -> None:
    # The first use of `Sized` came from the scan of the protocols, which it changed.
    run_with_asan(
        tmp_path,
        """class Holder[T: Sized]:
    pub value: T

    fn new(value: T):
        self.value = value

    pub fn size(self) -> int64:
        return self.value.len()

class Words:
    pub items: list[string] = ['a', 'b']

    pub fn len(self) -> int64:
        return self.items.len()

fn main() -> None:
    print(Holder('abc').size())
    print(Holder([1, 2]).size())
    print(Holder(Words()).size())
""",
        "3\n2\n2\n",
    )


def test_a_pipe_into_len_calls_the_method(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Words:
    pub items: list[string] = ['a', 'b']

    pub fn len(self) -> int64:
        return self.items.len()

fn main() -> None:
    let words = Words()
    print(words |> len)
    print(Words() |> len())
    print([1, 2, 3] |> len)
""",
        "2\n2\n3\n",
    )
