"""Type patterns, type tests, and narrowing on unions, for docs/examples/03-advanced/15f-union-patterns.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DECLARATIONS = """record Point:
    x: int32
    name: string

record Box[T]:
    value: T

class Counter:
    pub count: int32
    pub label: string

    fn new(count: int32, label: string):
        self.count = count
        self.label = label

    fn bump(self) -> None:
        self.count += 1

"""


def test_every_member_kind_binds_its_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn show(value: Union[int32, float64, string, list[string], set[int32], map[string, int32], Point, Box[string], tuple[int32, string], Option[string], Counter]) -> string:
    return match value:
        n: int32 => `int {n}`
        f: float64 => `float {f}`
        s: string => `string {s}`
        items: list[string] => `list {len(items)} {items.get(0)}`
        numbers: set[int32] => `set {len(numbers)}`
        table: map[string, int32] => `map {table.get('a', 0)}`
        p: Point => `point {p.x} {p.name}`
        b: Box[string] => `box {b.value}`
        (n, s): tuple[int32, string] => `tuple {n} {s}`
        o: Option[string] => o is None ? 'option none' : `option {o ?? ''}`
        counter: Counter => `counter {counter.count} {counter.label}`

fn main() -> None:
    print(show(1))
    print(show(2.5))
    print(show(`te{'xt'}`))
    print(show([`a{1}`, 'b']))
    print(show({1, 2}))
    print(show({'a': 3}))
    print(show(Point { x: 4, name: `p{4}` }))
    print(show(Box[string] { value: `b{5}` }))
    print(show((6, `t{6}`)))
    let some: Option[string] = `o{7}`
    print(show(some))
    let nothing: Option[string] = None
    print(show(nothing))
    print(show(Counter(8, `c{8}`)))
""",
        "int 1\nfloat 2.5\nstring text\nlist 2 a1\nset 2\nmap 3\npoint 4 p4\nbox b5\ntuple 6 t6\n"
        "option o7\noption none\ncounter 8 c8\n",
    )


def test_record_class_and_shape_patterns_without_annotations(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """record PointRest:
    name: string

fn show(value: Union[Point, Counter, tuple[string, string], list[string], int64, string]) -> string:
    return match value:
        Point { x: 0, name } => `origin {name}`
        Point { x, ...rest: PointRest } => `point {x} {rest.name}`
        Counter { count, label } => `counter {count} {label}`
        (a, b) => `pair {a}{b}`
        [first, ...others] => `list {first} {len(others)}`
        _: list[string] => 'empty list'
        0 => 'zero'
        1..=9 => 'digit'
        '' => 'empty'
        _: int64 => 'number'
        s: string => s

fn main() -> None:
    print(show(Point { x: 0, name: `o{0}` }))
    print(show(Point { x: 3, name: `p{3}` }))
    print(show(Counter(1, `c{1}`)))
    print(show((`a{1}`, `b{2}`)))
    print(show([`x{1}`, 'y', 'z']))
    let zero: int64 = 0
    let five: int64 = 5
    let many: int64 = 50
    print(show(zero))
    print(show(five))
    print(show(many))
    print(show(''))
    print(show(`w{1}`))
""",
        "origin o0\npoint 3 p3\ncounter 1 c1\npair a1b2\nlist x1 2\nzero\ndigit\nnumber\nempty\nw1\n",
    )


