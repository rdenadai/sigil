"""Check that the Sigil backend preserves protocol dispatch and error ownership."""

import json
from pathlib import Path
import signal
import subprocess

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_result_carries_a_class_error_through_a_protocol(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Unavailable:
    pub message: string
    pub waited: int64

    fn new(message: string, waited: int64):
        self.message = message
        self.waited = waited

fn fail() -> Result[int64, Error]:
    return Err(Unavailable('temporarily unavailable'.upper(), 7))

fn describe(issue: Error) -> string:
    return match issue:
        temporary: Unavailable => `{temporary.message}: {temporary.waited}`
        _ => issue.message

fn main():
    match fail():
        Ok(value) => print(value)
        Err(issue) => print(describe(issue))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "TEMPORARILY UNAVAILABLE: 7\n", "")


@pytest.mark.e2e
def test_native_codegen_forwards_an_existing_error_protocol_value(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "relay.sl").write_text(
        """module relay
export fn forward(issue: Error) -> Result[int32, Error]:
    return Err(issue)
"""
    )
    (tmp_path / "main.sl").write_text(
        """from relay import forward
record Invalid:
    message: string
fn main():
    let issue: Error = Invalid { message: 'forwarded'.upper() }
    print(match forward(issue):
        Ok(_) => 'unexpected success'
        Err(forwarded) => forwarded.message
    )
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "FORWARDED\n", "")


@pytest.mark.e2e
def test_native_codegen_imports_signature_with_user_protocol(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "messages.sl").write_text(
        """module messages
export protocol Renderable:
    fn render(self) -> string

export fn show(value: Renderable) -> string:
    return value.render()
"""
    )
    (tmp_path / "main.sl").write_text(
        """from messages import show
class Message:
    pub fn render(self) -> string:
        return 'through a protocol'.upper()
fn main():
    print(show(Message()))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "THROUGH A PROTOCOL\n", "")


@pytest.mark.e2e
def test_native_codegen_specializes_associated_protocols_across_modules(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "sources.sl").write_text(
        """module sources
export protocol Source:
    type Item
    type Tag
    fn get(self) -> Option[Item]
    fn tag(self) -> Tag

export fn number(source: Source[Tag=string, Item=int32]) -> int32:
    print(source.tag())
    return source.get() ?? 0

export fn text(source: Source[Item=string, Tag=string]) -> string:
    print(source.tag())
    return source.get() ?? ''
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """from sources import number, text
class Box[T]:
    value: T
    fn new(value: T):
        self.value = value
    pub fn get(self) -> Option[T]:
        return self.value
    pub fn tag(self) -> string:
        return 'box'

fn main():
    print(number(Box[int32](42)))
    print(text(Box[string]('value'.upper())))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "box\n42\nbox\nVALUE\n", "")


@pytest.mark.e2e
def test_native_protocol_uses_the_witness_of_the_active_union_member(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Named:
    fn name(self) -> string

class Cat:
    value: string = 'cat'.upper()
    pub fn name(self) -> string:
        return self.value

class Dog:
    value: string = 'dog'.upper()
    pub fn name(self) -> string:
        return self.value

fn pick(cat: bool) -> (Union[Cat, Dog]):
    if cat:
        return Cat()
    return Dog()

fn name(value: Named) -> string:
    return value.name()

fn by_pattern(value: Union[Cat, Dog]) -> string:
    return match value:
        cat: Cat => cat.name()
        dog: Dog => dog.name()

fn main():
    let stored = pick(true)
    print(name(stored))
    print(name(pick(false)))
    print(by_pattern(stored))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "CAT\nDOG\nCAT\n", "")


@pytest.mark.e2e
def test_native_stringable_witness_formats_a_record_and_a_default_class(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Plain:
    pub n: int32 = 1

record Item:
    n: int32
    text: string

fn show(value: Stringable) -> string:
    return value.to_string()

fn main():
    print(show(Plain()))
    print(show(Item { n: 42, text: 'sigil'.upper() }))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "Plain\nItem { n: 42, text: SIGIL }\n", "")


