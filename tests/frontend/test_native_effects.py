"""Check short effect handlers and the native cleanup path on abort."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_resumes_effects_with_arguments_and_captures(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Add:
    fn step(value: int32) -> int32:
        ...

fn twice(start: int32) -> int32 & {Add}:
    let first = perform Add.step(start)
    return perform Add.step(first)

fn main():
    let amount: int32 = 4
    let result = handle twice(1):
        effect Add.step(value) => resume value + amount
    print(result)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "9\n", "")


@pytest.mark.e2e
def test_native_codegen_aborts_across_effectful_frames_and_runs_finally(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Choice:
    fn pick(prompt: string) -> int32:
        ...

fn leaf(prompt: string) -> int32 & {Choice}:
    try:
        let value = perform Choice.pick(prompt)
        print('continued')
        return value
    finally:
        print('leaf cleanup')

fn intermediate(prompt: string) -> string & {Choice}:
    try:
        return string(leaf(prompt))
    finally:
        print('intermediate cleanup')

fn main():
    let result = handle intermediate('cancelled'):
        effect Choice.pick(prompt) => abort prompt
    print(result)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "leaf cleanup\nintermediate cleanup\ncancelled\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_restores_outer_effect_handler_after_inner_handle(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Counter:
    fn next_value() -> int32:
        ...

fn mixed() -> int32 & {Counter}:
    let inner_value = handle perform Counter.next_value():
        effect Counter.next_value() => resume 2
    return inner_value + perform Counter.next_value()

fn main():
    let result = handle mixed():
        effect Counter.next_value() => resume 7
    print(result)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "9\n", "")


@pytest.mark.e2e
def test_native_effectful_protocol_witnesses_dispatch_bound_methods(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Choose:
    fn ask(value: int32) -> int32:
        ...

protocol Picker:
    fn pick(self, value: int32) -> int32 & {Choose}:
        ...

protocol SizedPicker(Picker):
    fn size(self) -> int32:
        ...

class Base:
    pub fn pick(self, value: int32) -> int32 & {Choose}:
        try:
            return perform Choose.ask(value)
        finally:
            print('cleanup')
    pub fn size(self) -> int32:
        return 20

class Pure(Base):
    pub override fn pick(self, value: int32) -> int32:
        return value + 50

fn box(value: Base) -> SizedPicker:
    return value

fn ask(picker: Picker, value: int32) -> int32 & {Choose}:
    return picker.pick(value)

fn main():
    let saved: Picker = box(Base())
    let direct = handle ask(saved, 2):
        effect Choose.ask(value) => resume value * 3
    print(direct)
    let bound = saved.pick
    let cancelled = handle bound(3):
        effect Choose.ask(value) => abort value + 90
    print(cancelled)
    let specialized: Picker = box(Pure())
    let quiet = specialized.pick
    let result = handle quiet(4):
        effect Choose.ask(value) => resume -value
    print(result)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "cleanup\n6\ncleanup\n93\n54\n", "")


@pytest.mark.e2e
def test_native_runs_effect_handler_prefixes_in_the_outer_context(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Outer:
    fn lookup(prompt: string) -> string:
        ...

effect Inner:
    fn accept(prompt: string) -> string:
        ...

fn answer(prompt: string) -> string & {Inner}:
    try:
        let text = perform Inner.accept(prompt)
        return `accepted {text}`
    finally:
        print('cleaned')

fn combined(text: string, captures: list[string]) -> string & {Outer}:
    return handle answer(text):
        effect Inner.accept(prompt):
            captures.append(prompt)
            let reply = perform Outer.lookup(prompt)
            print(`asked {prompt}`)
            return resume reply

fn main():
    let captures: list[string] = []
    let text = handle combined('a', captures):
        effect Outer.lookup(prompt) => resume `<{prompt}>`
    print(text)
    print(captures)
    let stopped = handle answer('b'):
        effect Inner.accept(prompt):
            print(`blocking {prompt}`)
            abort `cancelled {prompt}`
    print(stopped)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "asked a\ncleaned\naccepted <a>\n[a]\nblocking b\ncleaned\ncancelled b\n",
        "",
    )


@pytest.mark.e2e
def test_native_resumes_or_aborts_from_tail_branches(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Pick:
    fn choose(value: int32) -> int32:
        ...
fn query(value: int32) -> string & {Pick}:
    try:
        let chosen = perform Pick.choose(value)
        return `continued {chosen}`
    finally:
        print('cleanup')
fn respond(value: int32) -> string:
    return handle query(value):
        effect Pick.choose(number):
            if number < 0:
                print('stopping')
                return `aborted {-number}`
            if number == 0:
                let fallback = 90
                return resume fallback
            else:
                print(number)
                return resume number + 1
fn main():
    print(respond(-3))
    print(respond(0))
    print(respond(3))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "stopping\ncleanup\naborted 3\ncleanup\ncontinued 90\n3\ncleanup\ncontinued 4\n",
        "",
    )


@pytest.mark.e2e
def test_native_dispatches_effectful_to_string_with_template_cleanup(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Content:
    fn read() -> string:
        ...

class Secret:
    pub fn to_string(self) -> string & {Content}:
        try:
            return perform Content.read()
        finally:
            print('cleanup')

class Hidden(Secret):
    pass

class Quiet(Secret):
    pub override fn to_string(self) -> string:
        return 'quiet'

fn render(value: Secret) -> string & {Content}:
    print(value)
    return string(value)

fn prefix() -> string:
    print('prefix')
    return 'left:'

fn main():
    let item: Secret = Hidden()
    let line = handle render(item):
        effect Content.read() => resume 'value'
    print(line)
    let interrupted = handle `{prefix()} {item}`:
        effect Content.read() => abort 'cancelled'
    print(interrupted)
    let quiet = Quiet()
    print(quiet)
    let upcast: Secret = quiet
    let final = handle `{upcast}`:
        effect Content.read() => resume 'ignored'
    print(final)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "cleanup\nvalue\ncleanup\nvalue\nprefix\ncleanup\ncancelled\nquiet\nquiet\n",
        "",
    )


@pytest.mark.e2e
def test_native_preserves_effects_of_lambdas_and_generic_local_functions(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Adjust:
    fn calculate(value: int32) -> int32:
        ...

fn run(step: Callable[int32, int32] & {Adjust}, value: int32) -> int32 & {Adjust}:
    return step(value)

fn main():
    let offset = 3
    fn adjusted[T](unused: T, value: int32) -> int32 & {Adjust}:
        try:
            return perform Adjust.calculate(value + offset)
        finally:
            print('local cleanup')
    let direct = handle adjusted(true, 2):
        effect Adjust.calculate(value) => resume value * 10
    print(direct)
    let twice = lambda value: int32 -> int32 & {Adjust} => perform Adjust.calculate(value + offset)
    let indirect = handle run(twice, 4):
        effect Adjust.calculate(value) => abort -value
    print(indirect)
    let saved = adjusted[bool]
    let delayed = handle saved(false, 1):
        effect Adjust.calculate(value) => resume value * 5
    print(delayed)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "local cleanup\n50\n-7\nlocal cleanup\n20\n", "")


@pytest.mark.e2e
def test_native_effectful_constructors_forward_and_clean_up_on_abort(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Content:
    fn read(prompt: string) -> string:
        ...

class Base:
    pub label: string = ''
    fn new(prompt: string) -> None & {Content}:
        let retained = [prompt]
        print(`initializing {prompt}`)
        self.label := perform Content.read(retained.get(0))

class Leaf(Base):
    pub flag: bool = false
    fn new(prompt: string) -> None & {Content}:
        super(prompt)
        self.flag := true

class Inherited(Base):
    pass

fn make(prompt: string) -> string & {Content}:
    let value = Leaf(prompt)
    print(value.flag)
    return value.label

fn main():
    let text = handle make('first'):
        effect Content.read(prompt) => resume `<{prompt}>`
    print(text)
    let stopped = handle make('stop'):
        effect Content.read(prompt) => abort `cancelled {prompt}`
    print(stopped)
    let inherited = handle Inherited('inherit'):
        effect Content.read(prompt) => resume `<{prompt}>`
    print(inherited.label)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "initializing first\ntrue\n<first>\ninitializing stop\ncancelled stop\ninitializing inherit\n<inherit>\n",
        "",
    )


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("computation", "allowed"),
    [
        ("work(try parse(1))", True),
        ("(try parse(1)) + 1", True),
        ("work(1) + try parse(1)", False),
        ("perform Ask.next(try parse(1))", False),
        ("work(try failing(1))", False),
        ("defaulted() + try parse(1)", False),
        ("defaulted(1) + try parse(1)", True),
    ],
)
def test_native_try_cannot_exit_a_suspending_computation(
    native_codegen: Path, tmp_path: Path, computation: str, allowed: bool
) -> None:
    source = f"""effect Ask:
    fn next(n: int32) -> int32:
        ...
