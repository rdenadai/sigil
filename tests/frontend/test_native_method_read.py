"""A method of a value that is read without a call is a function that calls it, as in the reference."""

import json
from pathlib import Path
import subprocess

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_a_provided_method_that_is_read_runs_on_its_object(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record R:
    a: int64
class C:
    a: int64 = 1
enum E:
    A
    B
fn apply(f: Callable[int64]) -> int64:
    return f()
fn main() -> None:
    let xs = [3, 1, 2]
    let size = xs.len
    print(size())
    print(apply(xs.len))
    let item = xs.get
    print(item(1))
    let has = xs.contains
    print(has(2))
    let m = {'a': 1}
    let keys = m.keys
    print(keys())
    let s = {1, 2}
    let put = s.add
    print(put(3))
    let text = 'ab cd'
    let upper = text.upper
    print(upper())
    let count = text.len
    print(count())
    let split = text.split
    print(split(' '))
    let value = 1.5
    let digits = value.to_string
    print(digits(2))
    let number: int64 = 7
    let code = number.hash
    print(code() == number.hash())
    let r = R { a: 2 }
    let dup = r.clone
    print(dup().a)
    let c = C()
    let show = c.to_string
    print(show())
    let picked = E.B
    let copied = picked.clone
    print(copied() == E.B)
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    expected = "3\n3\n1\ntrue\n[a]\ntrue\nAB CD\n5\n[ab, cd]\n1.50\ntrue\n2\nC\ntrue\n"
    assert (run.returncode, run.stdout, run.stderr) == (0, expected, "")


@pytest.mark.parametrize(
    ("kind", "value", "name", "written"),
    [
        ("list[int64]", "[1]", "len", "x.len()"),
        ("map[string, int64]", "{'a': 1}", "len", "x.len()"),
        ("string", "'a'", "len", "x.len()"),
        ("list[int64]", "[1]", "contains", "x.contains(...)"),
        ("float64", "1.0", "to_string", "x.to_string(...)"),
        ("bool", "true", "hash", "x.hash()"),
    ],
)
def test_print_of_a_read_method_says_to_call_it(
    native_codegen: Path, tmp_path: Path, kind: str, value: str, name: str, written: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        f"fn f() -> {kind}:\n    return {value}\nfn main() -> None:\n    let x = f()\n    print(x.{name})\n",
        encoding="utf-8",
    )
    check = subprocess.run(
        [native_codegen, "check", "--format=json", source], text=True, capture_output=True, check=False
    )
    found = [
        (item["code"], item["line"], item["column"], item["message"], item.get("help"))
        for item in json.loads(check.stdout)["diagnostics"]
    ]
    message = "print does not support argument type '<lambda>'"
    assert found == [("E0307", 5, 11, message, f"Did you mean `{written}`?")]


@pytest.mark.e2e
def test_a_read_method_of_a_function_complex_matrix_or_protocol_value_runs(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Named:
    fn name(self) -> string
class Q:
    fn name(self) -> string:
        return 'q'
fn one() -> int64:
    return 1
fn make() -> Named:
    return Q()
fn main() -> None:
    let call: Callable[int64] = one
    let same = call.equals
    print(same(one))
    let code = call.hash
    print(code() == call.hash())
    let z = complex(1.0, 2.0)
    let equal = z.equals
    print(equal(z))
    let shown = z.to_string
    print(shown())
    let m = m![[1.0]]
    print(m.to_string())
    let text = m.to_string
    print(text())
    let item = m.get
    print(item([0, 0]))
    let total = m.sum
    print(total())
    let named = make()
    let title = named.to_string
    print(title())
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(matrices=True))
    expected = "true\ntrue\ntrue\n1+2i\n[[1]]\n[[1]]\n1\n1\nQ\n"
    assert (run.returncode, run.stdout, run.stderr) == (0, expected, "")


@pytest.mark.parametrize(
    "body",
    [
        "    print(nothing())\n",
        "    let g = nothing\n    print(g())\n",
        "    let x = [1]\n    let f = x.reverse\n    print(f())\n",
    ],
)
def test_print_of_a_call_that_returns_none_is_rejected(native_codegen: Path, tmp_path: Path, body: str) -> None:
    source = tmp_path / "main.sl"
    source.write_text(f"fn nothing() -> None:\n    return\nfn main() -> None:\n{body}", encoding="utf-8")
    check = subprocess.run(
        [native_codegen, "check", "--format=json", source], text=True, capture_output=True, check=False
    )
    found = [(item["code"], item["message"]) for item in json.loads(check.stdout)["diagnostics"]]
    assert found == [("E0307", "print does not support argument type 'none'")]


@pytest.mark.e2e
def test_a_method_read_from_any_receiver_evaluates_it_once(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record R:
    items: list[int64]
class K:
    items: list[string] = [`a{1}b`]
    name: string = `x{1}y`
    fn run(self) -> None:
        let a = self.items.len
        let b = self.name.upper
        print(a())
        print(b())
fn make() -> list[string]:
    print('make')
    return [`q{1}r`, `s{1}t`]
fn text() -> string:
    print('text')
    return `he{1}llo`
fn taker() -> Callable[int64]:
    let h = R { items: [1, 2, 3] }
    return h.items.len
fn main() -> None:
    let h = R { items: [1] }
    let a = h.items.len
    let b = make().len
    let c = [1, 2].len
    let d = 'ab'.upper
    let e = (1.5).to_string
    let f = text().upper
    print('after')
    print(a())
    print(b())
    print(b())
    print(c())
    print(d())
    print(e(2))
    print(f())
    let t = taker()
    print(t())
    K().run()
    for i in 0..3:
        let m = make().contains
        print(m('qr'))
        let n = [`z{1}w`].len
        print(n())
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    expected = 'make\ntext\nafter\n1\n2\n2\n2\nAB\n1.50\nHE1LLO\n3\n1\nX1Y\nmake\nfalse\n1\nmake\nfalse\n1\nmake\nfalse\n1\n'
    assert (run.returncode, run.stdout, run.stderr) == (0, expected, "")
