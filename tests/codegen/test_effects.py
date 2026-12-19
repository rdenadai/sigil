"""Code generation for the effects corpus.

Every case here traces to docs/examples/04-expert/20-effects.sl or
docs/examples/04-expert/20b-effects-result-catch.sl.
"""

import re
from types import SimpleNamespace

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import INT32, FunctionType
from src.codegen import CodeGenerator
from src.codegen.base import CodegenError
from src.codegen.classes import ClassCodegenMixin
from src.codegen.expressions.effects.cps.clauses.flow import ClauseFlowCPSCodegenMixin
from src.lexer import Lexer
from src.parser import ASTNode, ASTType, Parser


def test_handler_loop_continue_uses_continue_callback_not_fallthrough() -> None:
    class Flow(ClauseFlowCPSCodegenMixin):
        def _cps_clause_runtime(self):
            return None, None, None

    flow = Flow()
    runner = SimpleNamespace(function_type=SimpleNamespace(return_type=None))
    options = {
        "owns_request": False,
        "on_fallthrough": lambda *_: "fallthrough",
        "on_continue": lambda *_: "continue",
    }
    assert flow._emit_cps_clause_stage([], runner, None, {}, **options) == "fallthrough"
    assert (
        flow._emit_cps_clause_stage([ASTNode(ASTType.CONTINUE_STATEMENT)], runner, None, {}, **options) == "continue"
    )


def test_handler_loop_consecutive_suspensions_do_not_expand_exponentially() -> None:
    # docs/examples/04-expert/20-effects.sl: sequential branches share continuations.
    source = """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(flags: list[bool]) -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            for flag in flags:
BODY
            return 9

fn main() -> None:
    let flags: list[bool] = [true]
    let result: int32 = handle route(flags):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
"""

    def generate(count: int) -> str:
        body = "\n".join(
            f"                if flag:\n"
            f"                    let value{index}: int32 = perform Choice.second()\n"
            f"                    resume value{index}"
            for index in range(count)
        )
        ast = Parser(Lexer("effects.sl", source.replace("BODY", body).splitlines()).tokenize()).parse()
        return CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()

    small = generate(2)
    large = generate(5)
    binding.parse_assembly(large).verify()
    assert ".sigil.effect.clause.join." in large
    assert len(large) < 5 * len(small)


def test_handler_loop_allocates_template_scratch_in_entry() -> None:
    # docs/examples/04-expert/20-effects.sl: iterative loops reuse template storage.
    source = """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn observe(text: string) -> None:
    return None

fn route(callback: Callable[int32] & {Choice}, values: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                observe(`item:{value}`)
                resume 0
            return 9

fn main() -> int32:
    let values: list[string] = ['x']
    return handle route(choose, values):
        effect Choice.first() => resume 0
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    functions = [f for f in module.functions if ".sigil.effect.clause.loop." in f.name and not f.is_declaration]
    assert functions
    for function in functions:
        blocks = list(function.blocks)
        assert any("template_pieces" in str(instruction) for instruction in blocks[0].instructions)


def test_conditional_resume_loop_does_not_duplicate_following_branches() -> None:
    # docs/examples/04-expert/20-effects.sl: sequential conditionals produce bounded IR.
    branches = "".join("                if n == 999:\n                    n := n\n" for _ in range(8))
    source = """effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.pick()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.pick():
            let n: int32 = 0
            loop n < 1:
BRANCHES                if n == 0:
                    resume n
                n := n + 1
            return 9
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.pick() => resume 0
    print(result)
""".replace("BRANCHES", branches)
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    llvm_ir = CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()
    binding.parse_assembly(llvm_ir).verify()
    assert len(llvm_ir) < 500_000


@pytest.mark.parametrize(
    ("header", "prefix", "suffix"),
    [
        ("for n in 0..1:", "", ""),
        ("loop n < 1:", "            let n: int32 = 0\n", "                n := n + 1\n"),
    ],
)
@pytest.mark.parametrize("count", [8, 12])
def test_forwarded_conditional_resume_does_not_duplicate_tail(
    header: str, prefix: str, suffix: str, count: int
) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarded loops share sequential branches.
    branches = "".join("                if n == 999:\n                    print(n)\n" for _ in range(count))
    source = (
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + perform Choice.second()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
PREFIX            HEADER
                if n == 0:
                    resume n
BRANCHESSUFFIX            return 9
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""".replace("PREFIX", prefix)
        .replace("HEADER", header)
        .replace("BRANCHES", branches)
        .replace("SUFFIX", suffix)
    )
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    llvm_ir = CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()
    binding.parse_assembly(llvm_ir).verify()
    assert len(llvm_ir) < 400_000


