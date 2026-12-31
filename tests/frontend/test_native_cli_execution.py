"""Exercise the reference CLI with semantic packets and native executable output."""

import json
from pathlib import Path

import pytest

from src.cli.command import main


@pytest.mark.e2e
def test_native_test_runner(native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    source = tmp_path / "value_test.sl"
    source.write_text("from helper import value\ntest 'computes answer':\n    assert_eq(value(), 42)\n")
    (tmp_path / "helper.sl").write_text("export fn value() -> int32:\n    return 42\n")

    assert main(["test", "--format=json", str(source)]) == 0
    captured = capfd.readouterr()
    report = json.loads(captured.out)
    assert not report["diagnostics"]
    assert [item["name"] for item in report["results"]] == ["computes answer"]
    assert not captured.err


def test_native_test_runner_rejects_duplicate_names(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "duplicate_test.sl"
    source.write_text("test 'same':\n    assert true\ntest 'same':\n    assert true\n")

    assert main(["test", "--format=json", str(source)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert [(item["code"], item["message"]) for item in report["diagnostics"]] == [
        ("E0360", "Duplicate test name 'same'")
    ]


@pytest.mark.e2e
def test_native_async_test_runs_the_task(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "async_test.sl"
    source.write_text(
        "async fn answer() -> int32:\n    return 42\ntest 'awaits answer':\n    assert_eq(await answer(), 42)\n"
    )
    assert main(["test", "--format=json", str(source)]) == 0
    report = json.loads(capfd.readouterr().out)
    assert not report["diagnostics"]
    assert [(item["name"], item["status"]) for item in report["results"]] == [("awaits answer", "pass")]


@pytest.mark.e2e
def test_native_property_uses_the_builtin_generator(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "same_test.sl"
    source.write_text("test 'same'(number: int32):\n    assert_eq(number, number)\n")

    assert main(["test", "--cases", "5", "--seed", "42", "--format=json", str(source)]) == 0
    report = json.loads(capfd.readouterr().out)
    assert not report["diagnostics"]
    assert report["results"][0]["status"] == "pass"
    assert "property" in report["results"][0]


def test_native_format_uses_the_same_tokens(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("fn main():\n  let total=1+2 # sum\n  print(total)\n")

    assert main(["fmt", str(source)]) == 0
    assert source.read_text() == "fn main():\n    let total = 1 + 2  # sum\n    print(total)\n"
    assert capsys.readouterr().err == ""


@pytest.mark.e2e
def test_native_env_module_with_both_import_styles(
    native_frontend: None, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """import std.system.env as env
from std.system.env import get
fn main():
    print(get('SIGIL_TEST_SETTING') ?? 'missing')
    print(env.get('SIGIL_TEST_SETTING') ?? 'missing')
"""
    )
    monkeypatch.setenv("SIGIL_TEST_SETTING", "present")
    assert main(["run", str(source)]) == 0
    assert capfd.readouterr().out == "present\npresent\n"


@pytest.mark.e2e
def test_native_core_protocols_reach_llvm(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Word:
    pub fn to_string(self) -> string:
        return 'answer'
async fn main() -> Result[None, Error]:
    print(Word())
    return Ok(None)
"""
    )
    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == "answer\n"
    assert captured.err == ""


@pytest.mark.e2e
def test_native_protocol_metadata_for_equality(
    native_frontend: None, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.delenv("SIGIL_NATIVE_CODEGEN", raising=False)
    source = tmp_path / "main.sl"
    source.write_text(
        """record Key:
    value: int32
fn same(a: Equatable, b: Equatable) -> bool:
    return a.equals(other=b)
fn main():
    let first: Hashable = Key { value: 1 }
    let second: Hashable = Key { value: 1 }
    print(same(first, second))
    print(first.hash() == hash(second))
""",
        encoding="utf-8",
    )
    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert (captured.out, captured.err) == ("true\ntrue\n", "")


@pytest.mark.e2e
def test_native_protocol_metadata_for_static_and_self_methods(
    native_frontend: None, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.delenv("SIGIL_NATIVE_CODEGEN", raising=False)
    source = tmp_path / "main.sl"
    source.write_text(
        """protocol Factory:
    static fn make(amount: int32) -> Self
protocol Reading:
    amount: int32
    fn again(self) -> Self
class Meter:
    pub amount: int32
    fn new(amount: int32):
        self.amount = amount
    pub static fn make(amount: int32) -> Self:
        return Meter(amount)
    pub fn again(self) -> Self:
        return self
fn create[T: Factory](amount: int32) -> T:
    return T.make(amount=amount)
fn main():
    let reader: Reading = create[Meter](42)
    let result = reader.again()
    print(result.amount)
""",
        encoding="utf-8",
    )
    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert (captured.out, captured.err) == ("42\n", "")


@pytest.mark.e2e
def test_native_c_pointer_null_check(native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text("fn main():\n    let pointer = ptr[byte]()\n    print(pointer.is_null())\n")
    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == "true\n"
    assert captured.err == ""


@pytest.mark.e2e
def test_native_protocol_dispatch_uses_a_parent_witness(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """protocol Named:
    fn name(self) -> string
protocol Numbered(Named):
    number: int32
class Label:
    pub number: int32 = 42
    pub fn name(self) -> string:
        return 'answer'
fn show(label: Named):
    print(label.name())
fn main():
    let label: Numbered = Label()
    show(label)
    print(label.number)
"""
    )
    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == "answer\n42\n"
    assert captured.err == ""


@pytest.mark.e2e
def test_native_encoding_wrappers_and_intrinsics(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        r"""import std.formats.encoding as enc
fn main():
    let octets = enc.utf8('A\n')
    print(enc.hex(octets))
    print(enc.base64(octets))
    print(enc.from_utf8(octets))
    print(enc.from_hex('gg'))
    print(enc.hex([b'\x41']))
    print(c'\u{1f642}')
"""
    )

    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == (
        "410a\nQQo=\nOk(A\n)\n"
        "Err(EncodingError { message: from_hex: expected a digit at position 0 but got 'g', position: 0 })\n"
        "41\n🙂\n"
    )
    assert captured.err == ""


@pytest.mark.e2e
@pytest.mark.parametrize("field_modifier", ["", "const "])
def test_native_writes_through_a_protocol(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path, field_modifier: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        f"""protocol Counted:
    {field_modifier}value: int32
class Counter:
    pub value: int32 = 1
fn main():
    let item: Counted = Counter()
    item.value += 41
    print(item.value)
"""
    )

    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == "42\n"
    assert captured.err == ""


@pytest.mark.e2e
def test_native_variadic_tuple_storage_and_unpacking(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn values() -> tuple[int64, ...]:
    let pair = (1, 2)
    return pair
fn main():
    let numbers = values()
    let (head, ...tail) = numbers
    print(head)
    print(tail)
    print(2 in numbers)
    for value in numbers:
        print(value)
"""
    )

    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == "1\n(2,)\ntrue\n1\n2\n"
    assert captured.err == ""


@pytest.mark.e2e
def test_native_infers_blocking_methods_and_text(native_frontend: None, tmp_path: Path) -> None:
    from subprocess import run

    source = tmp_path / "main.sl"
    built = tmp_path / "build"
    source.write_text(
        """class Reader:
    fn read(self) -> string:
        return input()
class Named:
    fn to_string(self) -> string:
        return input()
fn forward(value: Reader) -> string:
    return value.read()
fn main():
    let item = Named()
    print(forward(Reader()))
    print(item)
    print(string(item))
    print(`value {item}`)
"""
    )

    assert main(["build", "--build-dir", str(built), str(source)]) == 0
    result = run(
        [str(built / "main")], input="first\nsecond\nthird\nfourth\n", text=True, capture_output=True, check=True
    )
    assert result.stdout == "first\nsecond\nthird\nvalue fourth\n"
    assert result.stderr == ""


@pytest.mark.e2e
def test_native_pipeline_connects_calls_and_iterators(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn double(value: int32) -> int32:
    return value * 2
fn offset(value: int32, amount: int32 = 2) -> int32:
    return value + amount
fn main() -> Result[None, PipelineError]:
    21 |> double |> print
    print(40 |> offset(amount=3))
    let output = [1, 2, 3] |> transform(lambda x: int32 => x + 1) |> filter(lambda x => x > 2) |> to_list
    print(try output)
    return Ok(None)
"""
    )

    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == "42\n43\n[3, 4]\n"
    assert captured.err == ""


@pytest.mark.e2e
def test_native_async_and_generator_methods(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """protocol Answer:
    async fn get(self) -> int32
class Reader:
    pub async fn get(self) -> int32:
        return 42
class Numbers:
    pub fn values(self) -> Iterator[int32]:
        yield 1
        yield 2
fn numbers() -> Result[None, PipelineError]:
    let source = Numbers()
    for value in source.values():
        print(value)
    return Ok(None)
async fn main() -> Result[None, PipelineError]:
    let reader: Answer = Reader()
    print(await reader.get())
    try numbers()
    return Ok(None)
"""
    )

    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == "42\n1\n2\n"
    assert captured.err == ""
