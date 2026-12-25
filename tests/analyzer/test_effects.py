"""Semantic analysis for the effects corpus.

Every case here traces to docs/examples/04-expert/20-effects.sl or
docs/examples/04-expert/20b-effects-result-catch.sl.
"""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ModuleSymbol
from src.analyzer.types import ClassType, FunctionType, INT32, OptionType, ProtocolType, STRING, UnionType, can_assign
from src.lexer import Lexer
from src.parser import ASTNode, ASTType, Parser


def analyze(source: str):
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_callable_effect_sets_are_invariant() -> None:
    pure = FunctionType("callable", (STRING,), STRING)
    effectful = FunctionType("callable", (STRING,), STRING, effects=frozenset({"IO"}))

    assert not can_assign(pure, effectful)
    assert not can_assign(effectful, pure)
    assert len({pure, effectful}) == 2


def test_effect_operation_can_be_handled() -> None:
    analysis = analyze("""effect IO:
    fn read(prompt: string) -> string:
        ...

fn greet() -> string & {IO}:
    return perform IO.read('name?')

fn main() -> None:
    let name: string = handle greet():
        effect IO.read(prompt) => resume 'mocked'
    print(name)
""")
    assert analysis["diagnostics"] == []


def test_unhandled_effect_cannot_escape_main() -> None:
    with pytest.raises(ExceptionGroup, match="Semantic analysis errors occurred"):
        analyze("""effect IO:
    fn read(prompt: string) -> string:
        ...

fn greet() -> string & {IO}:
    return perform IO.read('name?')

fn main() -> None:
    print(greet())
""")


def test_indirect_effect_requires_all_operations_to_be_handled() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...
    fn write(text: string) -> None:
        ...

fn work() -> string & {IO}:
    return perform IO.read()

fn main() -> None:
    let value: string = handle work():
        effect IO.read() => resume 'ok'
""")
    assert any("Unhandled effect 'IO'" in str(item) for item in error.value.exceptions)


def test_effectful_function_cannot_be_assigned_to_pure_callable() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

fn read() -> string & {IO}:
    return perform IO.read()

fn main() -> None:
    let callback: Callable[string] = read
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_a_function_that_never_blocks_fits_where_one_may() -> None:
    """As a handler of std.network.http_sync.serve; a promise not to block and the effects of a handler still count."""
    source = """effect IO:
    fn read() -> string:
        ...

fn run(work: Callable[string] & {EXPECTED}) -> None:
    None

fn plain() -> string:
    return ''

fn waits() -> string:
    return input()

fn main() -> None:
    run(GIVEN)
"""
    for expected, given in (("Blocking", "plain"), ("Blocking", "waits"), ("Blocking", "lambda => 'a'")):
        analyze(source.replace("EXPECTED", expected).replace("GIVEN", given))
    for expected, given in (("IO", "plain"), ("IO, Blocking", "plain"), ("IO", "waits")):
        with pytest.raises(ExceptionGroup):
            analyze(source.replace("EXPECTED", expected).replace("GIVEN", given))


def test_effect_declaration_requires_known_effect() -> None:
    with pytest.raises(SemanticError, match="Unknown effect 'Missing'"):
        analyze("""fn read() -> string & {Missing}:
    return 'ok'
""")


def test_input_effect_cannot_be_hidden_in_pure_callable() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn ask() -> string:
    return input()

fn main() -> None:
    let callback: Callable[string] = ask
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_transitive_blocking_survives_forward_reference() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn wrapper() -> string:
    return ask()

fn ask() -> string:
    return input()

fn main() -> None:
    let callback: Callable[string] = wrapper
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize("action", ["resume 1", "abort 1"])
def test_handler_actions_outside_clause_are_rejected(action: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"fn main() -> None:\n    {action}\n")
    assert any("requires a handler clause" in str(item) for item in error.value.exceptions)


def test_resume_value_must_match_operation_result() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: int32 = handle choose():
        effect Choice.pick() => resume 'wrong'
""")
    assert any("resume value does not match" in str(item) for item in error.value.exceptions)


def test_return_cannot_erase_effects_from_callable_parameter() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

fn erase(callback: Callable[string] & {IO}) -> Callable[string]:
    return callback
""")
    assert any("Cannot return" in str(item) for item in error.value.exceptions)


def test_option_return_cannot_erase_nested_callable_effects() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

fn erase(callback: Option[Callable[string] & {IO}]) -> Option[Callable[string]]:
    return callback
""")
    assert any("Cannot return" in str(item) for item in error.value.exceptions)


def test_unrelated_user_input_function_is_not_blocking() -> None:
    analysis = analyze("""fn input() -> string:
    return 'ready'

fn wrapper() -> string:
    return input()

fn main() -> None:
    let callback: Callable[string] = wrapper
""")
    assert analysis["diagnostics"] == []


def test_declared_method_effect_is_kept_on_method_symbol() -> None:
    analysis = analyze("""effect IO:
    fn read() -> string:
        ...

class Reader:
    fn read(self) -> string & {IO}:
        return perform IO.read()

fn main() -> None:
    print('ready')
""")
    assert analysis["symbols"]["Reader"].methods["read"].type.effects == frozenset({"IO"})


