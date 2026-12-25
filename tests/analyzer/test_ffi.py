"""C foreign function interface rules, for docs/examples/04-expert/28-c-ffi.sl."""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.analyzer.symbols import CFunction
from src.analyzer.types import BOOL, CSTRING, INT64, STRING, CRecordType, PointerType, BYTE
from src.lexer import Lexer
from src.parser import ASTType, Parser
from conftest import find_all

LIBC = """extern 'C' fn strlen(text: string) -> int64
extern 'C' fn printf(format: string, ...) -> int32
extern 'C' fn getenv(name: cstring) -> ptr[byte]
extern 'C' fn secure_getenv(name: cstring) -> cstring
extern 'C' fn env_name() -> cstring
"""


def analyze(source: str):
    ast = Parser(Lexer("ffi.sl", dedent(source).splitlines()).tokenize()).parse()
    return ast, SemanticAnalyzer(ast).analyze()


def errors(source: str) -> list:
    # A signature type error stops analysis before the other errors are collected.
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        analyze(source)
    return list(getattr(error.value, "exceptions", [error.value]))


def assert_error(source: str, code: str, text: str) -> None:
    found = [(item.code, f"{item} {item.note} {item.help}") for item in errors(source)]
    assert any(item_code == code and text in detail for item_code, detail in found), found


def test_extern_declares_a_function_with_its_c_symbol() -> None:
    _, result = analyze(LIBC + "fn main() -> int32:\n    unsafe:\n        return int32(strlen('abc'))\n")
    strlen = result["symbols"]["strlen"]
    assert strlen.c_function == CFunction("strlen")
    assert strlen.codegen_name == "sigil__strlen"
    assert strlen.type.parameters == (STRING,) and strlen.type.returns == INT64
    assert result["symbols"]["printf"].c_function == CFunction("printf", variadic=True)
    assert result["symbols"]["getenv"].type.returns == PointerType(BYTE)
    assert result["symbols"]["secure_getenv"].type.returns == CSTRING


def test_export_keeps_its_internal_name_and_marks_the_c_symbol() -> None:
    _, result = analyze("extern 'C' fn add(a: int32, b: int32) -> int32:\n    return a + b\n")
    add = result["symbols"]["add"]
    assert add.c_function == CFunction("add", export=True)
    assert add.codegen_name == "sigil__add"


def test_variadic_call_types_the_extra_arguments() -> None:
    ast, result = analyze(
        LIBC
        + "fn main() -> int32:\n"
        + "    unsafe:\n        let home = getenv(env_name())\n"
        + "        return printf('%d %ld %f %s %p\\n', 1, int64(2), 1.5, 'x', home)\n"
    )
    call = next(node for node in find_all(ast, ASTType.CALL_EXPRESSION) if node.value == "printf")
    assert [str(kind) for kind in call.metadata["bound_argument_types"]] == [
        "string",
        "int32",
        "int64",
        "float64",
        "string",
        "ptr[byte]",
    ]


def test_pointers_compare_null_check_and_convert() -> None:
    ast, result = analyze(
        LIBC
        + "fn main() -> int32:\n"
        + "    unsafe:\n        let first = getenv(env_name())\n"
        + "        let same: bool = first == getenv(env_name())\n"
        + "        let text = secure_getenv(env_name())\n"
        + "    if not text.is_null():\n"
        + "        print(string(text))\n"
        + "    if first.is_null() or same:\n"
        + "        return 0\n"
        + "    return 1\n"
    )
    members = [node for node in find_all(ast, ASTType.CLASS_MEMBER_ACCESS)]
    assert all(result["node_types"][id(node)] == BOOL for node in members)


def test_extern_is_an_ordinary_name_elsewhere() -> None:
    analyze("fn main() -> int32:\n    let extern = 2\n    return extern\n")


@pytest.mark.parametrize("name", ["cstring", "ptr"])
def test_user_types_named_ptr_and_cstring_win(name: str) -> None:
    analyze(
        f"record {name}:\n    value: int32\n\n"
        f"fn read(item: {name}) -> int32:\n    return item.value\n\n"
        f"fn main() -> int32:\n    return read({name} {{ value: 1 }})\n"
    )


IMPORT = "extern 'C' fn abs(value: int32) -> int32 & {}\nextern 'C' fn rand() -> int32\n"


