"""C3 constructor defaults across multiple effectful bases."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_pure_selected_c3_method_keeps_each_base_dispatch_abi(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: pure base calls keep their ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

class Left:
    fn other(self) -> int32:
        return 4

    fn read(self) -> string:
        return 'pure'

class Right:
    fn read(self) -> string & {Choice}:
        return perform Choice.read()

class Both(Left, Right):
    value: int32 = 1

fn main() -> None:
    let left: Left = Both()
    print(left.other())
    let direct: string = left.read()
    print(direct)
    let right: Right = Both()
    let result: string = handle right.read():
        effect Choice.read() => resume 'effect'
    print(result)
    let both: Both = Both()
    let concrete: string = both.read()
    print(concrete)
""",
        "4\npure\npure\npure\n",
    )


def test_c3_effectful_vtable_dispatches_across_modules(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: base dispatch crosses module boundaries.
    (tmp_path / "bases.sl").write_text("""effect Choice:
    fn read() -> string:
        ...

export Choice
export class Left:
    pub fn other(self) -> int32:
        return 4

    pub fn read(self) -> string:
        return 'pure'

export class Right:
    pub fn read(self) -> string & {Choice}:
        return perform Choice.read()
""")
    (tmp_path / "derived.sl").write_text("""from bases import Left, Right

export class Both(Left, Right):
    value: int32 = 1
""")
    result = run_program(
        tmp_path,
        """from bases import Choice, Left, Right
from derived import Both

fn main() -> None:
    let left: Left = Both()
    print(left.other())
    let direct: string = left.read()
    print(direct)
    let right: Right = Both()
    let value: string = handle right.read():
        effect Choice.read() => resume 'effect'
    print(value)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "4\npure\npure\n"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("fn new() & {Choice}:\n        super()", "first\nsecond\nthird\n3\n3\n"),
        ("fn new() & {Choice}:\n        super(right=7)", "first\nsecond\n3\n7\n"),
        ("label: string = 'owned'", "first\nsecond\nthird\n3\n3\n"),
    ],
)
@pytest.mark.parametrize("right_effectful", [False, True])
@pytest.mark.parametrize("base_receiver", ["", "self, "])
def test_c3_effectful_defaults_run_once_in_owner_order(
    tmp_path: Path, body: str, expected: str, right_effectful: bool, base_receiver: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

class Root:
    value: int32 = 0

    fn new(root: int32 = perform Choice.second()):
        self.value := root

class Base(Root):
    fn new(BASE_RECEIVERbase: int32 = perform Choice.first()) & {Choice}:
        super()
        self.value := self.value + base

class Right:
    marker: int32 = 0

    fn new(right: int32 = perform Choice.third()) RIGHT_EFFECT:
        self.marker := right

class Child(Base, Right):
    CHILD_BODY

fn main() -> None:
    let child: Child = handle Child():
        effect Choice.first():
            print('first')
            return resume 1
        effect Choice.second():
            print('second')
            return resume 2
        effect Choice.third():
            print('third')
            return resume 3
    print(child.value)
    print(child.marker)
""".replace("CHILD_BODY", body)
        .replace("RIGHT_EFFECT", "& {Choice}" if right_effectful else "")
        .replace("BASE_RECEIVER", base_receiver),
        expected,
    )


def test_c3_multishot_defaults_share_allocated_child(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

class Root:
    value: int32 = 0

    fn new(root: int32 = perform Choice.second()):
        self.value := root

class Base(Root):
    fn new(base: int32 = perform Choice.first()) & {Choice}:
        super()
        self.value := self.value + base

class Right:
    marker: int32 = 0

    fn new(right: int32 = perform Choice.third()):
        self.marker := right

class Child(Base, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let child: Child = handle Child():
        effect Choice.first():
            let first: Child = resume 1
            let second: Child = resume 2
            print(first.value)
            return second
        effect Choice.second() => resume 3
        effect Choice.third() => resume 4
    print(child.value)
    print(child.marker)
""",
        "5\n5\n4\n",
    )


@pytest.mark.parametrize("receiver", ["", "self"])
def test_c3_later_base_constructor_can_suspend(tmp_path: Path, receiver: str) -> None:
    # docs/examples/04-expert/20-effects.sl: each C3 constructor may suspend.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    left: int32 = 0

    fn new():
        print('left')
        self.left := 1

class Right:
    right: int32 = 0

    fn new(RECEIVER) & {Choice}:
        print('right')
        self.right := perform Choice.pick()

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.left)
    print(result.right)
""".replace("RECEIVER", receiver),
        "left\nright\n1\n7\n",
    )


def test_c3_later_base_constructor_multishot_shares_instance(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: resumed constructor frames share the object.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    left: int32 = 0

    fn new():
        self.left := 1

class Right:
    right: int32 = 0

    fn new() & {Choice}:
        self.right := perform Choice.pick()

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick():
            let first: Both = resume 7
            let second: Both = resume 9
            print(first.right)
            return second
    print(result.left)
    print(result.right)
""",
        "9\n1\n9\n",
    )


@pytest.mark.parametrize(("arguments", "expected"), [("", "9\n"), ("right=5", "12\n")])
def test_c3_later_effectful_constructor_uses_parameters(tmp_path: Path, arguments: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: C3 constructor arguments survive suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(right: int32 = 2) & {Choice}:
        self.value := perform Choice.pick() + right

class Both(Left, Right):
    fn new() & {Choice}:
        super(ARGUMENTS)

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.value)
""".replace("ARGUMENTS", arguments),
        f"left\n{expected}",
    )


@pytest.mark.parametrize(("argument", "expected"), [("2", "9"), ("-1", "0")])
def test_c3_later_constructor_suspends_in_conditional(tmp_path: Path, argument: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: effectful constructor control flow composes with C3.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(amount: int32 = 2) & {Choice}:
        if amount > 0:
            self.value := perform Choice.pick() + amount
        else:
            self.value := 0

class Both(Left, Right):
    fn new() & {Choice}:
        super(amount=ARGUMENT)

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.value)
""".replace("ARGUMENT", argument),
        f"left\n{expected}\n",
    )


def test_c3_later_constructor_suspends_in_loop(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: C3 constructor loops retain continuations.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new() & {Choice}:
        let count: int32 = 0
        loop count < 2:
            let picked: int32 = perform Choice.pick()
            self.value := self.value + picked
            count := count + 1

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 3
    print(result.value)
""",
        "left\n6\n",
    )


@pytest.mark.parametrize(("amount", "expected"), [(1, "7"), (2, "2")])
def test_c3_later_constructor_suspends_in_match(tmp_path: Path, amount: int, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: match arms retain constructor parameters.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(amount: int32 = 1) & {Choice}:
        match amount:
            1 => self.value := perform Choice.pick()
            _ => self.value := amount

class Both(Left, Right):
    fn new() & {Choice}:
        super(amount=AMOUNT)

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.value)
""".replace("AMOUNT", str(amount)),
        f"left\n{expected}\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "3"), ("Err('bad')", "9")])
def test_c3_later_constructor_matches_suspended_result(tmp_path: Path, answer: str, expected: str) -> None:
    # docs/examples/04-expert/20b-effects-result-catch.sl: constructors inspect suspended results.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new() & {Choice}:
        let picked: Result[int32, string] = perform Choice.pick()
        match picked:
            Ok(value) => self.value := value + 1
            _ => self.value := 9

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume ANSWER
    print(result.value)
""".replace("ANSWER", answer),
        f"left\n{expected}\n",
    )