def test_effect_reachability_handles_long_forward_chain() -> None:
    # docs/examples/04-expert/20-effects.sl: long call chains still reach operations.
    count = 400
    functions = [f"fn f{index}() -> int32 & {{Choice}}:\n    return f{index + 1}()" for index in range(count - 1)]
    functions.append(f"fn f{count - 1}() -> int32 & {{Choice}}:\n    return perform Choice.pick()")
    source = "effect Choice:\n    fn pick() -> int32:\n        ...\n\n" + "\n".join(functions)
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    codegen = CodeGenerator(SemanticAnalyzer(ast).analyze())
    assert all(codegen._function_has_perform(node) for node in ast["body"] if node.type == ASTType.FUNCTION_DECLARATION)


@pytest.mark.parametrize(
    "function",
    [
        "fn leaf() -> None & {E}:\n    try:\n        return None\n    finally:\n        print('cleanup')",
        "fn helper() -> Result[int32, string]:\n    return Err('bad')\n\n"
        "fn leaf() -> Result[int32, string] & {E}:\n"
        "    let value: int32 = try helper()\n    return Ok(value)",
    ],
)
def test_effect_declared_function_uses_outcome_abi_on_try_exit(function: str) -> None:
    # docs/examples/04-expert/20-effects.sl: effect declarations retain their ABI without suspension.
    source = "effect E:\n    fn signal() -> None:\n        ...\n\n" + function
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


@pytest.mark.parametrize("count", [8, 16])
def test_sequential_effectful_conditionals_do_not_duplicate_tail_exponentially(count: int) -> None:
    # docs/examples/04-expert/20-effects.sl: control flow scales with program size.
    conditions = "".join("    if flag:\n        print('branch')\n" for _ in range(count))
    source = f"""effect Choice:
    fn pick() -> int32:
        ...

fn choose(flag: bool) -> int32 & {{Choice}}:
{conditions}    return perform Choice.pick()
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    output = CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()
    binding.parse_assembly(output).verify()
    assert len(output) < count * 12_500


@pytest.mark.parametrize(
    ("terminal", "callback", "result"),
    [
        (
            "reduce(range(1, 4), 0, callback)",
            "fn callback(total: int32, item: int32) -> int32 & {Choice}:\n    return total + perform Choice.pick(item)",
            "Result[int32, PipelineError]",
        ),
        (
            "each(range(1, 4), callback)",
            "fn callback(item: int32) -> None & {Choice}:\n    perform Choice.pick(item)",
            "Result[None, PipelineError]",
        ),
    ],
)
def test_effectful_terminal_callback_emits_valid_cps(terminal: str, callback: str, result: str) -> None:
    # docs/examples/04-expert/20-effects.sl: no executable wrong-ABI callback.
    source = f"""effect Choice:
    fn pick(value: int32) -> int32:
        ...

{callback}

fn main() -> None:
    let value: {result} = handle {terminal}:
        effect Choice.pick(item) => resume item
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_effectful_lambda_argument_expression_emits_valid_ir() -> None:
    # docs/examples/04-expert/20-effects.sl: lambda operation arguments are evaluated before suspension.
    source = """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn main() -> None:
    let callback: Callable[int32, int32] & {Choice} = lambda n: int32 -> int32 & {Choice} => perform Choice.pick(n + 1)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_function_substitution_keeps_effects_and_default_effects() -> None:
    signature = FunctionType(
        "callback",
        (INT32,),
        INT32,
        ("value",),
        (ASTNode(ASTType.INTEGER_LITERAL, value=1),),
        frozenset({"Choice"}),
        (frozenset({"Blocking"}),),
    )

    substituted = ClassCodegenMixin._substitute_type(signature, {})

    assert substituted.effects == signature.effects
    assert substituted.default_effects == signature.default_effects


def test_nested_handle_capture_mutation_lowers_to_valid_ir() -> None:
    source = """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    print('safe')
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_generic_nested_handle_specializes_managed_result() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> string & {Choice}:
    perform Choice.pick()
    return 'value'

fn route[T](callback: Callable[T] & {Choice}) -> T & {Choice}:
    let result: T = handle callback():
        effect Choice.pick() => resume 1
    return result

