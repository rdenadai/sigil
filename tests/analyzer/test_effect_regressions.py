from pathlib import Path

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.analyzer.types import FunctionType, STRING
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import ASTNode, ASTType, Parser


def analyze(source: str):
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_lambda_cannot_capture_handler_at_creation() -> None:
    source = """effect E:
    fn op() -> int32:
        ...

fn main() -> None:
    let callback: Callable[int32] = handle lambda -> int32 => perform E.op():
        effect E.op() => resume 1
    print(callback())
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Unhandled effect 'E'" in str(item) for item in error.value.exceptions)


def test_default_discharges_locally_handled_effect() -> None:
    analyze("""effect E:
    fn op() -> int32:
        ...

fn choose(value: int32 = handle perform E.op():
    effect E.op() => resume 1
) -> int32:
    return value

fn main() -> None:
    print(choose())
""")


def test_forward_call_cannot_hide_effectful_default() -> None:
    source = """effect IO:
    fn read() -> string:
        ...

fn caller() -> string:
    return ask()

fn ask(text: string = read()) -> string:
    return text

fn read() -> string & {IO}:
    return perform IO.read()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Unhandled effect 'IO'" in str(item) for item in error.value.exceptions)


def test_forward_callable_cannot_hide_blocking_default_through_alias() -> None:
    source = """fn main() -> None:
    let safe: Callable[string] = caller

fn caller() -> string:
    let alias: Callable[string, string] = ask
    return alias()

fn ask(text: string = input()) -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    diagnostics = [str(item) for item in error.value.exceptions]
    assert any("Blocking" in item for item in diagnostics), diagnostics


def test_safe_member_call_does_not_infer_effects_from_unrelated_function() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: optional calls resolve their receiver.
    analyze("""fn describe() -> string:
    return input()
class Item:
    fn describe(self) -> string:
        return 'item'
fn render(item: Option[Item]) -> Option[string]:
    return item?.describe()
fn main() -> None:
    let pure: Callable[Option[Item], Option[string]] = render
""")


def test_safe_member_call_infers_effects_from_method() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: optional calls retain method effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""class Item:
    fn describe(self) -> string:
        return input()
fn render(item: Option[Item]) -> Option[string]:
    return item?.describe()
fn main() -> None:
    let pure: Callable[Option[Item], Option[string]] = render
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("arguments", ["...('first', 'ready')", "...(), 'first', 'ready'"])
def test_spread_arguments_supply_blocking_defaults(arguments: str) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: supplied defaults are not evaluated.
    analyze(f"""fn ask(first: string, second: string = input()) -> string:
    return second
fn caller() -> string:
    return ask({arguments})
fn main() -> None:
    let pure: Callable[string] = caller
""")


def test_record_spread_supplies_blocking_default() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: record spread supplies all fields.
    analyze("""record Config:
    name: string = input()
fn caller(base: Config) -> Config:
    return Config { ...base }
fn main() -> None:
    let pure: Callable[Config, Config] = caller
""")


def test_empty_spread_does_not_supply_blocking_default() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: empty spread supplies no arguments.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn ask(first: string = input()) -> string:
    return first
fn caller() -> string:
    return ask(...())
fn main() -> None:
    let pure: Callable[string] = caller
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_tuple_parameter_spread_supplies_blocking_default() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: fixed tuple spreads supply their full arity.
    analyze("""fn ask(first: string, second: string = input()) -> string:
    return second
fn caller(pair: tuple[string, string]) -> string:
    return ask(...pair)
fn main() -> None:
    let pure: Callable[tuple[string, string], string] = caller
""")


def test_short_tuple_parameter_spread_keeps_blocking_default() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: an omitted default still executes.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn ask(first: string, second: string = input()) -> string:
    return second
fn caller(pair: tuple[string]) -> string:
    return ask(...pair)
fn main() -> None:
    let pure: Callable[tuple[string], string] = caller
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_local_tuple_spread_supplies_blocking_default() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: local fixed tuple spreads supply each argument.
    analyze("""fn ask(first: string, second: string = input()) -> string:
    return second
fn caller() -> string:
    let pair = ('first', 'ready')
    return ask(...pair)
fn main() -> None:
    let pure: Callable[string] = caller
""")


@pytest.mark.parametrize("argument", ["...pair()", "...(true ? pair() : ('first', 'ready'))", "...provider.pair()"])
def test_tuple_result_spread_supplies_blocking_default(argument: str) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: call spread skips supplied defaults.
    analyze(f"""fn ask(first: string, second: string = input()) -> string:
    return second
fn pair() -> tuple[string, string]:
    return ('first', 'ready')
class Provider:
    pub fn pair(self) -> tuple[string, string]:
        return pair()
fn caller() -> string:
    let provider = Provider()
    return ask({argument})
fn main() -> None:
    let pure: Callable[string] = caller
""")


@pytest.mark.parametrize(
    "argument,raises",
    [("...(1, 2)", False), ("...pair()", False), ("...(optional_pair() ?? (1, 2))", False), ("...(), 1", True)],
)
def test_forward_default_counts_spread_arity_for_user_effect(argument: str, raises: bool) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: an empty spread supplies no arguments.
    source = f"""effect Choice:
    fn pick() -> int32:
        ...
fn caller() -> int32:
    return outer()
fn outer(x: int32 = leaf({argument})) -> int32:
    return x
fn leaf(x: int32, y: int32 = perform Choice.pick()) -> int32:
    return y
fn pair() -> tuple[int32, int32]:
    return (1, 2)
fn optional_pair() -> Option[tuple[int32, int32]]:
    return pair()
"""
    if raises:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("Unhandled effect 'Choice' at line 5" in str(item) for item in error.value.exceptions)
    else:
        analyze(source)


def test_forward_callable_remains_pure_when_alias_supplies_default() -> None:
    result = analyze("""fn main() -> None:
    let safe: Callable[string] = caller

fn caller() -> string:
    let alias: Callable[string, string] = ask
    return alias('ready')

fn ask(text: string = input()) -> string:
    return text
""")
    assert not result["symbols"]["caller"].type.effects


def test_forward_callable_cannot_hide_blocking_alias_inside_branch() -> None:
    source = """fn main() -> None:
    let safe: Callable[string] = caller

fn caller() -> string:
    if true:
        let alias: Callable[string, string] = ask
        return alias()
    else:
        return 'ready'