@pytest.mark.parametrize(("allowed", "expected"), [("true", "7"), ("false", "2")])
def test_c3_later_constructor_suspends_in_guarded_match(tmp_path: Path, allowed: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: guards and match arms preserve C3 continuation state.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn allow() -> bool:
        ...
    fn pick() -> int32:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new() & {Choice}:
        match 1:
            1 if perform Choice.allow() => self.value := perform Choice.pick()
            _ => self.value := 2

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.allow() => resume ALLOWED
        effect Choice.pick() => resume 7
    print(result.value)
""".replace("ALLOWED", allowed),
        f"left\n{expected}\n",
    )


@pytest.mark.parametrize(("allowed", "expected"), [("true", "owned"), ("false", "fallback")])
def test_c3_guarded_match_retains_managed_subject(tmp_path: Path, allowed: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: managed match bindings survive guarded suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn allow() -> bool:
        ...
    fn read(value: string) -> string:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: string = 'initial'

    fn new(label: string = 'owned') & {Choice}:
        match label:
            item if perform Choice.allow() => self.value := perform Choice.read(item)
            _ => self.value := 'fallback'

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.allow() => resume ALLOWED
        effect Choice.read(value) => resume value
    print(result.value)
""".replace("ALLOWED", allowed),
        f"left\n{expected}\n",
    )