fn main() -> None:
    let result: string = handle route[string](choose):
        effect Choice.pick() => resume 0
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


@pytest.mark.parametrize(("return_type", "body"), [("None", "print('ok')"), ("Option[int32]", "return 1")])
def test_pure_protocol_witness_supports_effectful_requirement(return_type: str, body: str) -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

protocol Provider:
    fn provide(self) -> RETURN_TYPE & {Choice}:
        ...

class Concrete:
    fn provide(self) -> RETURN_TYPE:
        BODY

fn main() -> None:
    let provider: Provider = Concrete()
""".replace("RETURN_TYPE", return_type).replace("BODY", body)
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


@pytest.mark.parametrize(
    "result_type",
    [
        "union[int32, string]",
        "Option[union[int32, string]]",
        "Result[int32, union[int32, string]]",
        "tuple[int32, union[int32, string]]",
        "Option[tuple[int32, complex]]",
        "union[int32, complex]",
    ],
)
def test_effect_operation_result_support_is_checked_before_runtime(result_type: str) -> None:
    source = """effect Choice:
    fn pick() -> RESULT_TYPE:
        ...

fn unused() -> int32 & {Choice}:
    perform Choice.pick()
    return 1

fn main() -> None:
    print('safe')
""".replace("RESULT_TYPE", result_type)
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_effect_operation_union_with_callable_member_is_gated() -> None:
    # docs/examples/04-expert/20-effects.sl: an operation layout without value operations is rejected.
    source = """effect Choice:
    fn pick() -> Union[int32, Callable[int32, int32]]:
        ...

fn unused() -> int32 & {Choice}:
    perform Choice.pick()
    return 1

fn main() -> None:
    print('safe')
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    with pytest.raises(CodegenError, match="Continuation lowering is required"):
        CodeGenerator(analysis).generate()


def test_generic_effectful_function_specialization_compiles() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> T & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: int32 = handle choose[int32](42):
        effect Choice.pick() => resume 1
    print(value)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_generic_effectful_function_supports_complex_specialization() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> T & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: complex = handle choose[complex](complex(1.0, 2.0)):
        effect Choice.pick() => resume 1
    print(value)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


@pytest.mark.parametrize("value_type", ["complex", "Option[complex]"])
def test_generic_effectful_capture_complex_specialization(value_type: str) -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> int32 & {Choice}:
    let copy: T = value
    perform Choice.pick()
    return 1

fn main() -> None:
    let value: VALUE_TYPE = complex(1.0, 2.0)
    let result: int32 = handle choose[VALUE_TYPE](value):
        effect Choice.pick() => resume 0
    print(result)
""".replace("VALUE_TYPE", value_type)
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


@pytest.mark.parametrize("field_type", ["complex", "Option[complex]"])
@pytest.mark.parametrize("payload", ["Box", "Option[Box]"])
def test_effectful_record_containing_complex_specialization(field_type: str, payload: str) -> None:
    # docs/examples/04-expert/20-effects.sl: captured aggregate ABIs must be clone-safe.
    source = """effect Choice:
    fn pick() -> int32:
        ...

record Box:
    value: FIELD

fn choose(value: PAYLOAD) -> PAYLOAD & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: PAYLOAD = Box {value: complex(1.0, 2.0)}
    let result: PAYLOAD = handle choose(value):
        effect Choice.pick() => resume 2
""".replace("FIELD", field_type).replace("PAYLOAD", payload)
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


@pytest.mark.parametrize(
    "result_type,answer", [("complex", "complex(1.0, 2.0)"), ("Option[complex]", "complex(1.0, 2.0)")]
)
def test_direct_handle_complex_operation_result(result_type: str, answer: str) -> None:
    # docs/examples/04-expert/20-effects.sl: unsupported aggregate ABIs remain gated.
    source = """effect Choice:
    fn pick() -> RESULT:
        ...

fn main() -> None:
    let result: RESULT = handle perform Choice.pick():
        effect Choice.pick() => resume ANSWER
""".replace("RESULT", result_type).replace("ANSWER", answer)
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_none_tail_perform_uses_declared_operation_argument_abi() -> None:
    # docs/examples/04-expert/20-effects.sl: performed arguments use the operation's ABI.
    source = """effect Choice:
    fn put(value: Option[string]) -> None:
        ...

