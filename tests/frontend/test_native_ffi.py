"""Check the C ABI through the native frontend and the in-process LLVM driver."""

import json
import os
from pathlib import Path
import subprocess

import pytest

from src import main as compiler
from src.cli.command import main
from src.cli.toolchain import LinkOptions
from tests.frontend.native_linker import invoke


@pytest.fixture
def c_formatting_project(tmp_path: Path) -> Path:
    (tmp_path / "formatting.sl").write_text(
        """module formatting
export extern 'C' as 'snprintf' fn format_into(buffer: ptr[byte], size: int64, pattern: string, ...) -> int32
export extern 'C' fn malloc(size: int64) -> ptr[byte]
export extern 'C' fn free(buffer: ptr[byte]) -> None
export extern 'C' fn puts(buffer: ptr[byte]) -> int32
export extern 'C' fn strchr(buffer: ptr[byte], value: int32) -> cstring
"""
    )
    entry = tmp_path / "main.sl"
    entry.write_text(
        """import formatting as c
from formatting import format_into
fn caption(n: int32) -> string:
    return `item {n}`
fn main():
    unsafe:
        let buffer = c.malloc(64)
        let heading = caption(7)
        c.format_into(buffer, 64, '%d|%ld|%.2f|%s|%s', -7, int64(5000000000), -1.5, heading, 'é')
        c.puts(buffer)
        format_into(buffer, 64, 'plain é')
        c.puts(buffer)
        let copied = string(c.strchr(buffer, 97))
        let reinterpreted = ptr[cstring](buffer)
        print(reinterpreted.is_null())
        c.free(buffer)
    print(copied)
    let empty = ptr[cstring]()
    print(empty.is_null())
"""
    )
    return entry


@pytest.mark.e2e
def test_native_codegen_lowers_variadic_c_calls(
    native_codegen: Path, c_formatting_project: Path, tmp_path: Path
) -> None:
    # The second argument replaces the name whose old value the first argument borrows.
    entry = c_formatting_project.read_text().replace(
        "        format_into(buffer, 64, 'plain é')",
        "        format_into(buffer, 64, '%s|%s', heading, (heading := caption(9)))\n"
        "        c.puts(buffer)\n"
        "        format_into(buffer, 64, 'plain é')",
    )
    c_formatting_project.write_text(entry)
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "compile-object", c_formatting_project, output],
        text=True,
        capture_output=True,
        timeout=20,
        env={**os.environ, "PATH": ""},
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    result = subprocess.run(
        [executable],
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:exitcode=99"},
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "-7|5000000000|-1.50|item 7|é\nitem 7|item 9\nplain é\nfalse\nain é\ntrue\n",
        "",
    )