fn ask(text: string = input()) -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    diagnostics = [str(item) for item in error.value.exceptions]
    assert any("Blocking" in item for item in diagnostics), diagnostics


@pytest.mark.parametrize(
    "body",
    [
        "try:\n        let alias: Callable[string, string] = ask\n        return alias()\n    finally:\n        print('done')",
        "for index in 0..1:\n        let alias: Callable[string, string] = ask\n        let ignored: string = alias()\n    return 'ready'",
    ],
)
def test_forward_callable_cannot_hide_blocking_alias_in_scoped_block(body: str) -> None:
    source = """fn main() -> None:
    let safe: Callable[string] = caller

fn caller() -> string:
    BODY

fn ask(text: string = input()) -> string:
    return text
""".replace("BODY", body)
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_scoped_callable_shadow_does_not_replace_outer_alias() -> None:
    result = analyze("""fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let alias: Callable[string, string] = ask
    if true:
        let alias: Callable[string, string] = safe
        print(alias())
    return alias('ready')

fn ask(text: string = input()) -> string:
    return text

fn safe(text: string = 'safe') -> string:
    return text
""")
    assert not result["symbols"]["caller"].type.effects


def test_forward_callable_tracks_alias_changes_across_loop_iterations() -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let first: Callable[string, string] = ask
    let second: Callable[string, string] = safe
    let third: Callable[string, string] = safe
    for index in 0..2:
        third := second
        second := first
        let ignored: string = third()
    return 'ready'

fn ask(text: string = input()) -> string:
    return text

fn safe(text: string = 'safe') -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_alias_in_repeated_loop_condition() -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let probe: Callable[string, string] = safe
    loop probe() == 'go':
        probe := ask
    return 'done'

fn safe(text: string = 'go') -> string:
    return text

fn ask(text: string = input()) -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_nested_loop_cache_tracks_outer_alias_updates() -> None:
    # docs/examples/04-expert/20-effects.sl: repeated loop calls keep inferred effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let probe: Callable[string] = safe
    loop false:
        loop false:
            let ignored: string = probe()
        probe := ask
    return 'done'

fn safe() -> string:
    return 'safe'

fn ask() -> string:
    return input()
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_alias_assigned_in_finally() -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let probe: Callable[string, string] = safe
    try:
        print('ok')
    finally:
        probe := ask
    return probe()

fn safe(text: string = 'go') -> string:
    return text

fn ask(text: string = input()) -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_transitive_local_defaults() -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    fn readtext(text: string = input()) -> string:
        return text
    fn inner(value: string = readtext()) -> string:
        return value
    return inner()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_pure_default_callable_parameter_shadows_blocking_builtin() -> None:
    result = analyze("""fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    return choose(safe)

fn choose(input: Callable[string], text: string = input()) -> string:
    return text

fn safe() -> string:
    return 'ok'
""")
    assert not result["symbols"]["caller"].type.effects


def test_pure_default_callable_parameter_shadows_effectful_global() -> None:
    analyze("""effect IO:
    fn get() -> string:
        ...

fn caller() -> string:
    return choose(safe)

fn choose(read: Callable[string], text: string = read()) -> string:
    return text

fn read() -> string & {IO}:
    return perform IO.get()

fn safe() -> string:
    return 'ok'
""")


@pytest.mark.parametrize(
    "body", ["return inner()", "let alias: Callable[string] & {Blocking} = inner\n    return alias()"]
)
def test_forward_callable_cannot_hide_blocking_local_function(body: str) -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    fn inner() -> string:
        return input()
    BODY
""".replace("BODY", body)
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    diagnostics = [str(item) for item in error.value.exceptions]
    assert any("Blocking" in item for item in diagnostics), diagnostics


def test_forward_callable_tracks_blocking_parameter_of_local_function() -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    fn inner(callback: Callable[string] & {Blocking}) -> string:
        return callback()
    return inner(input)
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_local_function_inside_branch() -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    if true:
        fn inner() -> string:
            return input()
        return inner()
    else:
        return 'ready'
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_alias_captured_by_local_function() -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let alias: Callable[string, string] = ask
    fn inner() -> string:
        return alias()
    return inner()

fn ask(text: string = input()) -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_unused_blocking_local_function_does_not_affect_caller() -> None:
    result = analyze("""fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    fn inner() -> string:
        return input()
    return 'ready'
""")
    assert not result["symbols"]["caller"].type.effects


def test_forward_callable_tracks_alias_inside_handler_clause() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let pure: Callable[int32] = caller

fn caller() -> int32:
    return handle perform Choice.pick():
        effect Choice.pick():
            let alias: Callable[string, string] = ask
            let ignored: string = alias()
            return resume 1

fn ask(text: string = input()) -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_alias_assigned_by_handler_clause() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let alias: Callable[string, string] = safe
    let result: int32 = handle perform Choice.pick():
        effect Choice.pick():
            alias := ask
            return resume 1
    return alias()

fn safe(text: string = 'safe') -> string:
    return text

fn ask(text: string = input()) -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_ternary_alias() -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let probe: Callable[string, string] = true ? ask : safe
    return probe()

fn safe(text: string = 'safe') -> string:
    return text

fn ask(text: string = input()) -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("declaration", "invocation"),
    [
        ("let probe: Callable[string] & {Blocking} = lambda -> string & {Blocking} => input()", "probe()"),
        ("let probe = lambda -> string => input()", "probe()"),
        ("let probe: Callable[string, string] = match 1:\n        1 => ask\n        _ => safe", "probe()"),
        (
            "let probe: Callable[string, string] = handle ask:\n        effect Choice.pick() => resume 1",
            "probe()",
        ),
    ],
)
def test_forward_callable_tracks_composed_callable_values(declaration: str, invocation: str) -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    DECLARATION
    return INVOCATION

fn safe(text: string = 'safe') -> string:
    return text

fn ask(text: string = input()) -> string:
    return text
""".replace("DECLARATION", declaration).replace("INVOCATION", invocation)
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_effectful_factory_result() -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let callback: Callable[string] & {Blocking} = make()
    return callback()

fn make() -> (Callable[string] & {Blocking}):
    return input
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_blocking_method_call() -> None:
    source = """class Reader:
    fn read(self) -> string:
        return input()

fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let reader: Reader = Reader()
    return reader.read()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_method_on_class_parameter() -> None:
    source = """class Reader:
    fn read(self) -> string:
        return input()