def test_guards_or_patterns_as_and_union_bindings(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn show(value: Union[int32, int64, string, Point]) -> string:
    return match value:
        n: int32 if n < 0 => `negative {n}`
        s: string if len(s) > 3 => `long {s}`
        _: string or Point { x: 0 } => 'short or origin'
        number: Union[int32, int64] => `number {number == 1}`
        p: Point as whole => `point {p.name} {whole == p}`

fn main() -> None:
    print(show(-1))
    print(show(`long{1}`))
    print(show('ab'))
    print(show(Point { x: 0, name: `o{1}` }))
    print(show(1))
    let wide: int64 = 2
    print(show(wide))
    print(show(Point { x: 2, name: `p{2}` }))
""",
        "negative -1\nlong long1\nshort or origin\nshort or origin\nnumber true\nnumber false\npoint p2 true\n",
    )


def test_match_statement_nested_patterns_and_record_fields(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """record Shape:
    at: Union[Point, string]
    tags: list[Union[int32, string]]

fn main() -> None:
    let first = Shape { at: Point { x: 1, name: `p{1}` }, tags: [1, `t{2}`] }
    let shapes = [first, Shape { at: `here{2}`, tags: [] }]
    for shape in shapes:
        match shape:
            Shape { at: p: Point } => print(`at point {p.name}`)
            Shape { at: s: string } => print(`at {s}`)
            _ => print('unreachable')
        for tag in shape.tags:
            match tag:
                n: int32 => print(`tag {n}`)
                s: string => print(`tag {s}`)
    let pairs: list[tuple[Union[int32, string], int32]] = [(1, 2), (`a{1}`, 3)]
    for pair in pairs:
        let text = match pair:
            (n: int32, m) => `{n + m}`
            (s: string, m) => `{s}{m}`
            _ => 'unreachable'
        print(text)
""",
        "at point p1\ntag 1\ntag t2\nat here2\n3\na13\n",
    )


def test_type_tests_and_narrowing(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn size(value: Union[int32, string, Point, list[string]]) -> int64:
    if value is string:
        return len(value)
    else if value is Point:
        return len(value.name)
    if value is not int32:
        return len(value)
    return 0

fn describe(value: Union[int32, string, Counter]) -> string:
    if value is int32 and value > 10:
        return `big {value}`
    if not (value is Counter):
        return value is string ? `text {value}` : 'small'
    value.bump()
    return `counter {value.count}`

fn main() -> None:
    print(size(`abc{1}`))
    print(size(Point { x: 1, name: `pp{1}` }))
    print(size([`a{1}`, 'b']))
    print(size(3))
    print(describe(20))
    print(describe(`s{1}`))
    print(describe(1))
    let counter = Counter(1, `c{1}`)
    print(describe(counter))
    print(counter.count)
    let maybe: Option[Union[int64, string]] = `m{1}`
    print(maybe is string)
    print(maybe is int64)
    if maybe is string:
        print(len(maybe))
    let nothing: Option[Union[int64, string]] = None
    print(nothing is string or nothing is int64)
""",
        "4\n3\n2\n0\nbig 20\ntext s1\nsmall\ncounter 2\n2\ntrue\nfalse\n2\nfalse\n",
    )


def test_narrowing_ends_at_assignment_and_in_loops(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let value: Union[int32, string] = `start{1}`
    if value is string:
        print(value)
        value := `next{2}`
        print(value is string)
        if value is string:
            value := 5
        print(value is int32)
    let items: list[Union[int32, string]] = [1, `a{1}`, 2]
    let total: int32 = 0
    for item in items:
        if item is string:
            continue
        total += item
    print(total)
    let current: Union[int32, string] = 3
    loop current is int32:
        print(current + 1)
        if current > 0:
            current := current - 1
        else:
            current := 'done'
    print(current)
    let text: Union[int32, string] = `t{1}`
    assert text is string
    print(len(text))
    let captured: Union[int32, string] = `cap{1}`
    if captured is string:
        let show = lambda suffix: string -> string => `{captured}{suffix}`
        captured := 0
        print(show('!'))
""",
        "start1\ntrue\ntrue\n3\n4\n3\n2\n1\ndone\n2\ncap1!\n",
    )


def test_bindings_are_released_on_every_exit(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn first_text(values: list[Union[int32, string, Point, list[string]]]) -> string:
    for value in values:
        let text = match value:
            n: int32 => `skip {n}`
            s: string => s
            Point { name } => name
            items: list[string] => items.get(0)
        if len(text) > 3:
            return text
        print(text)
    return 'none'

fn loop_exits(values: list[Union[string, Point]]) -> int32:
    let seen: int32 = 0
    for value in values:
        let label = match value:
            s: string => s
            p: Point => p.name
        if label == 'stop':
            break
        if label == 'skip':
            continue
        seen += 1
    return seen

fn main() -> None:
    print(first_text([`ab`, Point { x: 1, name: `p{1}` }, [`l{1}`], `long{1}`, `after{1}`]))
    print(loop_exits([`a{1}`, 'skip', Point { x: 1, name: `p{1}` }, 'stop', `b{1}`]))
""",
        "ab\np1\nl1\nlong1\n2\n",
    )