def test_protocol_method_effect_is_kept_on_requirement() -> None:
    analysis = analyze("""effect IO:
    fn read() -> string:
        ...

protocol Reader:
    fn read(self) -> string & {IO}:
        ...
""")
    assert analysis["symbols"]["Reader"].methods["read"].type.effects == frozenset({"IO"})


def test_abort_cannot_be_followed_by_resume() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

fn work() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: int32 = handle work():
        effect Choice.pick():
            abort 1
            resume 2
""")
    assert any("abort" in str(item).lower() for item in error.value.exceptions)


def test_block_handler_must_return_result_or_abort() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

fn work() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: int32 = handle work():
        effect Choice.pick():
            let first: int32 = resume 1
""")
    assert any("handler clause must return" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize("arm", ["1 => abort 42", "_ if false => abort 42"])
def test_handler_match_requires_unguarded_exhaustive_arm(arm: str) -> None:
    # docs/examples/04-expert/20-effects.sl: nonexhaustive matches cannot terminate every path.
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """effect Choice:
    fn pick() -> int32:
        ...

fn work() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: int32 = handle work():
        effect Choice.pick():
            match 1:
                ARM
""".replace("ARM", arm)
        )
    assert any("wildcard" in str(item).lower() for item in error.value.exceptions)


def test_local_function_cannot_capture_active_handler_at_declaration() -> None:
    # docs/examples/04-expert/20-effects.sl: named functions do not inherit declaration-time handlers.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Outer:
    fn pick() -> int32:
        ...

effect Inner:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Inner}:
    return perform Inner.pick()

fn identity(value: int32) -> int32:
    return value

fn main() -> None:
    let result: int32 = handle identity(handle choose():
        effect Inner.pick():
            fn deferred() -> int32:
                return perform Outer.pick()
            return 1
    ):
        effect Outer.pick() => resume 7
""")
    assert any("Unhandled effect 'Outer'" in str(item) for item in error.value.exceptions)


def test_handler_binding_does_not_hide_enclosing_generic_bound() -> None:
    # docs/examples/04-expert/20-effects.sl: clause names do not shadow generic function metadata.
    analyze("""protocol Named:
    label: string

effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn leaf() -> int32 & {Choice}:
    return perform Choice.pick(1)

fn render[T: Named](value: T) -> int32:
    return handle leaf():
        effect Choice.pick(render):
            print(value.label)
            return resume render
""")


def test_protocol_rejects_nested_callable_effect_mismatch() -> None:
    # docs/examples/04-expert/20-effects.sl: callable effects are part of the witness ABI.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

protocol Runner:
    fn run(self, callback: Callable[int32]) -> int32:
        ...

class Worker:
    fn run(self, callback: Callable[int32] & {Choice}) -> int32:
        return handle callback():
            effect Choice.pick() => resume 7

fn main() -> None:
    let runner: Runner = Worker()
""")
    assert any("incompatible signature" in str(item) for item in error.value.exceptions)


def test_protocol_omitted_default_contributes_blocking_effect() -> None:
    # docs/examples/04-expert/20-effects.sl: protocol defaults contribute effects when omitted.
    analysis = analyze("""protocol Reader:
    fn read(self, text: string = input()) -> string:
        ...

fn omitted(reader: Reader) -> string:
    return reader.read()

fn supplied(reader: Reader) -> string:
    return reader.read('ready')
""")
    assert analysis["symbols"]["omitted"].type.effects == frozenset({"Blocking"})
    assert analysis["symbols"]["supplied"].type.effects == frozenset()


def test_protocol_omitted_default_contributes_user_effect() -> None:
    # docs/examples/04-expert/20-effects.sl: protocol defaults propagate user effects.
    analysis = analyze("""effect Choice:
    fn pick() -> int32:
        ...

protocol Reader:
    fn read(self, value: int32 = perform Choice.pick()) -> int32:
        ...

fn omitted(reader: Reader) -> int32 & {Choice}:
    return reader.read()

fn supplied(reader: Reader) -> int32:
    return reader.read(3)
""")
    assert analysis["symbols"]["omitted"].type.effects == frozenset({"Choice"})
    assert analysis["symbols"]["supplied"].type.effects == frozenset()


def test_generic_protocol_default_is_checked_after_specialization() -> None:
    # docs/examples/04-expert/20-effects.sl: protocol defaults use the specialized parameter type.
    analyze("""protocol Merge[T]:
    fn merge(self, first: T, second: T = first) -> T:
        ...

fn choose(value: Merge[int32]) -> int32:
    return value.merge(42)
""")


def test_bounded_protocol_default_uses_the_bound_parameter_type() -> None:
    # docs/examples/04-expert/20-effects.sl: a bounded receiver specializes the protocol default.
    analyze("""protocol Merge[T]:
    fn merge(self, first: T, second: T = first) -> T:
        ...

fn choose[U: Merge[int32]](value: U) -> int32:
    return value.merge(42)
""")


