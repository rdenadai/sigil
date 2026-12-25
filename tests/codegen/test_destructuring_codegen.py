"""LLVM coverage for docs/examples/02-intermediate/18-destructuring.sl."""

from llvmlite import binding
import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.analyzer.symbols import ModuleSymbol
from src.analyzer.types import ClassType


def reachable_list_snapshots(module, root):
    pending = [root]
    visited = set()
    snapshots = 0
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        try:
            function = module.get_function(name)
        except NameError:
            continue
        if function.is_declaration:
            continue
        for block in function.blocks:
            for instruction in block.instructions:
                if instruction.opcode != "call":
                    continue
                callee = list(instruction.operands)[-1].name
                if callee == "sigil_list_copy_frozen":
                    snapshots += 1
                elif callee:
                    pending.append(callee)
    return snapshots


def direct_call_names(function):
    return {
        list(instruction.operands)[-1].name
        for block in function.blocks
        for instruction in block.instructions
        if instruction.opcode == "call"
    }


def test_generic_specialization_discovery_is_shared_during_codegen(parse):
    source = "".join(f"fn identity{index}[T](value: T) -> T:\n    return value\n" for index in range(8))
    source += "fn main() -> None:\n" + "".join(f"    identity{index}({index})\n" for index in range(8))
    analysis = SemanticAnalyzer(parse(source)).analyze()

    class CountingGenerator(CodeGenerator):
        scans = 0

        def _all_generic_function_specializations(self):
            self.scans += 1
            return super()._all_generic_function_specializations()

    generator = CountingGenerator(analysis)
    module = binding.parse_assembly(generator.generate())
    module.verify()
    assert generator.scans <= 3


def test_local_tuple_rest_compiles(parse):
    ast = parse("""
fn main() -> int32:
    let (first, ...rest) = (1, 2, 3)
    return first
""")
    binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()).verify()


