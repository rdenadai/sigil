"""Check native argument binding and lifetimes of omitted defaults."""

import json
from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.native_check import run_check
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_evaluates_named_arguments_then_lexical_defaults(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "labels.sl").write_text(
        """module labels
const prefix = 'd-'
fn mark(value: string) -> string:
    print(`default {value}`)
    return `{prefix}{value}`
export fn label(first: string, second: string = mark(first), third: string = mark(second)) -> string:
    return `{first}|{second}|{third}`
"""
    )
    (tmp_path / "main.sl").write_text(
        """import labels as api
fn written(value: string) -> string:
    print(`written {value}`)
    return `{value}`
fn main():
    let prefix = 'caller'
    let first = 'shadow'
    print(api.label(third=written('third'), first=written('first')))
    print(api.label(first='plain'))
    print(`{prefix} {first}`)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "written third\nwritten first\ndefault first\nfirst|d-first|third\n"
        "default plain\ndefault d-plain\nplain|d-plain|d-d-plain\ncaller shadow\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_binds_constructor_and_method_defaults(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "entries.sl").write_text(
        """module entries
export class Entry:
    pub name: string
    fn new(self, prefix: string, name: string = `{prefix}!`):
        self.name = name
    pub fn describe(self, label: string, suffix: string = `{label}:{self.name}`) -> string:
        return suffix
    pub static fn make(prefix: string, suffix: string = `{prefix}?`) -> Entry:
        return Entry(name=suffix, prefix=prefix)
"""
    )
    (tmp_path / "main.sl").write_text(
        """from entries import Entry
fn main():
    let item = Entry(prefix='cargo')
    print(item.describe(label='open'))
    print(item.describe(suffix='given', label='unused'))
    let static_item = Entry.make(prefix='static')
    print(static_item.describe('ready'))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "open:cargo!\ngiven\nready:static?\n", "")


@pytest.mark.e2e
def test_native_codegen_evaluates_async_defaults_before_running_each_task(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn fresh() -> list[string]:
    print('default')
    return [`item-{1}`]
async fn compute(values: list[string] = fresh()) -> int64:
    print('task')
    values.append('new')
    return values.len()
async fn main():
    let first = compute()
    let second = compute()
    print('created')
    print(await first)
    print(await second)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "default\ndefault\ncreated\ntask\n2\ntask\n2\n", "")