fn main() -> None:
    let pure: Callable[Reader, string] = caller

fn caller(reader: Reader) -> string:
    return reader.read()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_default_tracks_blocking_method_call() -> None:
    source = """class Reader:
    fn read(self) -> string:
        return input()

fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let reader: Reader = Reader()
    return choose(reader)

fn choose(reader: Reader, text: string = reader.read()) -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_blocking_class_initializer() -> None:
    source = """class Reader:
    text: string = input()

fn main() -> None:
    let pure: Callable[Reader] = caller

fn caller() -> Reader:
    return Reader()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_transitive_class_initializer() -> None:
    source = """class Reader:
    text: string = load()

fn main() -> None:
    let pure: Callable[Reader] = caller

fn caller() -> Reader:
    return Reader()

fn load() -> string:
    return input()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_method_on_factory_result() -> None:
    source = """class Reader:
    fn read(self) -> string:
        return input()

fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let reader: Reader = make()
    return reader.read()

fn make() -> Reader:
    return Reader()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_method_on_generic_factory_result() -> None:
    source = """class Reader:
    fn read(self) -> string:
        return input()

fn identity[T](value: T) -> T:
    return value

fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let reader: Reader = identity(Reader())
    return reader.read()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_method_through_class_field() -> None:
    source = """class Reader:
    fn read(self) -> string:
        return input()

class Holder:
    reader: Reader = Reader()
    fn read(self) -> string:
        return self.reader.read()

fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let holder: Holder = Holder()
    return holder.read()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("constructor", ["", "    fn new():\n        super()\n"])
def test_forward_callable_tracks_inherited_blocking_constructor(constructor: str) -> None:
    source = """class Parent:
    fn new(text: string = input()):
        print(text)

class Child(Parent):
    value: int32 = 1
CONSTRUCTOR
fn main() -> None:
    let pure: Callable[Child] = caller

fn caller() -> Child:
    return Child()
""".replace("CONSTRUCTOR", constructor)
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_skips_supplied_parent_constructor_default() -> None:
    result = analyze("""class Parent:
    fn new(text: string = input()):
        print(text)

class Child(Parent):
    fn new():
        super('ready')

fn main() -> None:
    let pure: Callable[Child] = caller

fn caller() -> Child:
    return Child()
""")
    assert not result["symbols"]["caller"].type.effects


@pytest.mark.parametrize("argument", ["", "text='ready'"])
def test_forward_callable_checks_all_c3_constructor_defaults(argument: str) -> None:
    source = """class Left:
    fn new():
        print('left')

class Right:
    fn new(text: string = input()):
        print(text)

class Child(Left, Right):
    fn new():
        super(ARGUMENT)

fn main() -> None:
    let pure: Callable[Child] = caller

fn caller() -> Child:
    return Child()
""".replace("ARGUMENT", argument)
    if argument:
        assert not analyze(source)["symbols"]["caller"].type.effects
    else:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_method_default_with_explicit_argument_does_not_add_user_effect() -> None:
    analyze("""effect IO:
    fn read() -> string:
        ...

class Reader:
    fn read(self, text: string = perform IO.read()) -> string:
        return text

fn main() -> None:
    let reader: Reader = Reader()
    print(choose(reader))

fn choose(reader: Reader, text: string = reader.read('ok')) -> string:
    return text
""")


def test_forward_callable_checks_implicit_c3_constructor_chain() -> None:
    source = """class Left:
    fn new():
        print('left')

class Right:
    fn new(text: string = input()):
        print(text)

class Child(Left, Right):
    value: int32 = 1

fn main() -> None:
    let pure: Callable[Child] = caller

fn caller() -> Child:
    return Child()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_tracks_implicit_super_in_own_constructor() -> None:
    source = """class Parent:
    fn new(text: string = input()):
        print(text)

class Child(Parent):
    fn new():
        print('child')

fn main() -> None:
    let pure: Callable[Child] = caller

fn caller() -> Child:
    return Child()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(("argument", "blocking"), [("", True), ("'ready'", False)])
def test_forward_callable_tracks_constructor_default(argument: str, blocking: bool) -> None:
    source = """class Reader:
    text: string
    fn new(text: string = input()):
        self.text = text

fn main() -> None:
    let pure: Callable[Reader] = caller

fn caller() -> Reader:
    return Reader(ARGUMENT)
""".replace("ARGUMENT", argument)
    if blocking:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("Blocking" in str(item) for item in error.value.exceptions)
    else:
        assert not analyze(source)["symbols"]["caller"].type.effects


def test_forward_callable_allows_pure_method_call() -> None:
    result = analyze("""class Reader:
    fn read(self) -> string:
        return 'ready'

fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let reader: Reader = Reader()
    return reader.read()
""")
    assert not result["symbols"]["caller"].type.effects


@pytest.mark.parametrize(("argument", "blocking"), [("", True), ("'ready'", False)])
def test_forward_callable_tracks_omitted_method_default(argument: str, blocking: bool) -> None:
    source = """class Reader:
    fn read(self, text: string = input()) -> string:
        return text

fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let reader: Reader = Reader()
    return reader.read(ARGUMENT)
""".replace("ARGUMENT", argument)
    if blocking:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("Blocking" in str(item) for item in error.value.exceptions)
    else:
        assert not analyze(source)["symbols"]["caller"].type.effects


def test_unused_blocking_lambda_does_not_affect_caller() -> None:
    result = analyze("""fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let unused = lambda -> string => input()
    return 'ready'
""")
    assert not result["symbols"]["caller"].type.effects


def test_ternary_alias_with_explicit_argument_stays_pure() -> None:
    result = analyze("""fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let probe: Callable[string, string] = true ? ask : safe
    return probe('ready')

fn safe(text: string = 'safe') -> string:
    return text

fn ask(text: string = input()) -> string:
    return text
""")
    assert not result["symbols"]["caller"].type.effects


@pytest.mark.parametrize(("argument", "blocking"), [("", True), ("'ready'", False)])
def test_local_function_default_contributes_only_when_omitted(argument: str, blocking: bool) -> None:
    source = """fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    fn inner(text: string = input()) -> string:
        return text
    return inner(ARGUMENT)
""".replace("ARGUMENT", argument)
    if blocking:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("Blocking" in str(item) for item in error.value.exceptions)
    else:
        assert not analyze(source)["symbols"]["caller"].type.effects