def test_grouped_owned_complex_binding_transfers_without_copy(parse):
    ast = parse("""fn make() -> complex:
    return 2i
fn main() -> None:
    let (value) = make()
    print(value)
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert "call void @.sigil.typeops.complex.copy" not in str(module.get_function("main"))


def test_owned_record_pattern_transfers_selected_complex_field(parse):
    ast = parse("""record Cell:
    value: complex
    unused: complex
fn make() -> Cell:
    return Cell { value: 2i, unused: 3i }
fn main() -> None:
    let Cell { value } = make()
    print(value)
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert "call void @.sigil.typeops.complex.copy" not in str(module.get_function("main"))
    assert not any(name.endswith("Cell.copy") for name in direct_call_names(module.get_function("main")))


@pytest.mark.parametrize("expression", ["match true:\n        _ => make()", "try make_result()"])
def test_owned_record_forwarding_does_not_copy_complex_fields(parse, expression):
    ast = parse(f"""record Cell:
    value: complex
    unused: complex
fn make() -> Cell:
    return Cell {{ value: 2i, unused: 3i }}
fn make_result() -> Result[Cell, string]:
    return Ok(make())
fn run() -> Result[int32, string]:
    let Cell {{ value }} = {expression}
    print(value)
    return Ok(0)
fn main() -> None:
    let _ = run()
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert "call void @.sigil.typeops.complex.copy" not in str(module.get_function("sigil__run"))
    assert not any(name.endswith("Cell.copy") for name in direct_call_names(module.get_function("sigil__run")))


def test_try_transfers_owned_complex_error_without_copy(parse):
    ast = parse("""fn fail() -> Result[int32, complex]:
    return Err(2i)
fn run() -> Result[int32, complex]:
    let value = try fail()
    return Ok(value)
fn main() -> None:
    let _ = run()
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    block = next(block for block in module.get_function("sigil__run").blocks if block.name == "try_error")
    assert ".sigil.typeops.complex.copy" not in str(block)


def test_statement_match_assignment_does_not_copy_discarded_result(parse):
    ast = parse("""fn make() -> complex:
    return 2i
fn run() -> None:
    let x = 1i
    match true:
        _ => (x := make())
    return None
fn main() -> None:
    let _ = run()
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert str(module.get_function("sigil__run")).count(".sigil.typeops.complex.copy") == 2


def test_discarded_record_assignment_does_not_copy_result(parse):
    ast = parse("""record Cell:
    first: complex
    second: complex
fn run() -> None:
    let cell = Cell { first: 1i, second: 2i }
    cell := Cell { first: 3i, second: 4i }
    return None
fn main() -> None:
    let _ = run()
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert str(module.get_function("sigil__run")).count("call void @.sigil.typeops.complex.copy") == 4
    assert not any(name.endswith("Cell.copy") for name in direct_call_names(module.get_function("sigil__run")))


def test_partial_record_pattern_does_not_copy_omitted_complex_fields(parse):
    ast = parse("""record Cell:
    count: int32
    unused: complex
class Holder:
    cell: Cell
    fn new(cell: Cell):
        self.cell = cell
fn read(holder: Holder) -> int32:
    let Cell { count } = holder.cell
    return count
fn main() -> None:
    let holder = Holder(Cell { count: 7, unused: 2i })
    print(read(holder))
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert "call void @.sigil.typeops.complex.copy" not in str(module.get_function("sigil__read"))
    assert not any(name.endswith("Cell.copy") for name in direct_call_names(module.get_function("sigil__read")))


def test_partial_tuple_pattern_does_not_copy_omitted_complex_fields(parse):
    ast = parse("""class Holder:
    pair: tuple[int32, complex, complex]
    fn new(pair: tuple[int32, complex, complex]):
        self.pair = pair
fn read(holder: Holder) -> int32:
    let (count, ..._) = holder.pair
    return count
fn main() -> None:
    let holder = Holder((7, 2i, 3i))
    print(read(holder))
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert "call void @.sigil.typeops.complex.copy" not in str(module.get_function("sigil__read"))
    assert not any("tuple[int32, complex, complex].copy" in name for name in direct_call_names(module.get_function("sigil__read")))


def test_module_constructor_moves_owned_record_default(parse):
    ast = parse("""record Box:
    text: string
    unused: Option[complex] = None
fn make() -> Box:
    return Box { text: `hello {42}` }
export class Holder:
    pub box: Box = make()
""")
    analysis = SemanticAnalyzer(ast, module_name="state").analyze()
    for _ in range(2):
        module = binding.parse_assembly(CodeGenerator(analysis, module_name="state").generate())
        module.verify()
        constructor = str(module.get_function("sigil_module_5_state___Holder.new"))
        # The field takes the value that the call returns, so no copy is made and none is released.
        assert "sigil.typeops.sigil_module_5_state___Box" not in constructor


def test_empty_tuple_literal_and_annotation_compile(parse):
    ast = parse("""
fn empty() -> tuple[]:
    return ()
fn main() -> None:
    let value: tuple[] = empty()
""")
    binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()).verify()


def test_short_circuit_owned_map_get_verifies(parse):
    ast = parse("""fn main() -> None:
    let m: map[string, string] = {'key': 'hello'}
    print(2 < 1 < len(m.get('key', 'fallback')))
""")
    binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()).verify()


def test_short_circuit_cast_of_owned_map_get_verifies(parse):
    ast = parse("""fn main() -> None:
    let m: map[int32, string] = {1: '42'}
    print(2 < 1 < int32(m.get(1, '0')))
""")
    binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()).verify()


def test_scalar_record_projection_does_not_snapshot_collection(parse):
    ast = parse("""record Cell:
    count: int32
    values: list[int32]
    unused: Option[complex] = None
class Holder:
    cell: Cell
    fn new(cell: Cell):
        self.cell = cell
fn read(holder: Holder) -> int32:
    return holder.cell.count
fn direct(cell: Cell) -> int32:
    return cell.count
fn main() -> None:
    let holder = Holder(Cell { count: 3, values: [1, 2, 3] })
    print(read(holder))
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert "@.sigil.typeops.Cell.copy" not in str(module.get_function("sigil__read"))
    assert "@.sigil.typeops.Cell.copy" not in str(module.get_function("sigil__direct"))
    assert reachable_list_snapshots(module, "sigil__read") == 0
    assert reachable_list_snapshots(module, "sigil__direct") == 0
    assert "@sigil_list_copy_frozen" not in str(module.get_function("sigil__read"))
    assert "@sigil_list_copy_frozen" not in str(module.get_function("sigil__direct"))


@pytest.mark.parametrize(
    "source",
    [
        """fn inspect[T](result: Result[T, string]) -> int32:
    match result:
        _ => print(0)
    return 0
fn main() -> None:
    let result: Result[int32, string] = Ok(1)
    inspect(result)
""",
        """fn choose() -> Option[tuple[string, complex]]:
    return match true:
        _ => (`hello {42}`, 2i)
fn main() -> None:
    let value = choose()
""",
    ],
)
def test_generic_and_optional_match_verify(parse, source):
    binding.parse_assembly(CodeGenerator(SemanticAnalyzer(parse(source)).analyze()).generate()).verify()


def test_borrowed_record_alias_does_not_snapshot_collection(parse):
    ast = parse("""record Cell:
    count: int32
    values: list[int32]
    unused: Option[complex] = None
fn alias(cell: Cell) -> int32:
    let copied = cell
    return copied.count
fn relay(cell: Cell) -> Cell:
    return cell
fn selected(cell: Cell) -> int32:
    return match cell:
        item if true => item.count
        _ => 0
fn consume(cell: Cell) -> int32:
    return cell.count
fn main() -> None:
    let cell = Cell { count: 3, values: [1, 2, 3] }
    print(alias(cell))
    print(consume(Cell { count: 3, values: [1, 2, 3] }))
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert "@.sigil.typeops.Cell.copy" not in str(module.get_function("sigil__alias"))
    assert "@.sigil.typeops.Cell.copy" not in str(module.get_function("sigil__relay"))
    assert "@.sigil.typeops.Cell.copy" not in str(module.get_function("sigil__selected"))
    assert "@.sigil.typeops.Cell.copy" not in str(module.get_function("main"))
    for name in ("sigil__alias", "sigil__relay", "sigil__selected"):
        assert "@sigil_list_copy_frozen" not in str(module.get_function(name))
        assert reachable_list_snapshots(module, name) == 0


@pytest.mark.parametrize("projection", ["text", "cell.text"])
def test_module_argument_ownership_is_stable_across_specializations(parse, projection):
    source = "export let text = `hello {42}`\n"
    if projection == "cell.text":
        source = "export record Cell:\n    text: string\nexport let cell = Cell { text: `hello {42}` }\n"
    provider = SemanticAnalyzer(parse(source), module_name="state")
    state = provider.analyze()
    module_symbol = ModuleSymbol(
        "state",
        ClassType("module.state"),
        members=provider.exported_symbols,
        codegen_symbols={symbol.codegen_name: symbol for symbol in state["symbols"].values() if symbol.codegen_name},
    )
    imported_record = "from state import Cell\n" if projection == "cell.text" else ""
    ast = parse(f"""import state
{imported_record}
fn consume(value: string) -> None:
    print(value)
    return None
fn use[T](x: T) -> None:
    consume(state.{projection})
    return None
fn main() -> None:
    use(1)
    use(true)
    print(state.{projection})
""")
    analysis = SemanticAnalyzer(ast, modules={"state": module_symbol}).analyze()
    for _ in range(2):
        module = binding.parse_assembly(CodeGenerator(analysis).generate())
        module.verify()
        for name in ("sigil__use.int32", "sigil__use.bool"):
            text = str(module.get_function(name))
            assert text.count("call void @sigil_string_retain") == 1
            assert text.count("call void @sigil_string_release") == 1


@pytest.mark.parametrize(
    ("name", "declaration"),
    [
        (
            "Reader.read",
            "class Reader:\n    dummy: int32 = 0\n    fn read(cell: Cell) -> int32:\n        return cell.count\n",
        ),
        ("sigil__choose", "fn choose(flag: bool, left: Cell, right: Cell) -> Cell:\n    return flag ? left : right\n"),
        (
            "sigil__extract",
            "fn extract(result: Result[Cell, string]) -> Result[int32, string]:\n    let cell = try result\n    return Ok(cell.count)\n",
        ),
        ("sigil__replace", "fn replace(cell: Cell) -> None:\n    let chosen = cell\n    chosen := cell\n    return None\n"),
    ],
)
def test_record_ownership_paths_do_not_snapshot_collections(parse, name, declaration):
    ast = parse(
        """record Cell:
    count: int32
    values: list[int32]
    unused: Option[complex] = None
"""
        + declaration
    )
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert "@.sigil.typeops.Cell.copy" not in str(module.get_function(name))
    assert "@sigil_list_copy_frozen" not in str(module.get_function(name))
    assert reachable_list_snapshots(module, name) == 0


def test_junction_record_write_does_not_snapshot_collection(parse):
    ast = parse("""record Cell:
    values: list[int32]
    unused: Option[complex] = None
class Holder:
    pub cell: Cell
    fn new(cell: Cell):
        self.cell = cell
fn replace(values: any[Holder], cell: Cell) -> None:
    values.cell := cell
    return None
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    callback = next(function for function in module.functions if function.name.startswith(".sigil.junction.write"))
    assert "@.sigil.typeops.Cell.copy" not in str(callback)
    assert "@sigil_list_copy_frozen" not in str(callback)
    assert reachable_list_snapshots(module, callback.name) == 0


def test_record_construction_still_snapshots_collection(parse):
    ast = parse("""record Cell:
    values: list[int32]
    unused: Option[complex] = None
fn main() -> None:
    let cell = Cell { values: [1, 2, 3] }
""")
    module = binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate())
    module.verify()
    assert reachable_list_snapshots(module, "main") == 1


def test_generic_result_forwarding_with_complex_error(parse):
    ast = parse("""fn wrap[T](value: T) -> Result[T, complex]:
    return Ok(value)
fn relay[T](value: T) -> Result[T, complex]:
    let result: Result[T, complex] = wrap(value)
    return result
fn main() -> None:
    let result = relay(42)
    match result:
        Ok(value) => print(value)
        _ => print(0)
""")
    binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()).verify()


@pytest.mark.parametrize("pattern", ["z", "(z)"])
def test_generic_assignment_ownership_is_stable(parse, pattern):
    ast = parse(f"""fn unpack[T](x: T) -> None:
    let y = x
    let {pattern} = (y := x)
    return None
fn main() -> None:
    unpack(`hello {{42}}`)
    unpack(2i)
""")
    analysis = SemanticAnalyzer(ast).analyze()
    counts = []
    for _ in range(2):
        module = binding.parse_assembly(CodeGenerator(analysis).generate())
        module.verify()
        function = next(f for f in module.functions if "unpack" in f.name and "string" in f.name)
        counts.append(
            (
                str(function).count("call void @sigil_string_retain"),
                str(function).count("call void @sigil_string_release"),
            )
        )
    assert counts[0][0] > 0 and counts[0][1] > 0
    assert counts[0] == counts[1]


def test_generic_field_assignment_ownership_is_stable(parse):
    ast = parse("""class Holder[T]:
    value: T
    fn new(value: T):
        self.value = value
fn assign[T](holder: Holder[T], value: T) -> None:
    let copy = (holder.value := value)
    return None
fn main() -> None:
    let s = Holder[string](`hello {42}`)
    let c = Holder[complex](2i)
    assign(s, `other {1}`)
    assign(c, 3i)
""")
    analysis = SemanticAnalyzer(ast).analyze()
    counts = []
    for _ in range(2):
        module = binding.parse_assembly(CodeGenerator(analysis).generate())
        module.verify()
        function = next(f for f in module.functions if "assign" in f.name and "string" in f.name)
        counts.append(
            (
                str(function).count("call void @sigil_string_retain"),
                str(function).count("call void @sigil_string_release"),
            )
        )
    assert counts[0][0] > 0 and counts[0][1] > 0
    assert counts[0] == counts[1]


@pytest.mark.parametrize("statement", [False, True])
def test_match_acquires_optional_complex_binding(parse, statement):
    arm = "match result:" if statement else "let selected = match result:"
    result = "print(1)" if statement else "1"
    fallback = "print(0)" if statement else "0"
    ast = parse(f"""fn main() -> None:
    let result: Result[Option[complex], int32] = Ok(2i)
    {arm}
        Ok(value) => {result}
        _ => {fallback}
""")
    binding.parse_assembly(CodeGenerator(SemanticAnalyzer(ast).analyze()).generate()).verify()


@pytest.mark.parametrize("reverse", [False, True])
def test_repeated_codegen_preserves_generic_record_cleanup(parse, reverse):
    ast = parse("""record Box[T]:
    value: T
fn unpack[T](x: T) -> None:
    let Box { value } = Box[T] { value: true ? x : x }
    return None
fn main() -> None:
    let a = Box[complex] { value: 2i }
    let b = Box[string] { value: `hello {42}` }
    unpack(2i)
    unpack(`hello {42}`)
""")
    if reverse:
        main = ast["body"][-1]
        main.children[-2], main.children[-1] = main.children[-1], main.children[-2]
    analysis = SemanticAnalyzer(ast).analyze()
    modules = [binding.parse_assembly(CodeGenerator(analysis).generate()) for _ in range(2)]
    releases = []
    for module in modules:
        module.verify()
        releases.append(
            {
                function.name: str(function).count("call void @sigil_string_release")
                for function in module.functions
                if "unpack" in function.name and "string" in function.name
            }
        )
    assert releases[0]
    assert all(count > 0 for count in releases[0].values())
    assert releases[0] == releases[1]


def test_repeated_codegen_preserves_generic_class_field_cleanup(parse):
    ast = parse("""record Box[T]:
    value: T
class Holder[T]:
    value: T
    fn new(value: T):
        self.value = value
fn unpack[T](holder: Holder[T]) -> None:
    let Box { value } = Box[T] { value: holder.value }
    return None
fn main() -> None:
    let a = Box[complex] { value: 2i }
    let b = Box[string] { value: `anchor {42}` }
    let c = Holder[complex](2i)
    let s = Holder[string](`hello {42}`)
    unpack(s)
    unpack(c)
""")
    analysis = SemanticAnalyzer(ast).analyze()
    counts = []
    for _ in range(2):
        module = binding.parse_assembly(CodeGenerator(analysis).generate())
        module.verify()
        counts.append(
            {
                function.name: str(function).count("call void @sigil_string_release")
                for function in module.functions
                if "unpack" in function.name and "string" in function.name
            }
        )
    assert counts[0]
    assert all(count > 0 for count in counts[0].values())
    assert counts[0] == counts[1]
