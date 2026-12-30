"""Exercise Unicode traversal and runtime decoder results in the Sigil backend."""

import os
from pathlib import Path
import subprocess

import pytest

from src import main as compiler
from src.cli.toolchain import LinkOptions
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_iterates_unicode_and_decodes_byte_lists(native_codegen: Path, tmp_path: Path) -> None:
    source = """import std.formats.encoding as codec
fn first(text: string) -> string:
    for scalar in `{text}!`:
        return `{scalar}`
    return ''
fn main():
    let text = 'a🙂λz'
    for index, scalar in text:
        text := 'replaced'
        if index == 0:
            continue
        if index == 3:
            break
        print(`{index}: {scalar}`)
    for _ in '':
        print('unreachable')
    print(first('é'))
    let hex = codec.from_hex('6f6b')
    print(match hex:
        Ok(bytes) => codec.from_utf8_lossy(bytes)
        Err(_) => 'unexpected error'
    )
    let base64 = codec.from_base64('8J+Zgg==')
    print(match base64:
        Ok(bytes) => codec.from_utf8_lossy(bytes)
        Err(_) => 'unexpected error'
    )
    print(match codec.from_hex('é0'):
        Ok(_) => 'unexpected success'
        Err(issue) => issue.message
    )
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output],
        input=source,
        text=True,
        capture_output=True,
        timeout=20,
        env={**os.environ, "PATH": ""},
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    execution = subprocess.run(
        [executable],
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:exitcode=99"},
    )
    expected = "1: 🙂\n2: λ\né\nok\n🙂\nfrom_hex: expected a digit at position 0 but got 'é'\n"
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, expected, "")


@pytest.mark.e2e
def test_native_codegen_decodes_template_escapes_exactly_once(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        r"""fn main():
    let kind = 'record'
    let text = `MODULE\t{kind}\n\{brace\} \\n \u\{1F642\}\0end`
    print(text)
"""
    )
    execution = build_and_run(native_codegen, tmp_path)
    assert (execution.returncode, execution.stdout, execution.stderr) == (
        0,
        "MODULE\trecord\n{brace} \\n 🙂\0end\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_formats_composite_values(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Kind:
    Ready
record Entry:
    status: Kind
    values: list[int64]
fn outcome(good: bool) -> Result[list[int64], string]:
    if good:
        return Ok([7, 8])
    return Err('failed')
fn main():
    let first: list[int64] = [1, 2]
    let nested: list[list[int64]] = [first, []]
    let missing: Option[string] = None
    let some: Option[string] = '🙂'
    let items: set[int64] = {9}
    let named: map[string, list[int64]] = {'key': first}
    let flags = (false, char('é'), byte(255), int8(-7))
    print(`{first} {nested} {missing} {some} {items} {named}`)
    print(`{flags} {(true,)} {()}`)
    print(`{outcome(true)} {outcome(false)}`)
    print(Entry { status: Kind.Ready, values: first })
"""
    )
    execution = build_and_run(native_codegen, tmp_path)
    assert (execution.returncode, execution.stdout, execution.stderr) == (
        0,
        "[1, 2] [[1, 2], []] None 🙂 {9} {key: [1, 2]}\n"
        "(false, U+00E9, 255, -7) (true,) ()\n"
        "Ok([7, 8]) Err(failed)\nEntry { status: Ready, values: [1, 2] }\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_keeps_class_text_output_separate_from_templates(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Item:
    pub value: string = 'value'
    pub fn to_string(self) -> string:
        print('from to_string')
        let parts: list[string] = [self.value]
        return `{parts}`
fn main():
    let item = Item()
    print(`before {item} after`)
    print(item)
    print(string(item))
"""
    )
    execution = build_and_run(native_codegen, tmp_path)
    assert (execution.returncode, execution.stdout, execution.stderr) == (
        0,
        "from to_string\nbefore [value] after\nfrom to_string\n[value]\nfrom to_string\n[value]\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_releases_composite_template_text_on_try_failure(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn word(ok: bool) -> Result[string, string]:
    if ok:
        return Ok('last')
    return Err('failed')
fn format_line(ok: bool) -> Result[string, string]:
    let values: list[string] = ['first', '🙂']
    return Ok(`{values}: {try word(ok)}`)
fn main():
    print(format_line(false))
    print(format_line(true))
"""
    )
    execution = build_and_run(native_codegen, tmp_path)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "Err(failed)\nOk([first, 🙂]: last)\n", "")


@pytest.mark.e2e
def test_native_text_named_arguments_evaluate_left_to_right(native_codegen: Path, tmp_path: Path) -> None:
    # SEP-012 requires source order. The Python backend currently calls these
    # slice arguments in formal order, so its output is not an oracle here.
    (tmp_path / "main.sl").write_text(
        """fn mark(value: int64) -> int64:
    print(value)
    return value
fn main() -> None:
    print('abcd'.slice(end=mark(3), start=mark(1)))
    print('a'.pad_start(fill='.', width=3))
"""
    )
    execution = build_and_run(native_codegen, tmp_path)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, "3\n1\nbc\n..a\n", "")