def test_forward_call_tracks_transitive_effectful_defaults() -> None:
    source = """effect IO:
    fn read() -> string:
        ...

fn caller() -> string:
    return first()

fn first(value: string = second()) -> string:
    return value

fn second(value: string = read()) -> string:
    return value

fn read() -> string & {IO}:
    return perform IO.read()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Unhandled effect 'IO'" in str(item) for item in error.value.exceptions)


def test_default_discharges_locally_handled_effectful_call() -> None:
    analyze("""effect E:
    fn op() -> int32:
        ...

fn read() -> int32 & {E}:
    return perform E.op()

fn choose(value: int32 = handle read():
    effect E.op() => resume 1
) -> int32:
    return value

fn main() -> None:
    print(choose())
""")


def test_default_preserves_effect_performed_by_handler_clause() -> None:
    source = """effect E:
    fn op() -> int32:
        ...

fn choose(value: int32 = handle perform E.op():
    effect E.op():
        return perform E.op()
) -> int32:
    return value

fn main() -> None:
    print(choose())
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Unhandled effect 'E'" in str(item) for item in error.value.exceptions)


def test_forward_default_tracks_perform_inside_clause_try() -> None:
    source = """effect E:
    fn op() -> int32:
        ...

fn main() -> None:
    print(choose())

fn choose(value: int32 = handle perform E.op():
    effect E.op():
        try:
            let selected: int32 = perform E.op()
            return selected
        finally:
            print('cleanup')
) -> int32:
    return value
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Unhandled effect 'E'" in str(item) for item in error.value.exceptions)


def test_forward_default_tracks_effectful_alias_inside_handler_clause() -> None:
    source = """effect E:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn main() -> None:
    print(choose())

fn choose(value: int32 = handle perform E.first():
    effect E.first():
        let callback: Callable[int32] & {E} = read
        return callback()
) -> int32:
    return value

fn read() -> int32 & {E}:
    return perform E.second()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Unhandled effect 'E'" in str(item) for item in error.value.exceptions)


def test_forward_default_tracks_alias_captured_in_handler_local_function() -> None:
    source = """effect E:
    fn first() -> int32:
        ...

fn main() -> None:
    let pure: Callable[int32] = caller

fn caller() -> int32:
    return choose()

fn choose(value: int32 = handle perform E.first():
    effect E.first():
        let alias: Callable[string, string] = ask
        fn read() -> string:
            return alias()
        let ignored: string = read()
        return resume 1
) -> int32:
    return value

fn ask(text: string = input()) -> string:
    return text
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_invalid_local_function_preserves_outer_effect_context() -> None:
    source = """effect E:
    fn op() -> int32:
        ...

fn outer() -> int32 & {E}:
    fn invalid() -> int32:
        let value: int32 = 1
    return perform E.op()
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    diagnostics = [str(item) for item in error.value.exceptions]
    assert any("must return" in item for item in diagnostics)
    assert not any("Unhandled effect 'E'" in item for item in diagnostics)


@pytest.mark.parametrize(
    "cleanup",
    ["perform IO.read()", "read()", "callback()"],
)
def test_finally_cannot_suspend(cleanup: str) -> None:
    source = f"""effect IO:
    fn read() -> int32:
        ...

fn read() -> int32 & {{IO}}:
    return perform IO.read()

fn work(callback: Callable[int32] & {{IO}}) -> int32 & {{IO}}:
    try:
        return 1
    finally:
        {cleanup}
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("finally cannot suspend" in str(item) for item in error.value.exceptions), error.value.exceptions


def test_pure_finally_still_runs_analysis() -> None:
    analyze("""fn work() -> int32:
    try:
        return 1
    finally:
        print('done')
""")


@pytest.mark.parametrize("effect", [False, True])
def test_finally_rejects_fallible_iterator_loop(effect: bool) -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose(values: list[int32]) -> Result[int32, PipelineError] EFFECT:
    try:
        return Ok(VALUE)
    finally:
        for item in iter(values):
            print(item)
""".replace("EFFECT", "& {Choice}" if effect else "").replace("VALUE", "perform Choice.pick()" if effect else "1")
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Iterator loops are not allowed inside finally" in str(item) for item in error.value.exceptions)


def test_local_function_declared_in_finally_can_iterate() -> None:
    analyze("""fn choose() -> int32:
    try:
        return 1
    finally:
        fn later(values: list[int32]) -> Result[int32, PipelineError]:
            for item in iter(values):
                print(item)
            return Ok(1)
""")


@pytest.mark.parametrize(
    "cleanup",
    [
        "let value: int32 = try Err('bad')",
        "try:\n            let value: int32 = try Err('bad')\n        catch 'other':\n            print('handled')",
        "try:\n            let value: int32 = try Err('bad')\n        catch _:\n            let again: int32 = try Err('again')",
    ],
)
def test_finally_rejects_uncaught_try_propagation(cleanup: str) -> None:
    source = """fn choose() -> Result[int32, string]:
    try:
        return Ok(1)
    finally:
        CLEANUP
""".replace("CLEANUP", cleanup)
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("try in finally requires an exhaustive catch" in str(item) for item in error.value.exceptions)


def test_finally_allows_try_caught_inside_cleanup() -> None:
    analyze("""fn choose() -> Result[int32, string]:
    try:
        return Ok(1)
    finally:
        try:
            let value: int32 = try Err('bad')
            print(value)
        catch _ as failure:
            print(failure)
""")


def test_local_function_finally_does_not_inherit_outer_cleanup_catch() -> None:
    source = """fn choose() -> Result[int32, string]:
    try:
        return Ok(1)
    finally:
        try:
            fn later() -> Result[int32, string]:
                try:
                    return Ok(1)
                finally:
                    let value: int32 = try Err('bad')
            print('done')
        catch _:
            print('caught')
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("try in finally requires an exhaustive catch" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    "source",
    [
        "fn work() -> int32:\n    try:\n        return 1\n    finally:\n        return 2\n",
        "fn work() -> int32:\n    try:\n        return 1\n    finally:\n        if true:\n            return 2\n        else:\n            print('done')\n",
        "effect Choice:\n    fn pick() -> int32:\n        ...\n\nfn work() -> int32 & {Choice}:\n    try:\n        return perform Choice.pick()\n    finally:\n        return 2\n",
    ],
)
def test_return_inside_finally_is_rejected(source: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any(
        "return is not allowed inside finally" in str(item) and item.line is not None for item in error.value.exceptions
    )


@pytest.mark.parametrize(
    "action",
    ["abort 2", "if true:\n                    abort 2\n                else:\n                    print('done')"],
)
def test_abort_inside_finally_is_rejected(action: str) -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            try:
                return resume 1
            finally:
                ACTION
    print(result)
""".replace("ACTION", action)
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any(
        "abort is not allowed inside finally" in str(item) and item.line is not None for item in error.value.exceptions
    )