fn parse(n: int32) -> Result[int32, string]:
    return Ok(n)
fn failing(n: int32) -> Result[int32, string] & {{Ask}}:
    return Ok(perform Ask.next(n))
fn work(n: int32) -> int32 & {{Ask}}:
    return perform Ask.next(n)
fn body() -> Result[int32, string]:
    let value = handle {computation}:
        effect Ask.next(n) => resume n
    return Ok(value)
fn defaulted(n: int32 = perform Ask.next(1)) -> int32:
    return n
"""
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    errors = json.loads(result.stdout)["diagnostics"]
    if allowed:
        assert errors == []
    else:
        (error,) = errors
        assert error["code"] == "E0430"
        assert (error["line"], error["column"]) == (11, source.splitlines()[10].index("try ") + 1)


@pytest.mark.e2e
def test_native_blocking_and_user_effects_keep_each_resumed_result(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Prompt:
    fn ask() -> int32:
        ...
    fn other() -> int32:
        ...

fn issue() -> string & {Prompt}:
    let reply = perform Prompt.ask()
    return `value:{reply}`

fn route(label: string) -> string & {Prompt, Blocking}:
    return handle issue():
        effect Prompt.ask():
            let result = resume perform Prompt.other()
            return `{label}:{result}`

fn main() -> None & {Blocking}:
    let text = handle route('ok'):
        effect Prompt.ask() => resume 10
        effect Prompt.other():
            let first = resume 2
            let second = resume 3
            return `{first}/{second}`
    print(text)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "ok:value:2/ok:value:3\n", "")


@pytest.mark.e2e
def test_declared_blocking_is_checked_even_when_the_body_does_not_block(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn read() -> int32 & {Blocking}:
    return 7

async fn main() -> None:
    print(read())
""",
        encoding="utf-8",
    )
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(entry["code"], entry["message"]) for entry in diagnostics] == [
        ("E0374", "Blocking call in async fn would stop every Task"),
    ]


