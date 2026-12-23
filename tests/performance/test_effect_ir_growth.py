"""IR growth budgets for effect lowering; coverage program: docs/examples/04-expert/20-effects.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from tests.performance.test_pipeline_performance import lex_source, parse_tokens


@pytest.mark.performance
@pytest.mark.parametrize("capture", ["none", "string", "list"])
@pytest.mark.parametrize("work", ["none", "print", "assign", "between", "binding", "break"])
@pytest.mark.parametrize("named", [False, True])
def test_sequential_handler_suspending_loops_ir_growth(capture: str, work: str, named: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: each continuation is emitted once.
    def ir_size(count: int) -> int:
        parameter = {"none": "", "string": "text: string", "list": "text: list[int32]"}[capture]
        declaration = {
            "none": "",
            "string": "            let label: string = 'value'\n",
            "list": "            let label: list[int32] = [1]\n",
        }[capture]
        if work == "assign":
            declaration += "            let total: int32 = 0\n"
        if named:
            declaration += "".join(f"            let span{index} = 0..2\n" for index in range(count))
        source = (
            "effect Choice:\n"
            "    fn first() -> int32:\n"
            "        ...\n"
            f"    fn next({parameter}) -> int32:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return perform Choice.first()\n"
            "fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:\n"
            "    return handle callback():\n"
            "        effect Choice.first():\n"
            + declaration
            + "".join(
                f"            for item{index} in {'span' + str(index) if named else '0..2'}:\n"
                f"                let value{index} = perform Choice.next({'label' if capture != 'none' else ''})\n"
                + (
                    f"                print(value{index})\n"
                    if work == "print"
                    else f"                total := total + value{index}\n"
                    if work == "assign"
                    else "                break\n"
                    if work == "break"
                    else ""
                )
                + (
                    "            print(99)\n"
                    if work == "between"
                    else f"            let extra{index}: int32 = {index}\n"
                    if work == "binding"
                    else ""
                )
                for index in range(count)
            )
            + (
                f"            return resume extra{count - 1}\n"
                if work == "binding"
                else "            return resume 1\n"
            )
            + "fn main() -> None:\n"
            "    let result: int32 = handle route(choose):\n"
            "        effect Choice.first() => resume 0\n"
            f"        effect Choice.next({'text' if capture != 'none' else ''}) => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(4) < 3 * ir_size(2)


@pytest.mark.performance
def test_sequential_suspending_range_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            + "".join(f"    for item{index} in 0..=2:\n        perform Choice.pick()\n" for index in range(count))
            + "    return 0\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose():\n"
            "        effect Choice.pick() => resume 1\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 4 * ir_size(8)


@pytest.mark.performance
def test_handler_match_guard_capture_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn first() -> int32:\n"
            "        ...\n"
            "    fn guard() -> bool:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return perform Choice.first()\n"
            "fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:\n"
            "    return handle callback():\n"
            "        effect Choice.first():\n"
            "            match 1:\n"
            + "".join(
                f"                {index} if perform Choice.guard() => print({index})\n" for index in range(count)
            )
            + "                _ => print(0)\n"
            "            return resume 1\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle route(choose):\n"
            "        effect Choice.first() => resume 0\n"
            "        effect Choice.guard() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(64) < 3 * ir_size(32)


@pytest.mark.performance
@pytest.mark.parametrize("alternating", [False, True])
def test_handler_effectful_short_circuit_guard_ir_growth(alternating: bool) -> None:
    def ir_size(count: int) -> int:
        guard = "perform Choice.guard()"
        for index in range(1, count):
            operator = "or" if alternating and index % 2 else "and"
            guard = f"perform Choice.guard() {operator} ({guard})"
        source = (
            "effect Choice:\n"
            "    fn first() -> int32:\n"
            "        ...\n"
            "    fn guard() -> bool:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return perform Choice.first()\n"
            "fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:\n"
            "    return handle callback():\n"
            "        effect Choice.first():\n"
            "            match 1:\n"
            f"                1 if {guard} => print(1)\n"
            "                _ => print(0)\n"
            "            return resume 1\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle route(choose):\n"
            "        effect Choice.first() => resume 0\n"
            "        effect Choice.guard() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(12) < 4 * ir_size(6)


@pytest.mark.performance
def test_sequential_handler_effectful_match_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn first() -> int32:\n"
            "        ...\n"
            "    fn guard() -> bool:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return perform Choice.first()\n"
            "fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:\n"
            "    return handle callback():\n"
            "        effect Choice.first():\n"
            + "".join(
                "            match 1:\n"
                "                1 if perform Choice.guard() => print(1)\n"
                "                _ => print(0)\n"
                for _ in range(count)
            )
            + "            return resume 1\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle route(choose):\n"
            "        effect Choice.first() => resume 0\n"
            "        effect Choice.guard() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(12) < 4 * ir_size(6)


@pytest.mark.performance
@pytest.mark.parametrize("extra_locals", [False, True])
def test_sequential_cps_match_guards_share_suffix(extra_locals: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: both outcomes continue after each match.
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn guard() -> bool:\n"
            "        ...\n"
            "fn choose(value: int32) -> int32 & {Choice}:\n"
            + "".join(
                (f"    let unused{i} = value + {i}\n" if extra_locals else "")
                + "    match value:\n        1 if perform Choice.guard() => print(1)\n        _ => print(0)\n"
                for i in range(count)
            )
            + "    return value\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(1):\n"
            "        effect Choice.guard() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(8) < 3 * ir_size(4)
    small = ir_size(16)
    assert ir_size(32) < 3 * small
    assert ir_size(512) < 40 * small


@pytest.mark.performance
def test_handler_effectful_match_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn first() -> int32:\n"
            "        ...\n"
            "    fn guard() -> bool:\n"
            "        ...\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return perform Choice.first()\n"
            "fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:\n"
            "    return handle callback():\n"
            "        effect Choice.first():\n"
            "            match 1:\n"
            + "".join(
                f"                {index} if perform Choice.guard() => print({index})\n" for index in range(count)
            )
            + "                _ => print(0)\n"
            "            return resume 1\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle route(choose):\n"
            "        effect Choice.first() => resume 0\n"
            "        effect Choice.guard() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(12) < 4 * ir_size(6)


@pytest.mark.performance
def test_effectful_intermediate_match_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> bool:\n"
            "        ...\n\n"
            "fn identity(value: int32) -> int32:\n"
            "    return value\n\n"
            "fn choose() -> int32 & {Choice}:\n"
            "    return identity(match 1:\n"
            + "".join(f"        {index} if perform Choice.pick() => {index}\n" for index in range(count))
            + "        _ => 9\n"
            "    )\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose():\n"
            "        effect Choice.pick() => resume true\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(12) < 4 * ir_size(6)


@pytest.mark.performance
def test_nested_effectful_match_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn identity(value: bool) -> bool:\n"
            "    return value\n\n"
            "fn choose(value: Option[Box], enabled: bool) -> int32 & {Choice}:\n"
            "    return match 1:\n"
            + "".join(
                f"        {index} if identity(enabled and (value?.add(perform Choice.pick()) ?? 0) > 0) => {index}\n"
                for index in range(count)
            )
            + "        _ => 9\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None, true):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    baseline = ir_size(0)
    assert ir_size(9) - baseline < 4 * (ir_size(3) - baseline)


@pytest.mark.performance
def test_effectful_match_statement_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn choose(value: Option[Box], enabled: bool) -> int32 & {Choice}:\n"
            "    match 1:\n"
            + "".join(
                f"        {index} if enabled and (value?.add(perform Choice.pick()) ?? 0) > 0 => print({index})\n"
                for index in range(count)
            )
            + "        _ => print(9)\n"
            "    return 9\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None, true):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    baseline = ir_size(0)
    assert ir_size(9) - baseline < 4 * (ir_size(3) - baseline)


@pytest.mark.performance
def test_effectful_match_guard_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn choose(value: Option[Box], enabled: bool) -> int32 & {Choice}:\n"
            "    return match 1:\n"
            + "".join(
                f"        {index} if enabled and (value?.add(perform Choice.pick()) ?? 0) > 0 => {index}\n"
                for index in range(count)
            )
            + "        _ => 9\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None, true):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    baseline = ir_size(0)
    assert ir_size(9) - baseline < 4 * (ir_size(3) - baseline)


@pytest.mark.performance
def test_nested_effectful_short_circuit_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn identity(value: bool) -> bool:\n"
            "    return value\n\n"
            "fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:\n"
            + "".join(
                f"    let result{i} = identity(enabled and (value?.add(perform Choice.pick()) ?? 0) > 0)\n"
                for i in range(count)
            )
            + "    return result0\n\n"
            "fn main() -> None:\n"
            "    let result: bool = handle choose(None, true):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 4 * ir_size(8)


@pytest.mark.performance
def test_effectful_short_circuit_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn choose(value: Option[Box]) -> bool & {Choice}:\n"
            + "".join(
                f"    let result{i} = (value?.add(perform Choice.pick()) ?? 0) > 0 and "
                "(value?.add(perform Choice.pick()) ?? 0) > 0\n"
                for i in range(count)
            )
            + "    return result0\n\n"
            "fn main() -> None:\n"
            "    let result: bool = handle choose(None):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 4 * ir_size(8)


@pytest.mark.performance
@pytest.mark.parametrize("context", ["function", "module", "cps"])
def test_long_coalesce_expression_compiles(context: str) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: ?? associates to the right.
    chain = "value ?? " * 1200 + "7"
    if context == "module":
        source = f"let value: Option[int32] = None\nlet result = {chain}\nfn main() -> None:\n    print(result)\n"
    elif context == "cps":
        source = (
            "effect Choice:\n    fn pick() -> int32:\n        ...\n"
            "fn select(value: Option[int32]) -> int32 & {Choice}:\n"
            f"    let picked = perform Choice.pick()\n    return {chain}\n"
        )
    else:
        source = f"fn select(value: Option[int32]) -> int32:\n    return {chain}\n"
    analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
    if context == "module":
        generator = CodeGenerator(analysis, module_name="example", module_initializers=("example",))
    else:
        generator = CodeGenerator(analysis)
    output = generator.generate()
    assert output.count("phi  i32") == 1200


@pytest.mark.performance
def test_effectful_coalesce_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "fn choose(value: Option[int32]) -> int32 & {Choice}:\n"
            + "".join(f"    let result{i} = value ?? perform Choice.pick()\n" for i in range(count))
            + "    return result0\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 4 * ir_size(8)


@pytest.mark.performance
def test_effectful_coalesce_chain_ir_growth() -> None:
    # docs/examples/04-expert/20-effects.sl: continuations carry only live locals.
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "fn choose(value: Option[int32]) -> int32 & {Choice}:\n"
            + "".join(f"    let result{i} = value ?? perform Choice.pick()\n" for i in range(count))
            + "    return result0\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    small = ir_size(16)
    assert ir_size(32) < 3 * small
    assert ir_size(512) < 40 * small


@pytest.mark.performance
def test_effectful_optional_method_binding_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32) -> int32:\n"
            "        return value + 1\n\n"
            "fn choose(value: Option[Box]) -> int32 & {Choice}:\n"
            + "".join(f"    let result{i} = value?.add(...(perform Choice.pick(),))\n" for i in range(count))
            + "    return result0 ?? 0\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(32) < 3 * ir_size(16)


@pytest.mark.performance
def test_effectful_optional_defaults_ir_growth() -> None:
    def ir_size(count: int) -> int:
        source = (
            "effect Choice:\n"
            "    fn pick() -> int32:\n"
            "        ...\n\n"
            "class Box:\n"
            "    pub fn add(self, value: int32 = perform Choice.pick()) -> int32:\n"
            "        return value + 1\n\n"
            "fn choose(value: Option[Box]) -> int32 & {Choice}:\n"
            + "".join(f"    let result{i} = value?.add()\n" for i in range(count))
            + "    return result0 ?? 0\n\n"
            "fn main() -> None:\n"
            "    let result: int32 = handle choose(None):\n"
            "        effect Choice.pick() => resume 2\n"
            "    print(result)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(16) < 4 * ir_size(8)


@pytest.mark.performance
@pytest.mark.parametrize(
    "block",
    [
        pytest.param(
            "    try:\n        t := t + (try check(perform Ask.next()))\n        t := t + (try check(t))\n"
            "    catch e:\n        t := t + 1\n    finally:\n        t := t + 1\n",
            id="catch-finally",
        ),
        pytest.param(
            "    try:\n        t := perform Ask.next()\n        if t == 3:\n            t := perform Ask.next()\n"
            "    finally:\n        t := t + 1\n",
            id="finally-if",
        ),
        pytest.param(
            "    try:\n        t := perform Ask.next()\n        match t:\n            1 => t := perform Ask.next()\n"
            "            _ => t := 1\n    finally:\n        t := t + 1\n",
            id="finally-match",
        ),
        *(
            pytest.param(
                f"    {head}:\n        n# += 1\n        t := perform Ask.next()\n        if t == 2:\n            break\n",
                id=f"{name}-break",
            )
            for name, head in {
                "loop": "loop n# < 3",
                "range": "for i# in 0..3",
                "list": "for i# in [1, 2]",
                "string": "for i# in 'ab'",
            }.items()
        ),
    ],
)
def test_sequential_exits_share_the_code_after_their_block(block: str) -> None:
    # docs/examples/04-expert/20-effects.sl: the code after a block is emitted once, not once per exit of the block.
    def ir_size(count: int) -> int:
        source = (
            "effect Ask:\n    fn next() -> int32:\n        ...\n"
            "fn check(x: int32) -> Result[int32, string]:\n    return Ok(x)\n"
            "fn work() -> Result[int32, string] & {Ask}:\n    let t: int32 = 0\n"
            + "".join(f"    let n{index}: int32 = 0\n" for index in range(count))
            + "".join(block.replace("#", str(index)) for index in range(count))
            + "    return Ok(t)\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    assert ir_size(8) < 3 * ir_size(4)
