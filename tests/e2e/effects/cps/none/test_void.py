"""Native CPS execution for operations returning None."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_none_resume_operand_runs_before_continuation(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: resume evaluates its operand before resumption.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal() -> None:
        ...

fn leaf() -> int32 & {Choice}:
    perform Choice.signal()
    print('continued')
    return 42

fn forward() -> int32 & {Choice}:
    let result: int32 = leaf()
    return result

fn main() -> None:
    let result: int32 = handle forward():
        effect Choice.signal() => resume print('operand')
    print(result)
""",
        "operand\ncontinued\n42\n",
    )


def test_none_tail_forwarding_preserves_suspension(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: None tail calls propagate effect outcomes.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal() -> None:
        ...

fn leaf() -> None & {Choice}:
    perform Choice.signal()
    print('continued')

fn forward() -> None & {Choice}:
    return leaf()

fn main() -> None:
    handle forward():
        effect Choice.signal():
            print('handler')
            return resume None
""",
        "handler\ncontinued\n",
    )


def test_none_handler_handles_repeated_suspension(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: handlers remain installed after resume.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal() -> None:
        ...

fn leaf() -> None & {Choice}:
    perform Choice.signal()
    print('middle')
    perform Choice.signal()
    print('end')

fn main() -> None:
    handle leaf():
        effect Choice.signal() => resume None
""",
        "middle\nend\n",
    )


def test_none_operation_between_value_stages_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn log(value: int32) -> None:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    perform Choice.log(picked)
    return picked + 1

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.log(value) => resume None
    print(result)
""",
        "5\n",
    )


def test_partial_handler_resumes_none_operation_between_clones(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn log(value: int32) -> None:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first()
        perform Choice.log(first)
        return first + 1
    finally:
        print('cleanup')

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 99
        effect Choice.log(value) => resume None
    print(result)
""",
        # The outer resume copies the request that `first` holds too, so its `finally` runs twice more.
        "cleanup\n" * 7 + "5\n",
    )


def test_dynamic_cps_resumes_none_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal() -> None:
        ...

fn choose() -> None & {Choice}:
    return perform Choice.signal()

fn factory(callback: Callable[None] & {Choice}) -> (Callable[None] & {Choice}):
    let alias: Callable[None] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[None] & {Choice} = factory(choose)
    handle operation():
        effect Choice.signal() => resume None
    print(1)
""",
        "1\n",
    )


def test_dynamic_cps_clones_none_operation_for_each_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal() -> None:
        ...

fn choose() -> None & {Choice}:
    return perform Choice.signal()

fn factory(callback: Callable[None] & {Choice}) -> (Callable[None] & {Choice}):
    let alias: Callable[None] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[None] & {Choice} = factory(choose)
    handle operation():
        effect Choice.signal():
            resume None
            print(1)
            resume None
            print(2)
            return None
    print(3)
""",
        "1\n2\n3\n",
    )


def test_dynamic_cps_runs_none_suffix_once_per_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal() -> None:
        ...

fn choose() -> None & {Choice}:
    perform Choice.signal()
    print(9)
    return None

fn factory(callback: Callable[None] & {Choice}) -> (Callable[None] & {Choice}):
    let alias: Callable[None] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[None] & {Choice} = factory(choose)
    handle operation():
        effect Choice.signal():
            resume None
            resume None
            return None
    print(1)
""",
        "9\n9\n1\n",
    )


def test_dynamic_cps_none_operation_retains_managed_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal(text: string) -> None:
        ...

fn choose(label: string) -> None & {Choice}:
    return perform Choice.signal(label)

fn factory(callback: Callable[string, None] & {Choice}) -> (Callable[string, None] & {Choice}):
    let alias: Callable[string, None] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string, None] & {Choice} = factory(choose)
    handle operation(label):
        effect Choice.signal(text):
            print(text)
            return resume None
    print(label)
""",
        "owned\nowned\n",
    )


def test_dynamic_cps_none_operation_retains_list_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal(values: list[int32]) -> None:
        ...

fn choose(values: list[int32]) -> None & {Choice}:
    return perform Choice.signal(values)

fn factory(callback: Callable[list[int32], None] & {Choice}) -> (Callable[list[int32], None] & {Choice}):
    let alias: Callable[list[int32], None] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let shared: list[int32] = [1]
    let operation: Callable[list[int32], None] & {Choice} = factory(choose)
    handle operation(shared):
        effect Choice.signal(values):
            print(len(values))
            return resume None
    print(len(shared))
""",
        "1\n1\n",
    )


def test_a_match_without_a_value_runs_the_effects_of_its_arms(tmp_path: Path) -> None:
    # docs/examples/04-expert/20d-effect-clauses.sl: as the operand of `handle`, a returned value or a binding.
    run_with_asan(
        tmp_path,
        """class Log:
    pub lines: list[string] = []
    fn add(self, s: string) -> None:
        self.lines.append(s)
effect Ask:
    fn ask(s: string) -> string:
        ...
    fn tell(s: string) -> None:
        ...
fn say(s: string) -> None:
    print(`say {s}`)
fn chosen(n: int32, log: Log) -> None & {Ask}:
    return match n:
        1 => print(perform Ask.ask('a'))
        2 => perform Ask.tell('b')
        3 => log.add(perform Ask.ask('c'))
        4 if (perform Ask.ask('d')) == 'd4' => say('guard')
        k if k > 5 => match k:
            6 => say(perform Ask.ask('six'))
            _ => print(`many {k}`)
        _ => say('other')
fn subject(log: Log) -> None & {Ask}:
    return match perform Ask.ask('s'):
        's0' => log.add(perform Ask.ask('t'))
        's1' => print('one')
        _ => perform Ask.tell('u')
fn bound(n: int32) -> None & {Ask}:
    let done = match n:
        1 => print(perform Ask.ask('v'))
        _ => say('w')
    perform Ask.tell('done')
fn run(n: int32, log: Log) -> None:
    handle chosen(n, log):
        effect Ask.ask(s) => resume `{s}{n}`
        effect Ask.tell(s) => resume print(`told {s}{n}`)
fn ask(n: int32, log: Log) -> None:
    handle subject(log):
        effect Ask.ask(s) => resume `{s}{n}`
        effect Ask.tell(s) => resume print(`told {s}{n}`)
fn main() -> None:
    let log = Log()
    for n in 1..8:
        run(n, log)
        handle (match n:
            1 => print(perform Ask.ask('p'))
            2 => perform Ask.tell('q')
            3 => log.add(perform Ask.ask('r'))
            _ => say(`x{n}`)
        ):
            effect Ask.ask(s) => resume `{s}{n}`
            effect Ask.tell(s) => resume say(s)
    handle (match 1:
        1 => print(perform Ask.ask('stop'))
        _ => print('never')
    ):
        effect Ask.ask(s) => abort say('aborted')
        effect Ask.tell(s) => resume None
    for n in 0..3:
        ask(n, log)
    handle bound(1):
        effect Ask.ask(s) => resume `{s}!`
        effect Ask.tell(s) => resume print(s)
    print(log.lines)
""",
        "a1\n"
        "p1\n"
        "told b2\n"
        "say q\n"
        "say guard\n"
        "say x4\n"
        "say other\n"
        "say x5\n"
        "say six6\n"
        "say x6\n"
        "many 7\n"
        "say x7\n"
        "say aborted\n"
        "one\n"
        "told u2\n"
        "v!\n"
        "done\n"
        "[c3, r3, t0]\n",
    )
