from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program, run_with_asan


pytestmark = E2E_SKIP


@pytest.mark.parametrize("options", [(), ("--optimize",)])
def test_membership_uses_container_semantics(tmp_path: Path, options: tuple[str, ...]) -> None:
    program = tmp_path / "membership.sl"
    program.write_text(
        r"""fn main() -> None:
    let values: list[int64] = [1, 2]
    print(byte(2) in values)
    print(3 not in values)
    print(2 ∈ ![1, 2])
    print(2 in {1, 2})
    print('é' in 'café')
    print('\0b' in 'a\0b')
    print('' in '')
    print('a' not in '')
    let entries = {1: 'one', 2: 'two'}
    print(2 in entries)
    print(3 not in entries)
    print(4 not in {1: 3, 2: 4})
    print(entries.contains('one', by=MapPart.Value))
    print(false in [false])
    let optional: list[Option[int32]] = [None, 3]
    print(None in optional)
    print(3 in optional)
    print(3 in range(1, 6, 2))
    print(4 not in range(1, 6, 2))
    print(3 in range(5, 0, -2))
    print(1 in (3..=1))
    print(1 not in (3..1))
    print(9223372036854775807 in (-9223372036854775808..=9223372036854775807))
""",
        encoding="utf-8",
    )
    result = compile_program(program, tmp_path / "build", *options, "--run")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n" * 21


@pytest.mark.parametrize("options", [(), ("--optimize",)])
def test_identity_distinguishes_aliases_from_equal_objects(tmp_path: Path, options: tuple[str, ...]) -> None:
    program = tmp_path / "identity.sl"
    program.write_text(
        """class Box:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> None:
    let box = Box(1)
    let alias = box
    let other = Box(1)
    print(box is alias)
    print(box is not other)
    print(1 is 1)
    print(1 is not 2)
    let absent: Option[int32] = None
    let present: Option[int32] = 1
    print(absent is None)
    print(None is not present)
""",
        encoding="utf-8",
    )
    result = compile_program(program, tmp_path / "build", *options, "--run")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n" * 6


def test_membership_resumes_after_effectful_operand(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Read:
    fn values() -> list[int32]:
        ...

fn needle() -> int32:
    print(7)
    return 1

fn contains() -> bool & {Read}:
    return needle() in (perform Read.values())

fn main() -> None:
    let result: bool = handle contains():
        effect Read.values():
            print(8)
            return resume [1, 2]
    print(result)
""",
        "7\n8\ntrue\n",
    )


def test_a_literal_has_the_element_type_of_the_container(tmp_path: Path) -> None:
    source = """effect Step:
    fn next() -> int64:
        ...
class Tag:
    pub text: string
    fn new(self, text: string) -> None:
        self.text = text
    fn equals(self, other: Tag) -> bool:
        return self.text == other.text
class Child(Tag):
    pub n: int32
    fn new(self, text: string, n: int32) -> None:
        super(text)
        self.n = n
fn asked(xs: list[list[int64]]) -> bool & {Step}:
    let first = [1] in xs
    let n = perform Step.next()
    return first and [n] in xs
fn has[T](xs: list[Result[list[T], string]], v: T) -> bool:
    return Ok([v]) in xs
fn main() -> None:
    let xs: list[list[int64]] = [[1], [2]]
    print(`{[1] in xs} {[3] not in xs} {[] in xs}`)
    let small: list[int32] = [2]
    print(`{small in xs} {small}`)
    let others: list[list[int64]] = [[5]]
    print([1] in any(xs, others))
    let results: list[Result[int32, string]] = [Ok(1), Err('a')]
    print(`{Ok(1) in results} {Err('a') in results} {Ok(2) in results}`)
    let deep: list[Result[list[int64], string]] = [Ok([1])]
    print(`{Ok([1]) in deep} {Err('q') not in deep} {has([Ok([1])], 1)}`)
    let pairs: tuple[tuple[int64, Option[string]], ...] = ((1, 'a'), (2, None))
    print(`{(1, 'a') in pairs} {(2, None) in pairs}`)
    let keys: map[tuple[int64, int64], string] = {(1, 2): 'a'}
    print((1, 2) in keys)
    let maybe: list[Option[list[int64]]] = [[1], None]
    print(`{[1] in maybe} {None in maybe}`)
    let either: list[Union[list[int64], string]] = [[1], 'a']
    print(`{[1] in either} {'a' in either}`)
    let tags: list[Tag] = [Tag('a')]
    let groups: list[Result[Tag, string]] = [Ok(Tag('a'))]
    print(`{Child('a', 1) in tags} {Ok(Tag('a')) in groups} {[Tag('b')] in [tags]}`)
    let n = 1
    print(`{[n] in [[n++]]} {n}`)
    print(handle asked(xs):
        effect Step.next():
            let once = resume 9
            print(once)
            return resume 2
    )
"""
    expected = """true true false
true [2]
any(true, false)
true true false
true true true
true true
true
true true
true true
true true false
true 2
false
true
"""
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize("needle", ["['a']", "Ok(1)", "(1, 2)", "1"])
def test_a_literal_that_is_no_element_is_rejected(tmp_path: Path, needle: str) -> None:
    source = f"fn main() -> None:\n    let xs: list[list[int64]] = [[1]]\n    print({needle} in xs)\n"
    assert "error[E0300]: Cannot check membership of " in run_program(tmp_path, source).stderr


def test_an_object_of_a_subclass_of_a_generic_class_is_searched(tmp_path: Path) -> None:
    source = """class Cell[T]:
    pub v: T
    fn new(self, v: T) -> None:
        self.v = v
    fn equals(self, other: Cell[T]) -> bool:
        return self.v == other.v
class Named:
    pub name: string = 'n'
class Text(Cell[string]):
    pub n: list[int32] = [1]
    fn new(self, v: string) -> None:
        super(v)
class Both(Named, Cell[string]):
    fn new(self, v: string) -> None:
        super(v=v)
fn main() -> None:
    let cells: list[Cell[string]] = [Cell('a1')]
    print(Text(`a{1}`) in cells)
    print(Both(`a{1}`) in cells)
    let both = Both('b')
    print(`{both in cells} {both.name}`)
"""
    run_with_asan(tmp_path, source, "true\ntrue\nfalse n\n")


def test_a_literal_has_no_type_from_containers_of_different_elements(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let xs: list[list[int64]] = [[1]]
    let ys: list[list[int32]] = [[1]]
    print([1] in any(xs, ys))
"""
    assert "have different element types, so the literal has no single type" in run_program(tmp_path, source).stderr


def test_a_value_is_found_among_options_of_a_union(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        let n: int32 = 1
        let values: list[Option[Union[int64, string]]] = [n, None, `a{n}`]
        let some: Union[int64, string] = `a{n}`
        print(n in values)
        print(3 in values)
        print(`a{n}` in values)
        print('b' in values)
        print(None in values)
        print(some in values)
    """
    run_with_asan(tmp_path, source, "true\nfalse\ntrue\nfalse\ntrue\ntrue\n")