def test_local_function_declared_in_finally_can_return_from_its_own_body() -> None:
    analyze("""fn work() -> int32:
    try:
        return 1
    finally:
        fn later() -> int32:
            return 2
        print('done')
""")


def test_finally_does_not_execute_local_function_body() -> None:
    analyze("""effect IO:
    fn read() -> int32:
        ...

fn work() -> int32 & {IO}:
    try:
        return 1
    finally:
        fn later() -> int32 & {IO}:
            return perform IO.read()
        print('done')
""")


def test_finally_does_not_execute_lambda_body() -> None:
    analyze("""effect IO:
    fn read() -> int32:
        ...

fn work() -> int32 & {IO}:
    try:
        return 1
    finally:
        let later = lambda -> int32 & {IO} => perform IO.read()
        print('done')
""")


def test_finally_does_not_execute_decorated_local_function_body() -> None:
    analyze("""effect IO:
    fn read() -> int32:
        ...

fn identity(callback: Callable[int32] & {IO}) -> (Callable[int32] & {IO}):
    return callback

fn work() -> int32 & {IO}:
    try:
        return 1
    finally:
        @identity
        fn later() -> int32 & {IO}:
            return perform IO.read()
""")


@pytest.mark.parametrize("call", ["optional()", "alias()"])
def test_finally_checks_effects_of_omitted_defaults_and_aliases(call: str) -> None:
    source = f"""effect IO:
    fn read() -> int32:
        ...

fn optional(value: int32 = perform IO.read()) -> int32:
    return value

fn work() -> int32 & {{IO}}:
    let alias = optional
    try:
        return 1
    finally:
        {call}
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("finally cannot suspend" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("initializer", ["perform IO.read()", "read()"])
def test_finally_rejects_binding_not_initialized_before_suspension(initializer: str) -> None:
    source = f"""effect IO:
    fn read() -> int32:
        ...
fn read() -> int32 & {{IO}}:
    return perform IO.read()
fn work() -> int32 & {{IO}}:
    try:
        let value = {initializer}
    finally:
        print(value)
    return 0
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("may be uninitialized in finally" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(("kind", "expression", "binding"), [("int32", "value", "value"), ("Box", "box.value", "box")])
def test_finally_rejects_destructured_binding_after_suspension(kind: str, expression: str, binding: str) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: abort must not publish bindings.
    source = f"""record Box:
    value: int32
effect IO:
    fn read() -> tuple[{kind}, int32]:
        ...
fn work() -> int32 & {{IO}}:
    try:
        let ({binding}, other) = perform IO.read()
    finally:
        print({expression})
    return 0
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any(f"'{binding}' may be uninitialized in finally" in str(item) for item in error.value.exceptions)


def test_finally_rejects_binding_after_effectful_condition() -> None:
    source = """effect IO:
    fn check() -> bool:
        ...
fn work() -> int32 & {IO}:
    try:
        if perform IO.check():
            print(1)
        let value = 2
    finally:
        print(value)
    return 0
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("may be uninitialized in finally" in str(item) for item in error.value.exceptions)


def test_finally_accepts_binding_after_locally_handled_effect() -> None:
    analyze("""effect IO:
    fn read() -> int32:
        ...
fn work() -> int32:
    try:
        let ignored: int32 = handle perform IO.read():
            effect IO.read() => resume 1
        let value = 2
    finally:
        print(value)
    return 0
""")


def test_finally_rejects_binding_initialized_by_effectful_alias() -> None:
    source = """effect IO:
    fn read() -> int32:
        ...
fn read() -> int32 & {IO}:
    return perform IO.read()
fn work() -> int32 & {IO}:
    let alias = read
    try:
        let value = alias()
    finally:
        print(value)
    return 0
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("may be uninitialized in finally" in str(item) for item in error.value.exceptions)


def test_finally_skips_effectful_default_when_argument_is_supplied() -> None:
    analyze("""effect IO:
    fn read() -> int32:
        ...

fn optional(value: int32 = perform IO.read()) -> int32:
    return value

fn work() -> int32 & {IO}:
    try:
        return 1
    finally:
        optional(3)
""")


def test_bound_call_with_anonymous_default_does_not_crash() -> None:
    analyzer = SemanticAnalyzer({"type": ASTType.PROGRAM, "body": []})
    default = ASTNode(ASTType.STRING_LITERAL, "ready")
    call = ASTNode(ASTType.CALL_EXPRESSION, "read")
    signature = FunctionType("read", (STRING,), STRING, defaults=(default,), default_effects=(frozenset({"Blocking"}),))

    assert analyzer._bind_call_arguments(call, signature, bound=True) == [default]


@pytest.mark.parametrize(
    "source",
    [
        "class Box:\n    value: int32 = 5\n\neffect Box:\n    fn pick() -> int32:\n        ...\n",
        "effect Box:\n    fn pick() -> int32:\n        ...\n\nclass Box:\n    value: int32 = 5\n",
    ],
)
def test_effect_name_cannot_redeclare_class(source: str) -> None:
    with pytest.raises(SemanticError, match="already declared"):
        analyze(source)


def test_user_effect_default_is_skipped_for_explicit_argument() -> None:
    analysis = analyze("""effect IO:
    fn read() -> string:
        ...

fn ask(text: string = perform IO.read()) -> string:
    return text

fn main() -> None:
    let safe: string = ask('ready')
""")
    assert analysis["symbols"]["ask"].type.effects == frozenset()
    assert analysis["symbols"]["ask"].type.default_effects == (frozenset({"IO"}),)


def test_resume_result_constructor_uses_operation_type_not_handle_type() -> None:
    analysis = analyze("""effect Choice:
    fn check() -> Result[int32, int32]:
        ...

fn choose() -> Result[list[int32], int32] & {Choice}:
    let response: Result[int32, int32] = perform Choice.check()
    return Ok([1])

fn main() -> None:
    let result: Result[list[int32], int32] = handle choose():
        effect Choice.check() => resume Ok(2)
""")
    assert analysis["symbols"]["choose"].type.effects == frozenset({"Choice"})


def test_omitted_user_effect_default_is_checked_at_call_site() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

fn ask(text: string = perform IO.read()) -> string:
    return text

fn main() -> None:
    let unsafe: string = ask()
""")
    assert any("Unhandled effect 'IO'" in str(item) and item.line == 9 for item in error.value.exceptions)