fn choose(text: string) -> None & {Choice}:
    return perform Choice.put(text)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    ir_text = CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()
    binding.parse_assembly(ir_text).verify()
    (request,) = re.findall(r"alloca (%\"sigil\.frame\.\d+\")\n", ir_text)
    assert f"{request} = type {{i8*, i8*, {{i1, i8*}}}}" in ir_text


def test_effect_operation_record_containing_complex() -> None:
    # docs/examples/04-expert/20-effects.sl: operation records preserve their payload ABI.
    source = """record Box:
    value: complex

effect Choice:
    fn pick(value: Box) -> Box:
        ...

fn choose(value: Box) -> Box & {Choice}:
    return perform Choice.pick(value)

fn main() -> None:
    let value: Box = Box {value: complex(1.0, 2.0)}
    let result: Box = handle choose(value):
        effect Choice.pick(answer) => resume answer
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_effectful_generic_record_containing_complex_compiles() -> None:
    # docs/examples/04-expert/20-effects.sl: generic record fields are specialized before lowering.
    source = """record Box[T]:
    value: T

effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Box[complex]) -> Box[complex] & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: Box[complex] = Box[complex] {value: complex(1.0, 2.0)}
    let result: Box[complex] = handle choose(value):
        effect Choice.pick() => resume 2
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_effectful_local_complex_capture_has_clone_callbacks() -> None:
    # docs/examples/04-expert/20-effects.sl: local complex captures are copied into frames.
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: complex = complex(1.0, 2.0)
    perform Choice.pick()
    print(value)
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 0
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    ir_text = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir_text).verify()
    assert "complex_frame_copy" in ir_text


@pytest.mark.parametrize("value_type", ["union[int32, string]", "Option[union[int32, string]]"])
def test_generic_effectful_capture_checks_union_specialization(value_type: str) -> None:
    # docs/examples/04-expert/20-effects.sl: only supported captures reach executable IR.
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> int32 & {Choice}:
    let copy: T = value
    perform Choice.pick()
    return 1

fn main() -> None:
    let value: VALUE_TYPE = 7
    let result: int32 = handle choose[VALUE_TYPE](value):
        effect Choice.pick() => resume 0
    print(result)
""".replace("VALUE_TYPE", value_type)
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_generic_effectful_optional_specialization_compiles() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: Option[T]) -> Option[T] & {Choice}:
    let copy: Option[T] = value
    perform Choice.pick()
    return copy

fn main() -> None:
    let text: Option[string] = 'owned'
    let result: Option[string] = handle choose[string](text):
        effect Choice.pick() => resume 1
    print(result == text)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_generic_nested_effectful_optional_specialization_compiles() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: Option[T]) -> Option[T] & {Choice}:
    perform Choice.pick()
    return value

fn wrap[T](value: Option[T]) -> Option[T] & {Choice}:
    let result: Option[T] = choose[T](value)
    return result

fn main() -> None:
    let text: Option[string] = 'owned'
    let result: Option[string] = handle wrap[string](text):
        effect Choice.pick() => resume 1
    print(result == text)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()
    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_pure_assert_in_effectful_cleanup_compiles_without_runtime_stub() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn unused() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        assert true

fn main() -> None:
    print('safe')
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert "unsupported_effect:" not in ir


def test_effectful_call_frame_retains_class_receiver() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

class Choices:
    value: int32 = 5

    fn choose(self) -> int32 & {Choice}:
        let first: int32 = pick()
        let second: int32 = pick()
        return first + second + self.value

fn main() -> None:
    let receiver: Choices = Choices()
    let result: int32 = handle receiver.choose():
        effect Choice.pick() => resume 2
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    ir = CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()
    frame_retain = re.search(r'define private void @"\.sigil\.effect\.frame\.\d+\.retain".*?\{(.*?)\n\}', ir, re.S)
    assert frame_retain is not None
    assert "sigil_class_retain" in frame_retain.group(1)


def test_perform_through_function_emits_verified_continuation_ir() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let value: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(value)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert "sigil_effect_frame_new" in ir


def test_managed_continuation_uses_runtime_frame_clone() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    shared.append(picked)
    return len(shared)

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle choose(shared):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert "sigil_effect_frame_clone" in ir


def test_cps_resume_function_reads_heap_captured_parameter() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn main() -> None:
    let amount: int32 = 5
    let result: int32 = handle choose(amount):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert "sigil_effect_frame_new" in ir
    assert "sigil_effect_frame_clone" in ir


def test_effectful_function_handle_uses_cloned_frame() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn main() -> None:
    let result: int32 = handle choose(5):
        effect Choice.pick() => resume 2
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert "sigil_effect_frame_clone" in ir


def test_effectful_string_function_uses_generic_cps_entry() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    return `{label}:{picked}`

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle choose(label):
        effect Choice.pick() => resume 1
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert re.search(r'call .*@"sigil__choose"\(', ir)
    assert "unsupported_effect:" not in ir


def test_effectful_conditional_function_uses_generic_cps_entry() -> None:
    source = """effect Choice:
    fn decide() -> bool:
        ...

