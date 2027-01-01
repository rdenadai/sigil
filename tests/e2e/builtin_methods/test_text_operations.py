"""Case, parts of a text, and columns, for docs/examples/01-basics/05d-text-operations.sl."""

import re
from textwrap import dedent
import unicodedata
from decimal import ROUND_HALF_EVEN, Context, Decimal
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]

_TABLES = Path(__file__).parents[3] / "src/runtime/unicode/tables.h"
_VERSION = re.search(r'SIGIL_UNICODE_VERSION "(.*)"', _TABLES.read_text())[1]  # type: ignore[index]
same_unicode = pytest.mark.skipif(
    unicodedata.unidata_version != _VERSION, reason="this Python has another version of Unicode"
)
_CHARACTERS = "".join(map(chr, [*range(0xD800), *range(0xE000, 0x110000)]))


def _run_on_text(tmp_path: Path, text: str, body: str) -> str:
    """Run a program with the content of a file in `text`, and return what it writes to another one."""
    (tmp_path / "in.txt").write_text(text, encoding="utf-8", newline="")
    source = f"""
    import std.files.fs as fs
    fn main() -> None:
        let text = match fs.read_text('{tmp_path}/in.txt'):
            Ok(content) => content
            Err(_) => ''
{body}
        let _ = fs.write_text('{tmp_path}/out.txt', result)
    """
    result = run_program(tmp_path, source)
    assert result.returncode == 0, result.stderr
    return (tmp_path / "out.txt").read_bytes().decode()


@same_unicode
def test_every_character_changes_its_case_as_in_python(tmp_path: Path) -> None:
    body = "        let result = `{text.lower()}{text.upper()}`"
    assert _run_on_text(tmp_path, _CHARACTERS, body) == _CHARACTERS.lower() + _CHARACTERS.upper()


@same_unicode
def test_sigma_at_the_end_of_a_word(tmp_path: Path) -> None:
    around = _CHARACTERS[:0x3100] + _CHARACTERS[0xA000:0xF900] + _CHARACTERS[0x10000:0x20000]
    text = "".join(f" \u0391{c}\u03a3 \u0391\u03a3{c}\u0391" for c in around)
    assert _run_on_text(tmp_path, text, "        let result = text.lower()") == text.lower()


@same_unicode
def test_what_every_character_is(tmp_path: Path) -> None:
    body = """
        let found: list[string] = []
        for c in text:
            if c.is_letter():
                found.append(string(c))
        found.append('|')
        for c in text:
            if c.is_digit() or c.is_space():
                found.append(string(c))
        let result = ''.join(found)"""
    letters, _, others = _run_on_text(tmp_path, _CHARACTERS, body).partition("|")
    assert others == "".join(c for c in _CHARACTERS if c in "0123456789" or c.isspace() and c not in "\x1c\x1d\x1e\x1f")
    # The total of `Alphabetic` in DerivedCoreProperties.txt. The letters of Python are a part of them.
    assert len(letters) == 138387
    named = {c for c in _CHARACTERS if unicodedata.category(c) in {"Lu", "Ll", "Lt", "Lm", "Lo", "Nl"}}
    assert named <= set(letters)
    assert {unicodedata.category(c) for c in set(letters) - named} == {"Mn", "Mc", "So"}