def test_implicit_super_cannot_hide_omitted_effectful_default() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32 = perform Choice.pick()):
        self.value := value

class Box(Base):
    fn new():
        self.value := 1

fn main() -> None:
    let result: Box = Box()
""")
    assert any("Unhandled effect 'Choice'" in str(item) for item in error.value.exceptions)


def test_implicit_derived_constructor_cannot_hide_parent_default_effect() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32 = perform Choice.pick()):
        self.value := value

class Box(Base):
    label: string = 'ready'

fn main() -> None:
    let result: Box = Box()
""")
    assert any("Unhandled effect 'Choice'" in str(item) for item in error.value.exceptions)


def test_implicit_super_cannot_hide_parent_constructor_body_effect() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new() & {Choice}:
        self.value := perform Choice.pick()

class Box(Base):
    fn new():
        self.value := 1

fn main() -> None:
    let result: Box = Box()
""")
    assert any("Unhandled effect 'Choice'" in str(item) for item in error.value.exceptions)


def test_implicit_constructor_cannot_hide_inherited_new_effect() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new() & {Choice}:
        self.value := perform Choice.pick()

class Box(Base):
    label: string = 'ready'

fn main() -> None:
    let result: Box = Box()
""")
    assert any("Unhandled effect 'Choice'" in str(item) for item in error.value.exceptions)


def test_forward_omitted_user_effect_default_is_checked() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

fn caller() -> string:
    return ask()

fn ask(text: string = perform IO.read()) -> string:
    return text
""")
    assert any("Unhandled effect 'IO'" in str(item) and item.line == 6 for item in error.value.exceptions)


def test_forward_default_class_initializer_user_effect_is_checked() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

fn caller() -> Box:
    return choose()

fn choose(value: Box = Box()) -> Box:
    return value

class Box:
    value: string = perform IO.read()
""")
    assert any("Unhandled effect 'IO'" in str(item) and item.line == 6 for item in error.value.exceptions)


@pytest.mark.parametrize(
    "class_body",
    [
        "    value: string = 'ready'\n\n    fn new() & {IO}:\n        self.value := perform IO.read()",
        "    value: string = helper()",
    ],
)
def test_forward_default_class_transitive_user_effect_is_checked(class_body: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"""effect IO:
    fn read() -> string:
        ...

fn caller() -> Box:
    return choose()

fn choose(value: Box = Box()) -> Box:
    return value

class Box:
{class_body}

fn helper(value: string = perform IO.read()) -> string:
    return value
""")
    assert any("Unhandled effect 'IO'" in str(item) and item.line == 6 for item in error.value.exceptions)


@pytest.mark.parametrize(("argument", "effectful"), [("", True), ("'ready'", False)])
def test_forward_default_class_constructor_omitted_user_effect(argument: str, effectful: bool) -> None:
    source = f"""effect IO:
    fn read() -> string:
        ...

fn caller() -> Box:
    return choose()

class Box:
    value: string = 'ready'

    fn new(text: string = perform IO.read()):
        self.value := text

fn choose(value: Box = Box({argument})) -> Box:
    return value
"""
    if effectful:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("Unhandled effect 'IO'" in str(item) and item.line == 6 for item in error.value.exceptions)
    else:
        analyze(source)


def test_forward_default_class_initializer_discharges_local_handler() -> None:
    analyze("""effect IO:
    fn read() -> string:
        ...

fn caller() -> Box:
    return choose()

fn choose(value: Box = Box()) -> Box:
    return value

class Box:
    value: string = handle helper():
        effect IO.read() => resume 'ready'

fn helper(value: string = perform IO.read()) -> string:
    return value
""")


def test_forward_default_nested_class_initializer_user_effect_is_checked() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

fn caller() -> Outer:
    return choose()

fn choose(value: Outer = Outer()) -> Outer:
    return value

class Outer:
    inner: Inner = Inner()

class Inner:
    value: string = helper()

fn helper(value: string = perform IO.read()) -> string:
    return value
""")
    assert any("Unhandled effect 'IO'" in str(item) and item.line == 6 for item in error.value.exceptions)


def test_forward_class_constructor_accepts_explicit_arguments() -> None:
    analyze("""fn make() -> Box:
    return Box('ready')

class Box:
    value: string = ''

    fn new(value: string):
        self.value := value
""")


def test_forward_class_constructor_accepts_omitted_default() -> None:
    analyze("""fn make() -> Box:
    return Box()

class Box:
    value: string = ''

    fn new(value: string = 'ready'):
        self.value := value
""")


@pytest.mark.parametrize(("argument", "effectful"), [("", True), ("'ready'", False)])
def test_forward_class_constructor_checks_default_effect(argument: str, effectful: bool) -> None:
    source = f"""effect IO:
    fn read() -> string:
        ...

fn make() -> Box:
    return Box({argument})

class Box:
    value: string = ''

    fn new(value: string = perform IO.read()):
        self.value := value
"""
    if effectful:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("Unhandled effect 'IO'" in str(item) and item.line == 6 for item in error.value.exceptions)
    else:
        analyze(source)


def test_forward_class_constructor_rejects_wrong_argument_type() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn make() -> Box:
    return Box(42)

class Box:
    value: string = ''

    fn new(value: string):
        self.value := value
""")
    assert any("expects string" in str(item) for item in error.value.exceptions)


def test_forward_generic_class_constructor_specializes_arguments() -> None:
    analyze("""fn make() -> Box[string]:
    return Box[string]('ready')

class Box[T]:
    value: T

    fn new(value: T):
        self.value = value
""")


def test_main_cannot_expose_unhandled_user_effect() -> None:
    # docs/examples/04-expert/20-effects.sl: main handles user effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None & {Choice}:
    let value: int32 = perform Choice.pick()
    print(value)