def test_forward_constructor_call_sees_nested_field_initializer_effects() -> None:
    # docs/examples/04-expert/20-effects.sl: declaration order does not hide initializer effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

fn make() -> Outer:
    return Outer()

class Inner:
    n: int32 = perform Choice.pick()

class Outer:
    inner: Inner = Inner()
""")
    assert any("Unhandled effect 'Choice'" in str(item) for item in error.value.exceptions)


def test_forward_callable_check_sees_blocking_protocol_receiver() -> None:
    # docs/examples/04-expert/20-effects.sl: a protocol requirement contributes its effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""protocol Reader:
    fn read(self) -> string & {Blocking}:
        ...

fn check() -> None:
    let callback: Callable[Reader, string] = caller

fn caller(reader: Reader) -> string:
    return reader.read()
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_check_sees_blocking_protocol_default() -> None:
    # docs/examples/04-expert/20-effects.sl: omitted protocol defaults contribute effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""protocol Reader:
    fn read(self, message: string = input()) -> string:
        ...

fn check() -> None:
    let callback: Callable[Reader, string] = caller

fn caller(reader: Reader) -> string:
    return reader.read()
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_check_accepts_pure_protocol_receiver() -> None:
    # docs/examples/04-expert/20-effects.sl: a pure protocol requirement stays pure.
    analyze("""protocol Reader:
    fn read(self) -> string:
        ...

fn check() -> None:
    let callback: Callable[Reader, string] = caller

fn caller(reader: Reader) -> string:
    return reader.read()
""")


def test_protocol_valued_default_propagates_blocking() -> None:
    # docs/examples/04-expert/20-effects.sl: default calls on protocol parameters retain effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""protocol Source:
    fn read(self) -> string & {Blocking}:
        ...

protocol Reader:
    fn read(self, source: Source, message: string = source.read()) -> string:
        ...

fn check() -> None:
    let callback: Callable[Reader, Source, string] = caller

fn caller(reader: Reader, source: Source) -> string:
    return reader.read(source)
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_class_method_protocol_parameter_propagates_blocking() -> None:
    # docs/examples/04-expert/20-effects.sl: method parameters retain protocol effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""protocol Source:
    fn read(self) -> string & {Blocking}:
        ...

class Reader:
    fn read(self, source: Source) -> string:
        return source.read()

fn check() -> None:
    let callback: Callable[Reader, Source, string] = caller

fn caller(reader: Reader, source: Source) -> string:
    return reader.read(source)
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_protocol_default_infers_transitive_blocking() -> None:
    # docs/examples/04-expert/20-effects.sl: defaults propagate inferred effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn prompt() -> string:
    return input()

protocol Reader:
    fn read(self, message: string = prompt()) -> string:
        ...

fn check() -> None:
    let callback: Callable[Reader, string] = caller

fn caller(reader: Reader) -> string:
    return reader.read()
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_protocol_default_parameter_shadows_blocking_global() -> None:
    # docs/examples/04-expert/20-effects.sl: defaults resolve lexical parameters.
    analyze("""fn prompt() -> string & {Blocking}:
    return input()

fn ready() -> string:
    return 'ready'

protocol Reader:
    fn read(self, prompt: Callable[string], message: string = prompt()) -> string:
        ...

fn check() -> None:
    let callback: Callable[Reader, string] = caller

fn caller(reader: Reader) -> string:
    return reader.read(ready)
""")


def test_forward_callable_infers_blocking_through_protocol_bound() -> None:
    # docs/examples/04-expert/20-effects.sl: protocol bounds propagate effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""protocol Reader:
    fn read(self) -> string & {Blocking}:
        ...

class Worker:
    fn read(self) -> string & {Blocking}:
        return input()

fn check() -> None:
    let callback: Callable[Worker, string] = wrapper

fn wrapper(reader: Worker) -> string:
    return caller[Worker](reader)

fn caller[T: Reader](reader: T) -> string:
    return reader.read()
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_forward_callable_infers_blocking_from_bounded_parameter_default() -> None:
    # docs/examples/04-expert/20-effects.sl: bounded default calls retain effects.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""protocol Source:
    fn read(self) -> string & {Blocking}:
        ...

class Worker:
    fn read(self) -> string & {Blocking}:
        return input()

fn check() -> None:
    let callback: Callable[Worker, string] = wrapper

fn wrapper(reader: Worker) -> string:
    return read[Worker](reader)

fn read[T: Source](source: T, message: string = source.read()) -> string:
    return message
""")
    assert any("Blocking" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("name", ["Choice", "Blocking"])
def test_effect_declarations_require_module_scope(name: str) -> None:
    # docs/examples/04-expert/20-effects.sl: effects are declared at module scope.
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """fn main() -> None:
    effect NAME:
        fn pick() -> int32:
            ...
""".replace("NAME", name)
        )
    assert any("module scope" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("left_signature", "left_return"),
    [("fn read(self) -> string:", "'pure'"), ("fn read(self, value: int32) -> int32:", "value")],
)
def test_c3_rejects_incompatible_effect_dispatch(left_signature: str, left_return: str) -> None:
    # docs/examples/04-expert/20-effects.sl: C3 slots require compatible signatures.
    with pytest.raises(SemanticError, match="incompatible signature"):
        analyze(f"""effect Choice:
    fn pick() -> int32:
        ...

class Left:
    {left_signature}
        return {left_return}

class Right:
    fn read(self) -> int32 & {{Choice}}:
        return perform Choice.pick()

class Child(Left, Right):
    value: int32 = 0
""")