@pytest.mark.parametrize(
    "source",
    [
        "fn main():\n    print(abs(1))\n",
        "fn main():\n    rand()\n",
        "fn main():\n    print(1 |> abs)\n",
        "fn main():\n    let f = lambda n: int32 => abs(n)\n",
        "fn main():\n    unsafe:\n        let first = abs(1)\n    print(abs(first))\n",
        "fn unmarked() -> int32:\n    return abs(1)\n\nfn main():\n    unsafe:\n        print(unmarked())\n",
        "fn from_c(value: int32) -> int32:\n    requires abs(value) > 0\n    return value\n",
        "fn preset(value: int32 = abs(1)) -> int32:\n    return value\n",
        "let start = abs(1)\n",
        "extern 'C' fn exported(value: int32) -> int32:\n    return abs(value)\n",
    ],
)
def test_call_of_an_import_needs_an_unsafe_block(source: str) -> None:
    assert_error(IMPORT + source, "E0353", "needs an unsafe: block")


@pytest.mark.parametrize(
    "source",
    [
        "fn main():\n    unsafe:\n        print(1 |> abs)\n",
        "fn main():\n    unsafe:\n        let f = lambda n: int32 => abs(n)\n    print(f(1))\n",
        "fn main():\n    unsafe:\n        fn inner() -> int32:\n            return abs(1)\n    print(inner())\n",
        "extern 'C' fn twice(value: int32) -> int32:\n    return value * 2\n\n"
        "fn main():\n    let f = twice\n    print(twice(1) + f(2))\n",
        "pure fn size(value: int32) -> int32:\n    unsafe:\n        return abs(value)\n\n"
        "fn checked(value: int32) -> int32:\n    requires size(value) > 0\n    return value\n",
    ],
)
def test_unsafe_block_covers_the_calls_written_inside_it(source: str) -> None:
    analyze(IMPORT + source)


@pytest.mark.parametrize(
    "statement",
    [
        "let f = abs",
        "let f: Callable[int32, int32] = abs",
        "print(to_list([1] |> transform(abs)))",
        "let items = [abs]",
        "let f = lambda => abs",
    ],
)
def test_import_is_not_a_value(statement: str) -> None:
    assert_error(IMPORT + f"fn main():\n    unsafe:\n        {statement}\n", "E0337", "can only be called directly")


def test_import_can_be_a_c_callback() -> None:
    analyze(
        QSORT.replace(
            "count: int64) -> int32",
            "count: int64) -> int32\nextern 'C' fn order(a: ptr[byte], b: ptr[byte]) -> int32",
            1,
        )
        + "fn run(items: ptr[byte]):\n    unsafe:\n        qsort(items, 3, 1, order)\n        qsort(items, 3, 1, compare=order)\n"
    )


def test_import_of_another_module_follows_the_same_rules(tmp_path) -> None:
    library = "export extern 'C' fn rand() -> int32\n"
    for body, code in (("print(clib.rand())", "E0353"), ("let f = clib.rand", "E0337"), ("let f = rand", "E0337")):
        with pytest.raises(ExceptionGroup) as error:
            analyze_modules(tmp_path, library, f"import clib\nfrom clib import rand\n\nfn main():\n    {body}\n")
        assert error.value.exceptions[0].code == code


@pytest.mark.parametrize(
    ("source", "text"),
    [
        ("extern 'Rust' fn f() -> int32\n", "Unsupported ABI 'Rust'"),
        ("extern 'C' fn sigil_list_new() -> int32\n", "reserved"),
        ("extern 'C' fn main() -> int32:\n    return 0\n", "reserved"),
        ("extern 'C' fn pick[T](value: int32) -> int32\n", "cannot be generic"),
        ("@trace\nextern 'C' fn f() -> int32:\n    return 1\n", "cannot be decorated"),
        ("extern 'C' fn f(value: int32 = 1) -> int32\n", "default arguments"),
        ("extern 'C' fn f(value: int32, ...) -> int32:\n    return value\n", "cannot be variadic"),
    ],
)
def test_invalid_c_declarations_are_rejected(source: str, text: str) -> None:
    if source.startswith("@trace"):
        source = "fn trace(f: Callable[int32]) -> Callable[int32]:\n    return f\n\n" + source
    assert_error(source, "E0332", text)


