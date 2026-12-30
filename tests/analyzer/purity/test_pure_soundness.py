"""Functions that look pure and are not: what a scan that misses something would accept."""

from __future__ import annotations

import pytest

from src.analyzer.purity import bodies
from src.analyzer.walk import executed_nodes
from src.parser.schema import ASTNode, ASTType
from tests.analyzer.purity import programs

FUNCTIONS = """fn quiet(x: int32) -> int32:
    return x + 1
fn noisy(x: int32) -> int32:
    print(x)
    return x
"""


@pytest.fixture
def purity_errors(tmp_path):
    return lambda source, **modules: programs.errors(tmp_path, source, **modules)


@pytest.fixture
def impurities(tmp_path):
    """The reason of `call_impurity` for the call at the start of each marked line, or None."""

    def ask(source: str, *, reverse: bool = False) -> list[tuple[str, str] | None]:
        lines = source.splitlines()
        marked = [number for number, line in enumerate(lines, 1) if line.endswith("# ?")]
        analysis = next(reversed(programs.analyze(tmp_path, source).values()))
        calls: dict[int, ASTNode] = {}
        for node in executed_nodes(analysis["body"]):
            if node.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS, ASTType.PIPE_EXPRESSION}:
                line = node.token.line if node.token is not None else 0
                if line in marked and (line not in calls or node.token.column < calls[line].token.column):
                    calls[line] = node
        found = {line: analysis["purity"].call_impurity(calls[line]) for line in sorted(marked, reverse=reverse)}
        return [(found[line].fact[0], found[line].steps[-1].text) if found[line] else None for line in marked]

    return ask


STORED = """class Box:
    pub items: list[list[int32]] = []
"""
ANIMALS = """class A:
    pub fn f(self) -> int32:
        return 1
class M:
    pub fn f(self) -> int32:
        print(1)
        return 2
class C(M, A):
    pub x: int32 = 0
"""
SHOW = """protocol Show:
    fn show(self) -> int32
class Good:
    pub fn show(self) -> int32:
        return 1
class Bad:
    pub fn show(self) -> int32:
        print(1)
        return 1
class Base:
    pub pure fn f(self) -> int32:
        return 1
class Box[T: Show](Base):
    pub item: T
    pub fn new(self, item: T):
        self.item = item
    pub override pure fn f(self) -> int32:
        return self.item.show()
protocol Result2:
    pure fn f(self) -> int32
pure fn show[T: Show](item: T) -> int32:
    return item.show()
"""


