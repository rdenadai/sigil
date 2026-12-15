"""Stack bounded effect loops with pure calls."""

from pathlib import Path

import pytest

from src.codegen.expressions.effects.cps import RuntimeCPSCodegenMixin
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue
from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_dispatch_traverses_conditions_and_parameter_defaults() -> None:
    condition = ASTNode(ASTType.PERFORM_EXPRESSION, ("Choice", "ready"))
    default = ASTNode(ASTType.PERFORM_EXPRESSION, ("Choice", "pick"))
    nested = ASTNode(ASTType.IF_STATEMENT, {"condition": [condition]})
    declaration = ASTNode(
        ASTType.FUNCTION_DECLARATION,
        ASTFunctionDeclaration("choose", [ASTTypeValue("value", None, default=default)], None),
        [nested],
    )

    nodes = list(RuntimeCPSCodegenMixin()._cps_dispatch_nodes(declaration))
    assert condition in nodes
    assert default in nodes


def test_nonterminal_resume_with_unhandled_if_condition(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: propagated operations preserve clause suffixes.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn ready() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let selected: int32 = perform Choice.pick()
    if perform Choice.ready():
        return selected
    return 0

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.pick():
            let value: int32 = resume 1
            return value + 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.ready() => resume true
        effect Choice.pick() => resume 0
    print(result)
""",
        "2\n",
    )


def test_terminal_resume_with_effectful_argument_uses_staging(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: resume arguments can perform another operation.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            return resume perform Choice.second()

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.second() => resume 10
        effect Choice.first() => resume 0
    print(result)
""",
        "12\n",
    )


def test_bound_resume_with_effectful_argument_uses_staging(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: resumed results return to their clause.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = resume perform Choice.second()
            return value + 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.second() => resume 10
        effect Choice.first() => resume 0
    print(result)
""",
        "13\n",
    )


def test_nested_bound_resume_with_effectful_argument(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested clauses can suspend before resume.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            if true:
                let value: int32 = resume perform Choice.second()
                return value + 1
            return 0

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.second() => resume 10
        effect Choice.first() => resume 0
    print(result)
""",
        "13\n",
    )


def test_doubly_nested_bound_resume_with_effectful_argument(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested branch continuations retain their suffix.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            if true:
                if true:
                    let value: int32 = resume perform Choice.second()
                    return value + 1
            return 0

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.second() => resume 10
        effect Choice.first() => resume 0
    print(result)
""",
        "13\n",
    )


@pytest.mark.parametrize(
    ("condition", "expected"),
    [("true", "once\nouter:outer:value:3\nouter:outer:value:2\n"), ("false", "outer:skipped\n")],
)
def test_nested_bound_resume_scope_and_multishot(tmp_path: Path, condition: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: branch-local values survive cloned continuations.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn mark() -> int32:
    print('once')
    return 2

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.first()
    return `value:{picked}`

fn route(label: string, take: bool) -> string & {Choice}:
    return handle choose():
        effect Choice.first():
            if take:
                let branch: string = label
                let value: string = resume perform Choice.second(mark())
                return `{label}:{branch}:{value}`
            return `{label}:skipped`

fn main() -> None:
    let label: string = input()
    let result: string = handle route(label, CONDITION):
        effect Choice.second(value):
            let left: string = resume value
            let right: string = resume value + 1
            print(right)
            return left
        effect Choice.first() => resume 0
    print(result)
""".replace("CONDITION", condition),
        expected,
        input_data="outer\n",
    )


def test_nested_bound_resume_restores_shadowed_scope(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: branch locals do not escape their scope.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route(label: string) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            if true:
                let label: string = 'inner'
                let value: int32 = resume perform Choice.second()
                print(label)
                print(value)
            print(label)
            return 0

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(label):
        effect Choice.second() => resume 10
        effect Choice.first() => resume 0
    print(result)
""",
        "inner\n12\nouter\n0\n",
        input_data="outer\n",
    )


def test_nested_shadowed_managed_scope_multishot_and_cleanup(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: cloned branches preserve lexical values and cleanup.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.first() + 2
    finally:
        print('cleanup')

fn route(text: string) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let label: string = `outer:{text}`
            if true:
                if true:
                    let label: string = `inner:{text}`
                    let value: int32 = resume perform Choice.second()
                    print(label)
                    print(value)
            print(label)
            return 7

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(text):
        effect Choice.second():
            let left: int32 = resume 10
            let right: int32 = resume 20
            return left + right
        effect Choice.first() => resume 0
    print(result)
""",
        "cleanup\ninner:data\n12\nouter:data\ncleanup\ncleanup\ninner:data\n22\nouter:data\ncleanup\ncleanup\n14\n",
        input_data="data\n",
    )


@pytest.mark.parametrize(("condition", "expected"), [("true", "inner:value:10\n"), ("false", "skipped\n")])
def test_nested_branch_input_before_bound_resume(tmp_path: Path, condition: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: blocking input precedes a suspended resume.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.first()
    return `value:{picked}`

fn route() -> string & {Choice, Blocking}:
    return handle choose():
        effect Choice.first():
            if CONDITION:
                let label: string = input()
                let value: string = resume perform Choice.second()
                return `{label}:{value}`
            return 'skipped'

fn main() -> None:
    let result: string = handle route():
        effect Choice.second() => resume 10
        effect Choice.first() => resume 0
    print(result)
""".replace("CONDITION", condition),
        expected,
        input_data="inner\n",
    )


def test_clause_input_before_bound_resume(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: Blocking bindings are synchronous in staged clauses.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.first()
    return `value:{picked}`

fn route() -> string & {Choice, Blocking}:
    return handle choose():
        effect Choice.first():
            let label: string = input()
            let value: string = resume perform Choice.second()
            return `{label}:{value}`

fn main() -> None:
    let result: string = handle route():
        effect Choice.second() => resume 10
        effect Choice.first() => resume 0
    print(result)
""",
        "top:value:10\n",
        input_data="top\n",
    )