@pytest.mark.parametrize(
    ("source", "text"),
    [
        ("extern 'C' fn f(values: list[int32]) -> int32\n", "Parameter 'values' of type list[int32]"),
        ("extern 'C' fn f() -> string\n", "Return type string"),
        ("extern 'C' fn f(c: char) -> int32\n", "Parameter 'c' of type char"),
        ("extern 'C' fn f(text: string) -> int32:\n    return 0\n", "Parameter 'text' of type string"),
        ("record P:\n    x: int32\n\nextern 'C' fn f(p: P) -> int32\n", "Parameter 'p' of type P"),
        ("extern 'C' fn f(callback: Callable[int32, int32]) -> int32\n", "cannot cross the C boundary"),
        ("extern 'C' fn f(p: ptr) -> int32\n", "Parameter 'p' of type ptr"),
        ("fn f() -> int32:\n    let p: ptr = 1\n    return 0\n", "ptr requires a target type"),
    ],
)
def test_managed_values_cannot_cross_the_boundary(source: str, text: str) -> None:
    assert_error(source, "E0333", text)


@pytest.mark.parametrize(
    ("argument", "text"),
    [
        ("byte(1)", "type byte"),
        ("true", "type bool"),
        ("float32(1.5)", "type float32"),
        ("[1]", "type list[int32]"),
        ("format=1", "positional arguments only"),
        ("...[1, 2]", "positional arguments only"),
        ("small * small", "type float32"),
    ],
)
def test_variadic_arguments_are_limited(argument: str, text: str) -> None:
    source = (
        f"fn main() -> int32:\n    let small: float32 = 1.5\n    unsafe:\n        return printf('%d', {argument})\n"
    )
    assert_error(LIBC + source, "E0334", text)


def test_variadic_float64_expression_is_accepted() -> None:
    analyze(
        LIBC
        + "fn main() -> int32:\n    let wide: float64 = 2.0\n    unsafe:\n        return printf('%f', wide * 2.0)\n"
    )


def test_variadic_extern_cannot_be_a_module_member_value(tmp_path) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze_modules(
            tmp_path,
            "export extern 'C' fn printf(format: string, ...) -> int32\n",
            "import clib\n\nfn main() -> int32:\n    let p = clib.printf\n    return 0\n",
        )
    assert [item.code for item in error.value.exceptions] == ["E0337"]


@pytest.mark.parametrize(
    "source",
    [
        "extern 'C' fn malloc(size: int32) -> ptr[byte]\n",
        "extern 'C' fn free(pointer: ptr[byte]) -> int32\n",
        "extern 'C' fn strcmp(left: string, right: string) -> int64\n",
        "extern 'C' fn putchar(c: int64) -> int64\n",
        "extern 'C' fn atoi(text: cstring) -> int64\n",
    ],
)
def test_runtime_c_functions_must_keep_their_signature(source: str) -> None:
    assert_error(source, "E0335", "conflicts with the declaration the compiler uses")


@pytest.mark.parametrize(
    "name", ["printf", "putchar", "strlen", "memcpy", "fputs", "free", "atoi", "stdout", "connect", "socket"]
)
def test_export_cannot_replace_a_c_function_the_program_uses(name: str) -> None:
    assert_error(f"extern 'C' fn {name}(x: int32) -> int32:\n    return x\n", "E0335", "would replace the C library")


def test_export_may_use_other_c_library_names() -> None:
    analyze("extern 'C' fn rand(x: int32) -> int32:\n    return x\n")


def test_runtime_c_functions_with_the_same_signature_are_accepted() -> None:
    analyze(
        "extern 'C' fn malloc(size: int64) -> ptr[byte]\n"
        "extern 'C' fn free(pointer: ptr[byte]) -> None\n"
        "extern 'C' fn strcmp(left: string, right: cstring) -> int32\n"
        "extern 'C' fn putchar(c: int32) -> int32\n"
        "extern 'C' fn atoi(text: cstring) -> int32\n"
    )


def test_extern_may_only_declare_blocking() -> None:
    analyze("extern 'C' fn sleep(seconds: int32) -> int32 & {Blocking}\n")
    assert_error(
        "effect Log:\n    fn log(text: string) -> None:\n        ...\n\nextern 'C' fn f() -> int32 & {Log}\n",
        "E0336",
        "only declare the Blocking effect",
    )


def test_exports_must_be_effect_pure() -> None:
    assert_error("extern 'C' fn f() -> int32 & {Blocking}:\n    return 1\n", "E0336", "must be effect-pure")
    assert_error(
        "extern 'C' fn sleep(seconds: int32) -> int32 & {Blocking}\n\n"
        "extern 'C' fn nap() -> int32:\n    unsafe:\n        return sleep(1)\n",
        "E0336",
        "has Blocking",
    )