@pytest.mark.parametrize(
    ("source", "code", "line"),
    [
        pytest.param(
            """fn add(fs: list[Callable[int32, int32]]) -> None:
    fs.append(noisy)
pure fn p() -> int32:
    let fs: list[Callable[int32, int32]] = [quiet]
    add(fs)
    let f = fs.get(1)
    return f(1)
""",
            "E0390",
            12,
            id="a function that a callee stores in a list",
        ),
        pytest.param(
            """class Holder:
    pub f: Callable[int32, int32] = quiet
fn change(h: Holder) -> None:
    h.f := noisy
pure fn p() -> int32:
    let h = Holder()
    h.f := quiet
    change(h)
    let f = h.f
    return f(1)
""",
            "E0390",
            15,
            id="a function that a callee stores in a field",
        ),
        pytest.param(
            """pure fn p() -> int32:
    let fs: list[Callable[int32, int32]] = [quiet]
    let total: int32 = 0
    for i in range(3):
        let f = fs.get(fs.len() - 1)
        total += f(1)
        fs.append(noisy)
    return total
""",
            "E0390",
            11,
            id="a function that a later statement of the loop stores",
        ),
        pytest.param(
            """pure fn p() -> int32:
    let f: Callable[int32, int32] = quiet
    let total: int32 = 0
    for i in range(3):
        total += f(1)
        f := noisy
    return total
""",
            "E0390",
            10,
            id="a function that a later statement of the loop assigns",
        ),
        pytest.param(
            f"{ANIMALS}pure fn p(a: A) -> int32:\n    return a.f()\n",
            "E0390",
            16,
            id="an override that a sibling base brings",
        ),
        pytest.param(
            f"{ANIMALS.replace('    pub fn f(self) -> int32:\n        return 1', '    pub pure fn f(self) -> int32:\n        return 1')}",
            "E0393",
            13,
            id="a sibling base that breaks the promise of a pure method",
        ),
        pytest.param(
            """class Root:
    pub fn f(self) -> int32:
        return 1
class Left(Root):
    pub override fn f(self) -> int32:
        return super.f()
class Right(Root):
    pub override fn f(self) -> int32:
        print(1)
        return super.f()
class Both(Left, Right):
    pub override fn f(self) -> int32:
        return super.f()
pure fn p(x: Left) -> int32:
    return x.f()
""",
            "E0390",
            20,
            id="the next method of super in a subclass",
        ),
        pytest.param(
            """fn f(x: int32, y: int32 = noisy(1)) -> int32:
    return x + y
pure fn p() -> int32:
    let g = f
    return g(1)
""",
            "E0390",
            10,
            id="a default that runs through a local name",
        ),
        pytest.param(
            """pure fn p() -> int32:
    fn f(x: int32, y: int32 = noisy(1)) -> int32:
        return x + y
    return f(1)
""",
            "E0390",
            9,
            id="a default of a local function",
        ),
        pytest.param(
            """fn log(f: Callable[int32, int32]) -> Callable[int32, int32]:
    print(1)
    return f
pure fn p() -> int32:
    @log
    fn g(x: int32) -> int32:
        return x
    return 1
""",
            "E0390",
            10,
            id="a decorator of a local function",
        ),
        pytest.param(
            f"{SHOW}fn main() -> None:\n    let b: Base = Box(Bad())\n    print(b.f())\n",
            "E0393",
            29,
            id="a type argument behind a base class",
        ),
        pytest.param(
            f"{SHOW}fn main() -> None:\n    let b: Result2 = Box(Bad())\n    print(b.f())\n",
            "E0393",
            29,
            id="a type argument behind a protocol",
        ),
        pytest.param(
            f"{SHOW}fn main() -> None:\n    let f: Callable[Bad, int32] & {{}} = show[Bad]\n    print(f(Bad()))\n",
            "E0393",
            29,
            id="a type argument of a function value",
        ),
        pytest.param(
            """fn keep(xs: list[int32]) -> Callable[int32, list[int32]]:
    return lambda x: int32 -> list[int32] => xs
pure fn p(xs: list[int32]) -> int32:
    fn f(x: int32) -> list[int32]:
        return xs
    f(1).append(1)
    return 1
""",
            "E0391",
            11,
            id="a captured parameter that a closure returns",
        ),
        pytest.param(
            """pure fn keep(xs: list[int32]) -> (Callable[int32, list[int32]] & {}):
    return lambda x: int32 -> list[int32] & {} => xs
pure fn p(xs: list[int32]) -> int32:
    let f = keep(xs)
    f(1).append(1)
    return 1
""",
            "E0391",
            10,
            id="a captured parameter that the closure of another function returns",
        ),
        pytest.param(
            """class B:
    pub xs: list[int32] = []
    pub pure fn me(self) -> list[int32]:
        return []
class D(B):
    pub override pure fn me(self) -> list[int32]:
        return self.xs
pure fn p(b: B) -> int32:
    b.me().append(1)
    return 1
""",
            "E0391",
            14,
            id="a field that a pure override returns",
        ),
        pytest.param(
            """protocol Keeps:
    pure fn me(self) -> list[int32]
class D:
    pub xs: list[int32]
    pub fn new(self, xs: list[int32]):
        self.xs = xs
    pub pure fn me(self) -> list[int32]:
        return self.xs
fn kept(k: Keeps) -> list[int32]:
    return k.me()
pure fn p(xs: list[int32]) -> int32:
    let d = D(xs)
    let k: Keeps = d
    k.me().append(1)
    return 1
""",
            "E0391",
            19,
            id="a field that a protocol method returns",
        ),
        pytest.param(
            """const G: list[int32] = [1]
fn give(x: int32) -> list[int32]:
    return G
pure fn take(f: Callable[int32, list[int32]] & {}) -> list[int32]:
    return f(1)
pure fn p() -> int32:
    take(give).append(1)
    return 1
""",
            "E0390",
            12,
            id="a module value that a function argument returns",
        ),
        pytest.param(
            """effect Ask:
    fn ask() -> int32:
        ...
pure fn p(xs: list[int32]) -> int32:
    let r = handle quiet(perform Ask.ask()):
        effect Ask.ask() => resume 1
    let ys: list[int32] = handle pick():
        effect Ask.ask():
            if xs.len() > 0:
                abort xs
            return resume 1
    ys.append(1)
    return 1
fn pick() -> list[int32] & {Ask}:
    perform Ask.ask()
    return []
""",
            "E0391",
            17,
            id="a parameter that a nested abort returns",
        ),
        pytest.param(
            """pure fn p(xs: list[int32]) -> Result[int32, list[int32]]:
    let r: Result[list[int32], list[int32]] = Err(xs)
    try:
        let ys = try r
    catch Err(e):
        e.append(1)
    return Ok(1)
""",
            "E0391",
            11,
            id="a parameter that a catch clause gets",
        ),
        pytest.param(
            """record Pair:
    a: list[int32]
fn change(p: Pair) -> None:
    let Pair { a } = p
    a.append(1)
pure fn p(xs: list[int32]) -> int32:
    let q = Pair { a: xs }
    change(q)
    return 1
""",
            "E0391",
            13,
            id="a parameter that a callee takes out of a record",
        ),
    ],
)
def test_an_effect_that_takes_a_detour_is_an_error(purity_errors, source: str, code: str, line: int) -> None:
    found = purity_errors(FUNCTIONS + source)
    assert (code, line) in [(error[0], error[1]) for error in found], found


