"""Check the general multi-shot lowering, which keeps the locals of a computation in a heap frame."""

from pathlib import Path
import os
import subprocess
import sys

import pytest

from tests.e2e.native_harness import ROOT, run_with_asan

PICK = """effect Choice:
    fn pick(label: string) -> int32:
        ...
"""

TWICE = """
fn main() -> None:
    let found: int32 = handle build(3):
        effect Choice.pick(label):
            let a: int32 = resume 1
            let b: int32 = resume 2
            print(label)
            return a * 100 + b
    print(found)
"""

CASES = {
    "guard": (
        """
fn build(n: int32) -> int32 & {Choice}:
    if n == 0:
        return 0
    let name: string = `n {n}`
    let v: int32 = perform Choice.pick(name)
    print(name)
    return v + n
""",
        "n 3\nn 3\nn 3\n405\n",
    ),
    "branch and ternary": (
        """
fn build(n: int32) -> int32 & {Choice}:
    let kept: list[string] = ['x']
    let t: int32 = 0
    if n > 0:
        let v: int32 = perform Choice.pick(`if {n}`)
        kept.append(`{v}`)
    t := n > 0 ? perform Choice.pick(`ternary {n}`) : 0
    print(kept)
    return t + n
""",
        None,
    ),
    "for loop": (
        """
fn build(n: int32) -> int32 & {Choice}:
    let seen: list[string] = []
    let total: int32 = 0
    for name in ['a', 'b']:
        let v: int32 = perform Choice.pick(`{name}{n}`)
        seen.append(name)
        total := total + v
    for i in 0..n:
        if i == 2:
            break
        total := total + i
    print(seen)
    return total
""",
        None,
    ),
    "method and finally": (
        """
class Acc:
    total: int32 = 0

    fn step(self, label: string) -> int32 & {Choice}:
        self.total := self.total + perform Choice.pick(label)
        return self.total

fn build(n: int32) -> int32 & {Choice}:
    let acc = Acc()
    let text: string = `acc {n}`
    try:
        let _ = acc.step(text)
        let last: int32 = acc.step(text)
        return last
    finally:
        print(`closed {text}`)
""",
        None,
    ),
    "earlier operands": (
        """
fn add(a: int32, b: int32) -> int32:
    return a + b

fn show(a: string, b: int32, c: list[string]) -> int32:
    print(a)
    print(c)
    return b

fn ask(label: string) -> int32 & {Choice}:
    return perform Choice.pick(label)

fn build(n: int32) -> int32 & {Choice}:
    let t: string = `t {n}`
    let v: int32 = add(n * 2, perform Choice.pick(t))
    let w: int32 = show(`n {n}`, add(ask('r'), perform Choice.pick('q')), [t, t])
    return v + w
""",
        None,
    ),
    "short circuit and text": (
        """
fn build(n: int32) -> int32 & {Choice}:
    let names: list[string] = [`a{n}`, `b{perform Choice.pick('l')}`]
    if len(names) > 0 and perform Choice.pick('if') * 1000 != n:
        print(`{n} {perform Choice.pick('text')}`)
    print(names)
    return n
""",
        None,
    ),
    "method arguments and lambda": (
        """
class Box:
    total: int32 = 5
    items: list[string] = []

    fn mix(self, a: int32, b: string) -> int32:
        self.items.append(b)
        return self.total + a

fn build(n: int32) -> int32 & {Choice}:
    let box = Box()
    let v: int32 = box.mix(perform Choice.pick('a'), 'z')
    let twice: Callable[int32, int32] = lambda x => x * 2 + v
    let w: int32 = box.mix(n + 1, `{twice(perform Choice.pick('b'))}`)
    print(box.items)
    return v + w
""",
        None,
    ),
    "loop condition": (
        """
fn build(n: int32) -> int32 & {Choice}:
    let i: int32 = 0
    loop not (i >= 2) and perform Choice.pick(`c {i}`) > 0:
        i := i + 1
    return i + n
""",
        None,
    ),
    "named and spread arguments": (
        """
fn mix(a: int32, b: int32, c: int32) -> int32:
    return a * 100 + b * 10 + c

fn build(n: int32) -> int32 & {Choice}:
    let pair: tuple[int32, int32] = (n, 2)
    let x: int32 = mix(...pair, perform Choice.pick(`s {n}`))
    let y: int32 = mix(c=n, b=perform Choice.pick(`t {n}`), a=1)
    return x + y
""",
        None,
    ),
    "string loop": (
        """
fn build(n: int32) -> int32 & {Choice}:
    let total: int32 = 0
    for i, c in `ab{n}`:
        total := total * 2 + perform Choice.pick(`{i} {c}`)
    return total
""",
        None,
    ),
    "field chain receivers": (
        """
class Leaf:
    tag: string = 'leaf'

    fn ask(self, s: string) -> int32 & {Choice}:
        let v: int32 = perform Choice.pick(`{self.tag} {s}`)
        print(self.tag)
        return v

class Mid:
    leaf: Leaf = Leaf()

class Top:
    mid: Mid = Mid()

    fn go(self) -> int32 & {Choice}:
        let a: int32 = self.mid.leaf.ask('one')
        return self.mid.leaf.ask('two') + a

let shared: Top = Top()

fn build(n: int32) -> int32 & {Choice}:
    let top = Top()
    let v: int32 = top.go()
    return v + n + shared.mid.leaf.ask('g')
""",
        None,
    ),
}