def test_case_of_a_char_and_of_long_texts(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        let face = c'\\u{1F600}'
        print(`{c'\u00df'.upper()} {c'\u0130'.lower().len()} {c'A'.lower()} {c'1'.upper()} {face.lower()}`)
        for size in 0..20:
            let text = 'AZaz@[`{'.repeat(3).slice(0, size)
            assert text.lower() == 'azaz@[`{'.repeat(3).slice(0, size)
            assert text.upper() == 'AZAZ@[`{'.repeat(3).slice(0, size)
            assert `{text}\u00c9{text}`.lower() == `{text.lower()}\u00e9{text.lower()}`
            assert `{text}\u00c9{text}`.lower().len() == int64(2 * size + 1)
        print('a\\u{0}B'.upper() == 'A\\u{0}B')
    """
    run_with_asan(tmp_path, source, "SS 2 a 1 \U0001f600\ntrue\n")


@pytest.mark.parametrize("text", ["", "abcdef", "\u00e9\U0001f600a\u4e2d\u00e9b"], ids=["empty", "ascii", "unicode"])
def test_slice_is_the_one_of_python(tmp_path: Path, text: str) -> None:
    places = [-(2**63), -7, -6, -3, -1, 0, 1, 3, 6, 7, 2**63 - 1]
    source = f"""
    fn main() -> None:
        let places: list[int64] = [int64(0) - 9223372036854775807 - 1, {", ".join(map(str, places[1:]))}]
        for start in places:
            print(`[{{'{text}'.slice(start)}}]`)
            for end in places:
                print(`[{{'{text}'.slice(start, end)}}] {{'{text}'.slice(start, end).len()}}`)
    """
    expected = []
    for start in places:
        expected.append(f"[{text[start:]}]\n")
        expected += [f"[{text[start:end]}] {len(text[start:end])}\n" for end in places]
    run_with_asan(tmp_path, source, "".join(expected))


def test_parts_and_lines(tmp_path: Path) -> None:
    source = """
    fn show(parts: Option[tuple[string, string]]) -> None:
        match parts:
            (first, rest) => print(`[{first}][{rest}]`)
            None => print('none')
    fn main() -> None:
        let text = `\u00e9={1}=b`
        show(text.split_once('='))
        show(text.split_once(separator='\u00e9'))
        show(text.split_once('b'))
        show(text.split_once('c'))
        show(''.split_once('c'))
        text.split_once('=')
        print(text.split_once('=') == ('\u00e9', '1=b'))
        for sample in ['', '\\n', 'a', 'a\\n', 'a\\r\\nb', '\\r\\n\\r\\n', 'a\\rb\\r', '\\r', '\\n\\r\\n\u00e9']:
            print(sample.lines().len())
            print('|'.join(sample.lines()) == '|'.join(sample.replace('\\r\\n', '\\n').split('\\n')))
        let spaced = ' \\u{A0}a b \\u{3000}'
        print(`[{spaced.trim_start().len()}] [{spaced.trim_end().len()}]`)
        print(`[{'  '.trim_start()}] [{'  '.trim_end()}] [{''.trim()}]`)
        print(`{'abab'.find_last('ab') ?? -1} {'\u00e9ab\u00e9'.find_last('\u00e9') ?? -1} {'a'.find_last('ab') ?? -1}`)
        print(`{'aaa'.find_last('aa') ?? -1} {'\u00e9a'.find_last('') ?? -1} {''.find_last('a') ?? -1}`)
    """
    parts = "[\u00e9][1=b]\n[][=1=b]\n[\u00e9=1=][]\nnone\nnone\ntrue\n"
    lines = "0\ntrue\n1\nfalse\n1\ntrue\n1\nfalse\n2\ntrue\n2\nfalse\n1\ntrue\n1\ntrue\n3\ntrue\n"
    run_with_asan(tmp_path, source, f"{parts}{lines}[5] [5]\n[] [] []\n2 3 -1\n1 2 -1\n")


def test_padding_and_repetition(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        for width in 0..6:
            print(`{'ab'.pad_start(width, '\u00e9')} {'ab'.pad_end(width, fill='\\'')} [{'\u00e9'.pad_end(width)}]`)
        let fill = c'\\u{1F600}'
        print(''.pad_start(3, fill).len())
        print(`{'\u00e9b'.repeat(3)} [{'a'.repeat(0)}] [{''.repeat(9)}] {'\u00e9b'.repeat(3).len()}`)
        let kept = `a{1}`
        let same = kept.pad_end(1)
        print(`{kept} {same}`)
    """
    rows = "".join(f"{'ab'.rjust(n, chr(233))} {'ab'.ljust(n, chr(39))} [{chr(233).ljust(n)}]\n" for n in range(6))
    run_with_asan(tmp_path, source, f"{rows}3\n\u00e9b\u00e9b\u00e9b [] [] 6\na1 a1\n")


def test_float_with_fixed_digits(tmp_path: Path) -> None:
    numbers = [
        "0.0",
        "-0.0",
        "0.5",
        "1.5",
        "2.675",
        "-0.001",
        "123456789.125",
        "1e-320",
        "1.7976931348623157e308",
        "0.1",
    ]
    digits = [0, 1, 2, 5, 20, 100]
    source = f"""
    fn main() -> None:
        let values: list[float64] = [{", ".join(numbers)}]
        for value in values:
            for digits in {digits}:
                print(value.to_string(decimals=digits))
        let narrow: float32 = 0.1
        print(`{{narrow.to_string(10)}} {{(2.5).to_string(decimals=0)}} {{narrow.to_string()}}`)
        let zero: float64 = 0.0
        print(`{{(1.0 / zero).to_string(decimals=2)}} {{(-1.0 / zero).to_string(decimals=2)}}`)
    """
    exact = Context(prec=1000, rounding=ROUND_HALF_EVEN, Emin=-9999)
    expected = [
        f"{Decimal(float(number)).quantize(Decimal(1).scaleb(-count), context=exact):f}\n"
        for number in numbers
        for count in digits
    ]
    run_with_asan(tmp_path, source, "".join(expected) + "0.1000000015 2 0.1\ninf -inf\n")


def test_fixed_digits_respect_the_c_rounding_mode(tmp_path: Path) -> None:
    modes = tmp_path / "rounding.c"
    modes.write_text(
        """
        #include <fenv.h>
        #include <stdint.h>
        int32_t set_rounding_mode(int32_t mode) {
            const int modes[] = { FE_TONEAREST, FE_DOWNWARD, FE_UPWARD, FE_TOWARDZERO };
            return fesetround(modes[mode]);
        }
    """,
        encoding="utf-8",
    )
    source = tmp_path / "rounding.sl"
    source.write_text(
        dedent("""
        extern 'C' fn set_rounding_mode(mode: int32) -> int32

        fn main() -> None:
            let values: list[float64] = [2.5, -2.5, -0.3]
            for mode in 0..4:
                unsafe:
                    assert(set_rounding_mode(mode) == 0)
                for value in values:
                    print(value.to_string(decimals=0))
    """),
        encoding="utf-8",
    )
    result = compile_program(source, tmp_path / "build", "--run", "--optimize", f"--link-arg={modes}")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n-2\n-0\n2\n-3\n-1\n3\n-2\n-0\n2\n-2\n-0\n"


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        ("'a'.repeat(-1)", "string.repeat: -1 must not be negative"),
        ("'a'.pad_start(-2)", "string.pad_start: -2 must not be negative"),
        ("'a'.pad_end(-3, '.')", "string.pad_end: -3 must not be negative"),
        ("'a'.split_once('')", "string.split_once: separator must not be empty"),
        ("(1.5).to_string(decimals=-1)", "float.to_string: -1 is not from 0 to 100"),
        ("(1.5).to_string(decimals=101)", "float.to_string: 101 is not from 0 to 100"),
    ],
)
def test_wrong_arguments_end_the_program(tmp_path: Path, expression: str, message: str) -> None:
    result = run_program(tmp_path, f"fn main() -> None:\n    print('before')\n    print({expression})\n")
    assert (result.returncode, result.stdout) == (1, "before\n")
    assert f"Runtime error: {message}\n" in result.stderr