@pytest.mark.e2e
def test_native_codegen_propagates_protocol_errors_across_modules(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "checks.sl").write_text(
        """module checks
export record Invalid:
    message: string
    code: int32
export fn checked(value: int32) -> Result[int32, Invalid]:
    if value < 0:
        return Err(Invalid { message: `failed {value}`, code: value })
    return Ok(value + 1)
"""
    )
    (tmp_path / "main.sl").write_text(
        """from checks import Invalid, checked
fn calculate(value: int32) -> Result[int32, Error]:
    return Ok(try checked(value))
fn describe(error: Error) -> string:
    if error is Invalid:
        print(error.code)
    return match error:
        Invalid { message, code } => `{message} ({code})`
        _ => error.message
fn main() -> Result[None, Error]:
    let number = try calculate(4)
    print(number)
    print(match calculate(-2):
        Ok(_) => 'unexpected success'
        Err(error) => describe(error))
    print(calculate(-2))
    let _ = try checked(-9)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        1,
        "5\n-2\nfailed -2 (-2)\nErr(Invalid { message: failed -2, code: -2 })\n",
        "error: failed -9\n",
    )


@pytest.mark.e2e
def test_native_codegen_dispatches_protocol_parents_and_copies_class_fields(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Named:
    name: string
protocol Described(Named):
    fn describe(self, prefix: string) -> string
class Entry:
    pub name: string
    fn new(self, name: string):
        self.name = name
    pub fn describe(self, prefix: string) -> string:
        return `{prefix}{self.name}`
fn parent(value: Described) -> Named:
    return value
fn visit(item: Named) -> string:
    return match item:
        entry: Entry => entry.describe('entry ')
        _ => item.name
fn main():
    let value: Described = Entry(`name {1}`)
    let snapshot = (value, 7)
    let alias = parent(value)
    alias.name := `name {2}`
    print(visit(alias))
    print(value.describe('live '))
    print(match snapshot:
        (saved, _) => saved.describe('snapshot '))
    print(match snapshot:
        (_, number) => number)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "entry name 2\nlive name 2\nsnapshot name 1\n7\n",
        "",
    )


@pytest.mark.e2e
def test_native_protocol_equality_and_hashing_witnesses(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Numbered:
    number: int32
class Base:
    pub number: int32 = 1
class Key(Base):
    pub fn equals(self, other: Self) -> bool:
        return self.number == other.number
    pub fn hash(self) -> int64:
        return int64(self.number)
class Child(Key):
    pub marked: bool = false
record Point:
    number: int32
fn agree(a: Equatable, b: Equatable) -> bool:
    return a.equals(b)
protocol Same:
    fn equals(self, other: Self) -> bool
fn compare[T: Same](a: T, b: T) -> bool:
    return a.equals(other=b)
fn main():
    let a: Hashable = Key()
    let b: Hashable = Key()
    let child: Hashable = Child()
    let c: Hashable = Point { number: 1 }
    let d: Hashable = Point { number: 1 }
    print(a.equals(b))
    print(agree(c, d))
    print(a == child)
    print(a == c)
    print(a.hash())
    print(c.hash() == hash(d))
    print({a, b, child, c, d}.len())
    let names = {child: 'class', c: 'record'}
    print(names.get(a, 'missing'))
    print(names.get(d, 'missing'))
    let base: Base = Child()
    let original: Numbered = base
    let direct: Numbered = Key()
    print(original == direct)
    print(direct.hash())
    print(compare([Key()], [Key()]))
    print(compare(Point { number: 1 }, Point { number: 2 }))
    print(compare(Key(), Key()))
    let mutable_key = Key()
    let key: Hashable = mutable_key
    let snapshot = (key, 0)
    mutable_key.number := 2
    let saved = match snapshot:
        (item, _) => item
    print(saved.hash())
    print(key.hash())
    print(saved == a)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "true\ntrue\ntrue\nfalse\n1\ntrue\n2\nclass\nrecord\nfalse\n1\ntrue\nfalse\ntrue\n1\n2\ntrue\n",
        "",
    )


@pytest.mark.e2e
def test_native_protocol_hashes_record_collection_payloads(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Named:
    name: int32
record Sample:
    name: int32
    values: list[int32]
fn main():
    let a: Named = Sample { name: 1, values: [2, 3] }
    let b: Named = Sample { name: 1, values: [2, 3] }
    print(a == b)
    print(hash(a) == hash(b))
    print(hash(a))
    print({a, b}.len())
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\ntrue\n976732806265772126\n1\n", "")


@pytest.mark.e2e
def test_native_user_protocol_does_not_change_builtin_hashable_bound(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Equatable:
    fn balance(self) -> int32
fn hash(text: string) -> int32:
    return text.len() == 1 ? 1 : 0
fn both[T: Hashable](value: T) -> bool:
    return value.equals(value)
fn main():
    print(hash('a') + 1)
    print(both(1))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2\ntrue\n", "")


@pytest.mark.e2e
def test_native_protocol_self_checks_the_concrete_type(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Base:
    pub fn equals(self, other: Self) -> bool:
        return true
class Child(Base):
    pub marked: bool = false
fn main():
    let left: Equatable = Base()
    let right: Equatable = Child()
    print(left.equals(right))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        -signal.SIGILL,
        "",
        "Runtime error: the two values of a protocol method have different types\n",
    )


@pytest.mark.e2e
def test_native_protocol_reboxes_self_and_optional_self(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Counted:
    count: int32
protocol Copyable(Counted):
    fn again(self) -> Self
    fn maybe(self, present: bool) -> Option[Self]
class Box[T]:
    pub count: int32
    value: T
    fn new(count: int32, value: T):
        self.count = count
        self.value = value
    pub fn again(self) -> Self:
        return self
    pub fn maybe(self, present: bool) -> Option[Self]:
        if present:
            return Box(self.count + 1, self.value)
        return None
fn into_parent(value: Copyable) -> Counted:
    return value.again()
fn optional(present: bool) -> Option[Copyable]:
    let value: Copyable = Box(9, 'kept')
    return value.maybe(present)
fn main():
    let original: Copyable = Box(6, 'shared')
    let alias = into_parent(original)
    alias.count := 7
    print(original.count)
    let found = optional(true)
    let missing = optional(false)
    print(match found:
        None => 0
        copy: Copyable => copy.count)
    print(missing is None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "7\n10\ntrue\n", "")


@pytest.mark.e2e
def test_native_calls_static_protocol_requirements_in_documented_example(native_codegen: Path, tmp_path: Path) -> None:
    example = Path(__file__).resolve().parents[2] / "docs/examples/03-advanced/16d-protocol-parents.sl"
    (tmp_path / "main.sl").write_bytes(example.read_bytes())
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "Dune 990 3\n<Dune>\n<Dune>\nEmma: 550\nUlysses\nuntitled\n",
        "",
    )


@pytest.mark.e2e
def test_native_provided_text_formats_records_and_dispatches_on_objects(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Point:
    coordinates: list[int32]
class Silent:
    pub value: int32 = 1
class Custom(Silent):
    pub fn to_string(self) -> string:
        return 'custom'
pure fn record_text() -> string:
    let point = Point { coordinates: [1, 2] }
    return string(point)
pure fn object_text(value: Silent) -> string:
    return value.to_string()
pure fn option_text(value: Option[list[Silent]]) -> string:
    return `shown: {value.to_string()} | {value}`
fn main():
    print(record_text())
    print(object_text(Silent()))
    print(object_text(Custom()))
    let item: Silent = Custom()
    let entries: list[Silent] = [item]
    print(option_text(entries))
    print(option_text(None))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "Point { coordinates: [1, 2] }\nSilent\ncustom\nshown: [custom] | [custom]\nshown: None | None\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_reports_a_class_error_from_async_main(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Failure:
    pub message: string
    fn new(self, message: string):
        self.message = message
async fn reject(number: int32) -> Result[None, Failure]:
    return Err(Failure(`task {number} failed`))
async fn main() -> Result[None, Error]:
    let _ = try await reject(6)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True))
    assert (result.returncode, result.stdout, result.stderr) == (1, "", "error: task 6 failed\n")


@pytest.mark.e2e
def test_native_codegen_reports_the_standard_reason_from_main(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.files.io import IoError, IoReason
fn main() -> Result[None, IoError]:
    return Err(IoError { reason: IoReason.NotFound, message: 'missing' })
"""
    )
    result = build_and_run(native_codegen, tmp_path, files=True)
    assert (result.returncode, result.stdout, result.stderr) == (1, "", "io error [NotFound]: missing\n")


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("record", "pattern", "diagnostic"),
    [
        (
            "record Box[T]:\n    message: string\n    value: T",
            "Box { value: _ }",
            "The test for 'Box' needs its type arguments",
        ),
        ("record Other:\n    code: int32", "Other { code: _ }", "A value of protocol Error never holds Other"),
    ],
)
def test_native_codegen_reports_protocol_pattern_diagnostics(
    native_codegen: Path, tmp_path: Path, record: str, pattern: str, diagnostic: str
) -> None:
    source = f"""{record}
fn check(error: Error) -> int32:
    return match error:
        {pattern} => 1
        _ => 0
fn main():
    pass
"""
    output = tmp_path / "program.o"
    result = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert result.returncode == 2
    assert "E0322" in result.stdout and diagnostic in result.stdout
    assert not output.exists()


