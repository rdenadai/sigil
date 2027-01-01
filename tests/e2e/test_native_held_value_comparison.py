"""`==` between an `Option` or a union and a value that it can hold, under ASan.

Coverage programs: docs/examples/02-intermediate/28-json-values.sl, docs/examples/03-advanced/15e-union-members.sl
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.native_harness import NATIVE_ONLY, run_program, run_with_asan


def test_a_json_compares_with_plain_values(tmp_path: Path) -> None:
    source = """
    from std.formats.json import Json
    fn main() -> None:
        let n = 1
        let text = `Ana{n}`
        let at: Json = {'y': 1}
        let same = at == {'y': 1}
        let empty = {} == at
        let fields: map[string, Json] = {
            'age': 41, 'name': `Ana{n}`, 'tags': ['a', `b{n}`], 'at': at, 'real': 2.0, 'none': None,
        }
        print(`{fields.get('age') == 41} {41 == fields.get('age')} {fields.get('age') != 41}`)
        print(`{fields.get('zz') == 41} {fields.get('zz') != 41} {fields.get('name') == 41}`)
        print(`{fields.get('name') == text} {fields.get('name') == 'Bia'}`)
        print(`{fields.get('tags') == ['a', 'b1']} {['a', 1] == fields.get('tags')} {fields.get('tags') == []}`)
        print(`{same} {empty}`)
        print(`{fields.get('none') == None} {None == fields.get('zz')} {fields.get('at') != None}`)
        print(fields.get('name') == any('Ana1', None, 3))
    """
    expected = "true true false\nfalse true false\ntrue false\ntrue false false\ntrue false\ntrue true true\n"
    run_with_asan(tmp_path, source, expected + "any(true, false, false)\n")


def test_an_integer_is_no_float_where_both_can_be(tmp_path: Path) -> None:
    """`==`, `in` and `match` agree."""
    source = """
    from std.formats.json import Json
    fn main() -> None:
        let real: Json = 2.0
        let whole: Json = 2
        let either: Union[int64, float64] = 2.0
        print(`{real == 2} {2 in [real]} {real == 2.0} {2.0 in [real]}`)
        print(`{whole == 2} {2 in [whole]} {whole == 2.0} {2.0 in [whole]}`)
        print(`{either == 2} {2 in [either]} {either == 2.0}`)
        print(match real:
            2 => 'whole'
            2.0 => 'real'
            _ => 'other')
        let only: Option[float64] = 2.0
        print(`{only == 2} {2 in [only]}`)
    """
    expected = "false false true true\ntrue true false false\nfalse false true\nreal\ntrue true\n"
    run_with_asan(tmp_path, source, expected)


def test_a_held_value_compares_as_its_own_type(tmp_path: Path) -> None:
    source = """
    record Point:
        x: int32
        label: string
    enum Shape:
        Dot
        Named { text: string }
    class Key:
        pub text: string
        fn new(self, text: string) -> None:
            self.text = text
        pub fn equals(self, other: Self) -> bool:
            return self.text == other.text
    class Sub(Key):
        fn new(self, text: string) -> None:
            super(text)
    class Plain:
        pub n: int32 = 1
    type Small = int32 where value < 10
    fn same[T](left: Option[T], right: T) -> bool:
        return left == right
    fn result(value: Option[Result[int32, string]]) -> bool:
        return value == Err('bad')
    fn main() -> None:
        let n = 1
        let text = `a{n}`
        let point: Option[Point] = Point { x: 1, label: `a{n}` }
        print(point == Point { x: 1, label: 'a1' })
        print(point == Point { x: 2, label: 'a1' })
        let shape: Union[Shape, string] = Shape.Named { text: `a{n}` }
        print(shape == Shape.Named { text: 'a1' })
        print(`{shape == Shape.Dot} {shape == 'a1'}`)
        let key: Option[Key] = Key(`a{n}`)
        print(`{key == Key(text)} {Sub(text) == key} {key == Key('b')}`)
        let first = Plain()
        let plain: Option[Plain] = first
        print(`{plain == first} {plain == Plain()}`)
        let small: Option[Small] = Small(3)
        print(`{small == 3} {small == Small(4)}`)
        let nested: Option[Option[string]] = `a{n}`
        print(`{nested == text} {nested == None}`)
        let narrow: Option[string] = `a{n}`
        let wide: Option[Union[int64, string]] = `a{n}`
        print(`{wide == narrow} {wide == n}`)
        print(`{same(text, 'a1')} {same([text], ['b'])} {same[int32](None, 1)}`)
        print(`{result(Err('bad'))} {result(Ok(1))} {result(None)}`)
        let number: Option[complex] = 2i
        print(`{number == 2i} {number == 3i}`)
        let zero = 0.0
        let nan = zero / zero
        let real: Option[float64] = nan
        print(`{real == nan} {real != nan}`)
    """
    expected = (
        "true\nfalse\ntrue\nfalse false\ntrue true false\ntrue false\ntrue false\ntrue false\ntrue false\n"
        "true false false\ntrue false false\ntrue false\nfalse true\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_a_literal_has_the_type_of_the_other_side(tmp_path: Path) -> None:
    source = """
    from std.formats.json import Json
    fn result(value: Option[Result[int32, string]]) -> bool:
        return Ok(1) == value and value == Ok(1)
    fn main() -> None:
        let n = 1
        let mixed: Json = [None, `a{n}`, {'b': [None, 2.5]}]
        print(mixed == [None, 'a1', {'b': [None, 2.5]}])
        print([None, `a{n}`, {'b': [None, 2.5]}] == mixed)
        print(mixed == [None])
        let either: Union[list[Option[int32]], string] = [1, None]
        print([1, None] != either)
        print(result(Ok(1)))
        let table: Option[Matrix[int32]] = m![1, 2]
        print(table == m![1, 2])
        let pair: Option[tuple[int64, float64]] = (1, 0.1)
        print(pair == (1, 0.1))
        let count: int32 = 1
        let counts: Option[list[int32]] = [2]
        print([count := 2] == counts and count == 2)
    """
    run_with_asan(tmp_path, source, "true\ntrue\nfalse\nfalse\ntrue\ntrue\ntrue\ntrue\n")


def test_both_sides_run_once_from_left_to_right(tmp_path: Path) -> None:
    source = """
    fn plain(text: string) -> string:
        print(`plain {text}`)
        return text
    fn held(text: string) -> Option[string]:
        print(`held {text}`)
        return text
    fn main() -> None:
        let n = 1
        print(plain(`a{n}`) == held(`a{n}`))
        print(held(`b{n}`) == None)
    """
    run_with_asan(tmp_path, source, "plain a1\nheld a1\ntrue\nheld b1\nfalse\n")


@NATIVE_ONLY
def test_the_comparison_stands_in_every_kind_of_code(tmp_path: Path) -> None:
    source = """
    effect Ask:
        fn key() -> string:
            ...
    pure fn grown(ages: map[string, Option[int64]]) -> bool:
        return ages.get('Ana') == 41
    fn build() -> bool:
        return grown({'Ana': 41})
    fn asked(names: map[string, Option[string]]) -> bool & {Ask}:
        return names.get(perform Ask.key()) == perform Ask.key()
    fn checked(value: Option[int32]) -> int32:
        requires value == 1
        return 1
    async fn name(text: string) -> string:
        return `{text}`
    async fn main() -> None:
        let names: map[string, Option[string]] = {'a': `{'a'}`}
        let built = comptime build()
        print(built)
        print(handle asked(names):
            effect Ask.key() => resume 'a')
        print(`{names.get('a') == await name('a')} {names.get(await name('a')) == 'a'}`)
        print(checked(1))
        print(match 3:
            x if names.get('b') == 'a' => 'b'
            x if names.get('a') == 'a' => 'a'
            _ => 'no')
        assert names.get('a') == 'a'
        assert names.get('a') == 'a'
        assert 'b' == names.get('a')
    """
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.stdout == "true\ntrue\ntrue true\n1\na\n"
    assert "left:  b\n  right: a\n" in result.stderr


def test_held_lists_supply_context_to_mixed_literals_on_both_sides(tmp_path: Path) -> None:
    source = """
    fn compare(value: Option[list[Option[int32]]]) -> None:
        print(value == [1, None])
        print([1, None] != value)
    fn main() -> None:
        compare([1, None])
        compare(None)
    """
    run_with_asan(tmp_path, source, "true\nfalse\nfalse\ntrue\n")