def test_generators_may_call_only_pure_externs() -> None:
    # Pulling from an Iterator cannot block (docs/examples/04-expert/28-c-ffi.sl, 21b-generators.sl).
    source = (
        "extern 'C' fn abs(x: int32) -> int32\n"
        "extern 'C' fn usleep(us: int32) -> int32 & {Blocking}\n\n"
        "fn gen() -> Iterator[int32]:\n    unsafe:\n        yield abs(-3)\n"
    )
    analyze(source)
    assert_error(source + "    unsafe:\n        usleep(1)\n    yield 4\n", "E0328", "effects {Blocking}")


def test_variadic_extern_cannot_be_a_value() -> None:
    assert_error(LIBC + "fn main() -> int32:\n    let p = printf\n    return 0\n", "E0337", "called directly")


@pytest.mark.parametrize(
    "statement",
    [
        "let items = [getenv(env_name())]",
        "let maybe: Option[ptr[byte]] = None",
        "let pair = (getenv(env_name()), 1)",
        "let names = {1: secure_getenv(env_name())}",
        "let result: Result[cstring, string] = Ok(secure_getenv(env_name()))",
        "let either: Union[int32, cstring] = secure_getenv(env_name())",
    ],
)
def test_pointers_cannot_be_stored_in_containers(statement: str) -> None:
    assert_error(
        LIBC + f"fn main() -> int32:\n    unsafe:\n        {statement}\n    return 0\n", "E0338", "stores a C pointer"
    )


@pytest.mark.parametrize("kind", ["record", "class"])
def test_pointers_cannot_be_fields(kind: str) -> None:
    assert_error(f"{kind} Wrapper:\n    raw: ptr[byte]\n", "E0338", "Field 'raw' of 'Wrapper'")


def test_cstring_cannot_be_printed_without_conversion() -> None:
    with pytest.raises(ExceptionGroup):
        analyze(LIBC + "fn main() -> int32:\n    unsafe:\n        print(secure_getenv(env_name()))\n    return 0\n")


def analyze_modules(tmp_path, library: str, entry_source: str):
    from src.module_compiler import analyze_module_graph
    from src.module_graph import load_module_graph

    (tmp_path / "clib.sl").write_text("module clib\n" + library)
    entry = tmp_path / "main.sl"
    entry.write_text(entry_source)
    ast = Parser(Lexer("main.sl", entry_source.splitlines()).tokenize()).parse()
    return analyze_module_graph(load_module_graph(entry, ast))


def test_module_exports_an_extern(tmp_path) -> None:
    analyses = analyze_modules(
        tmp_path,
        "export extern 'C' fn strlen(text: string) -> int64\n",
        "from clib import strlen\nimport clib\n\nfn main() -> int32:\n    unsafe:\n        return int32(strlen('a') + clib.strlen('b'))\n",
    )
    assert analyses["clib"]["symbols"]["strlen"].c_function == CFunction("strlen")