@pytest.mark.parametrize(
    "code",
    [
        pytest.param(
            """fn apply(f: Callable[list[int32], None], xs: list[int32]) -> None:
    f(xs)
fn main() -> None:
    apply(push, G)
""",
            id="given to a function value",
        ),
        pytest.param(
            """protocol Sink:
    fn take(self, xs: list[int32]) -> None
class Pusher:
    pub fn take(self, xs: list[int32]) -> None:
        xs.append(1)
fn drain(s: Sink) -> None:
    s.take(G)
""",
            id="given to a protocol",
        ),
        pytest.param(
            """protocol Sink:
    fn take(self, xs: list[int32]) -> None
class Pusher:
    pub fn take(self, xs: list[int32]) -> None:
        xs.append(1)
fn drain[T: Sink](s: T, xs: list[int32]) -> None:
    s.take(xs)
fn main() -> None:
    drain(Pusher(), G)
""",
            id="given to a bounded type",
        ),
        pytest.param(
            """fn run(f: Callable[int32, None]) -> None:
    f(1)
fn main() -> None:
    fn inner(x: int32) -> None:
        G.append(x)
    run(inner)
""",
            id="changed by a local function that is passed on",
        ),
        pytest.param("let b = G\nfn main() -> None:\n    b.append(1)\n", id="changed through another variable"),
        pytest.param(
            "fn give() -> list[int32]:\n    return G\nlet b = give()\nfn main() -> None:\n    b.append(1)\n",
            id="changed through the result of a function",
        ),
        pytest.param(
            """class H:
    pub xs: list[int32]
    pub fn new(self, xs: list[int32]):
        self.xs = xs
let h = H(G)
fn main() -> None:
    h.xs.append(1)
""",
            id="changed through an object",
        ),
        pytest.param(
            """class S:
    pub static items: list[int32] = []
fn main() -> None:
    S.items := G
    S.items.append(1)
""",
            id="changed through a static field",
        ),
        pytest.param(
            """let (a, b) = (G, G)
fn main() -> None:
    a.append(1)
""",
            id="changed through a pattern",
        ),
        pytest.param(
            """fn keep(xs: list[int32]) -> Callable[int32, None]:
    fn add(x: int32) -> None:
        xs.append(x)
    return add
fn main() -> None:
    let add = keep(G)
    add(1)
""",
            id="changed by a closure that captured it",
        ),
        pytest.param(
            """fn mark(xs: list[int32]) -> Callable[Callable[int32, int32], Callable[int32, int32]]:
    fn wrap(f: Callable[int32, int32]) -> Callable[int32, int32]:
        fn call(x: int32) -> int32:
            xs.append(x)
            return f(x)
        return call
    return wrap
@mark(G)
fn f(x: int32) -> int32:
    return x
""",
            id="changed by a decorator that captured it",
        ),
        pytest.param(
            """effect Fill:
    fn fill(xs: list[int32]) -> None:
        ...
fn ask() -> None & {Fill}:
    perform Fill.fill(G)
fn main() -> None:
    handle ask():
        effect Fill.fill(xs):
            push(xs)
            return resume None
""",
            id="changed by a handler",
        ),
        pytest.param(
            """fn fill(n: int32, xs: list[int32] = G) -> None:
    xs.append(n)
fn main() -> None:
    fill(1)
""",
            id="changed as the default of a parameter",
        ),
        pytest.param(
            """record R:
    xs: list[int32] = G
fn main() -> None:
    let r = R {}
    let ys = r.xs
    ys.append(1)
""",
            id="changed as the default of a record",
        ),
    ],
)
def test_a_module_value_that_something_can_change_is_an_error_to_read(purity_errors, code: str) -> None:
    source = f"""let G: list[int32] = [1]
fn push(xs: list[int32]) -> None:
    xs.append(1)
pure fn p() -> int64:
    return G.len()
{code}"""
    assert [error[:2] for error in purity_errors(source)] == [("E0392", 5)]