@pytest.mark.parametrize("effect", ["First", "Later"])
def test_operation_callback_can_reference_local_effect(effect: str) -> None:
    # docs/examples/04-expert/20-effects.sl: effect identities are available before signatures resolve.
    analyze(f"""effect First:
    fn make() -> Callable[int32] & {{{effect}}}:
        ...

effect Later:
    fn get() -> int32:
        ...
""")


def test_resume_in_finally_is_rejected() -> None:
    # docs/examples/04-expert/20-effects.sl: synchronous cleanup cannot suspend.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.first()
    return perform Choice.second()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first():
            try:
                print('setup')
            finally:
                resume 1
            return 42
        effect Choice.second() => resume 2
    print(result)
""")
    assert any("resume" in str(item).lower() and "finally" in str(item).lower() for item in error.value.exceptions)


def test_constant_alias_of_reassigned_callable_cannot_use_stale_defaults() -> None:
    # docs/examples/04-expert/20-effects.sl: immutable aliases cannot inherit mutable target defaults.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn main() -> None:
    let f: Callable[int32, int32] = left
    f := right
    const snapshot = f
    print(snapshot())
""")
    assert any("expects 1 arguments, got 0" in str(item).lower() for item in error.value.exceptions)


def test_constant_alias_of_mutable_callable_accepts_explicit_argument() -> None:
    # docs/examples/04-expert/20-effects.sl: explicit arguments do not depend on target defaults.
    analyze("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn main() -> None:
    let f: Callable[int32, int32] = left
    f := right
    const snapshot = f
    print(snapshot(3))
""")


def test_mutable_callable_cannot_omit_target_specific_default() -> None:
    # docs/examples/04-expert/20-effects.sl: reassignment cannot reuse a previous target's defaults.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn main() -> None:
    let f: Callable[int32, int32] = left
    f := right
    print(f())
""")
    assert any("mutable callable" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize("argument", ["", "3"])
def test_destructuring_reassigned_callable_requires_explicit_argument(argument: str) -> None:
    # docs/examples/04-expert/20-effects.sl: destructuring invalidates callable defaults.
    source = f"""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn main() -> None:
    let f: Callable[int32, int32] = left
    (f,) := (right,)
    print(f({argument}))
"""
    if argument:
        analyze(source)
    else:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("mutable callable" in str(item).lower() for item in error.value.exceptions)


def test_mutable_callable_with_explicit_argument_remains_valid() -> None:
    analyze("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn main() -> None:
    let f: Callable[int32, int32] = left
    f := right
    print(f(3))
""")


def test_mutable_callable_default_is_rejected_before_loop_reassignment() -> None:
    # docs/examples/04-expert/20-effects.sl: later loop iterations may use a different target.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn main() -> None:
    let f: Callable[int32, int32] = left
    for i in 0..2:
        print(f())
        f := right
""")
    assert any("mutable callable" in str(item).lower() for item in error.value.exceptions)


def test_shadowed_callable_reassignment_does_not_hide_outer_defaults() -> None:
    # docs/examples/04-expert/20-effects.sl: lexical bindings with equal names are independent.
    analyze("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn outer() -> int32:
    let f: Callable[int32, int32] = left
    fn inner() -> int32:
        let f: Callable[int32, int32] = left
        f := right
        return f(3)
    return f()
""")


def test_block_local_callable_reassignment_does_not_hide_outer_defaults() -> None:
    # docs/examples/04-expert/20-effects.sl: a block-local binding is a distinct binding.
    analyze("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn main() -> None:
    let f: Callable[int32, int32] = left
    print(f())
    if true:
        let f: Callable[int32, int32] = left
        f := right
""")


def test_later_shadowed_reassignment_does_not_hide_outer_defaults() -> None:
    # docs/examples/04-expert/20-effects.sl: future shadowed writes target a distinct binding.
    analyze("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn outer() -> int32:
    let f: Callable[int32, int32] = left
    let value: int32 = f()
    fn inner() -> int32:
        let f: Callable[int32, int32] = left
        f := right
        return f(3)
    return value
""")


def test_captured_callable_cannot_be_reassigned() -> None:
    # docs/examples/04-expert/20-effects.sl: a capture is a copy, so defaults stay those of the outer binding.
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn outer() -> int32:
    let f: Callable[int32, int32] = left
    let value: int32 = f()
    fn inner() -> None:
        f := right
    return value
""")
    assert [item.message for item in error.value.exceptions] == ["Cannot assign to captured variable 'f'"]


def test_callable_reassignment_in_other_function_does_not_hide_defaults() -> None:
    # docs/examples/04-expert/20-effects.sl: callable bindings are lexical, not name-global.
    analyze("""fn left(n: int32 = 1) -> int32:
    return n
fn right(n: int32 = 2) -> int32:
    return n
fn first() -> int32:
    let f: Callable[int32, int32] = left
    return f()
fn second() -> int32:
    let f: Callable[int32, int32] = left
    f := right
    return f(3)
""")


def test_parenthesized_main_status_type_is_valid() -> None:
    # docs/examples/04-expert/20-effects.sl: grouped return types preserve main's status ABI.
    analyze("""fn main() -> (int32):
    return 42
""")


def test_unhandled_method_effect_cannot_escape_main() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

class Reader:
    fn read(self) -> string & {IO}:
        return perform IO.read()

fn main() -> None:
    let reader: Reader = Reader()
    print(reader.read())
""")
    assert any("Unhandled effect 'IO'" in str(item) for item in error.value.exceptions)


def test_effectful_override_cannot_implement_pure_base_method() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

class Base:
    fn read(self) -> string:
        return 'pure'

class Derived(Base):
    override fn read(self) -> string & {IO}:
        return perform IO.read()
""")
    assert any("effect" in str(item).lower() for item in error.value.exceptions)