def test_generic_unions_with_type_parameter_members(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn show[T](value: Union[T, string]) -> string:
    return match value:
        t: T => 'member'
        s: string => `text {s}`

fn is_text[T](value: Union[T, string]) -> bool:
    return value is string

fn main() -> None:
    let number: Union[int32, string] = 3
    let text: Union[int32, string] = `x{1}`
    print(show[int32](number))
    print(show[int32](text))
    print(is_text[int32](text))
    let same: Union[string] = `s{1}`
    print(show[string](same))
""",
        "member\ntext x1\ntrue\nmember\n",
    )


def test_narrowing_stays_inside_nested_blocks(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn f(v: Union[int32, string], flag: bool) -> int64:
    if flag:
        if v is not string:
            return 0
        print(len(v))
    let again: Union[int32, string] = v
    for i in 0..1:
        assert v is string
        print(v)
    print(again == v)
    loop flag:
        if v is int32:
            break
        print(len(v))
        break
    print(v is int32)
    return 1

fn main() -> None:
    print(f(`ab`, true))
    print(f(`cd`, false))
""",
        "2\nab\ntrue\n2\nfalse\n1\ncd\ntrue\nfalse\n1\n",
    )


def test_type_test_releases_a_computed_subject(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn make(n: int32) -> Union[int32, string, list[string]]:
    if n == 0:
        return n
    if n == 1:
        return `s{n}`
    return [`l{n}`]

fn main() -> None:
    print(make(0) is int32)
    print(make(1) is string)
    print(make(2) is not list[string])
    print(make(1) is Union[string, list[string]])
""",
        "true\ntrue\nfalse\ntrue\n",
    )


def test_complex_member_binds_and_narrows(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn show(value: Union[int32, complex, float64]) -> None:
    match value:
        n: int32 => print(n)
        c: complex => print(c)
        f: float64 => print(f)

fn main() -> None:
    show(1)
    let c = 1 + 2i
    show(c)
    show(2.5)
    let u: Union[int32, complex, float64] = c
    if u is complex:
        print(u)
""",
        "1\n1+2i\n2.5\n1+2i\n",
    )


def test_catch_selects_an_error_union_member(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record ParseError:
    line: int32

record IoError:
    path: string

fn load(n: int32) -> Result[int32, Union[IoError, ParseError]]:
    if n == 0:
        return Err(ParseError { line: 3 })
    if n == 1:
        return Err(IoError { path: `p{n}` })
    return Ok(n)

fn run(n: int32) -> Result[int32, Union[IoError, ParseError]]:
    try:
        let value = try load(n)
        print(value)
    catch (e: ParseError):
        print(`parse {e.line}`)
    catch (e: IoError):
        print(`io {e.path}`)
    return Ok(0)

fn main() -> None:
    let a = run(0)
    let b = run(1)
    let c = run(2)
""",
        "parse 3\nio p1\n2\n",
    )


def test_result_patterns_match_an_optional_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record P:
    x: int32

fn get(flag: int32) -> Option[Result[P, string]]:
    if flag == 0:
        return None
    if flag == 1:
        return Ok(P { x: 4 })
    return Err(`bad {flag}`)

fn show(flag: int32) -> string:
    return match get(flag):
        None => 'none'
        Ok(P { x }) => `ok {x}`
        Err('bad 3') => 'three'
        Err(e) => e
        _ => 'other'

fn main() -> None:
    print(show(0))
    print(show(1))
    print(show(2))
    print(show(3))
""",
        "none\nok 4\nbad 2\nthree\n",
    )
