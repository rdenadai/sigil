"""Field, record and parameter defaults that name a value which something else holds."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# Each type with an expression that allocates a value of it.
MANAGED = {
    "string": ("string", "`s{1}`"),
    "list": ("list[string]", "[`s{1}`, 'b']"),
    "set": ("set[string]", "{`s{1}`}"),
    "map": ("map[string, list[int32]]", "{`s{1}`: [1]}"),
    "tuple": ("tuple[list[int32], string]", "([1], `s{1}`)"),
    "complex": ("Option[complex]", "complex(1.0, 2.0)"),
    "object": ("Item", "Item()"),
    "closure": ("Callable[int32, int32]", "adder(2)"),
}


@pytest.mark.parametrize("kind", MANAGED)
def test_each_object_retains_a_default_that_names_a_shared_value(tmp_path: Path, kind: str) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    type_name, value = MANAGED[kind]
    run_with_asan(
        tmp_path,
        f"""class Item:
    pub n: int32 = 1

fn adder(by: int32) -> Callable[int32, int32]:
    return lambda x: int32 -> int32 => x + by

let SHARED: {type_name} = {value}

class Registry:
    static held: {type_name} = {value}

class Plain:
    pub x: {type_name} = SHARED

class FromStatic:
    pub x: {type_name} = Registry.held

class Built:
    pub x: {type_name} = SHARED
    pub n: int32

    pub fn new(n: int32):
        self.n = n

class Child(Built):
    pub m: int32 = 2

    pub fn new():
        super(1)

class Box[T]:
    pub x: {type_name} = SHARED
    pub item: T

    pub fn new(item: T):
        self.item = item

fn take(x: {type_name} = SHARED) -> {type_name}:
    return x

fn main() -> None:
    for i in range(3):
        let plain = Plain()
        let from_static = FromStatic()
        let built = Built(i)
        let child = Child()
        let box = Box(i)
        take()
        plain.x := {value}
        built.x := {value}
    let kept = SHARED
    print('ok')
""",
        "ok\n",
    )


def test_a_default_is_evaluated_for_each_object(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    run_with_asan(
        tmp_path,
        """let SHARED: list[int32] = [1]

class Sharing:
    pub items: list[int32] = SHARED

class Owning:
    pub items: list[int32] = []

fn main() -> None:
    let a = Sharing()
    let b = Sharing()
    a.items.append(2)
    print(b.items)
    print(SHARED)
    let c = Owning()
    let d = Owning()
    c.items.append(3)
    print(d.items)
""",
        "[1, 2]\n[1, 2]\n[]\n",
    )


def test_a_constructor_can_use_a_field_that_shares_a_module_value(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    run_with_asan(
        tmp_path,
        """class Tally:
    pub v: int32 = 0

    pub fn go(self) -> int32:
        self.v := self.v + 1
        return self.v

let TALLY: Tally = Tally()
let LOG: list[int32] = []

class User:
    pub tally: Tally = TALLY
    pub n: int32 = 0

    pub fn new():
        self.setup()

    pub fn setup(self) -> None:
        self.n := self.tally.go()

class Writer:
    pub log: list[int32] = LOG

    pub fn new():
        self.log.append(1)

fn make() -> int32:
    let user = User()
    return user.n

fn main() -> None:
    print(make())
    print(make())
    print(TALLY.v)
    print(Writer().log.len())
    print(Writer().log.len())
    print(LOG)
""",
        "1\n2\n2\n1\n2\n[1, 1]\n",
    )


def test_a_record_default_of_a_call_moves_into_the_field(tmp_path: Path) -> None:
    # docs/examples/03-advanced/15-records.sl
    run_with_asan(
        tmp_path,
        """record Label:
    text: string
    unused: Option[complex] = None

fn make() -> Label:
    return Label { text: `made {42}` }

let SHARED: Label = make()

class Holder:
    pub called: Label = make()
    pub named: Label = SHARED
    pub written: Label = Label { text: `written {1}` }

