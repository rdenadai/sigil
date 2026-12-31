"""Exercise concrete instances of generic Sigil functions in the native backend."""

from pathlib import Path
import json
import subprocess

import pytest

from src.frontend.process import NativeFrontend
from src.module_graph import STD_MODULE_ROOT
from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_iterable_bound_uses_the_specialized_iterator(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Holder:
    pub fn iter(self) -> Iterator[int32]:
        return iter([4, 5])

    pub fn len(self) -> int64:
        return 2

    pub fn contains(self, value: int32) -> bool:
        return value in [4, 5]

fn first[E, T: Iterable[E]](values: T) -> Result[Option[E], PipelineError]:
    for item in values:
        return Ok(item)
    return Ok(None)

fn contains_from_two[T: Collection[int32]](values: T, item: int32) -> bool:
    return len(values) == 2 and item in values

fn main() -> Result[None, PipelineError]:
    print((try first([1, 2])) ?? 0)
    print((try first({3})) ?? 0)
    print((try first(Holder())) ?? 0)
    print(contains_from_two([1, 2], 2))
    let holder = Holder()
    print(contains_from_two(holder, 5))
    print([...holder])
    print(try (holder |> filter(lambda value => value > 4) |> to_list()))
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n3\n4\ntrue\ntrue\n[4, 5]\n[5]\n", "")


@pytest.mark.e2e
def test_native_arithmetic_bounds_specialize_class_and_scalar_operations(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Counter:
    pub value: int64

    fn new(value: int64):
        self.value = value

    pub fn add(self, other: Self) -> Self:
        return Counter(self.value + other.value)

class Account:
    pub balance: Counter = Counter(1)

fn combine[T: Addable](a: T, b: T, c: T) -> T:
    let result = a + b
    result += c
    return result

fn main():
    let first = Counter(19)
    print(combine(first, Counter(20), Counter(3)).value)
    first += Counter(1)
    print(first.value)
    print(combine(19, 20, 3))
    let account = Account()
    account.balance += first
    print(account.balance.value)
    let row: Matrix[int32] = m![1, 2]
    print(combine(row, row, row))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(matrices=True))
    assert (run.returncode, run.stdout, run.stderr) == (0, "42\n20\n42\n21\n[3, 6]\n", "")


def test_native_arithmetic_bound_rejects_wrong_operand_type(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Counter:
    pub fn add(self, other: int64) -> Self:
        return Counter()

fn combine[T: Addable](a: T, b: T) -> T:
    return a + b

fn main():
    print(combine(Counter(), Counter()))
""",
        encoding="utf-8",
    )
    run = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        check=True,
        text=True,
        capture_output=True,
        timeout=20,
    )
    issues = json.loads(run.stdout)["diagnostics"]
    assert len(issues) == 1
    assert (issues[0]["code"], issues[0]["line"]) == ("E0304", 9)


@pytest.mark.e2e
def test_native_generic_function_preserves_class_payloads(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "relay.sl").write_text(
        """module relay
export fn carry[T](result: Result[T, string]) -> Result[T, string]:
    return match result:
        Ok(value) => Ok(value)
        Err(issue) => Err(issue)
"""
    )
    (tmp_path / "main.sl").write_text(
        """from relay import carry
class Parcel:
    pub text: string
    fn new(text: string):
        self.text = text
fn pack(text: string) -> Result[Parcel, string]:
    return Ok(Parcel(text))
fn main():
    let passed = carry(pack('hello'.upper()))
    print(match passed:
        Ok(parcel) => parcel.text
        Err(issue) => issue
    )
    let absent: Result[Parcel, string] = Err('missing')
    print(match carry(absent):
        Ok(parcel) => parcel.text
        Err(issue) => issue
    )
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "HELLO\nmissing\n", "")


@pytest.mark.e2e
def test_native_codegen_lowers_generic_calls_with_defaults_and_recursion(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "values.sl").write_text(
        """module values

export fn repeat[T](value: T, count: int64, fallback: T = value) -> T:
    if count <= 0:
        return fallback
    return repeat[T](value, count - 1, fallback)

export fn optional[T](value: T) -> Option[T]:
    return value
"""
    )
    (tmp_path / "main.sl").write_text(
        """from values import repeat
import values as v

enum Mode:
    Read
    Write

fn wrap[T](value: T) -> Option[T]:
    let captured: T = value
    return v.optional[T](captured)

fn describe[T](value: T) -> string:
    return `value={value}`

fn main():
    print(repeat(42, 2))
    print(repeat('hello', 3, fallback='world'))
    print(repeat[Mode](Mode.Read, 1, Mode.Write))
    print(wrap(21) ?? 0)
    print(wrap('sigil') ?? 'missing')
    print(describe(Mode.Read))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\nworld\nWrite\n21\nsigil\nvalue=Read\n", "")


@pytest.mark.e2e
def test_native_codegen_lowers_async_generic_calls(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """async fn identity[T](value: T) -> T:
    return value

async fn main():
    let text = await identity(`async-{42}`)
    let count = await identity(7)
    print(text)
    print(count)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "async-42\n7\n", "")


def test_native_analyzer_resolves_document_reflection_and_generic_templates(native_frontend: None) -> None:
    frontend = NativeFrontend.configured()
    assert frontend is not None
    prelude = (STD_MODULE_ROOT / "language/core.sl").read_bytes().hex()
    encoding = (STD_MODULE_ROOT / "formats/encoding.sl").read_bytes().hex()
    document = (STD_MODULE_ROOT / "formats/document.sl").read_bytes().hex()
    packet = f"sigil-native-analysis/1\n{prelude}\nstd.formats.encoding\t{encoding}\nstd.formats.document\t{document}"
    reply = frontend.run("semantic-wire", ["-"], packet.encode(), "<stdlib>")
    assert (reply.returncode, reply.stderr) == (0, b"")
    assert b"MODULE\tstd.formats.document\n" in reply.stdout
    assert b"UNSUPPORTED\t" not in reply.stdout
    assert b"SEMANTIC\t" not in reply.stdout
    assert f"INTRINSIC\t{'variant_at'.encode().hex()}\t".encode() in reply.stdout


@pytest.mark.e2e
def test_native_codegen_specializes_class_layouts_and_methods(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "boxes.sl").write_text(
        """module boxes

export class Box[T]:
    pub value: T
    pub saved: Option[T] = None

    fn new(value: T):
        self.value = value

    pub static fn of(value: T) -> Box[T]:
        return Box[T](value)

    pub static fn as_text(value: T) -> string:
        return `value={value}`

    pub fn remember(self, other: T = self.value) -> T:
        self.saved := other
        return other
"""
    )
    (tmp_path / "main.sl").write_text(
        """from boxes import Box
import boxes as b

enum Mode:
    Read
    Write

fn main():
    let count = Box[int32](5)
    let text = b.Box[string].of(`test-{42}`)
    let mode = Box[Mode](Mode.Write)
    print(count.remember())
    print(text.remember())
    print(mode.remember())
    text.value := 'changed'
    print(text.saved)
    print(text.remember(other='second'))
    print(Box[int32].as_text(7))
    print(b.Box[string].as_text('text'))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "5\ntest-42\nWrite\ntest-42\nsecond\nvalue=7\nvalue=text\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_projects_generic_parent_layouts(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """abstract class Base[T]:
    pub original: T

    fn new(original: T):
        self.original = original

    pub fn label(self) -> string:
        return `base={self.original}`

    pub fn active(self) -> T:
        pass

class Tagged[T](Base[T]):
    pub current: T

    fn new(current: T):
        super(current)
        self.current = current

    pub override fn label(self) -> string:
        return `{super.label()}; tag={self.current}`

    pub override fn active(self) -> T:
        return self.current

class TextTag(Tagged[string]):
    fn new(current: string):
        super(current)

fn show(value: Base[string]) -> string:
    return `{value.label()} ({value.active()})`

fn main():
    let first = TextTag(`text-{7}`)
    first.current := 'fresh'
    print(show(first))
    print(Tagged[int64](9000000000).label())
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "base=text-7; tag=fresh (fresh)\nbase=9000000000; tag=9000000000\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_specializes_record_storage_and_defaults(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "messages.sl").write_text(
        """module messages

export record Message[T]:
    value: T
    history: list[string] = []
    fallback: Option[int32] = None

export record Envelope[T]:
    message: Message[T]
"""
    )
    (tmp_path / "main.sl").write_text(
        """from messages import Envelope, Message

fn deliver[T](value: T) -> Envelope[T]:
    return Envelope { message: Message { value: value } }

fn main():
    let number = deliver(7)
    let words = [`text-{42}`]
    let packet = deliver(words)
    words.append('later')
    print(number.message.value)
    print(number.message.history.len())
    print(number.message.fallback is None)
    print(packet.message.value)
    print(packet.message.history.len())
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "7\n0\ntrue\n[text-42]\n0\n", "")


@pytest.mark.e2e
def test_native_discards_result_of_explicit_generic_call(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn mark[T](value: T) -> list[T]:
    print('called')
    return [value]

fn main() -> None:
    mark[string]('hello')
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "called\n", "")


@pytest.mark.e2e
def test_native_function_values_keep_explicit_specializations(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "ops.sl").write_text(
        """module ops

export fn echo[T](value: T) -> T:
    return value
"""
    )
    (tmp_path / "main.sl").write_text(
        """import ops

fn keep[T](value: T) -> T:
    return value

fn main() -> None:
    let large = ops.echo[int64]
    let small = ops.echo[int32]
    let text = keep[string]
    print(large(4294967299))
    print(small(-7))
    print(text('ok'))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "4294967299\n-7\nok\n", "")


@pytest.mark.e2e
def test_plain_option_argument_uses_the_direct_parameter_type(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn first[T](a: T, b: Option[T]) -> T:
    return b ?? a

fn fallback[T](b: Option[T], a: T) -> T:
    return b ?? a

fn main() -> None:
    let wide: int64 = 5
    print(first(wide, 1))
    print(fallback(2, wide))
    print(first(2.5, 3))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n2\n3\n", "")