def test_code_that_only_reads_a_module_value_does_not_change_it(purity_errors) -> None:
    source = """const G: list[int32] = [1]
protocol Order:
    fn before(self, other: Self) -> bool
class Number:
    pub value: int32 = 1
    pub fn before(self, other: Number) -> bool:
        return self.value < other.value
fn first[T: Order](items: list[T]) -> bool:
    return items.get(0).before(items.get(0))
const NUMBERS: list[Number] = [Number()]
fn total(xs: list[int32]) -> int32:
    let sum: int32 = 0
    for x in xs:
        sum += x
    return sum
pure fn p() -> int64:
    return G.len() + NUMBERS.len()
fn main() -> None:
    print(total(G))
    print(first(NUMBERS))
    print(G)
"""
    assert purity_errors(source) == []


def test_numbers_and_strings_never_make_a_new_object_read_only(purity_errors) -> None:
    source = """import std.files.path as path
record Point:
    x: int32
    name: string
pure fn words(text: string) -> list[string]:
    let parts = text.split(',')
    parts.append(text)
    return parts
pure fn grouped(names: list[string]) -> map[string, list[string]]:
    let groups: map[string, list[string]] = {}
    for name in names:
        let key = name.trim()
        if not groups.contains(key):
            groups.set(key, [])
        groups.get(key, []).append(name)
    return groups
pure fn stem(name: string) -> string:
    return path.stem(name)
pure fn points(all_points: list[Point]) -> list[Point]:
    let found: list[Point] = []
    for point in all_points:
        found.append(point)
    found.reverse()
    return found
class Tag:
    pub name: string
    pub hits: int32 = 0
    pub fn new(self, name: string):
        self.name = name
pure fn tags(names: list[string]) -> list[Tag]:
    let found: list[Tag] = []
    for name in names:
        let tag = Tag(name)
        tag.hits := 1
        found.append(tag)
    found.get(0).hits += 1
    return found
"""
    assert purity_errors(source) == []