fn choose(offset: int32) -> int32 & {Choice}:
    if perform Choice.decide():
        return offset + 10
    else:
        return offset + 20

fn main() -> None:
    let result: int32 = handle choose(5):
        effect Choice.decide() => resume true
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert re.search(r'call .*@"sigil__choose"\(', ir)
    assert "unsupported_effect:" not in ir


def test_tail_recursive_effectful_cps_entry_calls_itself() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(remaining - 1)
    else:
        return perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose(3):
        effect Choice.pick() => resume 2
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert len(re.findall(r'call .*@"sigil__choose"\(', ir)) == 2


def test_cps_resume_function_handles_direct_perform() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert "sigil_effect_frame_new" in ir


def test_cps_resume_function_retains_string_capture() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let selected: int32 = perform Choice.pick()
    return `{label}:{selected}`

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle choose(label):
        effect Choice.pick() => resume 1
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert "sigil_string_retain" in ir
    assert "sigil_effect_frame_clone" in ir


def test_cps_resume_function_transfers_direct_list_result() -> None:
    source = """effect Choice:
    fn pick() -> list[int32]:
        ...

fn choose() -> list[int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let shared: list[int32] = [1]
    let result: list[int32] = handle choose():
        effect Choice.pick() => resume shared
    print(len(result))
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert "sigil_list_retain" in ir


def test_cps_resume_function_uses_suspended_binding() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    return picked + 10

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert re.search(r'define private .*@"sigil__choose\.effect\.stage\.', ir)


def test_cps_resume_function_runs_suffix_with_managed_capture() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    print(label)
    return `{label}:{picked}`

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle choose(label):
        effect Choice.pick() => resume 1
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert re.search(r'define private .*@"sigil__choose\.effect\.stage\.', ir)
    assert "sigil_string_retain" in ir


def test_effectful_recursive_call_emits_verified_llvm() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return choose() + perform Choice.pick()

fn main() -> None:
    let value: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(value)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    ir = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir).verify()
    assert '@"sigil__choose"' in ir


def test_mutable_callable_dispatch_emits_verified_llvm() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn other() -> int32 & {Choice}:
    return perform Choice.pick() + 20

fn main() -> None:
    let operation: Callable[int32] & {Choice} = choose
    operation := other
    let value: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(value)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_reassigned_factory_alias_emits_runtime_cps_dispatch() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn pass_through(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = pass_through(choose)
    let value: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(value)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_abort_in_resumed_conditional_emits_nonlocal_cps_exit() -> None:
    source = """effect Choice:
    fn pick() -> bool:
        ...
    fn again() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let selected: bool = perform Choice.pick()
    if selected:
        return perform Choice.again() + 10
    else:
        return 20

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let branch: int32 = resume true
            print(99)
            return branch
        effect Choice.again() => abort 7
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_partial_managed_handler_emits_deep_cps_dispatch() -> None:
    source = """effect Choice:
    fn first() -> string:
        ...
    fn second() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[string] & {Choice}) -> string & {Choice}:
    return handle callback():
        effect Choice.second() => resume 'inner'

fn main() -> None:
    let result: string = handle route(choose):
        effect Choice.first() => resume 'outer'
        effect Choice.second() => resume 'fallback'
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_unknown_managed_callable_emits_mutable_handler_body() -> None:
    source = """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.pick()

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle operation():
        effect Choice.pick():
            let first: string = resume 'one'
            first := `changed:{first}`
            return first
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


@pytest.mark.parametrize("call", ["operation()", "apply(operation)", "apply_plus(operation)", "apply_bound(operation)"])
def test_mutable_callable_with_unknown_alias_target_compiles(call: str) -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn other() -> int32 & {Choice}:
    return perform Choice.pick() + 20