def test_junctions_generics_and_effects(tmp_path: Path) -> None:
    source = """
    effect Ask:
        fn name() -> string:
            ...
    class Base:
        name: string
        fn new(name: string):
            self.name = name
        fn key() -> string:
            return self.name.trim_start().lower()
    class Sub(Base):
        fn new(name: string):
            super(name)
    fn first[T](values: list[T], show: Callable[T, string]) -> string:
        return show(values.get(0)).upper()
    fn header() -> string & {Ask}:
        let (name, value) = (perform Ask.name()).split_once(':') ?? ('', '')
        return `{name.lower().pad_end(6, '.')}{value.slice(1)}{(perform Ask.name()).slice(0, 1).lower()}`
    async fn split(text: string) -> Option[tuple[string, string]]:
        return text.split_once('=')
    async fn main() -> None:
        print(any(1.5, 2.25).to_string(decimals=1))
        print(any('a', 'b').pad_end(any(2, 3), '.'))
        print(any('A', 'b').lower() == 'a')
        print(any(c'a', c'5').is_digit())
        print(Sub(' \u00c0B').key())
        print(first(['\u00e9'], lambda x: string -> string => x.pad_end(2, '!')))
        print(handle header():
            effect Ask.name() => resume 'Host: a')
        print((await split('a=b=c')) == ('a', 'b=c'))
        let maybe: Option[string] = 'QW'
        print(maybe?.lower())
    """
    expected = (
        "any('1.5', '2.2')\nany('a.', 'a..', 'b.', 'b..')\nany(true, false)\nany(false, true)\n\u00e0b\n\u00c9!\n"
        "host..ah\ntrue\nqw\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_they_run_while_the_program_is_compiled(tmp_path: Path) -> None:
    source = """
    const NAME: string = comptime('Content-Type'.lower().pad_end(14, '.'))
    const PRICE: string = comptime((2.5).to_string(decimals=2).pad_start(6, '0'))
    fn main() -> None:
        print(`{NAME}{PRICE}`)
    """
    assert run_program(tmp_path, source).stdout == "content-type..002.50\n"


def test_trim_preserves_aliases_and_scalar_counts(tmp_path: Path) -> None:
    source = r"""
    import std.concurrent.worker as worker
    from std.concurrent.worker import WorkerError

    fn echo(text: string) -> string:
        return text.trim_end()

    async fn main() -> Result[None, WorkerError]:
        let text = 'é\0😀'.repeat(2).trim()
        let alias = text.trim_start()
        let reply = try await worker.join(try worker.spawn(echo, alias.trim()))
        assert reply == 'é\0😀é\0😀'
        assert text.len() == 6
        let padded = ''.join(['\u{3000} ', text, '\u{A0}'])
        assert padded.trim_start().len() == 7
        assert padded.trim_end().len() == 8
        assert padded.trim() == text
        assert padded.len() == 9
        assert text.trim().len() == 6
        assert text == alias
        assert 'literal'.trim() == 'literal'
        assert ''.trim_end() == ''
        assert ' \u{2003}\t'.trim().len() == 0
        assert '\u{200B}x\u{FEFF}'.trim().len() == 3
        return Ok(None)
    """
    run_with_asan(tmp_path, source, "", optimize=True)
