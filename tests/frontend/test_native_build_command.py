"""Build and run programs through the standalone compiler and the system linker."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest

from src.cli.command import main
from tests.frontend.native_linker import invoke


@pytest.mark.e2e
@pytest.mark.parametrize("legacy", [False, True])
def test_verbose_run_prints_each_native_compiler_stage(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, legacy: bool
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("fn main() -> None:\n    print(42)\n", encoding="utf-8")
    built = invoke(standalone_linker, source, "build", str(source))
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "")
    args = ("legacy", str(source), "--run", "--verbose") if legacy else ("run", "--verbose", str(source))
    result = invoke(standalone_linker, source, *args)
    assert (result.returncode, result.stderr) == (0, "")
    headings = ("Tokens:\n", "AST:\n", "Semantic Analysis:\n", "LLVM IR:\n")
    positions = [result.stdout.index(heading) for heading in headings]
    assert positions == sorted(positions)
    assert "define" in result.stdout[positions[-1] :]
    assert result.stdout.endswith("\n42\n")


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
def test_standalone_await_runs_nested_finally_during_cancellation(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "await_cleanup.sl"
    source.write_text(
        """import std.chrono.time as time
from std.chrono.time import Duration

async fn child(wait: Duration) -> string:
    try:
        try:
            await time.sleep(wait)
            return 'ready'
        finally:
            print('child inner')
    finally:
        print('child outer')

async fn parent(wait: Duration) -> string:
    try:
        return await child(wait)
    finally:
        print('parent')

async fn main():
    print(await parent(time.milliseconds(1)))
    match await time.timeout(parent(time.seconds(10)), time.milliseconds(100)):
        Ok(value) => print(value)
        Err(_) => print('cancelled')
""",
        encoding="utf-8",
    )
    ran = invoke(standalone_linker, source, "run", str(source))
    assert (ran.returncode, ran.stdout, ran.stderr) == (
        0,
        "child inner\nchild outer\nparent\nready\nparent\nchild inner\nchild outer\ncancelled\n",
        "",
    )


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

fn fixed() -> int32 & {Inquiry}:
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
def test_standalone_c_header_matches_nested_record_layout(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "layout.sl"
    source.write_text(
        """@repr(C)
record Inner:
    flag: bool
    small: int8
@repr(C)
record Cell:
    inner: Inner
    next: ptr[Cell]
    weight: float64
export extern 'C' fn weight(location: ptr[Cell]) -> float64:
    unsafe:
        return location.read().weight
""",
        encoding="utf-8",
    )
    built = invoke(standalone_linker, source, "build", "--emit=shared", "--emit=header", str(source))
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "")

    build = tmp_path / "build"
    client = tmp_path / "client.c"
    executable = tmp_path / "client"
    client.write_text(
        """#include "layout.h"
int main(void) {
    struct Cell location = { .inner = { .flag = true, .small = 1 }, .weight = 3.5 };
    return weight(&location) == 3.5 ? 0 : 1;
}
""",
        encoding="utf-8",
    )
    _, environment = standalone_linker
    linked = subprocess.run(
        ["cc", "-Wall", "-Werror", "-I", build, client, build / "liblayout.so", "-o", executable],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert (linked.returncode, linked.stdout, linked.stderr) == (0, "", "")
    execution = subprocess.run([executable], env=environment, capture_output=True, text=True, check=False, timeout=10)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "", "")


@pytest.mark.e2e
def test_standalone_network_preserves_defaults_and_roundtrips_over_loopback(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """import std.network.net as net
import std.formats.encoding as encoding

async fn main() -> Result[None, Error]:
    let listener = try await net.listen(host='127.0.0.1', port=0, shared=false)
    let client = try await net.connect('127.0.0.1', net.port(listener))
    let server = try await net.accept(listener)
    try await net.write(client, encoding.utf8('native'))
    let message = try await net.read_exact(server, 6)
    print(encoding.from_utf8_lossy(message))
    print(net.peer(server).host == '127.0.0.1')
    try await net.close(client)
    try await net.close(server)
    net.stop(listener)
    return Ok(None)
"""
    )
    ran = invoke(standalone_linker, source, "run", str(source))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "native\ntrue\n", "")


@pytest.mark.e2e
def test_standalone_calls_optional_callable_after_narrowing(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "callable.sl"
    source.write_text(
        """fn twice(value: int32) -> int32:
    return value * 2

fn run(maybe: Option[Callable[int32, int32]]):
    if maybe is Callable[int32, int32]:
        print(maybe(21))

fn main():
    run(twice)
    run(None)
""",
        encoding="utf-8",
    )
    ran = invoke(standalone_linker, source, "run", str(source))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "42\n", "")


@pytest.mark.e2e
def test_standalone_union_holds_maps_and_lists_of_classes(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "objects.sl"
    source.write_text(
        """class Item:
    pub number: int32

    fn new(number: int32):
        self.number = number

type Items = Union[map[string, Item], list[Item]]

fn first(items: Items) -> int32:
    if items is map[string, Item]:
        let item = items.get('first')
        if item is Item:
            return item.number
        return 0
    return items.get(0).number

fn main():
    print(first({'first': Item(42)}))
    print(first([Item(21)]))
""",
        encoding="utf-8",
    )
    ran = invoke(standalone_linker, source, "run", str(source))
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "42\n21\n", "")


@pytest.mark.e2e
def test_legacy_run_accepts_options_after_source_and_forwards_arguments(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        "import std.system.env as env\nfn main() -> int32:\n    for arg in env.args():\n        print(arg)\n    return 7\n",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "legacy", str(source), "--optm", "--run", "--", "--", "hello world")
    assert (result.returncode, result.stdout, result.stderr) == (7, "--\nhello world\n", "")
    program = source.parent / "build" / "main"
    published = subprocess.run([program, "persisted"], capture_output=True, text=True, timeout=10, check=False)
    assert (published.returncode, published.stdout, published.stderr) == (7, "persisted\n", "")


@pytest.mark.e2e
def test_run_and_legacy_run_preserve_their_signal_exit_statuses(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn main() -> None:
    let maximum: int64 = 9223372036854775807
    print(maximum + 1)
""",
        encoding="utf-8",
    )
    modern = invoke(standalone_linker, source, "run", str(source))
    legacy = invoke(standalone_linker, source, "legacy", str(source), "--run")
    assert modern.returncode == 132
    assert legacy.returncode == 252
    assert modern.stderr == legacy.stderr
    assert "overflow" in legacy.stderr