def test_a_call_with_an_effect_anywhere_in_it_has_a_reason(impurities) -> None:
    source = f"""effect Ask:
    fn ask() -> int32:
        ...
{FUNCTIONS}fn asks() -> int32 & {{Ask}}:
    return perform Ask.ask()
class C:
    pub n: int32 = 0
    pub fn asks(self) -> int32 & {{Ask}}:
        return perform Ask.ask()
    pub fn bump(self) -> int32:
        self.n += 1
        return self.n
    pub fn twice(self) -> int32:
        self.bump() # ?
        return 1
fn push(xs: list[int32]) -> None:
    xs.append(1)
let G: list[int32] = [1]
fn body() -> None & {{Ask}}:
    let c = C()
    let xs = [1]
    const f = quiet
    let h: Callable[int32, int32] = noisy
    quiet(1) # ?
    quiet(asks()) # ?
    quiet(perform Ask.ask()) # ?
    asks() |> quiet # ?
    quiet(c.asks()) # ?
    quiet(xs.get(0)) # ?
    push(xs) # ?
    c.bump() # ?
    f(1) # ?
    h(1) # ?
    push(G) # ?
    G.get(0) # ?
fn main() -> None:
    handle body():
        effect Ask.ask() => resume 1
"""
    found = impurities(source)
    assert found == [
        ("handler", "assigns the field 'n'"),
        None,
        ("effect", "calls 'asks', which has the effect 'Ask'"),
        ("effect", "performs 'Ask.ask'"),
        ("effect", "calls 'asks', which has the effect 'Ask'"),
        ("effect", "calls 'C.asks', which has the effect 'Ask'"),
        None,
        ("handler", "calls 'append' on it"),
        ("handler", "assigns the field 'n'"),
        None,
        ("Console", "prints"),
        ("GlobalWrite", "calls 'append' on it"),
        ("read", "reads the module variable 'G'"),
    ]
    assert impurities(source, reverse=True) == found


def test_a_call_of_a_local_function_is_read_like_any_other(impurities) -> None:
    source = f"""{FUNCTIONS}fn outer(p: list[int32], f: Callable[int32, int32], q: Callable[int32, int32] & {{}}) -> int32:
    let acc = [1]
    fn ok(x: int32, by: int32 = quiet(1)) -> int32:
        return x + by + acc.get(0)
    fn relay(x: int32) -> int32:
        return ok(x) # ?
    fn rec(x: int32) -> int32:
        if x > 0:
            return rec(x - 1)
        return relay(x)
    fn push(x: int32) -> int32:
        acc.append(x)
        return x
    fn relay2(x: int32) -> int32:
        return push(x)
    fn loud(x: int32, by: int32 = noisy(1)) -> int32:
        return x
    fn change(xs: list[int32]) -> None:
        xs.append(1)
    let double = lambda x: int32 -> int32 => x * 2
    let shout = lambda x: int32 -> int32 => noisy(x)
    rec(1) # ?
    relay2(1) # ?
    loud(1) # ?
    loud(1, 2) # ?
    change([1]) # ?
    change(acc) # ?
    double(1) # ?
    shout(1) # ?
    f(1) # ?
    q(1) # ?
    1 |> ok # ?
    ok(noisy(1)) # ?
    return 1
fn main() -> None:
    let half = lambda x: int32 -> int32 => x // 2
    half(1) # ?
    outer([1], quiet, quiet)
"""
    append, prints = ("handler", "calls 'append' on it"), ("Console", "prints")
    unknown = ("unknown", "calls 'f', whose type does not end with `& {}`")
    found = impurities(source)
    assert found == [
        None,
        None,
        append,
        prints,
        None,
        None,
        append,
        None,
        prints,
        unknown,
        None,
        None,
        prints,
        None,
    ]
    assert impurities(source, reverse=True) == found


def test_every_kind_of_node_has_a_rule() -> None:
    groups = [bodies.HOLDERS, bodies.TRANSPARENT, bodies.PLAIN, bodies.PARTS, bodies.SEPARATE]
    special = {ASTType.IDENTIFIER, ASTType.LAMBDA_EXPRESSION}
    special |= {kind for kind in ASTType if hasattr(bodies.BodyScanner, f"_{kind.name.lower()}")}
    # The parser uses these for itself.
    special |= {ASTType.PROGRAM, ASTType.INDENT, ASTType.DEDENT, ASTType.EOF}
    for kind in ASTType:
        rules = [kind in special, *(kind in group for group in groups)]
        assert sum(rules) == 1, f"{kind} needs one rule in the scan of `pure`, and has {sum(rules)}"


def test_a_node_without_a_rule_is_an_effect(purity_errors, monkeypatch) -> None:
    monkeypatch.setattr(bodies, "HOLDERS", bodies.HOLDERS - {ASTType.BINARY_EXPRESSION})
    found = purity_errors("pure fn p(x: int32) -> int32:\n    return x + 1\n")
    assert found == [("E0390", 2, "'p' is declared pure but has a binary expression that cannot be checked")]