@pytest.mark.parametrize(("amount", "expected"), [(1, "7"), (2, "2")])
def test_c3_pure_match_guard_selects_suspending_arm(tmp_path: Path, amount: int, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: pure guards preserve staged effectful arms.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(amount: int32 = 1) & {Choice}:
        match amount:
            value if value == 1 => self.value := perform Choice.pick()
            _ => self.value := amount

class Both(Left, Right):
    fn new() & {Choice}:
        super(amount=AMOUNT)

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.value)
""".replace("AMOUNT", str(amount)),
        f"left\n{expected}\n",
    )


def test_c3_later_constructor_runs_finally_across_suspension(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: constructor cleanup follows every frame.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new() & {Choice}:
        try:
            self.value := perform Choice.pick()
        finally:
            print('cleanup')

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.value)
""",
        "left\ncleanup\ncleanup\n7\n",
    )


@pytest.mark.parametrize(("arguments", "expected"), [("", "default\nbody\n9\n"), ("right=5", "body\n12\n")])
def test_c3_later_effectful_constructor_default_and_body_suspend(tmp_path: Path, arguments: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: omitted defaults precede constructor bodies.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn default() -> int32:
        ...
    fn pick() -> int32:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(right: int32 = perform Choice.default()) & {Choice}:
        self.value := perform Choice.pick() + right

class Both(Left, Right):
    fn new() & {Choice}:
        super(ARGUMENTS)

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.default():
            print('default')
            return resume 2
        effect Choice.pick():
            print('body')
            return resume 7
    print(result.value)
""".replace("ARGUMENTS", arguments),
        f"left\n{expected}",
    )


@pytest.mark.parametrize("arguments", ["", "right=5"])
@pytest.mark.parametrize(
    ("default", "omitted_result"),
    [("perform Choice.default() + 1", 10), ("get_default() + 1", 10), ("get_default()", 9)],
)
def test_c3_later_constructor_composes_effectful_default(
    tmp_path: Path, arguments: str, default: str, omitted_result: int
) -> None:
    # docs/examples/04-expert/20-effects.sl: composite defaults suspend only when omitted.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn default() -> int32:
        ...
    fn pick() -> int32:
        ...

fn get_default() -> int32 & {Choice}:
    return perform Choice.default()

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(right: int32 = DEFAULT) & {Choice}:
        self.value := perform Choice.pick() + right

class Both(Left, Right):
    fn new() & {Choice}:
        super(ARGUMENTS)

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.default():
            print('default')
            return resume 2
        effect Choice.pick():
            print('body')
            return resume 7
    print(result.value)
""".replace("ARGUMENTS", arguments).replace("DEFAULT", default),
        f"left\ndefault\nbody\n{omitted_result}\n" if not arguments else "left\nbody\n12\n",
    )


@pytest.mark.parametrize(("default", "expected"), [("perform Choice.pick() + 1", 8), ("read()", 7)])
@pytest.mark.parametrize("annotation", [" & {Choice}", ""])
def test_c3_first_base_composes_effectful_default(tmp_path: Path, default: str, expected: int, annotation: str) -> None:
    # docs/examples/04-expert/20-effects.sl: first base defaults may contain suspended expressions.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn read() -> int32 & {Choice}:
    return perform Choice.pick()

class Left:
    value: int32 = 0

    fn new(left: int32 = DEFAULT)ANNOTATION:
        self.value := left

class Right:
    other: int32 = 2

    fn new():
        print('right')

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.value)
""".replace("DEFAULT", default).replace("ANNOTATION", annotation),
        f"right\n{expected}\n",
    )


@pytest.mark.parametrize(("arguments", "expected"), [("", "default\n8\n"), ("right=5", "5\n")])
@pytest.mark.parametrize("default", ["perform Choice.pick() + 1", "read() + 1"])
def test_c3_later_pure_constructor_composes_effectful_default(
    tmp_path: Path, arguments: str, expected: str, default: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: omitted defaults suspend separately from pure bodies.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn read() -> int32 & {Choice}:
    return perform Choice.pick()

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(right: int32 = DEFAULT):
        self.value := right

class Both(Left, Right):
    fn new() & {Choice}:
        super(ARGUMENTS)

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick():
            print('default')
            return resume 7
    print(result.value)
""".replace("ARGUMENTS", arguments).replace("DEFAULT", default),
        f"left\n{expected}",
    )