fn apply(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback()

fn apply_plus(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback() + 5

fn apply_bound(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let value: int32 = callback()
    return value + 5

fn main() -> None:
    let delta: int32 = 5
    let operation: Callable[int32] & {Choice} = choose
    let alias: Callable[int32] & {Choice} = other
    if input() == 'choose':
        alias := lambda -> int32 & {Choice} => choose() + delta * 2
    operation := alias
    let value: int32 = handle CALL_EXPRESSION:
        effect Choice.pick() => resume 2
    print(value)
""".replace("CALL_EXPRESSION", call)
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_shadowed_mutable_alias_emits_runtime_dispatch() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let alias: Callable[int32] & {Choice} = choose
    let operation: Callable[int32] & {Choice} = choose
    if true:
        let alias: Callable[int32] & {Choice} = lambda -> int32 & {Choice} => choose()
        operation := alias
    let result: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_parameterized_callable_with_unknown_alias_target_emits_runtime_cps() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn choose(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn other(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount + 20

fn apply(callback: Callable[int32, int32] & {Choice}, amount: int32) -> int32 & {Choice}:
    return callback(amount)

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = choose
    let alias: Callable[int32, int32] & {Choice} = choose
    if input() == 'other':
        alias := lambda amount: int32 -> int32 & {Choice} => other(amount)
    operation := alias
    let amount: int32 = 5
    let value: int32 = handle apply(operation, amount):
        effect Choice.pick() => resume 2
    print(value)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


@pytest.mark.parametrize("forwarded", ["inner(second, first)", "inner(first, first)"])
def test_effectful_wrapper_lowers_reordered_or_repeated_arguments(forwarded: str) -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn inner(first: int32, second: int32) -> int32 & {Choice}:
    return perform Choice.pick() + first + second

fn outer(first: int32, second: int32) -> int32 & {Choice}:
    return FORWARDED

fn main() -> None:
    let result: int32 = handle outer(1, 2):
        effect Choice.pick() => resume 3
    print(result)
""".replace("FORWARDED", forwarded)
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_effectful_wrapper_defers_pure_call_suffix() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn fixed() -> int32:
    return 5

fn inner(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn outer(amount: int32) -> int32 & {Choice}:
    return inner(amount) + fixed()

fn main() -> None:
    let result: int32 = handle outer(5):
        effect Choice.pick() => resume 1
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_effectful_wrapper_prefix_lowers_computed_argument_ordering() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn fixed() -> int32:
    print(1)
    return 5

fn inner(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn outer(amount: int32) -> int32 & {Choice}:
    print(2)
    return inner(amount)

fn main() -> None:
    let result: int32 = handle outer(fixed()):
        effect Choice.pick() => resume 1
    print(result)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_multi_shot_suffix_compiles_effectful_append_method() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

class Sink:
    fn append(self, value: int32) -> None & {Choice}:
        print(value)

fn choose(sink: Sink) -> int32 & {Choice}:
    let chosen: int32 = perform Choice.pick()
    sink.append(chosen)
    return chosen

fn main() -> None:
    let sink: Sink = Sink()
    let value: int32 = handle choose(sink):
        effect Choice.pick() => resume 1
    print(value)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_conditional_effectful_condition_compiles_with_handler() -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn condition() -> bool & {Choice}:
    return true

fn choose() -> int32 & {Choice}:
    if condition():
        return perform Choice.pick() + 10
    else:
        return 7

fn main() -> None:
    let value: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(value)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_list_operation_argument_emits_verified_ir() -> None:
    source = """effect Choice:
    fn pick(values: list[int32]) -> int32:
        ...

fn main() -> None:
    let values: list[int32] = [1]
    let value: int32 = handle perform Choice.pick(values):
        effect Choice.pick(captured) => resume 7
    print(value)
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_handle_compiles_perform_from_omitted_default() -> None:
    source = """effect IO:
    fn read() -> string:
        ...

fn ask(text: string = perform IO.read()) -> string:
    return text

fn main() -> None:
    let answer: string = handle ask():
        effect IO.read() => resume 'safe'
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_handle_compiles_effectful_to_string_interpolation() -> None:
    source = """effect IO:
    fn read() -> string:
        ...

class Secret:
    fn to_string(self) -> string & {IO}:
        return 'safe'

fn main() -> None:
    let value: Secret = Secret()
    let text: string = handle `{value}`:
        effect IO.read() => resume 'safe'
"""
    ast = Parser(Lexer("effects.sl", source.splitlines()).tokenize()).parse()
    analysis = SemanticAnalyzer(ast).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()