fn main() -> None:
    for i in range(2):
        let holder = Holder()
        holder.called := SHARED
        print(holder.named.text)
        print(holder.written.text)
""",
        "made 42\nwritten 1\n" * 2,
    )


def test_an_optional_field_takes_an_optional_default(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    run_with_asan(
        tmp_path,
        """let SHARED: Option[list[int32]] = [1]

fn find(n: int32) -> Option[string]:
    return `found {n}`

class Holder:
    pub items: Option[list[int32]] = SHARED
    pub name: Option[string] = find(4)
    pub empty: Option[string] = None

fn main() -> None:
    for i in range(2):
        let holder = Holder()
        print(holder.items is None)
        print(holder.name ?? 'missing')
        print(holder.empty ?? 'missing')
""",
        "false\nfound 4\nmissing\n" * 2,
    )


def test_a_default_of_an_imported_class_retains_the_value(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12-modules-and-imports.sl
    (tmp_path / "lib.sl").write_text(
        """export let SHARED: list[string] = ['a']

export class Base:
    pub xs: list[string] = SHARED
"""
    )
    run_with_asan(
        tmp_path,
        """import lib
from lib import Base

class Own:
    pub xs: list[string] = lib.SHARED

class Child(Base):
    pub n: int32 = 1

fn main() -> None:
    for i in range(3):
        let own = Own()
        let child = Child()
        let base = Base()
        child.xs := ['z']
    print(lib.SHARED)
""",
        "[a]\n",
    )


@pytest.mark.parametrize("head", ["Box[T]", "Box"])
def test_an_imported_class_can_write_self_in_its_constructor(tmp_path: Path, head: str) -> None:
    # docs/examples/02-intermediate/12-modules-and-imports.sl
    item = "T" if head == "Box[T]" else "string"
    (tmp_path / "lib.sl").write_text(
        f"""export class {head}:
    pub item: {item}

    pub fn new(self, item: {item}):
        self.item = item
"""
    )
    result = run_program(
        tmp_path,
        """from lib import Box

fn main() -> None:
    let box = Box('x')
    print(box.item)
""",
    )
    assert (result.returncode, result.stdout) == (0, "x\n"), result.stderr


def test_a_lambda_default_captures_the_earlier_parameters_and_not_its_own(tmp_path: Path) -> None:
    # docs/examples/01-basics/07-functions.sl
    run_with_asan(
        tmp_path,
        """fn text(n: int32) -> string:
    return `v{n}`

fn joined(base: string, by: Callable[string, string] = lambda n => `{n} {base}`) -> string:
    return by('x')

fn plus(item: int32, by: Callable[int32, int32] = lambda item => item + 1) -> int32:
    return by(10)

fn kept[T](item: T, by: Callable[T, list[T]] = lambda n => [n, item]) -> Callable[T, list[T]]:
    return by

fn same[T](item: T, by: Callable[T, T] = lambda item => item) -> T:
    return by(item)

fn main() -> None:
    let base = 'a variable of the caller'
    print(joined(text(3)))
    print(plus(5))
    let by = kept(text(7))
    print(by(text(8)))
    print(same('s'))
    print(base)
""",
        "x v3\n11\n[v8, v7]\ns\na variable of the caller\n",
    )


def test_handlers_run_only_for_omitted_record_and_variant_fields(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn next() -> int32:
        ...

record R:
    n: int32 = perform Ask.next()

enum A:
    X { n: int32 = perform Ask.next() }
    Y

fn make_variant() -> A & {Ask}:
    return A.X {}

fn make_record() -> R & {Ask}:
    return R {}

fn main() -> None:
    let a: A = handle make_variant():
        effect Ask.next() => resume 5
    print(a)
    let b: R = handle make_record():
        effect Ask.next() => resume 4
    print(b)
    print(R { n: 3 })
""",
        "X { n: 5 }\nR { n: 4 }\nR { n: 3 }\n",
    )