def test_effectful_method_cannot_witness_pure_protocol_method() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

protocol Reader:
    fn read(self) -> string:
        ...

class File:
    fn read(self) -> string & {IO}:
        return perform IO.read()

fn accept(value: Reader) -> None:
    print('ok')

fn main() -> None:
    accept(File())
""")
    assert any("effect" in str(item).lower() for item in error.value.exceptions)


def test_lambda_declared_effect_does_not_escape_its_creation() -> None:
    analysis = analyze("""effect IO:
    fn read() -> string:
        ...

fn main() -> None:
    let callback: Callable[string] & {IO} = lambda -> string & {IO} => perform IO.read()
""")
    assert analysis["diagnostics"] == []


def test_lazy_adapter_rejects_blocking_callback_at_creation() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn ask(value: int32) -> int32:
    input()
    return value

fn main() -> None:
    let values: Iterator[int32] = transform([1], ask)
""")
    assert any("effect" in str(item).lower() for item in error.value.exceptions)


def test_each_propagates_callback_effect_to_enclosing_function() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn ask(value: int32) -> None:
    input()

fn consume() -> None:
    let _ = each([1], ask)

fn main() -> None:
    let callback: Callable[None] = consume
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_imported_effectful_function_cannot_escape_main() -> None:
    imported = FunctionSymbol("ask", FunctionType("ask", returns=STRING, effects=frozenset({"IO"})))
    module = ModuleSymbol("lib", ClassType("module.lib"), members={"ask": imported})
    ast = Parser(Lexer("main.sl", ["from lib import ask", "fn main() -> None:", "    print(ask())"]).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast, modules={"lib": module}).analyze()
    assert any("Unhandled effect 'IO'" in str(item) for item in error.value.exceptions)


def test_resume_cannot_escape_into_nested_function() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect Choice:
    fn pick() -> int32:
        ...

fn work() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: int32 = handle work():
        effect Choice.pick():
            fn later() -> int32:
                return resume 1
            return later()
""")
    assert any("resume requires a handler clause" in str(item) for item in error.value.exceptions)


def test_inferred_blocking_method_cannot_witness_pure_protocol() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""protocol Reader:
    fn read(self) -> string:
        ...

class Console:
    fn read(self) -> string:
        return input()

fn accept(reader: Reader) -> None:
    print('ok')

fn main() -> None:
    accept(Console())
""")
    assert any("effect" in str(item).lower() for item in error.value.exceptions)


def test_inferred_blocking_override_cannot_replace_pure_base() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""class Base:
    fn read(self) -> string:
        return 'pure'

class Console(Base):
    override fn read(self) -> string:
        return input()
""")
    assert any("effect" in str(item).lower() for item in error.value.exceptions)


def test_default_input_runs_only_when_argument_is_omitted() -> None:
    analysis = analyze("""fn ask(text: string = input()) -> string:
    return text

fn main() -> None:
    let safe: string = ask('ready')
""")
    assert analysis["symbols"]["ask"].type.effects == frozenset()
    assert analysis["symbols"]["ask"].type.default_effects == (frozenset({"Blocking"}),)


def test_omitted_input_default_propagates_to_caller() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn ask(text: string = input()) -> string:
    return text

fn caller() -> string:
    return ask()

fn main() -> None:
    let safe: Callable[string] = caller
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_supplied_input_default_does_not_taint_caller() -> None:
    analysis = analyze("""fn ask(text: string = input()) -> string:
    return text

fn caller() -> string:
    return ask('ready')

fn main() -> None:
    let safe: Callable[string] = caller