def test_a_member_access_that_was_not_resolved_is_an_effect(tmp_path) -> None:
    source = f"""{STORED}fn same(x: bool) -> bool:
    return x
fn ask(box: Option[Box]) -> bool:
    return same(box?.items is None)
"""
    analysis = next(reversed(programs.analyze(tmp_path, source).values()))
    nodes = list(executed_nodes(analysis["body"]))
    call = next(node for node in nodes if node.type == ASTType.CALL_EXPRESSION and node.value == "same")
    assert analysis["purity"].call_impurity(call) is None
    next(node for node in nodes if node.type == ASTType.SAFE_MEMBER_EXPRESSION).metadata.pop("safe_member_access")
    assert analysis["purity"].call_impurity(call).steps[-1].text == "has a member access that cannot be checked"


@pytest.mark.parametrize(
    "value", ["let f: Callable[int32, int32] & {} = quiet", "fn g(f: Callable[int32, int32] & {} = quiet) -> None:"]
)
def test_only_a_type_that_asks_for_a_pure_function_is_enough_for_the_check(purity_errors, value: str) -> None:
    body = "    print(1)\n" if value.endswith(":") else ""
    assert purity_errors(f"{FUNCTIONS}{value}\n{body}") == []
    assert [error[0] for error in purity_errors(f"{FUNCTIONS}{value.replace('quiet', 'noisy')}\n{body}")] == ["E0393"]


@pytest.mark.parametrize(
    ("source", "text"),
    [
        (
            "pure fn p(f: Callable[int32, int32]) -> int32:\n    return f(1)\n",
            "Write the type of 'f' as `Callable[...] & {}`, or drop `pure`",
        ),
        (
            "protocol Show:\n    fn show(self) -> int32\npure fn p(s: Show) -> int32:\n    return s.show()\n",
            "Declare 'show' with `pure fn` in the protocol 'Show', or drop `pure`",
        ),
        (
            "const G: list[int32] = [1]\nfn w() -> None:\n    let xs = G\n    xs.append(1)\n"
            "pure fn p() -> int64:\n    return G.len()\n",
            "Pass the value as an argument, or change a copy of it where it changes",
        ),
        (
            "pure fn p(it: Iterator[int32]) -> bool:\n    return next(it) is None\n",
            "Take a list and make the iterator in the function, or drop `pure`",
        ),
        (
            "extern 'C' fn abs(x: int32) -> int32\npure fn p(x: int32) -> int32:\n    unsafe:\n        return abs(x)\n",
            "If 'abs' has no effects, end its import with `& {}`, or drop `pure`",
        ),
    ],
)
def test_the_help_says_what_to_declare(tmp_path, source: str, text: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        programs.analyze(tmp_path, source)
    assert [error.help for error in caught.value.exceptions] == [text]  # type: ignore[attr-defined]


@pytest.mark.parametrize("argument", ["Good", "Bad"])
@pytest.mark.parametrize("factory", [False, True])
def test_generic_override_checks_class_arguments_before_erasure(purity_errors, argument, factory) -> None:
    setup = "fn box[T: Show](x: T) -> Base:\n    return Box(x)\n" if factory else ""
    build = "box" if factory else "Box"
    source = f"{SHOW}{setup}fn main() -> None:\n    let b: Base = {build}({argument}())\n    print(b.f())\n"
    expected = [("E0393", 26 if factory else 24, "'Box.f' is declared pure but 'Bad.show' is not")]
    assert purity_errors(source) == (expected if argument == "Bad" else [])


def test_generic_override_still_checks_method_arguments_after_erasure(purity_errors) -> None:
    classes = SHOW.split("protocol Result2")[0]
    classes = classes.replace("fn f(self)", "fn f[U: Show](self, x: U)")
    classes = classes.replace("self.item.show()", "self.item.show() + x.show()")
    source = classes + "fn main() -> None:\n    let b: Base = Box(Good())\n    print(b.f(Bad()))\n"
    assert purity_errors(source) == [("E0393", 21, "'Box.f' is declared pure but 'Bad.show' is not")]
