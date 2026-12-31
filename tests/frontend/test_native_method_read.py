"""A method of a value that is read without a call is a function that calls it, as in the reference."""

import json
from pathlib import Path
import subprocess

import pytest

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