""")
    assert analysis["symbols"]["caller"].type.effects == frozenset()


def test_typed_callable_alias_keeps_omitted_default_effect() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn ask(text: string = input()) -> string:
    return text

fn caller() -> string:
    let alias: Callable[string, string] = ask
    return alias()

fn main() -> None:
    let callback: Callable[string] = caller
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)
    assert not any("expects 1 argument" in str(item).lower() for item in error.value.exceptions)


def test_forward_call_preserves_omitted_default_effect() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn caller() -> string:
    return ask()

fn ask(text: string = input()) -> string:
    return text

fn main() -> None:
    let safe: Callable[string] = caller
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize(
    "source",
    [
        "class Reader:\n    fn read(self) -> string & {Missing}:\n        return 'ok'\n",
        "protocol Reader:\n    fn read(self) -> string & {Missing}:\n        ...\n",
        "fn main() -> None:\n    let f = lambda -> string & {Missing} => 'ok'\n",
        "fn use(f: Callable[string] & {Missing}) -> None:\n    print('ok')\n",
    ],
)
def test_unknown_effect_is_rejected_in_every_signature(source: str) -> None:
    with pytest.raises((SemanticError, ExceptionGroup)) as error:
        analyze(source)
    errors = error.value.exceptions if isinstance(error.value, ExceptionGroup) else (error.value,)
    assert any("Unknown effect 'Missing'" in str(item) for item in errors)


@pytest.mark.parametrize(
    "source",
    [
        """effect IO:
    fn read() -> string:
        ...

class Reader:
    fn new(self) & {IO}:
        perform IO.read()

fn main() -> None:
    let reader: Reader = Reader()
""",
        """effect IO:
    fn read() -> string:
        ...

class Box[T]:
    value: T

    fn new(self, value: T) & {IO}:
        perform IO.read()
        self.value = value

fn main() -> None:
    let box: Box[int32] = Box(1)
""",
        """effect IO:
    fn read() -> string:
        ...

class Parent:
    fn new(self) & {IO}:
        perform IO.read()

class Child(Parent):
    fn new(self):
        super()

fn main() -> None:
    let child: Child = Child()
""",
    ],
)
def test_constructor_and_super_calls_check_effects(source: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("Unhandled effect 'IO'" in str(item) for item in error.value.exceptions), [
        str(item) for item in error.value.exceptions
    ]


def test_multiple_inheritance_super_checks_each_parent_effect() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

class Left:
    fn new(self) & {IO}:
        perform IO.read()

class Right:
    fn new(self):
        print('ready')

class Child(Left, Right):
    fn new(self):
        super()

fn main() -> None:
    let child: Child = Child()
""")
    assert any("Unhandled effect 'IO'" in str(item) for item in error.value.exceptions), [
        str(item) for item in error.value.exceptions
    ]


def test_interpolation_propagates_inferred_blocking_from_to_string() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""class Secret:
    fn to_string(self) -> string:
        return input()

fn render(value: Secret) -> string:
    return `value {value}`

fn main() -> None:
    let callback: Callable[Secret, string] = render
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_interpolation_checks_declared_to_string_effect() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

class Secret:
    fn to_string(self) -> string & {IO}:
        return perform IO.read()

fn render(value: Secret) -> string:
    return `value {value}`
""")
    assert any("Unhandled effect 'IO'" in str(item) for item in error.value.exceptions)


def test_c3_selected_method_must_fit_every_base_effect_contract() -> None:
    with pytest.raises((SemanticError, ExceptionGroup)) as error:
        analyze("""effect IO:
    fn read() -> string:
        ...

class Left:
    fn read(self) -> string & {IO}:
        return perform IO.read()

class Right:
    fn read(self) -> string:
        return 'safe'

class Both(Left, Right):
    value: int32 = 1
""")
    errors = error.value.exceptions if isinstance(error.value, ExceptionGroup) else (error.value,)
    assert any("effect" in str(item).lower() for item in errors)


def test_c3_selected_pure_method_can_satisfy_effectful_base() -> None:
    analysis = analyze("""effect IO:
    fn read() -> string:
        ...

class Left:
    fn read(self) -> string:
        return 'pure'

class Right:
    fn read(self) -> string & {IO}:
        return perform IO.read()

class Both(Left, Right):
    value: int32 = 1
""")
    assert analysis["diagnostics"] == []


def test_member_named_input_does_not_infer_builtin_blocking() -> None:
    analysis = analyze("""class Keypad:
    fn input(self) -> string:
        return 'safe'

fn read(device: Keypad) -> string:
    return device.input()

fn main() -> None:
    let callback: Callable[Keypad, string] = read
""")
    assert analysis["symbols"]["read"].type.effects == frozenset()


def test_union_does_not_collapse_option_callables_with_different_effects() -> None:
    pure = OptionType(FunctionType("callable", returns=STRING))
    effectful = OptionType(FunctionType("callable", returns=STRING, effects=frozenset({"IO"})))

    assert len(UnionType((pure, effectful)).members) == 2


def test_handled_constructor_and_interpolation_are_allowed() -> None:
    analysis = analyze("""effect IO:
    fn read() -> string:
        ...