@pytest.mark.parametrize(
    ("library", "entry"),
    [
        ("extern 'C' fn strlen(text: string) -> int64\n", "extern 'C' fn strlen(text: string) -> int32\n"),
        ("extern 'C' fn strlen(text: string) -> int64\n", "extern 'C' fn strlen(text: cstring) -> int64\n"),
        (
            "extern 'C' fn add(a: int32) -> int32:\n    return a\n",
            "extern 'C' fn add(a: int32) -> int32:\n    return a\n",
        ),
        ("extern 'C' fn add(a: int32) -> int32:\n    return a\n", "extern 'C' fn add(a: int32) -> int32\n"),
        ("extern 'C' fn add(a: int32) -> int32\n", "extern 'C' fn add(a: int32) -> int32:\n    return a\n"),
        (
            "extern 'C' as 'shared' fn one() -> int32:\n    return 1\n",
            "extern 'C' as 'shared' fn two() -> int32:\n    return 2\n",
        ),
    ],
)
def test_modules_must_agree_on_a_c_symbol(tmp_path, library: str, entry: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze_modules(tmp_path, library, "import clib\n" + entry + "\nfn main() -> int32:\n    return 0\n")
    assert [item.code for item in error.value.exceptions] == ["E0335"]
    assert getattr(error.value.exceptions[0], "filename", None) in {"main.sl", "clib.sl"}


def test_modules_may_repeat_an_identical_extern(tmp_path) -> None:
    analyze_modules(
        tmp_path,
        "extern 'C' fn strlen(text: string) -> int64\n",
        "import clib\nextern 'C' fn strlen(text: string) -> int64\n\nfn main() -> int32:\n    return 0\n",
    )


@pytest.mark.parametrize(
    "source",
    [
        "extern 'C' fn strchr(text: string, c: int32) -> cstring\n",
        "extern 'C' fn strstr(text: string, part: cstring) -> ptr[byte]\n",
    ],
)
def test_import_cannot_return_a_pointer_into_its_string_argument(source: str) -> None:
    assert_error(source, "E0333", "temporary C string freed after the call")
    assert_error(source, "E0333", "Pass a C-owned buffer")


def test_variadic_call_returning_a_pointer_takes_no_string() -> None:
    source = (
        "extern 'C' fn pick(count: int32, ...) -> cstring\n"
        "fn main() -> int32:\n    unsafe:\n        let found = pick(1, 'text')\n    return 0\n"
    )
    assert_error(source, "E0334", "returns cstring")


def test_import_that_keeps_its_string_argument_is_accepted() -> None:
    # The compiler cannot see that putenv keeps the pointer; the pitfall is documented instead.
    analyze(
        "extern 'C' fn putenv(text: string) -> int32\nfn main() -> int32:\n    unsafe:\n        return putenv('A=1')\n"
    )


GENERICS = """extern 'C' fn home() -> cstring

record Box[T]:
    value: T

class Holder[T]:
    fn keep(self, value: T) -> T:
        return value

fn keep[T](value: T) -> int32:
    let items: list[T] = [value]
    return int32(len(items))

"""


@pytest.mark.parametrize(
    ("body", "owner"),
    [
        ("    unsafe:\n        return keep(home())", "keep"),
        ("    unsafe:\n        return keep[cstring](home())", "keep"),
        ("    unsafe:\n        let box = Box { value: home() }\n    return 0", "Box"),
        ("    let holder = Holder[cstring]()\n    return 0", "Holder"),
    ],
)
def test_c_pointer_cannot_be_a_type_argument(body: str, owner: str) -> None:
    assert_error(GENERICS + f"fn main() -> int32:\n{body}\n", "E0338", f"Type argument T of '{owner}' is cstring")


def test_c_pointer_cannot_be_a_generic_base_argument() -> None:
    # Class bases are resolved before diagnostics are collected, so the error is raised alone.
    with pytest.raises(SemanticError) as error:
        analyze(GENERICS + "class Text(Holder[ptr[byte]]):\n    pass\n")
    assert error.value.code == "E0338" and "is ptr[byte]" in str(error.value)


@pytest.mark.parametrize("name", ["double", "int32_t", "_Exit", "long", "namespace", "INT32_MAX", "a__b"])
def test_export_name_must_be_declarable_in_c(name: str) -> None:
    assert_error(f"extern 'C' fn {name}() -> int32:\n    return 0\n", "E0332", "keyword or reserved name")


def test_stored_c_pointer_is_reported_once() -> None:
    codes = [
        item.code
        for item in errors(
            LIBC + "fn main() -> int32:\n    unsafe:\n        let items = [getenv(env_name())]\n    return 0\n"
        )
    ]
    assert codes == ["E0338"]


QSORT = """extern 'C' fn memcmp(left: ptr[byte], right: ptr[byte], count: int64) -> int32
extern 'C' fn qsort(base: ptr[byte], count: int64, size: int64, compare: cfn[ptr[byte], ptr[byte], int32]) -> None
extern 'C' fn sleep(seconds: int32) -> int32 & {Blocking}

fn ascending(left: ptr[byte], right: ptr[byte]) -> int32:
    unsafe:
        return memcmp(left, right, 1)

"""


def sort_with(argument: str, prelude: str = "") -> str:
    return QSORT + prelude + f"fn run(items: ptr[byte]) -> None:\n    unsafe:\n        qsort(items, 3, 1, {argument})\n"


@pytest.mark.parametrize(
    "argument",
    [
        "ascending",
        "lambda left, right => memcmp(right, left, 1)",
        "lambda left: ptr[byte], right: ptr[byte] -> int32 => 0",
        "compare=ascending",
    ],
)
def test_c_callback_is_a_top_level_function_or_a_plain_lambda(argument: str) -> None:
    ast, result = analyze(sort_with(argument))
    (call,) = [node for node in find_all(ast, ASTType.CALL_EXPRESSION) if node.value == "qsort"]
    callback = call.children[-1]
    callback = callback.children[0] if callback.type == ASTType.NAMED_ARGUMENT else callback
    assert str(callback.metadata["c_callback"][0]) == "cfn[ptr[byte], ptr[byte], int32]"
    assert result["symbols"]["qsort"].c_function == CFunction("qsort", callback=True)


@pytest.mark.parametrize(
    "source",
    [
        "fn f(compare: cfn[int32]) -> None:\n    return\n",
        "let compare: cfn[int32] = ascending\n",
        "extern 'C' fn f(compare: cfn[int32]) -> None:\n    return\n",
        "extern 'C' fn f() -> cfn[int32]\n",
        "extern 'C' fn f(compare: ptr[cfn[int32]]) -> None\n",
        "extern 'C' fn f(compare: cfn[cfn[int32], int32]) -> None\n",
        "extern 'C' fn f(compare: cfn[string, int32]) -> None\n",
    ],
)
def test_cfn_is_only_an_import_parameter_of_c_types(source: str) -> None:
    assert_error(QSORT + source, "E0350", "")


@pytest.mark.parametrize(
    ("prelude", "argument"),
    [
        ("", "lambda left, right => memcmp(left, items, 1)"),
        ("fn pick[T](left: ptr[byte], right: ptr[byte]) -> int32:\n    return 0\n\n", "pick"),
        ("let chosen = ascending\n\n", "chosen"),
        ("fn choose() -> Callable[ptr[byte], ptr[byte], int32]:\n    return ascending\n\n", "choose()"),
    ],
)
def test_c_callback_cannot_capture_or_be_a_value(prelude: str, argument: str) -> None:
    assert_error(sort_with(argument, prelude), "E0350", "top-level function or be a lambda that captures nothing")


def test_local_function_cannot_be_a_c_callback() -> None:
    source = QSORT + (
        "fn run(items: ptr[byte]) -> None:\n"
        "    fn inner(left: ptr[byte], right: ptr[byte]) -> int32:\n        return 0\n"
        "    unsafe:\n        qsort(items, 3, 1, inner)\n"
    )
    assert_error(source, "E0350", "captures nothing")


@pytest.mark.parametrize(
    ("prelude", "argument"),
    [
        ("fn wide(left: ptr[byte], right: ptr[byte]) -> int64:\n    return 0\n\n", "wide"),
        ("fn typed(left: ptr[int32], right: ptr[byte]) -> int32:\n    return 0\n\n", "typed"),
        ("", "lambda left: ptr[byte] -> int32 => 0"),
    ],
)
def test_c_callback_has_exactly_the_cfn_types(prelude: str, argument: str) -> None:
    assert_error(sort_with(argument, prelude), "E0350", "does not match cfn[ptr[byte], ptr[byte], int32]")


@pytest.mark.parametrize(
    ("prelude", "argument", "text"),
    [
        ("", "slow", "has Blocking"),
        ("async fn later(left: ptr[byte], right: ptr[byte]) -> int32:\n    return 0\n\n", "later", "cannot be async"),
    ],
)
def test_c_callback_is_effect_pure_and_synchronous(prelude: str, argument: str, text: str) -> None:
    # `slow` is declared after the call, so its effects are inferred after the call is checked.
    source = (
        sort_with(argument, prelude)
        + "\nfn slow(left: ptr[byte], right: ptr[byte]) -> int32:\n    unsafe:\n        return sleep(1)\n"
    )
    assert_error(source, "E0351", text)


C_RECORDS = """@repr(C)
record Pair:
    small: int8
    wide: float64

@repr(C)
record Node:
    pair: Pair
    label: cstring
    next: ptr[Node]

"""


def test_repr_c_record_is_a_c_struct() -> None:
    _, result = analyze(
        C_RECORDS + "extern 'C' fn walk(node: ptr[Node]) -> ptr[Pair]\n\n"
        "fn main() -> int32:\n    let pairs = [Pair{small: 1, wide: 2.0}]\n    return 0\n"
    )
    node = result["symbols"]["Node"].type
    assert isinstance(node, CRecordType) and node.c_name == "Node"
    assert list(node.fields) == ["pair", "label", "next"]


@pytest.mark.parametrize(
    ("source", "text"),
    [
        ("@repr(C)\nrecord Box[T]:\n    value: int32\n", "cannot be generic"),
        ("@repr(C)\nrecord Words:\n    text: string\n", "field 'text' of type string"),
        ("record Plain:\n    x: int32\n\n@repr(C)\nrecord Outer:\n    inner: Plain\n", "field 'inner' of type Plain"),
        ("@repr(C)\nrecord Many:\n    items: list[int32]\n", "which is not a C type"),
        ("@repr(C)\nrecord Keyword:\n    long: int32\n", "field 'long', a name that C reserves"),
        ("@repr(C)\nrecord double:\n    x: int32\n", "a name that C reserves"),
    ],
)
def test_repr_c_record_fields_are_c_types(source: str, text: str) -> None:
    assert_error(source, "E0352", text)


@pytest.mark.parametrize(
    "statement",
    ["let nodes: list[Node] = []", "let maybe: Option[Node] = None", "let pairs: list[Option[Node]] = []"],
)
def test_repr_c_record_with_a_pointer_is_stored_like_a_pointer(statement: str) -> None:
    assert_error(C_RECORDS + f"fn main() -> int32:\n    {statement}\n    return 0\n", "E0338", "C pointer")


def test_record_holding_a_c_struct_with_a_pointer_is_rejected() -> None:
    assert_error(C_RECORDS + "record Holder:\n    node: Node\n", "E0338", "Field 'node' of 'Holder'")


@pytest.mark.parametrize("signature", ["(node: Node) -> int32", "() -> Pair"])
def test_repr_c_record_crosses_by_pointer_only(signature: str) -> None:
    assert_error(C_RECORDS + f"extern 'C' fn by_value{signature}\n", "E0333", "cannot cross the C boundary")


def test_explicit_c_name_is_the_symbol() -> None:
    _, result = analyze(
        "extern 'C' as 'abs' fn absolute(value: int32) -> int32\n\n"
        "extern 'C' as 'mylib_add' fn add(left: int32, right: int32) -> int32:\n    unsafe:\n        return absolute(left) + right\n\n"
        "extern 'C' as 'malloc' fn allocate(size: int64) -> ptr[byte]\n\n"
        "extern 'C' as 'add' fn sigil_helper() -> int32:\n    return 1\n"
    )
    assert result["symbols"]["absolute"].c_function == CFunction("abs")
    assert result["symbols"]["add"].c_function == CFunction("mylib_add", export=True)
    assert result["symbols"]["add"].codegen_name == "sigil__add"
    assert result["symbols"]["sigil_helper"].c_function == CFunction("add", export=True)


@pytest.mark.parametrize(
    ("source", "code", "text"),
    [
        ("extern 'C' as 'my-add' fn add() -> int32:\n    return 1\n", "E0332", "is not a C identifier"),
        ("extern 'C' as '' fn add() -> int32\n", "E0332", "is not a C identifier"),
        ("extern 'C' as 'long' fn add() -> int32:\n    return 1\n", "E0332", "C or C++ keyword"),
        ("extern 'C' as 'sigil_add' fn add() -> int32:\n    return 1\n", "E0332", "reserved"),
        ("extern 'C' as 'main' fn add() -> int32:\n    return 1\n", "E0332", "reserved"),
        ("extern 'C' as 'printf' fn say() -> int32:\n    return 1\n", "E0335", "would replace"),
        ("extern 'C' as 'free' fn release(size: int64) -> None\n", "E0335", "conflicts with the declaration"),
    ],
)
def test_explicit_c_name_follows_the_symbol_rules(source: str, code: str, text: str) -> None:
    assert_error(source, code, text)


def test_two_exports_in_one_module_cannot_share_a_c_name(tmp_path) -> None:
    source = (
        "extern 'C' as 'shared_name' fn one() -> int32:\n    return 1\n\n"
        "extern 'C' as 'shared_name' fn two() -> int32:\n    return 2\n\nfn main() -> int32:\n    return 0\n"
    )
    with pytest.raises(ExceptionGroup) as error:
        analyze_modules(tmp_path, "", source)
    assert [item.code for item in error.value.exceptions] == ["E0335"]
    assert "C symbol 'shared_name' is exported twice" in str(error.value.exceptions[0])


@pytest.mark.parametrize(
    ("main_record", "codes"),
    [
        # Each module defines its own Point: the header would define `struct Point` twice.
        ("@repr(C)\nrecord Point:\n    x: int32\n\n", ["E0352"]),
        # Both exports use the one Point of clib.
        ("from clib import Point\n\n", []),
    ],
)
def test_exported_c_structs_need_distinct_names(tmp_path, main_record: str, codes: list[str]) -> None:
    library = "export @repr(C)\nrecord Point:\n    x: int32\n\nexport extern 'C' fn first(p: ptr[Point]) -> bool:\n    return p.is_null()\n"
    source = main_record + "extern 'C' fn second(p: ptr[Point]) -> bool:\n    return p.is_null()\n\nimport clib\n"
    if not codes:
        analyze_modules(tmp_path, library, source)
        return
    with pytest.raises(ExceptionGroup) as error:
        analyze_modules(tmp_path, library, source)
    assert [item.code for item in error.value.exceptions] == codes
    assert "struct 'Point'" in str(error.value.exceptions[0])


POINTERS = (
    C_RECORDS
    + """extern 'C' fn malloc(size: int64) -> ptr[byte]

"""
)


def test_unsafe_block_reads_writes_and_moves_pointers() -> None:
    ast, result = analyze(
        POINTERS + "fn main() -> int32:\n"
        "    unsafe:\n        let numbers = ptr[int32](malloc(16))\n"
        "    let nodes = ptr[Node]()\n"
        "    unsafe:\n"
        "        numbers.write(3)\n"
        "        let second = numbers.offset(1)\n"
        "        let total = numbers.read() + second.read()\n"
        "        let pair = nodes.read().pair\n"
        "        let check = lambda => numbers.read()\n"
        "    print(total + int32(pair.small))\n"
        "    print(nodes.is_null())\n    return 0\n"
    )
    pair = next(node for node in find_all(ast, ASTType.VARIABLE_DECLARATION) if node.value.name == "pair")
    assert str(result["node_types"][id(pair.children[0])]) == "Pair"


@pytest.mark.parametrize(
    "statement",
    ["print(numbers.read())", "numbers.write(1)", "let moved = numbers.offset(2)", "let f = lambda => numbers.read()"],
)
def test_pointer_access_needs_unsafe(statement: str) -> None:
    source = (
        POINTERS
        + f"fn main() -> int32:\n    unsafe:\n        let numbers = ptr[int32](malloc(8))\n    {statement}\n    return 0\n"
    )
    assert_error(source, "E0353", "needs an unsafe: block")


def test_unsafe_does_not_reach_a_function_called_from_it() -> None:
    source = POINTERS + (
        "fn peek(numbers: ptr[int32]) -> int32:\n    return numbers.read()\n\n"
        "fn main() -> int32:\n    unsafe:\n        print(peek(ptr[int32](malloc(8))))\n    return 0\n"
    )
    assert_error(source, "E0353", "needs an unsafe: block")


@pytest.mark.parametrize(
    ("statement", "text"),
    [
        ("let text = ptr[string](raw)\n    unsafe:\n        print(text.read())", "string is not one"),
        ("let items = ptr[list[int32]](raw)\n    unsafe:\n        let moved = items.offset(1)", "is not one"),
        ("let bad = ptr[int32](5)", "one C pointer to convert"),
        ("let bad = ptr[int32](raw, raw)", "one C pointer to convert"),
        ("let bad = ptr[int32](value=raw)", "one C pointer to convert"),
    ],
)
def test_pointer_access_needs_a_c_type(statement: str, text: str) -> None:
    source = (
        POINTERS + f"fn main() -> int32:\n    unsafe:\n        let raw = malloc(8)\n    {statement}\n    return 0\n"
    )
    assert_error(source, "E0354", text)


def test_cstring_is_not_dereferenced() -> None:
    source = LIBC + "fn main() -> int32:\n    unsafe:\n        print(env_name().read())\n    return 0\n"
    assert_error(source, "E0362", "Unknown cstring member 'read'")


@pytest.mark.parametrize(
    "callback",
    [
        # The capture is only the match subject, which is the node's value, not a child.
        "lambda left, right => match flag:\n            0 => 0\n            _ => 1\n        )\n",
        # A nested lambda's parameter has the captured name; the outer lambda still reads the local.
        "lambda left, right => apply(lambda flag => flag, flag))\n",
    ],
)
def test_lambda_capturing_through_a_match_or_a_shadowing_lambda_is_rejected(callback: str) -> None:
    source = QSORT + (
        "fn apply(f: Callable[int32, int32], value: int32) -> int32:\n    return f(value)\n\n"
        f"fn run(items: ptr[byte], flag: int32) -> None:\n    unsafe:\n        qsort(items, 2, 1, {callback}"
    )
    assert_error(source, "E0350", "captures nothing")


def test_the_internal_name_of_an_index_call_is_unknown() -> None:
    assert_error("fn main() -> None:\n    __junction_index_call()\n", "E0361", "Unknown callable")
