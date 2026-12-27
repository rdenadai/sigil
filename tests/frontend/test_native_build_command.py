"""Build and run programs through the standalone compiler and the system linker."""

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess

import pytest

from src.cli.command import main


@pytest.fixture
def standalone_linker(native_codegen: Path, tmp_path: Path) -> tuple[Path, dict[str, str]]:
    archive = Path(os.environ.get("SIGIL_RUNTIME_ARCHIVE", f"{native_codegen.resolve()}.runtime.a")).resolve()
    if not archive.is_file():
        pytest.skip("requires a native compiler bootstrapped with --with-runtime")
    toolchain = tmp_path / "toolchain"
    toolchain.mkdir()
    for executable in ("cc", "as", "ld", "ar"):
        resolved = shutil.which(executable)
        if resolved is None:
            pytest.skip(f"the native compiler needs {executable}")
        (toolchain / executable).symlink_to(resolved)
    environment = {**os.environ, "PATH": str(toolchain)}
    if "SIGIL_RUNTIME_ARCHIVE" in environment:
        environment["SIGIL_RUNTIME_ARCHIVE"] = str(archive)
    return native_codegen, environment


def invoke(toolchain: tuple[Path, dict[str, str]], source: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    compiler, environment = toolchain
    return subprocess.run(
        [compiler, *arguments],
        cwd=source.parent.parent,
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=40,
    )


@pytest.mark.e2e
def test_standalone_build_and_run_use_the_native_linker(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    project = tmp_path / "project with spaces"
    project.mkdir()
    (project / "greeting.sl").write_text("module greeting\nexport const greeting = 'native'\n", encoding="utf-8")
    source = project / "main.sl"
    source.write_text(
        """from greeting import greeting
import std.system.env as env
extern 'C' fn answer() -> int32
fn main() -> int32:
    print(greeting)
    unsafe:
        print(answer())
    for argument in env.args():
        print(argument)
    return 7
""",
        encoding="utf-8",
    )
    c_file = project / "link input.c"
    c_file.write_text("int answer(void) { return 42; }\n", encoding="utf-8")
    options = ("--build-dir=build here", f"--link-arg={c_file}", "--optimize")
    built = invoke(standalone_linker, source, "build", *options, str(source))
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "")
    build_dir = project / "build here"
    exe = build_dir / "main"
    assert list(build_dir.iterdir()) == [exe]
    original = exe.read_bytes()

    ran = invoke(standalone_linker, source, "run", *options, str(source), "--", "hello world", "--flag")
    assert (ran.returncode, ran.stdout, ran.stderr) == (7, "native\n42\nhello world\n--flag\n", "")

    failed = invoke(standalone_linker, source, "build", *options, "--link-lib=sigil_missing_test_library", str(source))
    assert failed.returncode != 0
    assert "sigil_missing_test_library" in failed.stderr
    assert exe.read_bytes() == original
    assert list(build_dir.iterdir()) == [exe]

    source.write_text("fn main() -> int32:\n    return false\n", encoding="utf-8")
    rejected = invoke(standalone_linker, source, "build", *options, str(source))
    assert rejected.returncode == 1
    assert "Cannot return bool from function returning int32" in rejected.stderr
    assert exe.read_bytes() == original
    assert list(build_dir.iterdir()) == [exe]


@pytest.mark.e2e
def test_standalone_run_links_the_async_runtime(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    source = tmp_path / "async.sl"
    source.write_text(
        "async fn main() -> Result[None, Error]:\n    print('async')\n    return Ok(None)\n",
        encoding="utf-8",
    )
    ran = invoke(standalone_linker, source, "run", str(source))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "async\n", "")


@pytest.mark.e2e
def test_standalone_build_exports_the_c_abi_in_both_library_formats(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    project = tmp_path / "library, with spaces"
    project.mkdir()
    (project / "counter.sl").write_text(
        """module counter
let count: int32 = 11
export extern 'C' as 'advance' fn step(delta: int8) -> int32:
    count += int32(delta)
    return count
""",
        encoding="utf-8",
    )
    source = project / "example.sl"
    source.write_text(
        """from counter import step
export extern 'C' fn negate_flag(value: bool) -> bool:
    return not value
export extern 'C' fn advance_by_one() -> int32:
    return step(1)
export extern 'C' fn increment(location: ptr[int32]) -> None:
    unsafe:
        location.write(location.read() + 1)
export extern 'C' fn twice(value: float32) -> float32:
    return value + value
""",
        encoding="utf-8",
    )
    built = invoke(
        standalone_linker,
        source,
        "build",
        "--optimize",
        "--emit=shared",
        "--emit=staticlib",
        "--emit=header",
        str(source),
    )
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "")
    build = project / "build"
    assert sorted(path.name for path in build.iterdir()) == ["example.h", "libexample.a", "libexample.so"]
    header = (build / "example.h").read_text(encoding="utf-8")
    assert "int32_t advance(int8_t delta);" in header
    assert "bool negate_flag(bool value);" in header
    assert "int32_t advance_by_one(void);" in header
    c_client = project / "client.c"
    c_client.write_text(
        """#include "example.h"
int main(void) {
    if (advance(-2) != 9) return 1;
    if (advance_by_one() != 10) return 2;
    if (advance(4) != 14) return 3;
    if (!negate_flag(false) || negate_flag(true)) return 4;
    int32_t number = 4;
    increment(&number);
    if (number != 5 || twice(1.25f) != 2.5f) return 5;
    return 0;
}
""",
        encoding="utf-8",
    )
    _, environment = standalone_linker
    for suffix in ("a", "so"):
        client = project / f"client-{suffix}"
        linked = subprocess.run(
            [
                "cc",
                "-Wall",
                "-Werror",
                "-I",
                build,
                c_client,
                build / f"libexample.{suffix}",
                "-Xlinker",
                f"-rpath={build}",
                "-o",
                client,
            ],
            cwd=project,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        assert (linked.returncode, linked.stdout, linked.stderr) == (0, "", "")
        ran = subprocess.run([client], env=environment, capture_output=True, text=True, check=False, timeout=10)
        assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")


@pytest.mark.e2e
def test_standalone_build_rejects_an_entry_point_in_a_c_library(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("fn main():\n    print(1)\n", encoding="utf-8")
    built = invoke(standalone_linker, source, "build", "--emit=shared", "--emit=header", str(source))
    assert built.returncode == 1
    assert "library for C cannot declare main" in built.stderr
    assert list((tmp_path / "build").iterdir()) == []


@pytest.mark.e2e
def test_standalone_header_only_needs_no_runtime_archive(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "empty.sl"
    source.write_text("export extern 'C' fn noop():\n    return\n", encoding="utf-8")
    environment = {**os.environ, "PATH": "", "SIGIL_RUNTIME_ARCHIVE": str(tmp_path / "missing.a")}
    built = invoke((native_codegen, environment), source, "build", "--emit=header", str(source))
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "")
    build = tmp_path / "build"
    assert sorted(path.name for path in build.iterdir()) == ["empty.h"]
    assert "void noop(void);" in (build / "empty.h").read_text(encoding="utf-8")


@pytest.mark.e2e
def test_native_handlers_match_imported_effects_by_module_identity(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    for name in ("first", "second"):
        (tmp_path / f"{name}.sl").write_text(
            """effect Lookup:
    fn query(number: int32) -> int32:
        ...
export Lookup

export fn ask(number: int32) -> int32 & {Lookup}:
    return perform Lookup.query(number)
""",
            encoding="utf-8",
        )
    source = tmp_path / "main.sl"
    source.write_text(
        """from first import Lookup as First, ask as left
from second import Lookup as Second, ask as right

fn compute() -> int32 & {First, Second}:
    return left(1) + right(2)

fn main() -> None:
    let answer = handle compute():
        effect First.query(number) => resume number * 10
        effect Second.query(number) => resume number * 100
    print(answer)
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "210\n", "")


@pytest.mark.e2e
def test_native_callable_values_carry_effect_handlers(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """effect Inquiry:
    fn query() -> int32:
        ...

fn ask() -> int32 & {Inquiry}:
    return perform Inquiry.query()

fn fixed() -> int32:
    return 7

fn invoke(callback: Callable[int32] & {Inquiry}) -> int32 & {Inquiry}:
    return callback() + 1

fn main() -> None:
    let found = handle invoke(ask):
        effect Inquiry.query() => resume 41
    let plain = handle invoke(fixed):
        effect Inquiry.query() => resume 99
    let aborted = handle invoke(ask):
        effect Inquiry.query() => abort 5
    print(found)
    print(plain)
    print(aborted)
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\n8\n5\n", "")


@pytest.mark.e2e
def test_native_union_values_cross_modules(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    (tmp_path / "messages.sl").write_text(
        """module messages
export type Message = Union[string, int64]
export fn make(number: int32) -> Message:
    if number > 0:
        return `message-{number}`
    return number
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from messages import Message, make
type Wide = Union[bool, Message]

fn describe(value: Wide) -> string:
    if value is Message:
        return match value:
            0 => 'zero'
            n: int64 => `number:{n}`
            s: string => s
    return value ? 'true' : 'false'

fn optional(value: Option[Message]) -> string:
    return match value:
        None => 'empty'
        n: int64 if n < 0 => 'negative'
        n: int64 => `number:{n}`
        s: string => s

fn narrow(value: Option[Message]) -> string:
    if value is int64:
        return `number:{value}`
    return value ?? 'fallback'

fn widen(value: Union[byte, string]) -> Message:
    return value

fn main() -> None:
    let words: list[Wide] = [make(-42), make(3), true, make(0)]
    for value in words:
        print(describe(value))
    print(optional(None))
    print(optional(make(-42)))
    print(optional(make(0)))
    print(optional(make(3)))
    print(words.get(1) == make(3))
    print(words.get(3) != make(1))
    print(words.get(0) == int64(-42))
    print(narrow(None))
    print(narrow(widen(byte(255))))
    print(narrow(widen('widened')))
""",
        encoding="utf-8",
    )
    ran = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (ran.returncode, ran.stdout, ran.stderr) == (
        0,
        "number:-42\nmessage-3\ntrue\nzero\nempty\nnegative\nnumber:0\nmessage-3\ntrue\ntrue\ntrue\nfallback\nnumber:255\nwidened\n",
        "",
    )


@pytest.mark.e2e
def test_native_union_collections_own_and_compare_payloads(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """record Entry:
    name: string
    items: list[string]

type Key = Union[int64, string]
type Item = Union[Key, Entry]
type Group = Union[list[string], bool]

fn saved() -> map[Key, Item]:
    let result: map[Key, Item] = {}
    for index in 0..40:
        let key: Key = `entry-{index}`
        let value = Entry { name: `record-{index}`, items: [`item-{index}`] }
        result.set(key, value)
    let number: Key = int64(1)
    result.set(number, int64(-42))
    return result

fn show(item: Item) -> None:
    match item:
        n: int64 => print(n)
        s: string => print(s)
        e: Entry => print(`{e.name} {e.items.get(0)}`)

fn main() -> None:
    let values = saved()
    let copy = values.clone()
    let key: Key = 'entry-39'
    let last = copy.get(key)
    if last is Item:
        show(last)
    let number: Key = int64(1)
    let value = copy.get(number)
    if value is Item:
        show(value)
    print(values == copy)
    let entries: set[Key] = {number, '1', number}
    print(len(entries))
    print(number in entries)
    let groups: map[string, Option[Group]] = { 'items': [`item-{len(values)}`] }
    let cloned = groups.clone()
    match cloned.get('items'):
        items: list[string] => print(items.get(0))
        _ => print('missing')
    print(groups == cloned)
""",
        encoding="utf-8",
    )
    ran = invoke(standalone_linker, source, "run", str(source))
    assert (ran.returncode, ran.stdout, ran.stderr) == (
        0,
        "record-39 item-39\n-42\ntrue\n2\ntrue\nitem-41\ntrue\n",
        "",
    )


@pytest.mark.e2e
def test_native_precondition_reports_the_caller(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    (tmp_path / "limits.sl").write_text(
        """module limits

export pure fn scale(value: int32, factor: int32 = 2) -> int32:
    requires value >= 0, 'value must be nonnegative'
    requires factor > 0
    requires value + 1 > 0
    return value * factor
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from limits import scale
import std.system.env as env

fn main() -> None:
    for argument in env.args():
        print(scale(int32(argument)))
""",
        encoding="utf-8",
    )
    accepted = invoke(standalone_linker, source, "run", "--optimize", str(source), "--", "21")
    assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, "42\n", "")

    rejected = invoke(standalone_linker, source, "run", "--optimize", str(source), "--", "-1")
    assert (rejected.returncode, rejected.stdout) == (134, "")
    assert rejected.stderr == (
        "contract violated: requires value >= 0: value must be nonnegative\n"
        "  --> limits.sl:4:5\n"
        "  caller: main.sl:6:15\n"
        "  blame: caller\n"
    )

    overflow = invoke(standalone_linker, source, "run", "--optimize", str(source), "--", "2147483647")
    assert overflow.returncode != 0
    assert "integer overflow" in overflow.stderr
    assert "inside contract: requires value + 1 > 0\n  --> limits.sl:6:5" in overflow.stderr


@pytest.mark.e2e
def test_native_constructor_precondition_keeps_the_call_site(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "limits.sl").write_text(
        """module limits

fn default_value(value: int32) -> int32:
    requires value >= 0
    return value

export class Scale[T]:
    pub saved: T
    initial: int32 = default_value(1)
    fn new(saved: T, factor: int32 = 2):
        requires factor > 0, 'factor must be positive'
        self.saved = saved
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from limits import Scale
import std.system.env as env

fn main() -> None:
    for argument in env.args():
        let value = Scale(42, int32(argument))
        print(value.saved)
""",
        encoding="utf-8",
    )
    accepted = invoke(standalone_linker, source, "run", str(source), "--", "2")
    assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, "42\n", "")

    rejected = invoke(standalone_linker, source, "run", str(source), "--", "-1")
    assert (rejected.returncode, rejected.stdout) == (134, "")
    assert rejected.stderr == (
        "contract violated: requires factor > 0: factor must be positive\n"
        "  --> limits.sl:11:9\n"
        "  caller: main.sl:6:21\n"
        "  blame: caller\n"
    )


@pytest.mark.e2e
def test_native_constructor_precondition_runs_before_explicit_super(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """import std.system.env as env

class Base:
    fn new(value: int32):
        requires value != 0
        let _ = value

class Child(Base):
    fn new(value: int32):
        requires value > 0
        super(value)

fn main() -> None:
    for argument in env.args():
        let thing = Child(int32(argument))
        print('constructed')
""",
        encoding="utf-8",
    )
    accepted = invoke(standalone_linker, source, "run", str(source), "--", "2")
    assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, "constructed\n", "")

    rejected = invoke(standalone_linker, source, "run", str(source), "--", "0")
    assert (rejected.returncode, rejected.stdout) == (134, "")
    assert "requires value > 0" in rejected.stderr


def test_native_constructor_precondition_rejects_known_default(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "limits.sl").write_text(
        """module limits
export class Bounded[T]:
    pub value: T
    fn new(value: T, limit: int32 = 0):
        requires 0 < limit <= 10
        self.value = value
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from limits import Bounded
fn main() -> None:
    let value = Bounded(42)
""",
        encoding="utf-8",
    )
    checked = invoke(standalone_linker, source, "check", "--format=json", str(source))
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["line"], diagnostic["code"], diagnostic["message"]) == (
        3,
        "E0401",
        "This call breaks the contract of 'new': requires 0 < limit <= 10",
    )


@pytest.mark.e2e
def test_native_document_readers(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        r"""import std.formats.json as json
import std.formats.toml as toml
from std.formats.json import Json

fn json_doc(source: string) -> None:
    match json.parse_value(source):
        Ok(value) => print(value)
        Err(error) => print(error.message)

fn toml_doc(source: string) -> None:
    match toml.parse(source):
        Ok(fields) => print(fields)
        Err(error) => print(error.message)

fn identify(value: None) -> Json:
    return value

fn main() -> None:
    json_doc('{"users": [7, null, {"name": "\\uD83D\\uDE00"}]}')
    json_doc('{"name": 1, "name": 2}')
    toml_doc('[package]\nname = "demo"\n[[bin]]\npath = "src/one.sl"\n[[bin]]\npath = "src/two.sl"')
    toml_doc('a = 1\na = 2\n')
    print(identify(None))
""",
        encoding="utf-8",
    )
    ran = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (ran.returncode, ran.stdout, ran.stderr) == (
        0,
        "{users: [7, None, {name: 😀}]}\n"
        'line 1, column 13: the key "name" is there twice\n'
        "{package: {name: demo}, bin: [{path: src/one.sl}, {path: src/two.sl}]}\n"
        'line 2, column 1: the key "a" has a value already\n'
        "None\n",
        "",
    )


@pytest.fixture
def homonymous_protocols(tmp_path: Path) -> Path:
    (tmp_path / "counts.sl").write_text(
        "module counts\nexport protocol Measure:\n    fn measure(self) -> int32\n",
        encoding="utf-8",
    )
    (tmp_path / "labels.sl").write_text(
        "module labels\nexport protocol Measure:\n    fn measure(self) -> string\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from counts import Measure as Count
import labels

class Counter:
    pub fn measure(self) -> int32:
        return 12

class Label:
    pub fn measure(self) -> string:
        return 'size'

fn count(value: Count) -> int32:
    return value.measure()

fn label(value: labels.Measure) -> string:
    return value.measure()

fn main() -> None:
    print(count(Counter()))
    print(label(Label()))
""",
        encoding="utf-8",
    )
    return source


@pytest.mark.e2e
def test_native_protocol_imports_with_the_same_name(
    standalone_linker: tuple[Path, dict[str, str]], homonymous_protocols: Path
) -> None:
    ran = invoke(standalone_linker, homonymous_protocols, "run", str(homonymous_protocols))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "12\nsize\n", "")


@pytest.mark.e2e
def test_hybrid_protocol_imports_with_the_same_name(
    native_frontend: None, homonymous_protocols: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", str(homonymous_protocols)]) == 0
    captured = capfd.readouterr()
    assert (captured.out, captured.err) == ("12\nsize\n", "")


@pytest.mark.e2e
def test_standalone_run_resolves_modules_from_the_manifest(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "lib").mkdir()
    (tmp_path / "sigil.toml").write_text('[package]\nname = "demo"\n')
    (tmp_path / "lib/util.sl").write_text("module lib.util\nexport fn count() -> int32:\n    return 7\n")
    entry = tmp_path / "app/start.sl"
    entry.write_text("module app.start\nfrom lib.util import count\nfn main():\n    print(count())\n")

    result = invoke(standalone_linker, entry, "run", "--optimize", str(entry))
    assert (result.returncode, result.stdout, result.stderr) == (0, "7\n", "")


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("example", "entry", "expected"),
    [
        ("21-packages", "main.sl", "[** sigil **]\n"),
        ("21b-workspace", "app/main.sl", "== workspace ==\n"),
    ],
)
def test_standalone_runs_documented_path_packages(
    standalone_linker: tuple[Path, dict[str, str]],
    tmp_path: Path,
    example: str,
    entry: str,
    expected: str,
) -> None:
    examples = Path(__file__).resolve().parents[2] / "docs/examples/02-intermediate"
    project = tmp_path / example
    shutil.copytree(examples / example, project)
    source = project / entry

    result = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


@pytest.mark.e2e
def test_standalone_executes_each_test_without_running_main(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "example.sl"
    source.write_text(
        """fn twice(value: int64) -> int64:
    return value * 2

fn main() -> None:
    print('ordinary main')

test 'passes':
    assert twice(21) == 42

test 'fails':
    assert twice(3) == 9

test 'continues after failure':
    assert twice(-3) == -6
""",
        encoding="utf-8",
    )
    directory = tmp_path / "isolated build"
    result = invoke(standalone_linker, source, "test", f"--build-dir={directory}", str(source))
    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        "PASS passes",
        "FAIL fails (exit 134)",
        "PASS continues after failure",
        "2 passed, 1 failed",
    ]
    assert "assertion failed: assert twice(3) == 9" in result.stderr
    assert not list(directory.iterdir())


@pytest.mark.e2e
def test_standalone_runs_scalar_property_tests(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        "test 'property'(value: int32, text: string, flag: bool):\n"
        "    assert value == value and text == text and flag == flag\n",
        encoding="utf-8",
    )
    directory = tmp_path / "isolated build"
    result = invoke(
        standalone_linker,
        source,
        "test",
        "--cases=7",
        "--seed=18446744073709551615",
        f"--build-dir={directory}",
        str(source),
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "PASS property (7 cases)\n1 passed, 0 failed\n", "")
    assert not list(directory.iterdir())

    invalid = invoke(standalone_linker, source, "test", "--seed=18446744073709551616", str(source))
    assert invalid.returncode == 2
    assert "--seed expects" in invalid.stderr


@pytest.mark.e2e
def test_standalone_property_reports_the_seed_and_failing_arguments(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text("test 'property'(value: int32):\n    assert value != value\n")
    result = invoke(
        standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=3", "--max-shrinks=0", str(source)
    )
    assert (result.returncode, result.stderr) == (1, "")
    (outcome,) = json.loads(result.stdout)["results"]
    assert outcome["exit"] == -6
    assert outcome["property"]["seed"] == 42
    assert outcome["property"]["cases"] == 1
    assert outcome["property"]["counterexample"]["value"] == "9892048"


@pytest.mark.e2e
def test_standalone_replays_saved_property_failures_and_forgets_fixed_cases(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text("test 'property'(value: int32):\n    assert value != value\n", encoding="utf-8")
    directory = tmp_path / "artifacts"
    flags = ("test", "--format=json", "--cases=2", "--max-shrinks=0", f"--build-dir={directory}")

    seeded = invoke(standalone_linker, source, *flags, "--seed=42", str(source))
    assert seeded.returncode == 1
    original = json.loads(seeded.stdout)["results"][0]["property"]
    assert original["saved"] is False
    (entry,) = directory.glob(".sigil-property-*.failure")

    replayed = invoke(standalone_linker, source, *flags, str(source))
    assert replayed.returncode == 1
    persisted = json.loads(replayed.stdout)["results"][0]["property"]
    assert persisted == {**original, "saved": True}

    chosen = invoke(standalone_linker, source, *flags, "--seed=43", str(source))
    assert chosen.returncode == 1
    selected = json.loads(chosen.stdout)["results"][0]["property"]
    assert selected["seed"] == 43
    assert selected["saved"] is False

    source.write_text("test 'property'(value: int32):\n    assert value == value\n", encoding="utf-8")
    fixed = invoke(standalone_linker, source, *flags, str(source))
    assert fixed.returncode == 0
    assert json.loads(fixed.stdout)["results"][0]["property"]["cases"] == 2
    assert not entry.exists()


@pytest.mark.e2e
def test_standalone_generates_compound_property_arguments(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """test 'compound'(nested: list[map[string, set[int32]]],
                fixed: array[tuple[int32, string], 3], variadic: tuple[bool, ...],
                optional: Option[Result[None, string]], choice: Union[int8, int32, float32, string]):
    assert nested == nested
    assert len(fixed) == 3
    assert len(variadic) >= 1
    assert optional == optional
    if choice is float32:
        assert choice == choice or choice != choice
    else:
        assert choice == choice
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", "--cases=20", "--seed=42", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "PASS compound (20 cases)\n1 passed, 0 failed\n",
        "",
    )


@pytest.mark.e2e
def test_standalone_property_runs_draw_and_explicit_record_generator(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """record Point:
    x: int32
    name: string

fn point(value: int32) -> Point:
    return Point { x: value, name: 'point' }

test 'explicit'(point_value: Point from point(7), chosen: int32 from perform Draw.int32(3, 8),
                coin: bool from perform Draw.bool(), fixed: int64 from 9):
    assert point_value.x == 7 and point_value.name == 'point'
    assert chosen >= 3 and chosen <= 8
    assert coin == coin
    assert fixed == 9

test 'reports'(value: Point from point(7)):
    assert value.x == 0
""",
        encoding="utf-8",
    )
    outcome = invoke(
        standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=12", "--max-shrinks=0", str(source)
    )
    assert (outcome.returncode, outcome.stderr) == (1, "")
    passed, failed = json.loads(outcome.stdout)["results"]
    assert passed["status"] == "pass"
    assert failed["property"]["counterexample"] == {"value": "Point { x: 7, name: 'point' }"}


@pytest.mark.e2e
def test_standalone_property_uses_standard_draw_combinators(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        """from std.language.testing import Draw, list_of

fn small() -> int32 & {Draw}:
    return perform Draw.int32(1, 9)

test 'draws list'(numbers: list[int32] from list_of(small)):
    for value in numbers:
        assert 1 <= value and value <= 9
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", "--cases=25", "--seed=42", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "PASS draws list (25 cases)\n1 passed, 0 failed\n",
        "",
    )


@pytest.mark.e2e
def test_standalone_rejects_effects_other_than_draw_in_generators(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "effectful.sl"
    source.write_text(
        """fn impure() -> int32:
    print('outside the property')
    return 7

test 'effectful'(value: int32 from impure()):
    assert value == 7
""",
        encoding="utf-8",
    )
    checked = invoke(standalone_linker, source, "check", "--format=json", str(source))
    assert (checked.returncode, checked.stderr) == (0, "")
    (diagnostic,) = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == "E0375"
    assert diagnostic["message"] == "A generator can perform only Draw"


@pytest.mark.e2e
def test_standalone_reports_comparison_operands_and_match_pattern(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "assertions.sl"
    source.write_text(
        """fn observe(value: string) -> string:
    print(value)
    return value

test 'passes':
    assert_eq([1, 2], [1, 2])
    assert_eq(None, None)
    assert_matches((7, 'same'), (7, same))

test 'comparison':
    assert_eq(observe('actual'), observe('expected'))

test 'pattern':
    assert_matches((7, 'actual'), (8, _))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "test", "--format=json", str(source))
    assert (result.returncode, result.stderr) == (1, "")
    passed, comparison, pattern = json.loads(result.stdout)["results"]
    assert passed["status"] == "pass"
    assert comparison["stdout"] == "actual\nexpected\n"
    assert "assertion failed: assert_eq(observe('actual'), observe('expected'))\n" in comparison["stderr"]
    assert comparison["stderr"].endswith("  left:  actual\n  right: expected\n")
    assert pattern["stderr"].endswith("  value:   (7, actual)\n  pattern: (8, _)\n")


@pytest.mark.e2e
def test_standalone_keeps_ir_and_object_when_requested(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "intermediate.sl"
    source.write_text("fn main() -> int32:\n    return 17\n", encoding="utf-8")
    destination = tmp_path / "artifacts"
    flags = ("--keep-intermediates", "--optimize", f"--build-dir={destination}")
    built = invoke(standalone_linker, source, "build", *flags, str(source))
    assert built.returncode == 0, built.stderr
    assert {item.name for item in destination.iterdir()} == {
        "intermediate",
        "intermediate.ll",
        "intermediate_opt.ll",
        "intermediate.o",
    }
    assert "define i32 @main" in (destination / "intermediate.ll").read_text(encoding="utf-8")
    assert "ret i32 17" in (destination / "intermediate_opt.ll").read_text(encoding="utf-8")
    assert (destination / "intermediate.o").read_bytes().startswith(b"\x7fELF")

    before = {item.name: item.read_bytes() for item in destination.iterdir()}
    failed = invoke(standalone_linker, source, "build", *flags, "--link-lib=sigil_missing_ir_test_library", str(source))
    assert failed.returncode != 0 and "sigil_missing_ir_test_library" in failed.stderr
    assert {item.name: item.read_bytes() for item in destination.iterdir()} == before


@pytest.mark.e2e
def test_standalone_discovers_and_filters_tests_in_directory(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    project = tmp_path / "suite"
    project.mkdir()
    (project / "nested").mkdir()
    (project / ".hidden").mkdir()
    (project / "a.sl").write_text("test 'keep first':\n    assert true\ntest 'skip':\n    assert false\n")
    (project / "nested" / "b_test.sl").write_text("test 'keep nested':\n    assert true\n")
    (project / ".hidden" / "hidden_test.sl").write_text("test 'keep hidden':\n    assert false\n")
    (project / "link_test.sl").symlink_to(project / ".hidden" / "hidden_test.sl")
    (project / "other.sl").write_text("fn main(:\n")

    build = tmp_path / "artifacts"
    result = invoke(standalone_linker, project / "a.sl", "test", str(project), "--filter=keep", f"--build-dir={build}")
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout.splitlines() == ["PASS keep first", "PASS keep nested", "2 passed, 0 failed"]
    assert not list(build.iterdir())


@pytest.mark.e2e
def test_standalone_test_fail_fast_removes_unrun_artifacts(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "test.sl"
    source.write_text("test 'fail':\n    assert false\ntest 'unrun':\n    print('unexpected')\n")
    build = tmp_path / "artifacts"
    result = invoke(standalone_linker, source, "test", "--fail-fast", str(source), f"--build-dir={build}")
    assert result.returncode == 1
    assert result.stdout.splitlines() == ["FAIL fail (exit 134)", "0 passed, 1 failed"]
    assert "assertion failed" in result.stderr
    assert not list(build.iterdir())


@pytest.mark.e2e
def test_standalone_reports_captured_tests_as_json(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "report.sl"
    source.write_text(
        "test 'pass':\n    print('the answer: π')\ntest 'trap':\n    print('about to fail')\n    assert false\n"
    )
    result = invoke(standalone_linker, source, "test", "--format=json", str(source))
    assert (result.returncode, result.stderr) == (1, "")
    document = json.loads(result.stdout)
    assert document["schema"] == "sigilc.tests/1"
    assert document["diagnostics"] == []
    passed, failed = document["results"]
    assert passed == {
        "file": f"{tmp_path.name}/report.sl",
        "name": "pass",
        "status": "pass",
        "exit": 0,
        "stdout": "the answer: π\n",
        "stderr": "",
        "message": None,
    }
    assert failed["status"] == "fail" and failed["exit"] == -6
    assert failed["stdout"] == "about to fail\n"
    assert "assertion failed" in failed["stderr"]
    assert failed["message"] == "killed by signal SIGABRT"
    rejected = invoke(standalone_linker, source, "test", "--format=json", "--no-capture", str(source))
    assert rejected.returncode == 2
    assert rejected.stdout == ""


@pytest.mark.e2e
def test_standalone_reports_test_compile_errors_as_json(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "report.sl"
    source.write_text("test 'broken':\n    let value: string = 5\n")
    result = invoke(standalone_linker, source, "test", "--format=json", str(source))
    assert (result.returncode, result.stderr) == (1, "")
    document = json.loads(result.stdout)
    assert document["schema"] == "sigilc.tests/1"
    assert document["results"] == []
    assert document["diagnostics"][0]["stage"] == "analyzer"


@pytest.mark.e2e
def test_standalone_shows_passing_output_only_when_requested(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "report.sl"
    source.write_text("test 'pass':\n    print('child output')\n")
    captured = invoke(standalone_linker, source, "test", str(source))
    streamed = invoke(standalone_linker, source, "test", "--no-capture", str(source))
    assert (captured.returncode, captured.stdout, captured.stderr) == (0, "PASS pass\n1 passed, 0 failed\n", "")
    assert (streamed.returncode, streamed.stdout, streamed.stderr) == (
        0,
        "child output\nPASS pass\n1 passed, 0 failed\n",
        "",
    )


@pytest.mark.e2e
def test_standalone_build_and_run_sync_the_workspace_lock_but_check_does_not(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    examples = Path(__file__).resolve().parents[2] / "docs/examples/02-intermediate"
    project = tmp_path / "workspace"
    shutil.copytree(examples / "21b-workspace", project)
    source = project / "app" / "main.sl"
    lock = project / "sigil.lock"
    original = lock.read_bytes()
    lock.unlink()

    checked = invoke(standalone_linker, source, "check", str(source))
    assert checked.returncode == 0, checked.stderr
    assert not lock.exists()

    built = invoke(standalone_linker, source, "build", str(source))
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "Updated sigil.lock\n")
    assert lock.read_bytes() == original
    assert not (source.parent / "sigil.lock").exists()

    manifest = project / "libs" / "text" / "sigil.toml"
    prior_manifest = manifest.read_text()
    version_line = next(line for line in prior_manifest.splitlines() if line.startswith("version"))
    manifest.write_text(prior_manifest.replace(version_line, 'version = "5.0.0"'))
    checked = invoke(standalone_linker, source, "check", str(source))
    assert checked.returncode == 0, checked.stderr
    assert lock.read_bytes() == original

    ran = invoke(standalone_linker, source, "run", str(source))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "== workspace ==\n", "Updated sigil.lock\n")
    assert b'version = "5.0.0"' in lock.read_bytes()


@pytest.mark.e2e
def test_standalone_links_each_test_file_once_and_runs_async_tests(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    _, environment = standalone_linker
    linker = Path(environment["PATH"]) / "cc"
    cc = linker.resolve()
    linker.unlink()
    invocations = tmp_path / "linked.log"
    linker.write_text(
        f"#!/bin/sh\nprintf 'linked\\n' >> {shlex.quote(str(invocations))}\nexec {shlex.quote(str(cc))} \"$@\"\n"
    )
    linker.chmod(0o755)
    source = tmp_path / "suite.sl"
    source.write_text(
        """import std.chrono.time as time

let counter: int32 = 0

test 'sync':
    assert counter == 0
    counter += 1

test 'async':
    await time.sleep(time.milliseconds(1))
    assert counter == 0
"""
    )
    result = invoke(standalone_linker, source, "test", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "PASS sync\nPASS async\n2 passed, 0 failed\n", "")
    assert invocations.read_text() == "linked\n"


@pytest.mark.e2e
def test_standalone_shrinks_a_property_without_changing_the_failed_assertion(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text("test 'property'(value: int32):\n    assert value >= 0\n    assert value < 3\n")
    result = invoke(
        standalone_linker,
        source,
        "test",
        "--format=json",
        "--seed=42",
        "--cases=1",
        "--max-shrinks=100",
        str(source),
    )
    assert (result.returncode, result.stderr) == (1, "")
    (outcome,) = json.loads(result.stdout)["results"]
    report = outcome["property"]
    assert report["counterexample"] == {"value": "3"}
    assert report["shrinks"] > 0
    assert "assert value < 3" in outcome["stderr"]


@pytest.mark.e2e
def test_standalone_property_keeps_only_the_tail_of_noisy_output(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "property.sl"
    source.write_text(
        "test 'noisy'(value: int32):\n"
        "    for index in 0..32:\n"
        "        print('xyz'.repeat(2048))\n"
        "    print('finished')\n"
    )
    result = invoke(standalone_linker, source, "test", "--format=json", "--seed=42", "--cases=1", str(source))
    assert (result.returncode, result.stderr) == (0, "")
    (outcome,) = json.loads(result.stdout)["results"]
    assert len(outcome["stdout"]) == 65536
    assert outcome["stdout"].endswith("finished\n")