class Secret:
    fn new(self) & {IO}:
        perform IO.read()

    fn to_string(self) -> string & {IO}:
        return perform IO.read()

fn main() -> None:
    let value: Secret = handle Secret():
        effect IO.read() => resume 'ok'
    let text: string = handle `value {value}`:
        effect IO.read() => resume 'ok'
""")
    assert analysis["diagnostics"] == []


def test_union_assignment_tries_next_member_after_protocol_mismatch() -> None:
    analyzer = SemanticAnalyzer({"type": ASTType.PROGRAM, "body": []})
    union = UnionType((ProtocolType("Reader"), INT32))

    assert analyzer._is_assignable(union, union)


def test_default_effects_distinguish_callable_types_in_unions() -> None:
    pure = FunctionType("callable", (STRING,), STRING, default_effects=(frozenset(),))
    blocking = FunctionType("callable", (STRING,), STRING, default_effects=(frozenset({"Blocking"}),))

    assert pure != blocking
    assert len(UnionType((OptionType(pure), OptionType(blocking))).members) == 2


def test_class_field_initializer_effect_propagates_to_construction() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""class Reader:
    text: string = input()

fn make() -> Reader:
    return Reader()

fn main() -> None:
    let callback: Callable[Reader] = make
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_record_field_default_effect_runs_only_when_omitted() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""record Answer:
    text: string = input()

fn missing() -> Answer:
    return Answer {}

fn main() -> None:
    let callback: Callable[Answer] = missing
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)

    analysis = analyze("""record Answer:
    text: string = input()

fn safe() -> Answer:
    return Answer { text: 'ready' }
""")
    assert analysis["symbols"]["safe"].type.effects == frozenset()


def test_pure_field_redeclaration_removes_inherited_initializer_effect() -> None:
    analysis = analyze("""class Parent:
    text: string = input()

class Child(Parent):
    text: string = 'ready'

fn make() -> Child:
    return Child()

fn main() -> None:
    let callback: Callable[Child] = make
""")
    assert analysis["symbols"]["make"].type.effects == frozenset()


def test_constructor_assignment_does_not_erase_selected_initializer_effect() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""class Parent:
    text: string = input()

class Child(Parent):
    fn new(self):
        self.text = 'ready'

fn make() -> Child:
    return Child()

fn main() -> None:
    let callback: Callable[Child] = make
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_multiple_inheritance_super_propagates_omitted_default_effect() -> None:
    analysis = analyze("""class Left:
    fn new(self, text: string = input()):
        print(text)

class Right:
    fn new(self):
        print('ready')

class Child(Left, Right):
    fn new(self):
        super()
""")
    assert analysis["symbols"]["Child"].methods["new"].type.effects == frozenset({"Blocking"})


def test_multiple_inheritance_super_skips_supplied_default_effect() -> None:
    analysis = analyze("""class Left:
    fn new(self, text: string = input()):
        print(text)

class Right:
    fn new(self):
        print('ready')

class Child(Left, Right):
    fn new(self):
        super(text='safe')
""")
    assert analysis["symbols"]["Child"].methods["new"].type.effects == frozenset()


def test_forward_class_construction_preserves_field_initializer_effect() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn make() -> Reader:
    return Reader()

class Reader:
    text: string = input()

fn main() -> None:
    let callback: Callable[Reader] = make
""")
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_forward_call_preserves_blocking_from_qualified_import() -> None:
    imported = FunctionSymbol("ask", FunctionType("ask", returns=STRING, effects=frozenset({"Blocking"})))
    module = ModuleSymbol("lib", ClassType("module.lib"), members={"ask": imported})
    source = """import lib

fn caller() -> string:
    return wrapper()

fn wrapper() -> string:
    return lib.ask()

fn main() -> None:
    let safe: Callable[string] = caller
"""
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast, modules={"lib": module}).analyze()
    assert any("cannot assign" in str(item).lower() for item in error.value.exceptions)


def test_forward_call_distinguishes_pure_import_from_blocking_local_name() -> None:
    imported = FunctionSymbol("ask", FunctionType("ask", returns=STRING))
    module = ModuleSymbol("lib", ClassType("module.lib"), members={"ask": imported})
    source = """import lib

fn main() -> None:
    let safe: Callable[string] = caller

fn caller() -> string:
    return lib.ask()

fn ask() -> string:
    return input()
"""
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast, modules={"lib": module}).analyze()
    assert not analysis["symbols"]["caller"].type.effects


def test_forward_callable_tracks_blocking_method_on_imported_class() -> None:
    reader_type = ClassType("Reader")
    method = FunctionSymbol(
        "read", FunctionType("read", (reader_type,), STRING, ("self",), effects=frozenset({"Blocking"})), is_pub=True
    )
    reader = ClassSymbol("Reader", reader_type, methods={"read": method})
    module = ModuleSymbol("lib", ClassType("module.lib"), members={"Reader": reader})
    source = """from lib import Reader

fn main() -> None:
    let pure: Callable[Reader, string] = caller

fn caller(value: Reader) -> string:
    return value.read()
"""
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast, modules={"lib": module}).analyze()
    diagnostics = [str(item) for item in error.value.exceptions]
    assert any("Blocking" in item for item in diagnostics), diagnostics