@pytest.mark.parametrize(
    ("second_default", "arguments", "expected"),
    [
        ("perform Choice.pick()", "", "first\nsecond\nright\n9\n"),
        ("first + perform Choice.pick()", "", "first\nsecond\nright\n11\n"),
        ("first + perform Choice.pick()", "first=5", "second\nright\n17\n"),
    ],
)
def test_c3_pure_constructor_defaults_keep_parameter_order(
    tmp_path: Path, second_default: str, arguments: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: defaults run in declaration order, including pure calls.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn first_default() -> int32:
    print('first')
    return 2

class Left:
    value: int32 = 0

    fn new(first: int32 = first_default(), second: int32 = SECOND_DEFAULT):
        self.value := first + second

class Right:
    fn new():
        print('right')

class Both(Left, Right):
    fn new() & {Choice}:
        super(ARGUMENTS)

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick():
            print('second')
            return resume 7
    print(result.value)
""".replace("SECOND_DEFAULT", second_default).replace("ARGUMENTS", arguments),
        expected,
    )


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [("", "left\nfirst\nsecond\n11\n"), ("first=5", "left\nsecond\n17\n")],
)
def test_c3_later_pure_constructor_default_uses_prior_parameter(tmp_path: Path, arguments: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: later owners retain earlier default parameters.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn first_default() -> int32:
    print('first')
    return 2

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(first: int32 = first_default(), second: int32 = first + perform Choice.pick()):
        self.value := first + second

class Both(Left, Right):
    fn new() & {Choice}:
        super(ARGUMENTS)

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick():
            print('second')
            return resume 7
    print(result.value)
""".replace("ARGUMENTS", arguments),
        expected,
    )


@pytest.mark.parametrize("later", [False, True])
@pytest.mark.parametrize(("body", "expected"), [("value", 10), ("box.amount + value", 13)])
def test_c3_default_uses_prior_class_member(tmp_path: Path, later: bool, body: str, expected: int) -> None:
    # docs/examples/04-expert/20-effects.sl: defaults retain member access through suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    amount: int32 = 3

class Left:
    LEFT_FIELD
    LEFT_BODY

class Right:
    RIGHT_FIELD
    RIGHT_BODY

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.value)
""".replace("    LEFT_FIELD\n", "" if later else "    value: int32 = 0\n")
        .replace("    RIGHT_FIELD\n", "    value: int32 = 0\n" if later else "")
        .replace(
            "LEFT_BODY",
            "fn new():\n        print('left')"
            if later
            else "fn new(box: Box = Box(), value: int32 = box.amount + perform Choice.pick()):\n"
            f"        self.value := {body}",
        )
        .replace(
            "RIGHT_BODY",
            "fn new(box: Box = Box(), value: int32 = box.amount + perform Choice.pick()):\n"
            f"        self.value := {body}"
            if later
            else "fn new():\n        print('right')",
        ),
        f"{'left' if later else 'right'}\n{expected}\n",
    )


@pytest.mark.parametrize(
    ("default_access", "body_access"),
    [("box.inner.amount", "box.inner.amount + value"), ("box.inner.get()", "box.inner.get(value)")],
)
def test_c3_later_constructor_uses_nested_member_on_prepared_parameter(
    tmp_path: Path, default_access: str, body_access: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: prepared receivers preserve nested member access.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Inner:
    amount: int32 = 3

    fn get(self, offset: int32 = 0) -> int32:
        return self.amount + offset

class Box:
    inner: Inner = Inner()

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(box: Box = Box(), value: int32 = DEFAULT_ACCESS + perform Choice.pick()):
        self.value := BODY_ACCESS

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.value)
""".replace("DEFAULT_ACCESS", default_access).replace("BODY_ACCESS", body_access),
        "left\n13\n",
    )


def test_c3_later_constructor_uses_method_on_prepared_parameter(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: prepared receivers keep method dispatch.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    amount: int32 = 3

    fn get(self, offset: int32 = 0) -> int32:
        return self.amount + offset

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(box: Box = Box(), value: int32 = box.get() + perform Choice.pick()):
        self.value := box.get(value)

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.value)
""",
        "left\n13\n",
    )


def test_c3_pure_constructor_managed_default_survives_multishot(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: cloned frames retain earlier managed defaults.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    label: string = 'initial'
    value: int32 = 0

    fn new(label: string = input(), value: int32 = perform Choice.pick()):
        self.label := label
        self.value := value

class Right:
    fn new():
        print('right')

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick():
            let first: Both = resume 1
            let second: Both = resume 2
            print(first.label)
            return second
    print(result.label)
    print(result.value)
""",
        "right\nright\nowned\nowned\n2\n",
        input_data="owned\n",
    )