def reference_output(tmp_path: Path, source: str) -> str:
    """Run a program with the reference compiler."""
    program = tmp_path / "reference.sl"
    program.write_text(source)
    command = [sys.executable, "-m", "src.main", str(program), "--run", "--build-dir", str(tmp_path / "reference")]
    # CI selects the native adapter for this folder, and the reference is the compiler without it.
    environment = {name: value for name, value in os.environ.items() if not name.startswith("SIGIL_NATIVE_")}
    finished = subprocess.run(
        command, cwd=ROOT, env=environment, capture_output=True, text=True, check=True, timeout=120
    )
    return finished.stdout


@pytest.mark.e2e
@pytest.mark.parametrize("name", CASES)
def test_native_frames_resume_twice_like_the_reference(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    body, expected = CASES[name]
    source = PICK + body + TWICE
    expected = expected or reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


@pytest.mark.e2e
@pytest.mark.parametrize("limit", [0, 1, 2])
def test_native_frames_release_discarded_and_resumed_states(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: int
) -> None:
    source = (
        PICK
        + f"""
fn inner(name: string) -> int32 & {{Choice}}:
    let held: list[string] = [name]
    try:
        let v: int32 = perform Choice.pick(`inner {{name}}`)
        held.append(`{{v}}`)
        return v + 1
    finally:
        print(`inner closed {{held}}`)

fn build(n: int32) -> int32 & {{Choice}}:
    let label: string = `outer {{n}}`
    try:
        let first: int32 = inner(label)
        let second: int32 = inner(label)
        return first * 10 + second
    finally:
        print(`outer closed {{label}}`)

fn main() -> None:
    let limit: int32 = {limit}
    let used: int32 = 0
    let found: int32 = handle build(3):
        effect Choice.pick(label):
            used := used + 1
            if used > limit:
                return 7
            let a: int32 = resume 1
            let b: int32 = resume 2
            return a + b
    print(found)
"""
    )
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


@pytest.mark.e2e
@pytest.mark.parametrize("limit", [0, 1, 3])
def test_native_frames_release_held_operands(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: int
) -> None:
    source = (
        PICK
        + f"""
fn join(a: string, b: list[string], c: int32) -> int32:
    print(a)
    print(b)
    return c

fn build(n: int32) -> int32 & {{Choice}}:
    let found: int32 = join(`first {{n}}`, [`second {{n}}`], perform Choice.pick('a') + perform Choice.pick('b'))
    return join(`third {{n}}`, ['x'], perform Choice.pick('c')) + found

fn main() -> None:
    let used: int32 = 0
    let found: int32 = handle build(3):
        effect Choice.pick(label):
            used := used + 1
            if used > {limit}:
                return 7
            let a: int32 = resume 1
            let b: int32 = resume 2
            return a + b
    print(found)
"""
    )
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


@pytest.mark.e2e
def test_native_frames_keep_the_global_receiver_read_before_a_request(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = (
        PICK
        + """
let kept: list[int32] = [7]

fn build(n: int32) -> int32 & {Choice}:
    kept.append(perform Choice.pick('g'))
    print(kept)
    return n

fn main() -> None:
    let found: int32 = handle build(3):
        effect Choice.pick(label):
            kept := [100]
            let a: int32 = resume 1
            kept := [200]
            let b: int32 = resume 2
            return a * 100 + b
    print(found)
    print(kept)
"""
    )
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


ASK = """
fn ask() -> int32 & {Choice}:
    return perform Choice.pick('ask')

fn other() -> int32 & {Choice}:
    return perform Choice.pick('other') + 1

fn apply(f: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let v: int32 = f()
    return v * 2
"""

VALUE_CASES = {
    "local alias": """
fn build(n: int32) -> int32 & {Choice}:
    let chosen = ask
    return chosen() + n
""",
    "chosen at run time": """
fn build(n: int32) -> int32 & {Choice}:
    let chosen = n > 0 ? ask : other
    let text: string = `kept {n}`
    let v: int32 = chosen()
    print(text)
    return v + n
""",
    "callable parameter": """
fn build(n: int32) -> int32 & {Choice}:
    return apply(ask) + apply(other) + n
""",
    "parameters of two callable types": """
fn twice(g: Callable[Callable[int32] & {Choice}, int32] & {Choice}) -> int32 & {Choice}:
    let a: int32 = g(ask)
    return a + g(other)

fn build(n: int32) -> int32 & {Choice}:
    return twice(apply) + n
""",
    "two effectful calls in one return": """
fn build(n: int32) -> int32 & {Choice}:
    return ask() + other()
""",
    "two requests in one sum": """
fn build(n: int32) -> int32 & {Choice}:
    return perform Choice.pick('a') + perform Choice.pick('b') + n
""",
}


@pytest.mark.e2e
@pytest.mark.parametrize("name", VALUE_CASES)
def test_native_frames_call_function_values_like_the_reference(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    source = PICK + ASK + VALUE_CASES[name] + TWICE
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


@pytest.mark.e2e
@pytest.mark.parametrize("called", [True, False])
def test_native_frames_handle_a_callable_parameter(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, called: bool
) -> None:
    main = "    print(run(ask))\n    print(run(other))\n" if called else "    print(1)\n"
    source = (
        PICK
        + ASK
        + """
fn run(f: Callable[int32] & {Choice}) -> int32:
    return handle f():
        effect Choice.pick(label):
            let a: int32 = resume 1
            let b: int32 = resume 2
            return a * 100 + b

fn main() -> None:
"""
        + main
    )
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


def test_native_frames_run_a_local_function_passed_as_a_value(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = (
        PICK
        + ASK
        + """
fn build(n: int32) -> int32 & {Choice}:
    fn inner() -> int32 & {Choice}:
        return ask() + n
    return apply(inner)
"""
        + TWICE
    )
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


SPLIT_CASES = {
    # Each environment of two suspending operations has its own header slot.
    "two different operations": """
fn build(n: int32) -> int32 & {Choice, Flag}:
    let p: int32 = perform Choice.pick('a')
    let q: int32 = perform Flag.ask('b')
    return p * 10 + q + n
""",
    # A shape lowering would call `other` without the handler of `pick`.
    "request then call after a loop": """
fn build(n: int32) -> int32 & {Choice, Flag}:
    for i in 0..n:
        print(i)
    return perform Choice.pick('a') * 10 + other()
""",
    # The first argument of `inc` is held while `other` suspends.
    "nested calls as arguments": """
fn build(n: int32) -> int32 & {Choice, Flag}:
    return two(inc(other()), perform Flag.ask('b')) + n
""",
}

SPLIT_PROGRAM = """
effect Flag:
    fn ask(label: string) -> int32:
        ...

fn other() -> int32 & {{Choice}}:
    return perform Choice.pick('other')

fn inc(x: int32) -> int32:
    return x + 1

fn two(x: int32, y: int32) -> int32:
    return x * 10 + y
{build}
fn main() -> None:
    let found: int32 = handle build(3):
        effect Choice.pick(label):
            let a: int32 = resume 1
            let b: int32 = resume 2
            print(label)
            return a * 100 + b
        effect Flag.ask(label):
            let a: int32 = resume 3
            let b: int32 = resume 4
            print(label)
            return a * 100 + b
    print(found)
"""


@pytest.mark.e2e
@pytest.mark.parametrize("name", SPLIT_CASES)
def test_native_frames_answer_every_request_of_a_computation(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    source = PICK + SPLIT_PROGRAM.format(build=SPLIT_CASES[name])
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


VALUE_TYPES = """type Picker = Callable[int32] & {Choice}
type Op = Callable[int32, int32] & {Choice}
"""

LAMBDA_CASES = {
    # Issue #812: the variable changes from a local function to a lambda.
    "written over a local function": """
fn build(n: int32) -> int32 & {Choice}:
    fn first() -> int32 & {Choice}:
        return perform Choice.pick('a')
    let f: Picker = first
    f := lambda -> int32 & {Choice} => perform Choice.pick('b')
    return f() + n
""",
    "bound once with a capture": """
fn build(n: int32) -> int32 & {Choice}:
    let label: string = `n {n}`
    let f: Picker = lambda -> int32 & {Choice} => perform Choice.pick(label)
    print(label)
    return f() + n
""",
    "written over a lambda, with a parameter": """
fn build(n: int32) -> int32 & {Choice}:
    let label: string = `n {n}`
    let f: Callable[int32, int32] & {Choice} = lambda x: int32 -> int32 & {Choice} => perform Choice.pick(`{x}`)
    f := lambda x: int32 -> int32 & {Choice} => x + perform Choice.pick(label)
    return f(5)
""",
}


@pytest.mark.e2e
@pytest.mark.parametrize("name", LAMBDA_CASES)
def test_native_frames_run_a_lambda_held_by_a_variable(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    source = PICK + "type Picker = Callable[int32] & {Choice}\n" + LAMBDA_CASES[name] + TWICE
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


# Issue #812: values that the writes of one function do not name. A frame picks
# them by their function pointer when the call runs.
ELSEWHERE_CASES = {
    "passed as an argument": """
fn run(f: Picker) -> int32 & {Choice}:
    let x: int32 = f()
    return x + f()

fn build(n: int32) -> int32 & {Choice}:
    let label: string = `n {n}`
    return run(lambda -> int32 & {Choice} => perform Choice.pick(label)) + n
""",
    "handled by the function that takes it": """
fn run(f: Picker) -> int32:
    return handle f():
        effect Choice.pick(label):
            let a: int32 = resume 1
            let b: int32 = resume 2
            return a * 100 + b

fn build(n: int32) -> int32 & {Choice}:
    return run(lambda -> int32 & {Choice} => perform Choice.pick('z')) + perform Choice.pick('q') + n
""",
    "returned by a function": """
fn make(label: string) -> Picker:
    return lambda -> int32 & {Choice} => perform Choice.pick(label)

fn named(label: string) -> Picker:
    fn inner() -> int32 & {Choice}:
        print(`in {label}`)
        return perform Choice.pick(label)
    return inner

fn build(n: int32) -> int32 & {Choice}:
    let f: Picker = make(`make {n}`)
    let g: Picker = named(`named {n}`)
    print(n)
    return f() + g()
""",
    "a list element": """
fn build(n: int32) -> int32 & {Choice}:
    let label: string = `n {n}`
    let items: list[Picker] = [lambda -> int32 & {Choice} => perform Choice.pick(label)]
    fn other() -> int32 & {Choice}:
        return perform Choice.pick('other')
    items.append(other)
    let total: int32 = 0
    for f in items:
        total := total * 10 + f()
    let g: Picker = items.get(1)
    return total + g()
""",
    "a lambda and a named function through one parameter": """
fn named(x: int32) -> int32 & {Choice}:
    return x + perform Choice.pick('named')

fn apply(f: Op, x: int32) -> int32 & {Choice}:
    return f(x) + perform Choice.pick('after')

fn build(n: int32) -> int32 & {Choice}:
    let a: int32 = apply(named, n)
    let label: string = `l {n}`
    return apply(lambda y: int32 -> int32 & {Choice} => y + perform Choice.pick(label), a)
""",
    "a local function declared later in the loop": """
fn build(n: int32) -> int32 & {Choice}:
    fn first() -> int32 & {Choice}:
        return perform Choice.pick('first')
    let f: Picker = first
    let total: int32 = 0
    for i in 0..n:
        total := total * 10 + f()
        fn second() -> int32 & {Choice}:
            return perform Choice.pick(`second {i}`)
        f := second
    return total
""",
    "a lambda written later in the loop": """
fn build(n: int32) -> int32 & {Choice}:
    fn first() -> int32 & {Choice}:
        return perform Choice.pick('first')
    let f: Picker = first
    let total: int32 = 0
    for i in 0..n:
        total := total * 10 + f()
        f := lambda -> int32 & {Choice} => perform Choice.pick(`lambda {i}`)
    return total
""",
    "a method value, a field and a global": """
class Acc:
    total: int32 = 5

    fn ask(self) -> int32 & {Choice}:
        return self.total + perform Choice.pick('ask')

class Holder:
    f: Picker

    fn new(self, f: Picker):
        self.f = f

let shared: Picker = lambda -> int32 & {Choice} => perform Choice.pick('global')

fn run(f: Picker) -> int32 & {Choice}:
    return f()

fn build(n: int32) -> int32 & {Choice}:
    let acc = Acc()
    let held = Holder(lambda -> int32 & {Choice} => perform Choice.pick(`held {n}`))
    let g: Picker = held.f
    return run(acc.ask) + run(g) + shared() + n
""",
    "lambdas that call captured lambdas": """
fn apply(f: Op, x: int32) -> int32 & {Choice}:
    return f(x)

fn compose(f: Op, g: Op) -> Op:
    return lambda x: int32 -> int32 & {Choice} => f(g(x)) + perform Choice.pick('c')

fn build(n: int32) -> int32 & {Choice}:
    let a: Op = lambda x: int32 -> int32 & {Choice} => x % 7 + perform Choice.pick('a') % 7
    return apply(compose(a, a), n) % 10
""",
    "text, no result and a recursive local": """
fn shout(x: string) -> string & {Choice}:
    return `{x}!{perform Choice.pick(x)}`

fn say(f: Callable[string, None] & {Choice}) -> None & {Choice}:
    f('first')

fn log(x: string) -> None & {Choice}:
    print(`{x} {perform Choice.pick(x)}`)

fn apply(f: Op, x: int32) -> int32 & {Choice}:
    return f(x)

fn build(n: int32) -> int32 & {Choice}:
    let suffix: string = `s{n}`
    let items: list[Callable[string, string] & {Choice}] = [shout]
    items.append(lambda x: string -> string & {Choice} => `{x}{suffix}{perform Choice.pick(suffix)}`)
    let text: string = 'a'
    for f in items:
        text := f(text)
    print(text)
    say(log)
    fn down(x: int32) -> int32 & {Choice}:
        if x == 0:
            return 0
        return perform Choice.pick(suffix) + down(x - 1)
    return apply(down, 2)
""",
}


ONCE = """
fn main() -> None:
    let found: int32 = handle build(3):
        effect Choice.pick(label):
            print(label)
            let a: int32 = resume 1
            return a
    print(found)
"""


@pytest.mark.e2e
@pytest.mark.parametrize("name", ELSEWHERE_CASES)
def test_native_frames_run_a_function_value_from_elsewhere(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    # Two answers for each of many requests would overflow the total.
    main = ONCE if name == "text, no result and a recursive local" else TWICE
    source = PICK + VALUE_TYPES + ELSEWHERE_CASES[name] + main
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


@pytest.mark.e2e
def test_native_frames_release_a_discarded_function_value_call(
    native_codegen: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = PICK + VALUE_TYPES + DISCARDED
    expected = reference_output(tmp_path, source)
    monkeypatch.setenv("SIGIL_STANDALONE_E2E", str(native_codegen))
    run_with_asan(tmp_path, source, expected)


DISCARDED = """
fn run(f: Picker, tag: string) -> int32 & {Choice}:
    let kept: list[string] = [tag, `t {tag}`]
    try:
        let v: int32 = f()
        print(kept)
        return v
    finally:
        print(`closed {tag}`)

fn build() -> int32 & {Choice}:
    let s: string = 'go'
    let a: int32 = run(lambda -> int32 & {Choice} => perform Choice.pick(s), 'one')
    let stop: string = 'stop'
    return a + run(lambda -> int32 & {Choice} => perform Choice.pick(stop), 'two')

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            print(label)
            if label == 'stop':
                return -1
            let a: int32 = resume 1
            return a * 100
    print(found)
"""


# No frame can run these. The compiler refuses the call that might reach them.
UNFRAMED = {
    "precondition": """
fn checked() -> int32 & {Choice}:
    requires 1 > 0
    return perform Choice.pick('checked')

fn run(f: Picker) -> int32 & {Choice}:
    return f()

fn build(n: int32) -> int32 & {Choice}:
    return run(checked)
""",
    "lambda of a generic function": """
fn make[T](x: T) -> Picker:
    return lambda -> int32 & {Choice} => perform Choice.pick(`{x}`)

fn run(f: Picker) -> int32 & {Choice}:
    return f()

fn build(n: int32) -> int32 & {Choice}:
    return run(make(n))
""",
}


@pytest.mark.e2e
@pytest.mark.parametrize("name", UNFRAMED)
def test_native_frames_refuse_a_function_value_without_a_frame(native_codegen: Path, tmp_path: Path, name: str) -> None:
    program = tmp_path / "unframed.sl"
    program.write_text(PICK + VALUE_TYPES + UNFRAMED[name] + TWICE)
    finished = subprocess.run([native_codegen, "build", program], capture_output=True, text=True, timeout=120)
    assert finished.returncode != 0
    assert "issue #812" in finished.stdout + finished.stderr
