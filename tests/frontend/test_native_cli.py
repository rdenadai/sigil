"""Exercise the CLI with the Sigil frontend and the Python implementation disabled."""

import json
from pathlib import Path

import pytest

from src.cli.command import main


def test_native_check_does_not_create_files(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    helper = tmp_path / "helpers.sl"
    source.write_text("from helpers import value\nfn main():\n    print(value())\n")
    helper.write_text("export fn value() -> int32:\n    return 42\n")

    assert main(["check", "--format=json", str(source)]) == 0
    assert json.loads(capsys.readouterr().out)["diagnostics"] == []
    assert set(tmp_path.iterdir()) == {source, helper}


def test_native_check_infers_protocol_bounds_from_generic_receivers(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """protocol Source[E]:
    fn pull(self) -> E
protocol Child[E](Source[E]):
    fn size(self) -> int64
fn pull[E, T: Source[E]](value: T) -> E:
    return value.pull()
fn through_bound[E, T: Child[E]](value: T) -> E:
    return pull(value)
fn through_protocol[E](value: Child[E]) -> E:
    return pull(value)
"""
    )

    assert main(["check", "--format=json", str(source)]) == 0
    assert json.loads(capsys.readouterr().out)["diagnostics"] == []


def test_native_check_resolves_standard_file_and_process_apis(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """from std.files.io import buffer
import std.system.process as process
from std.system.process import Child, Pipe
async fn collect() -> Result[None, process.ProcessError]:
    let child: Child = try await process.start('fixture')
    let output: Option[Pipe] = process.stdout(child)
    let status = try await process.wait(child)
    return Ok(None)
fn main():
    let output = buffer('text')
    print(output.size())
    print(process.id())
"""
    )

    assert main(["check", "--format=json", str(source)]) == 0
    assert json.loads(capsys.readouterr().out)["diagnostics"] == []


def test_native_check_resolves_filesystem_results_and_file_reexports(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """import std.files.fs as fs
from std.files.fs import File, FileInfo, read_bytes
from std.files.io import IoError
fn read(path: string) -> Result[list[byte], IoError]:
    let details: FileInfo = try fs.info(path, follow=false)
    let file: File = try fs.open(path)
    try file.close()
    let names: list[string] = try fs.list_dir('.')
    try fs.make_dir('output', parents=true)
    try fs.write_text(path, details.kind, atomic=true)
    return read_bytes(path)
"""
    )

    assert main(["check", "--format=json", str(source)]) == 0
    assert json.loads(capsys.readouterr().out)["diagnostics"] == []


@pytest.mark.parametrize(
    ("program", "diagnostic"),
    [
        (
            "import std.files.fs as fs\nfn main():\n    fs.stat_path('.')\n",
            ("E0362", "Unknown member 'stat_path' on module 'std.files.fs'", 3, 8),
        ),
        (
            "from std.files.fs import current_dir, read_text\nasync fn bad():\n"
            "    let cwd = current_dir()\n    let result = read_text('.')\n",
            ("E0374", "Blocking call in async fn would stop every Task", 4, 18),
        ),
    ],
)
def test_native_check_preserves_filesystem_diagnostics(
    native_frontend: None,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    program: str,
    diagnostic: tuple[str, str, int, int],
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(program)

    assert main(["check", "--format=json", str(source)]) == 0
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [(item["code"], item["message"], item["line"], item["column"]) for item in diagnostics] == [diagnostic]


@pytest.mark.parametrize("read_before_value", [False, True])
def test_native_check_tracks_constructor_initialization_through_loops(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path, read_before_value: bool
) -> None:
    source = tmp_path / "main.sl"
    constructor = (
        "        for i in range(value):\n            self.value = i\n        print(self.value)\n"
        if read_before_value
        else "        self.value = 0\n        for i in range(value):\n            self.value += i\n"
        "        loop self.value < value:\n            self.value += 1\n"
    )
    source.write_text("class Counter:\n    pub value: int32\n    fn new(value: int32):\n" + constructor)

    assert main(["check", "--format=json", str(source)]) == 0
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    expected = (
        [("E0367", "The constructor of 'Counter' reads field 'value' before it has a value", 6, 15)]
        if read_before_value
        else []
    )
    assert [(item["code"], item["message"], item["line"], item["column"]) for item in diagnostics] == expected


@pytest.mark.e2e
def test_native_frontend_propagates_prelude_error_results_across_modules(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    (tmp_path / "worker.sl").write_text(
        """module worker
record Fault:
    message: string
export fn fetch(valid: bool) -> Result[int32, Error]:
    if valid:
        return Ok(42)
    return Err(Fault { message: 'invalid' })
"""
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from worker import fetch
import worker as named
fn forward(valid: bool) -> Result[int32, Error]:
    return Ok((try fetch(valid)) + (try named.fetch(valid)))
fn describe(problem: Error) -> string:
    return problem.message
fn main():
    let status = forward(false)
    print(match status:
        Ok(_) => 'unexpected success'
        Err(problem) => describe(problem)
    )
"""
    )

    assert main(["check", "--format=json", str(source)]) == 0
    assert json.loads(capfd.readouterr().out)["diagnostics"] == []
    assert main(["run", str(source)]) == 0
    assert capfd.readouterr() == ("invalid\n", "")


@pytest.mark.parametrize("header", ["for index in 0..n:", "loop n > 0:"])
def test_native_check_drops_option_narrowing_after_break(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path, header: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        f"""class Folder:
    pub size: int32 = 0
fn inspect(item: Option[Folder], n: int32) -> int32:
    let current = item
    if current is None:
        return 0
    {header}
        if n == 2:
            current := None
            break
    return current.size
"""
    )

    assert main(["check", "--format=json", str(source)]) == 0
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [(item["code"], item["message"]) for item in diagnostics] == [
        ("E0362", "Type 'Option[Folder]' has no members")
    ]


@pytest.mark.e2e
def test_native_runs_present_protocol_type_tests(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """record Small:
    message: string
    n: int32
fn inspect(problem: Option[Error]) -> int32:
    return problem is not None and problem is Small ? problem.n : 0
fn main():
    let problem: Error = Small { message: 'small', n: 7 }
    print(inspect(problem))
    print(inspect(None))
"""
    )

    assert main(["run", str(source)]) == 0
    output = capfd.readouterr()
    assert (output.out, output.err) == ("7\n0\n", "")


@pytest.mark.e2e
def test_native_runs_matches_on_optional_class_instances(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Widget:
    pub label: string = 'value'
fn label_of(item: Option[Widget]) -> string:
    return match item:
        obj: Widget => obj.label
        None => 'empty'
fn guarded_label(item: Option[Widget]) -> string:
    return match item:
        obj if obj is not None => obj.label
        _ => 'empty'
fn main():
    print(label_of(Widget()))
    print(label_of(None))
    print(guarded_label(Widget()))
    print(guarded_label(None))
"""
    )

    assert main(["run", str(source)]) == 0
    output = capfd.readouterr()
    assert (output.out, output.err) == ("value\nempty\nvalue\nempty\n", "")


@pytest.mark.e2e
def test_native_runs_nominal_option_type_tests(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """record Entry:
    number: int32
fn inspect(item: Option[Entry]) -> int32:
    if item is Entry:
        return item.number
    return -1
fn main():
    print(inspect(Entry { number: 4 }))
    print(inspect(None))
"""
    )

    assert main(["run", str(source)]) == 0
    output = capfd.readouterr()
    assert (output.out, output.err) == ("4\n-1\n", "")


@pytest.mark.e2e
def test_native_runs_nested_class_field_assignments(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Worker:
    pub done: bool = false
    pub count: int32 = 0
class WorkerRef:
    pub current: Worker
    fn new(current: Worker):
        self.current = current
class Group:
    pub lead: WorkerRef
    fn new(lead: WorkerRef):
        self.lead = lead
fn complete(worker: Option[Worker]):
    if worker is Worker:
        worker.done := true
fn update(group: Option[Group]):
    if group is Group:
        complete(group.lead.current)
        group.lead.current.count += 7
fn main():
    let loaded: Result[Worker, string] = Ok(Worker())
    let worker = match loaded:
        Ok(found) => found
        Err(_) => Worker()
    update(Group(WorkerRef(worker)))
    print(worker.done)
    print(worker.count)
    print(worker is worker)
    print(worker is not Worker())
"""
    )

    assert main(["run", str(source)]) == 0
    output = capfd.readouterr()
    assert (output.out, output.err) == ("true\n7\ntrue\ntrue\n", "")


@pytest.mark.e2e
def test_native_runs_text_methods_through_fields(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """record Section:
    text: string
class Source:
    section: Section
    fn new(section: Section):
        self.section = section
    pub fn prefix(self, end: int64) -> string:
        return self.section.text.slice(0, end)
fn main():
    print(Source(Section { text: 'sigil' }).prefix(3))
"""
    )

    assert main(["run", str(source)]) == 0
    output = capfd.readouterr()
    assert (output.out, output.err) == ("sig\n", "")


@pytest.mark.parametrize(
    ("contents", "line", "code", "stage"),
    [
        ("fn main():\n    let n: bool = 1\n", 2, "E0300", "analyzer"),
        ("fn main():\n    let n =\n", 2, None, "parser"),
        ('fn main():\n    print("hello")\n', 2, None, "lexer"),
        ("fn main():\n    let flags = [true]\n    flags.sort()\n", 3, "E0300", "analyzer"),
        ("fn main():\n    let values = [1]\n    values.sort(2)\n", 3, "E0307", "analyzer"),
        (
            "protocol Reader:\n    fn read(self) -> string & {Blocking}:\n        ...\n"
            "async fn read(reader: Reader) -> string:\n    return reader.read()\nfn main():\n    return\n",
            5,
            "E0374",
            "analyzer",
        ),
    ],
)
def test_native_check_diagnostics(
    native_frontend: None,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    contents: str,
    line: int,
    code: str | None,
    stage: str,
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(contents)

    assert main(["check", "--format=json", str(source)]) == 0
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    assert diagnostics
    assert {(item["stage"], item["code"], item["line"]) for item in diagnostics} == {(stage, code, line)}


@pytest.mark.e2e
def test_native_run_with_module(native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text("from arithmetic import add_one\nfn main():\n    print(add_one(41))\n")
    (tmp_path / "arithmetic.sl").write_text("export fn add_one(n: int32) -> int32:\n    return n + 1\n")
    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == "42\n"
    assert captured.err == ""


def test_native_check_rejects_qualified_blocking_calls(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    (tmp_path / "inputs.sl").write_text("export fn read() -> string:\n    return input()\n")
    source = tmp_path / "main.sl"
    source.write_text(
        "import inputs as streams\nasync fn collect() -> string:\n    return streams.read()\nfn main():\n    return\n"
    )

    assert main(["check", "--format=json", str(source)]) == 0
    diagnostics = json.loads(capfd.readouterr().out)["diagnostics"]
    assert len(diagnostics) == 1
    diagnostic = diagnostics[0]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"], diagnostic["endColumn"]) == (
        "E0374",
        3,
        20,
        24,
    )


def test_native_check_handles_static_fields_and_spawn_methods_in_tests(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Job:
    static name: string = 'job'
    fn spawn(self) -> int32:
        return 1
test 'job':
    let name = input()
    assert Job.name == 'job'
    assert_eq(Job().spawn(), 1)
"""
    )

    assert main(["check", "--format=json", str(source)]) == 0
    assert json.loads(capsys.readouterr().out)["diagnostics"] == []


@pytest.mark.e2e
def test_native_protocol_allows_a_nonblocking_implementation(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """protocol Reader:
    fn read(self) -> string & {Blocking}:
        ...
class FixedReader:
    pub fn read(self) -> string:
        return 'ready'
fn main():
    let reader: Reader = FixedReader()
    print(reader.read())
"""
    )

    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert (captured.out, captured.err) == ("ready\n", "")


@pytest.mark.e2e
def test_native_runs_qualified_pipes(native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    (tmp_path / "arithmetic.sl").write_text("export fn double(value: int32) -> int32:\n    return value * 2\n")
    source = tmp_path / "main.sl"
    source.write_text(
        """import arithmetic as numbers
class Base:
    fn adjust(self, value: int32) -> int32:
        return value + 1
class Derived(Base):
    override fn adjust(self, value: int32) -> int32:
        return value |> numbers.double |> super.adjust
fn main():
    let item = Derived()
    print(20 |> item.adjust)
"""
    )

    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert (captured.out, captured.err) == ("41\n", "")


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("program", "output"),
    [
        (
            """fn values() -> Iterator[int32]:
    yield 1
    yield from [2, 3]
    yield 4
fn main() -> Result[None, PipelineError]:
    for value in values():
        print(value)
    return Ok(None)
""",
            "1\n2\n3\n4\n",
        ),
        (
            """fn main() -> Result[None, PipelineError]:
    let small = iter([-3, 4])
    let wide: Iterator[int64] = small
    let first = try next(wide)
    print(first ?? 0)
    return Ok(None)
""",
            "-3\n",
        ),
        (
            """fn main():
    print(abs(-7))
    print(min(4, 2))
    print(max('a', 'z'))
""",
            "7\n2\nz\n",
        ),
        (
            """class Counter:
    pub amount: int32 = 1
    pub fn add(self, amount: int32):
        self.amount += amount
fn main():
    let counter = Counter()
    counter.add(41)
    print(counter.amount)
""",
            "42\n",
        ),
        (
            """fn main():
    let values = ['long', 'x', 'abc']
    values.sort(by=lambda value => value.len())
    print(values.get(0))
    print(values.get(2))
""",
            "x\nlong\n",
        ),
    ],
    ids=["generator-delegation", "iterator-widening", "scalar-extrema", "class-compound-assignment", "list-sort-key"],
)
def test_native_analyzer_annotations_reach_llvm(
    native_frontend: None, capfd: pytest.CaptureFixture[str], tmp_path: Path, program: str, output: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(program)
    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert captured.out == output
    assert captured.err == ""


def test_native_ownership_reports_both_linear_bindings_at_try(
    native_frontend: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Transaction:
    @finishes
    pub fn commit(self) -> int32:
        return 0
fn load() -> Result[int32, string]:
    return Ok(1)
fn save() -> Result[int32, string]:
    linear let first = Transaction()
    linear let second = Transaction()
    let value = try load()
    first.commit()
    second.commit()
    return Ok(value)
"""
    )
    assert main(["check", "--format=json", str(source)]) == 0
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [(item["code"], item["message"]) for item in diagnostics] == [
        ("E0394", "`first` is not finished when this `try` leaves the function"),
        ("E0394", "`second` is not finished when this `try` leaves the function"),
    ]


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