def test_c3_managed_default_is_available_to_suspending_default(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: later defaults can read a retained managed parameter.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    label: string = 'initial'
    value: int32 = 0

    fn new(label: string = input(), value: int32 = int32(len(label)) + perform Choice.pick()):
        self.label := label
        self.value := value

class Right:
    fn new():
        print('right')

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick():
            let first: Both = resume 1
            let second: Both = resume 2
            print(first.label)
            return second
    print(result.label)
    print(result.value)
""",
        "right\nright\nowned\nowned\n7\n",
        input_data="owned\n",
    )


def test_c3_later_pure_constructor_managed_default_survives_multishot(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: later owner defaults survive cloned frames.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Left:
    fn new():
        print('left')

class Right:
    label: string = 'initial'
    value: int32 = 0

    fn new(label: string = input(), value: int32 = perform Choice.pick()):
        self.label := label
        self.value := value

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick():
            let first: Both = resume 1
            let second: Both = resume 2
            print(first.label)
            return second
    print(result.label)
    print(result.value)
""",
        "left\nowned\nowned\n2\n",
        input_data="owned\n",
    )


def test_c3_later_constructor_stages_supplied_effectful_argument(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: explicit super arguments run once in source order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn argument() -> int32:
        ...
    fn pick() -> int32:
        ...

class Left:
    fn new():
        print('left')

class Right:
    value: int32 = 0

    fn new(right: int32 = 2) & {Choice}:
        self.value := perform Choice.pick() + right

class Both(Left, Right):
    fn new() & {Choice}:
        super(right=perform Choice.argument())

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.argument():
            print('argument')
            return resume 3
        effect Choice.pick():
            print('body')
            return resume 7
    print(result.value)
""",
        "argument\nleft\nbody\n10\n",
    )


def test_c3_super_arguments_suspend_in_source_order(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: named arguments evaluate in source order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn left() -> int32:
        ...
    fn right() -> int32:
        ...
    fn body() -> int32:
        ...

class Left:
    left: int32 = 0

    fn new(left: int32):
        self.left := left

class Right:
    right: int32 = 0

    fn new(right: int32) & {Choice}:
        self.right := perform Choice.body() + right

class Both(Left, Right):
    fn new() & {Choice}:
        super(right=perform Choice.right(), left=perform Choice.left())

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.left():
            print('left arg')
            return resume 2
        effect Choice.right():
            print('right arg')
            return resume 3
        effect Choice.body():
            print('body')
            return resume 7
    print(result.left)
    print(result.right)
""",
        "right arg\nleft arg\nbody\n2\n10\n",
    )


def test_c3_effectful_base_bodies_keep_owner_order(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: C3 owners run in order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Left:
    left: int32 = 0

    fn new() & {Choice}:
        self.left := perform Choice.first()

class Right:
    right: int32 = 0

    fn new() & {Choice}:
        self.right := perform Choice.second()

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.first():
            print('left')
            return resume 1
        effect Choice.second():
            print('right')
            return resume 2
    print(result.left)
    print(result.right)
""",
        "left\nright\n1\n2\n",
    )


def test_c3_explicit_super_suspends_before_returning_to_base(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: super resumes before remaining base body.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Root:
    fn new():
        print('root')

class Left(Root):
    left: int32 = 0

    fn new() & {Choice}:
        super()
        self.left := perform Choice.first()

class Right(Root):
    right: int32 = 0

    fn new() & {Choice}:
        self.right := perform Choice.second()

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.first():
            print('left')
            return resume 1
        effect Choice.second():
            print('right')
            return resume 2
    print(result.left)
    print(result.right)
""",
        "right\nroot\nleft\n1\n2\n",
    )