@pytest.mark.e2e
@pytest.mark.parametrize(
    "effect_list, nested, allowed",
    [("Blocking", False, True), ("IO", False, False), ("IO, Blocking", False, False), ("Blocking", True, False)],
)
def test_callable_effect_compatibility(
    native_check_binary: Path, tmp_path: Path, effect_list: str, nested: bool, allowed: bool
) -> None:
    from tests.analyzer.purity.programs import errors

    target = f"Callable[string] & {{{effect_list}}}"
    if nested:
        target = f"Callable[{target}, string]"
    parameter = "f: Callable[string]" if nested else ""
    source = f"""effect IO:
    fn read() -> string:
        ...
fn run(work: {target}) -> None:
    None
fn plain({parameter}) -> string:
    return ''
fn main() -> None:
    run(plain)
"""
    reference = errors(tmp_path, source)
    assert [code for code, _, _ in reference] == ([] if allowed else ["E0307"])
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(d["code"], d["message"]) for d in diagnostics] == [(code, message) for code, _, message in reference]


@pytest.mark.parametrize(
    "body",
    [
        "let action = choose ? blocked : blocked\n    return action()",
        "for action in [blocked]:\n        return action()\n    return ''",
        "let action = blocked\n    let alias = action\n    return alias()",
    ],
)
def test_native_blocking_through_indirect_calls(native_check_binary: Path, tmp_path: Path, body: str) -> None:
    from tests.analyzer.purity.programs import errors

    source = f"""async fn run() -> string:
    return tail(true)

fn tail(choose: bool) -> string:
    {body}

fn blocked() -> string:
    return input()
"""
    reference = errors(tmp_path, source)
    assert [code for code, _, _ in reference] == ["E0374"]
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(d["code"], d["line"], d["message"]) for d in diagnostics] == reference


@pytest.mark.parametrize(
    "body",
    [
        "let action = true ? blocked : blocked\n    return action()",
        "for action in [blocked]:\n        return action()\n    return ''",
        "let action = lambda -> string => input()\n    return action()",
        "let action = lambda -> string => input()\n    return 'ready'",
    ],
)
def test_native_sync_indirect_blocking_effects(native_check_binary: Path, tmp_path: Path, body: str) -> None:
    from tests.analyzer.purity.programs import errors

    source = f"""fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    {body}

fn blocked() -> string:
    return input()
"""
    reference = errors(tmp_path, source)
    assert len(reference) == (0 if "ready" in body else 1)
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(d["code"], d["line"], d["message"]) for d in diagnostics] == reference


def test_handler_argument_is_immutable(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn ask(value: int32) -> int32:
        ...

fn once() -> int32 & {Ask}:
    return perform Ask.ask(4)

fn main():
    let result = handle once():
        effect Ask.ask(q):
            q := 1
            return resume(q)
    print(result)
"""
    )
    reply = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    [issue] = json.loads(reply.stdout)["diagnostics"]
    assert (issue["code"], issue["message"]) == ("E0366", "Cannot assign to constant variable 'q'")
    assert (issue["line"], issue["column"], issue["endColumn"]) == (11, 13, 14)


@pytest.mark.e2e
def test_native_codegen_lets_a_clause_change_the_collections_of_an_operation(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """class Box:
    items: list[int32] = []

effect Choice:
    fn pick(box: Box, m: map[string, int32], s: set[int32], values: list[int32]) -> int32:
        ...

fn main():
    let shared: list[int32] = [1]
    let result = handle perform Choice.pick(Box(), {'a': 1}, {1}, shared):
        effect Choice.pick(box, m, s, values):
            box.items.append(1)
            m.set('b', 2)
            s.add(2)
            values.append(3)
            return resume int32(len(box.items) + len(m) + len(s) + len(values))
    print(result)
    print(len(shared))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "7\n2\n", "")