""")
    assert any("entry point" in str(item).lower() for item in error.value.exceptions)


def test_block_handler_cannot_fall_through_after_bare_resume() -> None:
    # docs/examples/04-expert/20-effects.sl: block handlers must return.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let result: int32 = handle perform Choice.pick():
        effect Choice.pick():
            resume 1
""")
    assert any("must return" in str(item).lower() for item in error.value.exceptions)


def test_forward_class_initializer_can_handle_its_own_effect() -> None:
    # docs/examples/04-expert/20-effects.sl: local handlers discharge operations.
    analyze("""effect Choice:
    fn pick() -> int32:
        ...

fn make() -> Box:
    return Box()

class Box:
    value: int32 = handle perform Choice.pick():
        effect Choice.pick() => resume 7
""")


def test_match_binding_shadows_blocking_builtin_in_prepass() -> None:
    # docs/examples/04-expert/20-effects.sl: pure callable aliases remain pure.
    analysis = analyze("""fn render(callback: Callable[string]) -> string:
    return match callback:
        input if true => input()
        _ => 'safe'

fn main() -> None:
    let pure: Callable[Callable[string], string] = render
""")
    assert not analysis["symbols"]["render"].type.effects


def test_forward_interpolation_tracks_blocking_to_string() -> None:
    # docs/examples/04-expert/20-effects.sl: indirect Blocking cannot be erased.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""class Secret:
    fn to_string(self) -> string:
        return input()

fn forward(value: Secret) -> string:
    return render(value)

fn render(value: Secret) -> string:
    return `value {value}`

fn main() -> None:
    let callback: Callable[Secret, string] = forward
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_super_method_checks_user_effects() -> None:
    # docs/examples/04-expert/20-effects.sl: calls must handle declared effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn tick() -> None:
        ...

class Base:
    fn notify(self) -> None & {Choice}:
        perform Choice.tick()

class Child(Base):
    fn run(self) -> None:
        super.notify()

fn main() -> None:
    let child: Child = Child()
    child.run()
""")
    assert any("Unhandled effect 'Choice'" in str(item) for item in error.value.exceptions)


def test_imported_effects_with_same_name_keep_distinct_identity(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: handlers match declared effects.
    (tmp_path / "left.sl").write_text("""effect IO:
    fn read() -> int32:
        ...

export IO
export fn ask() -> int32 & {IO}:
    return perform IO.read()
""")
    (tmp_path / "right.sl").write_text("""effect IO:
    fn read() -> int32:
        ...

export IO
""")
    entry = tmp_path / "main.sl"
    entry.write_text("""from left import IO as LeftIO, ask
from right import IO as RightIO

fn main() -> None:
    let result: int32 = handle ask():
        effect RightIO.read() => resume 1
""")
    ast = Parser(Lexer("main.sl", entry.read_text().splitlines()).tokenize()).parse()
    graph = load_module_graph(entry, ast)
    with pytest.raises(ExceptionGroup):
        analyze_module_graph(graph, tmp_path)


def test_forward_omitted_default_tracks_record_field_effect() -> None:
    # docs/examples/04-expert/20-effects.sl: default effects reach callers.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

record Answer:
    value: int32 = perform Choice.pick()

fn caller() -> Answer:
    return choose()

fn choose(answer: Answer = Answer {}) -> Answer:
    return answer
""")
    assert any("Unhandled effect 'Choice'" in str(item) and item.line == 9 for item in error.value.exceptions)


@pytest.mark.parametrize(("field", "effectful"), [("", True), ("value: 7", False)])
def test_forward_record_field_default_tracks_transitive_effect(field: str, effectful: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: supplied fields skip defaults.
    source = f"""effect Choice:
    fn pick() -> int32:
        ...

record Answer:
    value: int32 = helper()

fn caller() -> Answer:
    return choose()

fn choose(answer: Answer = Answer {{{field}}}) -> Answer:
    return answer

fn helper(value: int32 = perform Choice.pick()) -> int32:
    return value
"""
    if effectful:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("Unhandled effect 'Choice'" in str(item) and item.line == 9 for item in error.value.exceptions)
    else:
        analyze(source)


def test_effectful_decorator_application_is_rejected_in_finally() -> None:
    # docs/examples/04-expert/20-effects.sl: cleanup cannot suspend.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn tick() -> None:
        ...

fn decorate(callback: Callable[int32]) -> (Callable[int32]) & {Choice}:
    perform Choice.tick()
    return callback

fn main() -> None:
    try:
        print('body')
    finally:
        @decorate
        fn inner() -> int32:
            return 1
""")
    assert any("finally cannot suspend" in str(item) for item in error.value.exceptions), error.value.exceptions


def test_forward_decorated_call_checks_replacement_effects() -> None:
    # docs/examples/04-expert/20-effects.sl: replacement effects reach earlier callers.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

fn caller() -> int32:
    return choose()

fn replace(callback: Callable[int32]) -> (Callable[int32] & {Choice}):
    return lambda -> int32 & {Choice} => perform Choice.pick()

@replace
fn choose() -> int32:
    return 1
""")
    assert any("Unhandled effect 'Choice'" in str(item) and item.line == 6 for item in error.value.exceptions)


def test_forward_decorator_factory_call_checks_replacement_effects() -> None:
    # docs/examples/04-expert/20-effects.sl: factory decorators preserve replacement effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

fn caller() -> int32:
    return choose()

fn replace(callback: Callable[int32]) -> (Callable[int32] & {Choice}):
    return lambda -> int32 & {Choice} => perform Choice.pick()

fn factory() -> Callable[Callable[int32], Callable[int32] & {Choice}]:
    return replace

@factory()
fn choose() -> int32:
    return 1
""")
    assert any("Unhandled effect 'Choice'" in str(item) and item.line == 6 for item in error.value.exceptions)


def test_forward_imported_decorator_factory_checks_replacement_effects(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: imported factories preserve replacement effects.
    (tmp_path / "lib.sl").write_text("""effect Choice:
    fn pick() -> int32:
        ...

export Choice

fn replace(callback: Callable[int32]) -> (Callable[int32] & {Choice}):
    return lambda -> int32 & {Choice} => perform Choice.pick()

export fn factory() -> Callable[Callable[int32], Callable[int32] & {Choice}]:
    return replace
""")
    entry = tmp_path / "main.sl"
    entry.write_text("""import lib