def test_c3_later_effectful_base_can_call_super(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: later C3 owners may call super before suspending.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Root:
    fn new():
        print('root')

class Left(Root):
    fn new():
        print('left')

class Right(Root):
    value: int32 = 0

    fn new() & {Choice}:
        super()
        self.value := perform Choice.pick()

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick():
            print('right')
            return resume 7
    print(result.value)
""",
        "left\nroot\nright\n7\n",
    )


@pytest.mark.parametrize(
    ("argument", "handler", "expected"),
    [
        ("amount + 1", "effect Choice.offset() => resume 8", "left\n4\n10\n"),
        ("perform Choice.offset()", "effect Choice.offset() => resume 8", "left\n8\n10\n"),
    ],
)
def test_c3_later_effectful_base_passes_super_argument(
    tmp_path: Path, argument: str, handler: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: later super arguments bind before the remaining C3 chain.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn offset() -> int32:
        ...

class Root:
    root: int32 = 0

    fn new(root: int32 = 0):
        self.root := root

class Left(Root):
    fn new():
        print('left')

class Right(Root):
    value: int32 = 0

    fn new(amount: int32 = 3) & {Choice}:
        super(root=ARGUMENT)
        self.value := perform Choice.pick() + amount

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
        HANDLER
    print(result.root)
    print(result.value)
""".replace("ARGUMENT", argument).replace("        HANDLER\n", f"        {handler}\n" if handler else ""),
        expected,
    )


@pytest.mark.parametrize(
    ("root_parameter", "super_arguments", "root_output", "right_result"),
    [
        ("", "", "root", 5),
        ("root: int32 = 3", "root=5", "5", 5),
    ],
)
def test_c3_explicit_super_passes_later_constructor_default(
    tmp_path: Path, root_parameter: str, super_arguments: str, root_output: str, right_result: int
) -> None:
    # docs/examples/04-expert/20-effects.sl: C3 super composes effectful defaults and bodies.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Root:
    fn new(ROOT_PARAMETER):
        ROOT_PRINT

class Left(Root):
    left: int32 = 0

    fn new() & {Choice}:
        super(SUPER_ARGUMENTS)
        self.left := perform Choice.first()

class Right(Root):
    right: int32 = 0

    fn new(value: int32 = 3) & {Choice}:
        self.right := perform Choice.second() + value

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.first():
            print('left')
            return resume 1
        effect Choice.second():
            print('right')
            return resume 2
    print(result.left)
    print(result.right)
""".replace("ROOT_PARAMETER", root_parameter)
        .replace("ROOT_PRINT", "print(root)" if root_parameter else "print('root')")
        .replace("SUPER_ARGUMENTS", super_arguments),
        f"right\n{root_output}\nleft\n1\n{right_result}\n",
    )


def test_c3_first_base_super_argument_can_suspend(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested super arguments suspend before later owners.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn argument() -> int32:
        ...
    fn pick() -> int32:
        ...

class Root:
    root: int32 = 0

    fn new(value: int32 = 3):
        self.root := value
        print('root')

class Left(Root):
    fn new() & {Choice}:
        super(value=perform Choice.argument())
        print('left')

class Right(Root):
    value: int32 = 0

    fn new() & {Choice}:
        self.value := perform Choice.pick()

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.argument():
            print('argument')
            return resume 4
        effect Choice.pick():
            print('pick')
            return resume 7
    print(result.value)
    print(result.root)
""",
        "argument\npick\nroot\nleft\n7\n4\n",
    )


def test_c3_a_super_value_goes_to_the_first_parameter_of_its_name(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: the order of the built class decides, as without effects.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Root:
    root: int32 = 0
    fn new(amount: int32 = 1):
        self.root := amount

class Left(Root):
    value: int32 = 0
    fn new() & {Choice}:
        super(amount=4)
        self.value := perform Choice.pick()

class Right(Root):
    other: int32 = 0
    fn new(amount: int32 = 3):
        self.other := amount

class Both(Left, Right):
    fn new() & {Choice}:
        let unused: int32 = 0

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.other)
    print(result.value)
    print(result.root)
""",
        "4\n7\n1\n",
    )


def test_c3_inherited_super_named_pool_is_supported(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: named pools retain source indices.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Root:
    fn new():
        let unused: int32 = 0

class Left(Root):
    value: int32 = 0
    fn new() & {Choice}:
        super()
        self.value := perform Choice.pick()

class Right(Root):
    other: int32 = 0
    fn new(other: int32 = 3):
        self.other := other

class Both(Left, Right):
    fn new() & {Choice}:
        super(other=5)

class Leaf(Both):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Leaf = handle Leaf():
        effect Choice.pick() => resume 7
    print(result.other)
    print(result.value)
""",
        "5\n7\n",
    )