@pytest.mark.e2e
def test_native_codegen_unwinds_written_arguments_when_a_default_propagates(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """record Failure:
    message: string
fn checked(fail: bool) -> Result[int32, Failure]:
    if fail:
        return Err(Failure { message: `failed-{1}` })
    return Ok(7)
fn run(text: string, fail: bool, n: int32 = try checked(fail)) -> Result[int32, Failure]:
    print(text)
    return Ok(n)
fn caller(fail: bool) -> Result[int32, Failure]:
    return run(`argument-{2}`, fail)
fn main():
    print(match caller(false):
        Ok(number) => `ok-{number}`
        Err(error) => error.message)
    print(match caller(true):
        Ok(number) => `ok-{number}`
        Err(error) => error.message)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "argument-2\nok-7\nfailed-1\n", "")


_READ = """effect Read:
    fn number() -> int32:
        ...

"""
_NESTED = """fn outer(value: int32 = sample()) -> int32:
    return value

fn sample(value: int32 = perform Read.number()) -> int32:
    return value

"""
_INHERITED = """class Base:
    value: int32 = 0
    fn new(x: int32 = perform Read.number()):
        self.value := x

class Child(Base):
    y: int32 = 9

"""


_FIELD = """class Base:
    value: int32 = perform Read.number()

class Child(Base):
    fn new():
        self.value := self.value + 1

"""


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("declarations", "call"), [(_NESTED, "outer()"), (_INHERITED, "Child().value"), (_FIELD, "Child().value")]
)
def test_native_rejects_unhandled_omitted_defaults(
    native_codegen: Path, tmp_path: Path, declarations: str, call: str
) -> None:
    source = _READ + declarations + f"fn main() -> None:\n    print({call})\n"
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    (error,) = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["line"], error["message"]) == ("E0375", source.count("\n"), "Unhandled effect 'Read'")


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            _NESTED
            + """fn main() -> None:
    print(outer(4))
    let value = handle outer():
        effect Read.number() => resume 7
    print(value)
""",
            "4\n7\n",
        ),
        (
            _FIELD
            + """fn main() -> None:
    let child = handle Child():
        effect Read.number() => resume 8
    print(child.value)
""",
            "9\n",
        ),
        (
            _INHERITED
            + """fn main() -> None:
    let child = handle Child():
        effect Read.number() => resume 8
    print(child.value)
""",
            "8\n",
        ),
        (
            """fn main() -> None:
    let delta = 4
    fn sample(value: int32 = perform Read.number()) -> int32:
        return value + delta
    print(sample(1))
    let y = handle sample():
        effect Read.number() => resume 7
    print(y)
""",
            "5\n11\n",
        ),
    ],
)
def test_native_default_runs_only_in_the_omitting_callers_handler(
    native_codegen: Path, tmp_path: Path, source: str, expected: str
) -> None:
    (tmp_path / "main.sl").write_text(_READ + source)
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


@pytest.mark.e2e
@pytest.mark.parametrize("argument", ["", "'explicit'"])
def test_native_async_call_checks_blocking_defaults_only_when_omitted(
    native_codegen: Path, tmp_path: Path, argument: str
) -> None:
    (tmp_path / "main.sl").write_text(
        f"""fn show(text: string = input()) -> string:
    return text

async fn read() -> string:
    return show({argument})

fn main():
    print(show('ok'))
"""
    )
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    errors = json.loads(result.stdout)["diagnostics"]
    assert [(item["code"], item["line"], item["column"]) for item in errors] == ([] if argument else [("E0374", 5, 12)])


@pytest.mark.e2e
@pytest.mark.parametrize("other", ["R {}", "S {}"])
def test_native_rejects_recursive_field_defaults(native_codegen: Path, tmp_path: Path, other: str) -> None:
    source = f"""fn count[T](r: T) -> int32:
    return 1
record R:
    k: int32 = count({other})
record S:
    n: int32 = count(R {{}})
"""
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    (error,) = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["line"], error["message"]) == (
        "E0379",
        4,
        "The default of field 'k' of 'R' needs itself",
    )


@pytest.mark.e2e
def test_native_supplied_field_breaks_default_cycle(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn count(r: R) -> int32:
    return r.k
record R:
    k: int32 = count(R { k: 42 })
fn main() -> None:
    let item = R {}
    print(item.k)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\n", "")


@pytest.mark.e2e
def test_lambda_defaults_capture_values_and_use_previous_parameters(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let base: int32 = 4
    let total = lambda x: int32 = base, y: int32 = x + 1 -> int32 => x + y
    print(total())
    print(total(6))
    print(total(2, 7))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "9\n13\n9\n", "")


@pytest.mark.parametrize("default", ["x: float32 = 1e300", "x: int32 = 'a'", "x: int32 = missing"])
def test_lambda_default_errors_preserve_body_and_scope_diagnostics(
    native_check_binary: Path, tmp_path: Path, default: str
) -> None:
    from tests.analyzer.purity.programs import errors

    source = f"fn main():\n    let f = lambda {default} -> int32 => 'b' + 1\n    print(x)\n"
    reference = errors(tmp_path, source)
    assert len(reference) == 3
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert sorted((d["code"], d["line"], d["message"]) for d in diagnostics) == sorted(reference)


@pytest.mark.e2e
def test_native_keeps_parameter_names_on_function_values(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn mark(n: int32) -> int32:
    print(n)
    return n
fn combine(left: int32, right: int32 = left + 1) -> int32:
    return left * 10 + right
fn main():
    let operation = combine
    print(operation(right=mark(2), left=mark(1)))
    print(operation(left=3))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2\n1\n12\n34\n", "")