def test_nested_branch_input_scope_and_multishot(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: input before suspension runs once, after it once per resume.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route(label: string) -> int32 & {Choice, Blocking}:
    return handle choose():
        effect Choice.first():
            if true:
                let label: string = input()
                let value: int32 = resume perform Choice.second()
                let after: string = input()
                print(label)
                print(after)
                print(value)
            print(label)
            return 7

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(label):
        effect Choice.second():
            let left: int32 = resume 10
            let right: int32 = resume 20
            return left + right
        effect Choice.first() => resume 0
    print(result)
""",
        "inner\none\n12\nouter\ninner\ntwo\n22\nouter\n14\n",
        input_data="outer\ninner\none\ntwo\n",
    )


def test_nested_branch_input_with_continuation_cleanup(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: suspended frames run finally cleanup.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.first() + 2
    finally:
        print('cleanup')

fn route() -> int32 & {Choice, Blocking}:
    return handle choose():
        effect Choice.first():
            if true:
                let label: string = input()
                let value: int32 = resume perform Choice.second()
                print(label)
                return value + 1
            return 0

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.second() => resume 10
        effect Choice.first() => resume 0
    print(result)
""",
        "cleanup\nowned\ncleanup\ncleanup\n13\n",
        input_data="owned\n",
    )


def test_bound_resume_argument_evaluated_once_across_multishot(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: outer resumes clone the suspended clause.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn mark() -> int32:
    print('once')
    return 7

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = resume perform Choice.second(mark())
            return value + 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.second(value):
            let left: int32 = resume value
            let right: int32 = resume value + 1
            return left + right
        effect Choice.first() => resume 0
    print(result)
""",
        "once\n21\n",
    )


def test_bound_resume_argument_preserves_owned_values_across_multishot(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: cloned clauses retain managed captures.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.first()
    return `value:{picked}`

fn route(label: string) -> string & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: string = resume perform Choice.second()
            return `{label}:{value}`

fn main() -> None:
    let label: string = input()
    let result: string = handle route(label):
        effect Choice.second():
            let left: string = resume 2
            let right: string = resume 3
            print(right)
            return left
        effect Choice.first() => resume 0
    print(result)
""",
        "owned:value:3\nowned:value:2\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize("iterations", [2, 50000])
def test_long_stateful_handler_preserves_finally(tmp_path: Path, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: each abandoned frame runs cleanup.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    try:
        let total: int32 = 0
        for item in 0..ITERATIONS:
            let selected: int32 = perform Choice.pick()
            total := total + selected
        return total
    finally:
        print('cleanup')

fn main() -> None:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            count := count + 1
            return resume 1
    print(count)
    print(result)
""".replace("ITERATIONS", str(iterations)),
        "cleanup\n" * (iterations + 1) + f"{iterations}\n{iterations}\n",
    )


@pytest.mark.parametrize("iterations", [2, 5000, 50000])
def test_nonterminal_resume_preserves_handler_state(tmp_path: Path, iterations: int) -> None:
    # docs/examples/04-expert/20-effects.sl: resumed results return to their clause.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..ITERATIONS:
        let selected: int32 = perform Choice.pick()
        total := total + selected
    return total

fn route() -> int32 & {Choice}:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            count := count + 1
            let value: int32 = resume 1
            return value + 1
    print(count)
    return result + perform Choice.other()

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other() => resume 0
        effect Choice.pick() => resume 1
    print(result)
""".replace("ITERATIONS", str(iterations)),
        f"{iterations}\n{iterations * 2}\n",
    )


def test_nonterminal_and_terminal_clauses_share_iterative_dispatch(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: each clause resumes its own result.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..20000:
        total := total + perform Choice.pick()
        total := total + perform Choice.other()
    return total

fn route() -> int32 & {Choice}:
    let result: int32 = handle choose():
        effect Choice.pick():
            let value: int32 = resume 1
            return value + 2
        effect Choice.other() => resume 1
    return result + perform Choice.other()

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other() => resume 0
        effect Choice.pick() => resume 0
    print(result)
""",
        "80000\n",
    )


def test_long_effectful_loop_with_pure_call_and_stateful_handler(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: pure calls do not force recursive dispatch.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

fn identity(value: int32) -> int32:
    return value

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..50000:
        let selected: int32 = perform Choice.pick()
        total := total + identity(selected)
    return total

fn route() -> int32 & {Choice}:
    let count: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            count := count + 1
            return resume 1
    print(result)
    print(count)
    return perform Choice.other()

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other() => resume 7
        effect Choice.pick() => resume 1
    print(result)
""",
        "50000\n50000\n7\n",
    )


def test_effectful_rendering_returns_through_the_suspended_clause(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: an implicit to_string call can leave the handler.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

class Tag:
    fn to_string(self) -> string & {Choice}:
        let value: int32 = perform Choice.other()
        return `tag:{value}`

fn choose(tag: Tag) -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    let text: string = `{tag}`
    return first + second

fn route() -> int32 & {Choice}:
    let tag: Tag = Tag()
    return handle choose(tag):
        effect Choice.pick():
            let value: int32 = resume 1
            return value + 10

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.other() => resume 5
        effect Choice.pick() => resume 100
    print(result)
""",
        "22\n",
    )