def test_c3_inherited_super_ignores_unrelated_sibling_parameters(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: inherited super belongs to its lexical parent.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Root:
    fn new():
        let unused: int32 = 0

class Left(Root):
    value: int32 = 0
    fn new() & {Choice}:
        super()
        self.value := perform Choice.pick()

class Right(Root):
    other: int32 = 0
    fn new(other: int32 = 3):
        self.other := other

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.pick() => resume 7
    print(result.other)
    print(result.value)
""",
        "3\n7\n",
    )


def test_inlined_super_suspending_named_arguments_keep_source_order(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: named super arguments run in source order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Root:
    value: int32 = 0
    fn new(first: int32, second: int32):
        self.value := first * 10 + second

class Middle(Root):
    fn new() & {Choice}:
        super(second=perform Choice.second(), first=perform Choice.first())

class Leaf(Middle):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Leaf = handle Leaf():
        effect Choice.first():
            print('first')
            return resume 4
        effect Choice.second():
            print('second')
            return resume 5
    print(result.value)
""",
        "second\nfirst\n45\n",
    )


def test_c3_first_base_super_arguments_follow_source_order(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested super arguments run once in source order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn pick() -> int32:
        ...

class Root:
    value: int32 = 0

    fn new(first: int32 = 1, second: int32 = 2):
        self.value := first * 10 + second

class Left(Root):
    fn new() & {Choice}:
        super(second=perform Choice.second(), first=perform Choice.first())
        print('left')

class Right(Root):
    other: int32 = 0

    fn new() & {Choice}:
        self.other := perform Choice.pick()

class Both(Left, Right):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Both = handle Both():
        effect Choice.first():
            print('first')
            return resume 4
        effect Choice.second():
            print('second')
            return resume 5
        effect Choice.pick():
            print('pick')
            return resume 7
    print(result.value)
    print(result.other)
""",
        "second\nfirst\npick\nleft\n45\n7\n",
    )


def test_handler_loop_preserves_borrowed_derived_class_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

class Child(Base):
    fn new(value: int32):
        super(value)

fn choose() -> Child & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Child(picked)

fn main() -> None:
    let ready: Child = Child(7)
    let result: Child = handle choose():
        effect Choice.pick():
            for n in 1..3:
                resume n
            return ready
    print(result.value)
""",
        "7\n",
    )


def test_handler_loop_preserves_borrowed_branch_result(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a borrowed branch result survives the handler loop.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

class Child(Base):
    fn new(value: int32):
        super(value)

fn choose(ready: Child) -> Child & {Choice}:
    perform Choice.pick()
    return ready

fn main() -> None:
    let ready: Child = Child(7)
    let result: Child = handle choose(ready):
        effect Choice.pick():
            for n in 1..3:
                resume n
            return ready
    print(result.value)
""",
        "7\n",
    )


def test_forwarded_handler_releases_discarded_derived_class_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

class Child(Base):
    fn new(value: int32):
        super(value)

fn choose() -> Child & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return Child(first + second)

fn route(callback: Callable[Child] & {Choice}) -> Child & {Choice}:
    return handle callback():
        effect Choice.first():
            let first: Child = resume 1
            let second: Child = resume 2
            return second

fn main() -> None:
    let result: Child = handle route(choose):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 3
    print(result.value)
""",
        "5\n",
    )


def test_handler_clause_aborts_with_outer_performed_derived_class(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Base:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

class Child(Base):
    fn new(value: int32):
        super(value)

effect Choice:
    fn first() -> int32:
        ...
    fn second() -> Child:
        ...

fn choose() -> Child & {Choice}:
    let picked: int32 = perform Choice.first()
    return Child(picked)

fn route(callback: Callable[Child] & {Choice}) -> Child & {Choice}:
    return handle callback():
        effect Choice.first():
            abort perform Choice.second()

fn main() -> None:
    let result: Child = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume Child(7)
    print(result.value)
""",
        "7\n",
    )


def test_handler_clause_resumes_with_borrowed_derived_class(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Base:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

class Child(Base):
    fn new(value: int32):
        super(value)

effect Choice:
    fn pick() -> Child:
        ...

fn choose() -> Child & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let ready: Child = Child(7)
    let result: Child = handle choose():
        effect Choice.pick() => resume ready
    print(result.value)
""",
        "7\n",
    )