@pytest.mark.e2e
def test_native_open_protocol_infers_associated_types_without_exposing_them(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Producer:
    type Item
    fn get(self) -> Item:
        ...
    fn count(self) -> int32:
        ...

class Batch:
    fn get(self) -> string:
        return 'example'
    fn count(self) -> int32:
        return 1

fn read(value: Producer) -> int32:
    return value.count()

fn main():
    print(read(Batch()))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n", "")


def test_open_protocol_cannot_expose_unbound_method_result(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """protocol Producer:
    type Item
    fn get(self) -> Item:
        ...

fn read(value: Producer) -> int32:
    return value.get()
""",
        encoding="utf-8",
    )
    checked = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    issues = json.loads(checked.stdout)["diagnostics"]
    assert [(issue["code"], issue["message"]) for issue in issues] == [
        ("E0372", "Protocol 'Producer' requires an associated type binding for 'Item'")
    ]


@pytest.mark.e2e
def test_native_structural_iteration_and_membership_use_specialized_witnesses(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Words[T]:
    fn iter(self) -> Iterator[T]
    fn contains(self, value: T) -> bool
class Labels:
    pub values: list[string] = ['east', 'west']
    pub fn iter(self) -> Iterator[string]:
        return iter(self.values)
    pub fn contains(self, value: string) -> bool:
        return value in self.values
fn visit(items: Words[string]) -> Result[None, PipelineError]:
    for item in items:
        print(item)
    print('west' in items)
    print('north' in items)
    return Ok(None)
fn main() -> Result[None, PipelineError]:
    return visit(Labels())
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "east\nwest\ntrue\nfalse\n", "")


@pytest.mark.e2e
def test_native_generic_record_arithmetic_keeps_each_specialization(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """@derive(Addable)
record Point[T]:
    coordinate: T
fn twice[T: Addable](x: T) -> T:
    return x + x
fn main() -> None:
    let i = Point[int32] { coordinate: 4 }
    let f = Point[float64] { coordinate: 1.25 }
    print(twice(i).coordinate)
    print(twice(f).coordinate)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "8\n2.5\n", "")


@pytest.mark.e2e
def test_native_uses_declared_protocol_for_each_branch(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Named:
    fn name(self) -> string:
        ...
class Cat:
    fn name(self) -> string:
        return 'cat'
class Dog:
    fn name(self) -> string:
        return 'dog'
fn show(flag: bool, one: Named, pet: Union[Cat, Dog]):
    let a: Named = flag ? one : Dog()
    let b: Named = match flag:
        true => pet
        false => one
    let group: any[Named] = any(pet, Cat())
    print(a.name())
    print(b.name())
    print(group.name())
fn main():
    show(true, Cat(), Dog())
    show(false, Cat(), Cat())
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "cat\ndog\nany('dog', 'cat')\ndog\ncat\nany('cat', 'cat')\n",
        "",
    )


@pytest.mark.e2e
def test_lambda_infers_input_from_another_arguments_protocol_bound(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Source[T]:
    fn pull(self) -> T

class Words:
    pub fn pull(self) -> string:
        return 'hello'

fn use[E, T: Source[E]](source: T, change: Callable[E, E]) -> E:
    return change(source.pull())

fn main():
    print(use(Words(), lambda word => word.upper()))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "HELLO\n", "")