@pytest.mark.e2e
def test_native_frontend_preserves_the_variadic_c_signature(
    native_frontend: None, c_formatting_project: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", str(c_formatting_project)]) == 0
    result = capfd.readouterr()
    assert (result.out, result.err) == ("-7|5000000000|-1.50|item 7|é\nplain é\nfalse\nain é\ntrue\n", "")


def test_qualified_c_import_is_only_callable(
    native_frontend: None, c_formatting_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    c_formatting_project.write_text("import formatting as c\nfn main():\n    let formatter = c.format_into\n")
    assert main(["check", "--format=json", str(c_formatting_project)]) == 0
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [(item["code"], item["message"], item["line"], item["column"]) for item in diagnostics] == [
        ("E0337", "C function 'snprintf' can only be called directly", 3, 23)
    ]


@pytest.mark.e2e
def test_native_codegen_traps_when_copying_a_null_cstring(native_codegen: Path, tmp_path: Path) -> None:
    source = """extern 'C' fn strchr(text: ptr[byte], value: int32) -> cstring
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(buffer: ptr[byte]) -> None
fn main():
    unsafe:
        let key = calloc(1, 1)
        let missing = strchr(key, 97)
        free(key)
    print(string(missing))
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=15
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")
    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions())
    result = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert result.returncode != 0
    assert "cannot convert a null cstring to string" in result.stderr


@pytest.mark.parametrize(
    ("declaration", "call", "message"),
    [
        ("", "let wrong = ptr[cstring](1)", "E0354: ptr[cstring](...) takes no argument"),
        (
            "extern 'C' fn printf(pattern: string, ...) -> int32",
            "printf('%d', true)",
            "E0334: A variadic C argument cannot have type bool",
        ),
        (
            "extern 'C' fn printf(pattern: string, ...) -> int32",
            "printf('%f', float32(1.5))",
            "E0334: A variadic C argument cannot have type float32",
        ),
        (
            "extern 'C' fn printf(pattern: string, ...) -> int32",
            "printf(pattern='%d')",
            "E0334: A variadic C call takes positional arguments only",
        ),
        (
            "extern 'C' fn printf(pattern: string, ...) -> int32",
            "printf('%d', ...[1])",
            "E0334: A variadic C call takes positional arguments only",
        ),
        (
            "extern 'C' fn pick(count: int32, ...) -> cstring",
            "let found = pick(1, 'text')",
            "E0334: A string argument cannot be passed to a variadic C call",
        ),
        ("extern 'C' fn printf(pattern: string, ...) -> int32", "printf()", "E0306: 'printf' expects 1 arguments"),
        ("extern 'C' fn putchar(value: int32, ...) -> int32", "putchar(0)", "E0335: extern 'putchar' conflicts"),
        (
            "extern 'C' fn printf(pattern: string, ...) -> int32\nextern 'C' as 'printf' fn fixed(pattern: string) -> int32",
            "printf('plain')",
            "E0335: C symbol 'printf' is declared with two different signatures",
        ),
    ],
)
def test_variadic_c_calls_enforce_the_boundary(
    native_codegen: Path, tmp_path: Path, declaration: str, call: str, message: str
) -> None:
    source = f"{declaration}\nfn main():\n    unsafe:\n        {call}\n"
    output = tmp_path / "invalid.o"
    result = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=15
    )
    assert result.returncode == 2
    assert message in result.stdout
    assert not output.exists()


def test_native_c_callback_rejects_a_lambda_that_captures_locals(native_codegen: Path, tmp_path: Path) -> None:
    source = """extern 'C' fn qsort(base: ptr[byte], count: int64, size: int64, compare: cfn[ptr[byte], ptr[byte], int32]) -> None
fn main():
    let score = 42
    unsafe:
        qsort(ptr[byte](), 0, 1, lambda left, right => score)
"""
    output = tmp_path / "callback.o"
    result = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=15
    )
    assert result.returncode == 2
    assert "E0350: A C callback must name a top-level function or be a lambda that captures nothing" in result.stdout
    assert not output.exists()


@pytest.mark.e2e
@pytest.mark.parametrize("call", ["wait_for_stop()", "finish_within(time.seconds(1))"])
def test_native_library_leaves_signals_to_the_host(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, call: str
) -> None:
    source = tmp_path / "lib.sl"
    source.write_text(
        "import std.system.process as process\nimport std.chrono.time as time\n\n"
        f"extern 'C' fn begin() -> None:\n    let _ = process.{call}\n"
    )
    built = invoke(standalone_linker, source, "build", "--emit=staticlib", str(source))
    assert built.returncode == 1
    assert f"a library for C cannot call process.{call.split('(')[0]}: the signals" in built.stderr
    assert not (tmp_path / "build/liblib.a").exists()


@pytest.mark.parametrize(
    ("use", "expected"),
    [
        ("fn main() -> None:\n    let value: Option[ptr[byte]] = None", "E0338"),
        ("fn main() -> None:\n    let value: list[Option[Node]] = []", "E0338"),
        ("record Holder:\n    node: Node", "E0338"),
        ("extern 'C' fn by_value(node: Node) -> int32", "E0333"),
        ("extern 'C' fn by_pointer(node: ptr[Node]) -> int32", ""),
        (
            "extern 'C' fn abs(value: int32) -> int32 & {}\n"
            "pure fn size(value: int32) -> int32:\n    unsafe:\n        return abs(value)\n"
            "fn checked(value: int32) -> int32:\n    requires size(value) > 0\n    return value",
            "",
        ),
        (
            "fn trace(f: Callable[int32]) -> Callable[int32]:\n    return f\n@trace\nextern 'C' fn f() -> int32:\n    return 1",
            "E0332",
        ),
    ],
)
def test_native_pointer_storage_and_abi(native_check_binary: Path, tmp_path: Path, use: str, expected: str) -> None:
    from tests.analyzer.purity.programs import errors
    from tests.frontend.native_check import run_check

    source = "@repr(C)\nrecord Node:\n    label: cstring\n    next: ptr[Node]\n\n" + use + "\n"
    reference = errors(tmp_path, source)
    assert [code for code, _, _ in reference] == ([expected] if expected else [])
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(d["code"], d["line"], d["message"]) for d in diagnostics] == reference


@pytest.mark.e2e
def test_extern_callback_uses_its_c_symbol(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text("""extern 'C' as 'increment_native' fn increment(n: int32) -> int32
extern 'C' fn apply_callback(n: int32, work: cfn[int32, int32]) -> int32

fn main() -> None:
    unsafe:
        print(apply_callback(10, increment))
        print(apply_callback(20, work=increment))
""")
    helper = tmp_path / "helper.c"
    helper.write_text("""#include <stdint.h>
int32_t increment_native(int32_t n) { return n + 1; }
int32_t apply_callback(int32_t n, int32_t (*work)(int32_t)) { return work(n); }
""")
    result = subprocess.run(
        [native_codegen, "build", "--build-dir", tmp_path / "out", f"--link-arg={helper}", source],
        text=True,
        capture_output=True,
        timeout=40,
    )
    assert result.returncode == 0, result.stderr
    output = subprocess.run([tmp_path / "out/main"], text=True, capture_output=True, timeout=10)
    assert (output.returncode, output.stdout, output.stderr) == (0, "11\n21\n", "")