@pytest.mark.parametrize(("argument", "blocking"), [("", True), ("'ready'", False)])
def test_forward_callable_tracks_imported_method_default(argument: str, blocking: bool) -> None:
    reader_type = ClassType("Reader")
    default = ASTNode(ASTType.STRING_LITERAL, value="unused")
    method = FunctionSymbol(
        "read",
        FunctionType(
            "read",
            (reader_type, STRING),
            STRING,
            ("self", "text"),
            (None, default),
            default_effects=(frozenset(), frozenset({"Blocking"})),
        ),
        is_pub=True,
    )
    reader = ClassSymbol("Reader", reader_type, methods={"read": method})
    module = ModuleSymbol("lib", ClassType("module.lib"), members={"Reader": reader})
    source = """from lib import Reader

fn main() -> None:
    let pure: Callable[Reader, string] = caller

fn caller(value: Reader) -> string:
    return value.read(ARGUMENT)
""".replace("ARGUMENT", argument)
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()
    if blocking:
        with pytest.raises(ExceptionGroup) as error:
            SemanticAnalyzer(ast, modules={"lib": module}).analyze()
        assert any("Blocking" in str(item) for item in error.value.exceptions)
    else:
        analysis = SemanticAnalyzer(ast, modules={"lib": module}).analyze()
        assert not analysis["symbols"]["caller"].type.effects


@pytest.mark.parametrize(("argument", "blocking"), [("", True), ("'ready'", False)])
def test_forward_callable_tracks_imported_constructor_default(argument: str, blocking: bool) -> None:
    library = """class Reader:
    fn new(self, text: string = input()):
        print(text)
"""
    library_ast = Parser(Lexer("lib.sl", library.splitlines()).tokenize()).parse()
    reader = SemanticAnalyzer(library_ast, module_name="lib").analyze()["symbols"]["Reader"]
    module = ModuleSymbol("lib", ClassType("module.lib"), members={"Reader": reader})
    source = """from lib import Reader

fn main() -> None:
    let pure: Callable[Reader] = caller

fn caller() -> Reader:
    return Reader(ARGUMENT)
""".replace("ARGUMENT", argument)
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()
    if blocking:
        with pytest.raises(ExceptionGroup) as error:
            SemanticAnalyzer(ast, modules={"lib": module}).analyze()
        assert any("Blocking" in str(item) for item in error.value.exceptions)
    else:
        analysis = SemanticAnalyzer(ast, modules={"lib": module}).analyze()
        assert not analysis["symbols"]["caller"].type.effects


def test_forward_callable_tracks_imported_super_constructor_default() -> None:
    library = """class Parent:
    fn new(self, text: string = input()):
        print(text)
"""
    library_ast = Parser(Lexer("lib.sl", library.splitlines()).tokenize()).parse()
    parent = SemanticAnalyzer(library_ast, module_name="lib").analyze()["symbols"]["Parent"]
    module = ModuleSymbol("lib", ClassType("module.lib"), members={"Parent": parent})
    source = """from lib import Parent

class Child(Parent):
    fn new(self):
        super()

fn main() -> None:
    let pure: Callable[Child] = caller

fn caller() -> Child:
    return Child()
"""
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast, modules={"lib": module}).analyze()
    diagnostics = [str(item) for item in error.value.exceptions]
    assert any("Blocking" in item for item in diagnostics), diagnostics


def test_forward_callable_tracks_qualified_import_alias_with_blocking_default() -> None:
    default = ASTNode(ASTType.STRING_LITERAL, value="unused")
    imported = FunctionSymbol(
        "ask",
        FunctionType("ask", (STRING,), STRING, ("text",), (default,), default_effects=(frozenset({"Blocking"}),)),
    )
    module = ModuleSymbol("lib", ClassType("module.lib"), members={"ask": imported})
    source = """import lib

fn main() -> None:
    let pure: Callable[string] = caller

fn caller() -> string:
    let alias: Callable[string, string] = lib.ask
    return alias()
"""
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast, modules={"lib": module}).analyze()
    assert any("Blocking" in str(item) for item in error.value.exceptions)


def test_default_distinguishes_imported_function_from_local_name() -> None:
    default = ASTNode(ASTType.STRING_LITERAL, value="ready")
    imported = FunctionSymbol(
        "ask",
        FunctionType("ask", (STRING,), STRING, ("text",), (default,), default_effects=(frozenset(),)),
    )
    module = ModuleSymbol("lib", ClassType("module.lib"), members={"ask": imported})
    source = """import lib

effect IO:
    fn read() -> string:
        ...

fn main() -> None:
    print(choose())

fn choose(value: string = lib.ask()) -> string:
    return value

fn ask(value: string = read()) -> string:
    return value

fn read() -> string & {IO}:
    return perform IO.read()
"""
    ast = Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast, modules={"lib": module}).analyze()
    assert not analysis["symbols"]["choose"].type.default_effects[0]