fn caller() -> int32:
    return choose()

@lib.factory()
fn choose() -> int32:
    return 1
""")
    ast = Parser(Lexer("main.sl", entry.read_text().splitlines()).tokenize()).parse()
    graph = load_module_graph(entry, ast)
    with pytest.raises(ExceptionGroup):
        analyze_module_graph(graph, tmp_path)


@pytest.mark.parametrize(("argument", "effectful"), [("", True), ("1", False)])
def test_forward_pure_decorator_preserves_original_default_effects(argument: str, effectful: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: defaults remain separate from replacement effects.
    source = f"""effect Choice:
    fn pick() -> int32:
        ...

fn caller() -> int32:
    return choose({argument})

fn replace(callback: Callable[int32, int32] & {{Choice}}) -> (Callable[int32, int32]):
    return lambda value: int32 -> int32 => value

@replace
fn choose(value: int32 = perform Choice.pick()) -> int32 & {{Choice}}:
    return perform Choice.pick()
"""
    if effectful:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("Unhandled effect 'Choice'" in str(item) and item.line == 6 for item in error.value.exceptions)
    else:
        analyze(source)


@pytest.mark.parametrize("replacement_blocks", [False, True])
def test_forward_decorator_uses_replacement_blocking_effect(replacement_blocks: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: replacement determines callable effects.
    replacement_effect = " & {Blocking}" if replacement_blocks else ""
    replacement_body = "input()" if replacement_blocks else "'safe'"
    original_body = "'safe'" if replacement_blocks else "input()"
    source = f"""fn caller() -> string:
    return choose()

fn replace(callback: Callable[string] & {{Blocking}}) -> (Callable[string]{replacement_effect}):
    return lambda -> string{replacement_effect} => {replacement_body}

@replace
fn choose() -> string:
    return {original_body}

fn main() -> None:
    let pure: Callable[string] = caller
"""
    if replacement_blocks:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)
    else:
        analysis = analyze(source)
        assert not analysis["symbols"]["caller"].type.effects


@pytest.mark.parametrize("reverse", [False, True])
def test_blocking_propagates_across_long_call_chain(reverse: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: inference is declaration-order independent.
    count = 200
    functions = [f"fn f{index}() -> string:\n    return f{index + 1}()" for index in range(count - 1)]
    functions.append(f"fn f{count - 1}() -> string:\n    return input()")
    if reverse:
        functions.reverse()
    analysis = analyze("\n".join(functions))
    assert all("Blocking" in analysis["symbols"][f"f{index}"].type.effects for index in range(count))


@pytest.mark.parametrize("reverse", [False, True])
def test_user_effect_propagates_across_long_default_chain(reverse: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: default effects propagate through forward calls.
    count = 30
    functions = [
        f"fn f{index}(value: int32 = f{index + 1}()) -> int32:\n    return value" for index in range(count - 1)
    ]
    functions.append(f"fn f{count - 1}(value: int32 = perform Choice.pick()) -> int32:\n    return value")
    if reverse:
        functions.reverse()
    source = "effect Choice:\n    fn pick() -> int32:\n        ...\n\n" + "\n".join(functions)
    analysis = analyze(source)
    assert all("Choice" in analysis["symbols"][f"f{index}"].type.default_effects[0] for index in range(count))


def test_forward_class_initializer_includes_omitted_helper_default() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn helper(text: string = input()) -> string:
    return text

fn make() -> Reader:
    return Reader()

class Reader:
    text: string = helper()

fn main() -> None:
    let callback: Callable[Reader] = make
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_forward_record_construction_keeps_omitted_default_effect() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn make() -> Answer:
    return Answer {}

record Answer:
    text: string = input()

fn main() -> None:
    let callback: Callable[Answer] = make
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize("effect_name", ["IO", "RemoteIO"])
def test_imported_effect_can_handle_imported_helper(tmp_path: Path, effect_name: str) -> None:
    library = tmp_path / "lib.sl"
    library.write_text("""effect IO:
    fn read() -> string:
        ...

export IO

export fn ask() -> string & {IO}:
    return perform IO.read()
""")
    entry = tmp_path / "main.sl"
    entry.write_text(f"""from lib import IO{" as RemoteIO" if effect_name == "RemoteIO" else ""}, ask

fn main() -> None:
    let answer: string = handle ask():
        effect {effect_name}.read() => resume 'safe'
""")
    source = entry.read_text()
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()
    graph = load_module_graph(entry, ast)

    analyses = analyze_module_graph(graph, tmp_path)
    assert analyses[graph.root_name]["diagnostics"] == []


def test_alias_effect_is_preserved_in_local_function_signature(tmp_path: Path) -> None:
    (tmp_path / "lib.sl").write_text("""effect IO:
    fn read() -> string:
        ...

export IO
export fn ask() -> string & {IO}:
    return perform IO.read()
""")
    entry = tmp_path / "main.sl"
    entry.write_text("""from lib import IO as RemoteIO, ask

fn wrapper() -> string & {RemoteIO}:
    return ask()

fn main() -> None:
    let answer: string = handle wrapper():
        effect RemoteIO.read() => resume 'safe'
""")
    ast = Parser(Lexer("main.sl", entry.read_text().splitlines()).tokenize()).parse()
    graph = load_module_graph(entry, ast)

    analyses = analyze_module_graph(graph, tmp_path)
    symbols = analyses[graph.root_name]["symbols"]
    assert symbols["wrapper"].type.effects == frozenset({symbols["RemoteIO"].codegen_name})


@pytest.mark.parametrize("operation", ["fn read() -> Missing", "fn read(value: Missing) -> None"])
def test_effect_operations_reject_unknown_types(operation: str) -> None:
    with pytest.raises((SemanticError, ExceptionGroup)) as error:
        analyze(f"effect IO:\n    {operation}:\n        ...\n")
    errors = error.value.exceptions if isinstance(error.value, ExceptionGroup) else (error.value,)
    assert any("Unknown type 'Missing'" in str(item) for item in errors)


def test_local_input_function_does_not_infer_builtin_blocking() -> None:
    analysis = analyze("""fn wrapper() -> string:
    fn input() -> string:
        return 'safe'
    return input()

fn main() -> None:
    let callback: Callable[string] = wrapper
""")
    assert analysis["symbols"]["wrapper"].type.effects == frozenset()
