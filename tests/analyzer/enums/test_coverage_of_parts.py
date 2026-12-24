"""Arms that cover a value together, part by part (docs/examples/03-advanced/15g-enums.sl)."""

import time

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser

TYPES = """enum Why:
    Missing { name: string }
    Broke { code: int32 }

enum Light:
    Red
    Amber { seconds: int32 }
    Green

enum Job:
    Waiting
    Ended { result: Result[int32, Why] }

record Pair:
    left: Light
    right: Option[Light]

record Flags:
    on: bool
    light: Light

class Holder:
    pub light: Light = Light.Red

"""


def _analyze(source: str) -> list:
    lines = source.splitlines()
    try:
        SemanticAnalyzer(Parser(Lexer("match.sl", lines).tokenize(), lines).parse()).analyze()
    except ExceptionGroup as group:
        return list(group.exceptions)
    return []


def _errors(subject: str, arms: list[str], parameters: str = "") -> list:
    source = f"{TYPES}fn inspect{parameters}(value: {subject}) -> int32:\n    return match value:\n"
    first = source.count("\n")
    errors = _analyze(source + "".join(f"        {arm} => {index}\n" for index, arm in enumerate(arms)))
    return [(error.code, max(error.line - first, 0), error) for error in errors]


COMPLETE = [
    ("Result[int32, Why]", ["Ok(n)", "Err(Missing { name })", "Err(Broke { code })"]),
    ("Result[int32, Why]", ["Err(Why.Broke)", "Ok(0)", "Ok(n) if n > 4", "Err(Missing)", "Ok(_) as whole"]),
    ("Result[Light, Why]", ["Ok(Red)", "Err(Missing)", "Ok(Amber { seconds })", "Ok(Green)", "Err(_)"]),
    ("Option[Result[int32, Why]]", ["None", "Ok(n)", "Err(Missing)", "Err(Broke)"]),
    ("Result[Option[Light], string]", ["Ok(None)", "Ok(Red)", "Ok(Amber)", "Ok(Green)", "Err(_)"]),
    ("Result[Union[int32, Light], string]", ["Ok(n: int32)", "Ok(Red)", "Ok(_: Light)", "Err(_)"]),
    ("Job", ["Waiting", "Ended { result: Ok(n) }", "Ended { result: Err(Broke) }", "Ended { result: Err(Missing) }"]),
    ("tuple[Light, bool]", ["(Red, true)", "(Red, _)", "(Amber, _)", "(Green, ready)"]),
    ("tuple[Light, Light]", ["(Red, _)", "(_, Red)", "(_, Green)", "(Amber, Amber)", "(Green, Amber)"]),
    ("tuple[Light, int32, string]", ["(Red, ..._)", "(Amber, n, ..._)", "(Green, _, text)"]),
    ("tuple[Light, ...]", ["(Red, ..._)", "(Amber, ...tail)", "(Green, ..._)"]),
    ("Pair", ["Pair { left: Red }", "Pair { right: None }", "Pair { left, right: light: Light }"]),
    ("Pair", ["Pair { left, right }"]),
    ("Pair", ["Pair { left: Red } or Pair { left: Green }", "Pair { left: Amber }"]),
    # `true` and `false` are the only values of a `bool`.
    ("bool", ["true", "false"]),
    ("bool", ["false if value", "true", "false as no"]),
    ("Option[bool]", ["None", "true or false"]),
    ("Union[bool, string]", ["true", "text: string", "false"]),
    ("Result[bool, bool]", ["Ok(false)", "Err(true)", "Ok(true)", "Err(false)"]),
    ("Result[Option[bool], Light]", ["Err(_)", "Ok(None)", "Ok(true)", "Ok(false)"]),
    ("tuple[bool, bool]", ["(true, false)", "(false, _)", "(_, true)"]),
    ("tuple[Light, bool]", ["(Red, true)", "(Amber, _)", "(_, false)", "(Green, true)"]),
    (
        "Flags",
        ["Flags { on: true, light: Red }", "Flags { on: false }", "Flags { light: Amber }", "Flags { light: Green }"],
    ),
    ("Holder", ["Holder { light: Red }", "Holder { light: Amber }", "Holder { light: Green }"]),
]


@pytest.mark.parametrize(("subject", "arms"), COMPLETE)
def test_arms_cover_a_value_together(subject: str, arms: list[str]) -> None:
    assert _errors(subject, arms) == []


@pytest.mark.parametrize(("subject", "arms"), COMPLETE)
def test_a_wildcard_after_them_is_accepted(subject: str, arms: list[str]) -> None:
    assert _errors(subject, [*arms, "_"]) == []


@pytest.mark.parametrize(
    ("subject", "arms", "code", "missing"),
    [
        ("Result[int32, Why]", ["Ok(n)", "Err(Missing)"], "E0320", "Err(Broke)"),
        ("Result[int32, Why]", ["Ok(n)", "Err(Missing)", "Err(Broke { code: 1 })"], "E0320", "Err(Broke)"),
        ("Result[int32, Why]", ["Ok(n) if n > 1", "Err(Missing)", "Err(Broke)"], "E0320", "Ok(_)"),
        ("Option[Result[int32, Why]]", ["None", "Ok(n)", "Err(Missing)"], "E0320", "Err(Broke)"),
        ("Job", ["Waiting", "Ended { result: Ok(n) }"], "E0320", "Ended { result: Err(_) }"),
        (
            "Job",
            ["Waiting", "Ended { result: Ok(n) }", "Ended { result: Err(Broke) }"],
            "E0320",
            "Ended { result: Err(Missing) }",
        ),
        ("tuple[Light, Light]", ["(Red, _)", "(_, Red)", "(Amber, Green)"], "E0320", "(Amber, Amber)"),
        ("Pair", ["Pair { left: Red }", "Pair { right: None }"], "E0320", "Pair { left: Amber, right: Red }"),
        ("tuple[bool, bool]", ["(true, _)", "(false, true)"], "E0320", "(false, false)"),
        ("Result[bool, string]", ["Ok(true)", "Ok(false) if 1 > 2", "Err(_)"], "E0320", "Ok(false)"),
    ],
)
def test_the_error_names_what_the_arms_leave_out(subject: str, arms: list[str], code: str, missing: str) -> None:
    [(found, _, error)] = _errors(subject, arms)
    assert found == code
    assert error.note.endswith(missing)
    assert _errors(subject, [*arms, "_"]) == []


@pytest.mark.parametrize(
    ("subject", "arms", "missing", "example"),
    [
        ("Result[Light, string]", ["Ok(Red)"], "cases: Ok(Amber), Err(_)", "Ok(Amber)"),
        ("bool", ["true if value"], "cases: true, false", "true"),
        ("Option[bool]", ["None", "true"], "member: false", "false"),
        (
            "tuple[Option[Result[int32, bool]], bool]",
            ["(None, _)", "(Ok(_), _)", "(Err(true), _)", "(_, true)"],
            "case: (Err(false), false)",
            "(Err(false), false)",
        ),
        ("Pair", ["Pair { right: None }"], "case: Pair { right: Red }", "Pair { right: Red }"),
        ("Result[tuple[int32, string], bool]", ["Err(_)", "Ok((1, _))"], "case: Ok(_)", "Ok(_)"),
    ],
)
def test_the_help_writes_an_arm_that_compiles(subject: str, arms: list[str], missing: str, example: str) -> None:
    [(code, _, error)] = _errors(subject, arms)
    assert (code, error.note) == ("E0320", f"missing {missing}")
    assert error.help == f"Add an arm such as `{example} => ...`, or a final `_` arm"
    assert [error.note for _, _, error in _errors(subject, [*arms, example])] != [error.note]


@pytest.mark.parametrize(
    ("subject", "arms"),
    [
        ("int32", ["1", "2..=9"]),
        ("string", ["'a'"]),
        ("float64", ["1.5"]),
        ("list[bool]", ["[]", "[true]", "[false, ..._]"]),
        ("tuple[int32, string]", ["(1, _)"]),
    ],
)
def test_a_type_with_too_many_values_needs_a_wildcard(subject: str, arms: list[str]) -> None:
    [(code, _, error)] = _errors(subject, arms)
    assert code == "E0376"
    assert error.note == f"Literals, ranges and lists of a fixed length do not cover every {subject}"


@pytest.mark.parametrize(
    ("subject", "arms", "dead"),
    [
        ("Light", ["Red", "Amber", "Green", "_"], 4),
        ("Option[Light]", ["None", "light: Light", "_"], 3),
        ("Job", ["Ended", "Ended { result: Err(_) }", "Waiting"], 2),
        ("list[int32]", ["[]", "[...rest]", "_"], 3),
    ],
)
def test_an_arm_after_whole_members_can_never_match(subject: str, arms: list[str], dead: int) -> None:
    assert [(code, line) for code, line, _ in _errors(subject, arms)] == [("E0321", dead)]


@pytest.mark.parametrize(
    ("subject", "arms"),
    [
        ("Result[int32, string]", ["Ok(1)", "Ok(1)", "Ok(1..=4)", "Ok(2)", "_"]),
        ("Result[Light, string]", ["Ok(Red) if 1 > 2", "Ok(Red)", "_"]),
        ("tuple[list[int32], Light]", ["([a], Red)", "([a], _)", "([], Red)", "_"]),
        ("tuple[Light, Light]", ["(Red, _)", "(_, Red)", "(Red, Red)", "_"]),
        ("Result[Light, string]", ["Ok(Red)", "Ok(Red)", "Ok(Amber)", "Ok(Green)", "Ok(light)", "Err(_)"]),
    ],
)
def test_arms_that_look_inside_a_value_can_repeat(subject: str, arms: list[str]) -> None:
    assert _errors(subject, arms) == []


def test_a_name_does_not_stand_for_the_last_wildcard() -> None:
    assert [code for code, _, _ in _errors("Result[int32, Why]", ["Ok(n)", "other"])] == ["E0376"]


def test_arms_cover_the_parts_of_a_generic_value() -> None:
    assert _errors("Result[T, Option[Light]]", ["Ok(v)", "Err(None)", "Err(_: Light)"], "[T]") == []


GADTS = """enum Val[T]:
    Num { value: int32 } -> Val[int32]
    Truth { yes: bool } -> Val[bool]
    Less { inner: Val[T] }

record Pair[T]:
    a: Val[T]
    b: Val[T]

"""


def _gadt_errors(subject: str, arms: list[str]) -> list:
    rows = "".join(f"        {arm} => {index}\n" for index, arm in enumerate(arms))
    errors = _analyze(f"{GADTS}fn inspect[T](value: {subject}) -> int32:\n    return match value:\n{rows}")
    return [(error.code, error.note) for error in errors]


# docs/examples/03-advanced/15h-gadts.sl
@pytest.mark.parametrize(
    ("subject", "arms"),
    [
        # A variant that the type cannot have needs no arm, at any depth.
        ("Result[string, Val[int32]]", ["Ok(_)", "Err(Num)", "Err(Less)"]),
        ("Option[Result[Val[bool], string]]", ["None", "Ok(Truth)", "Ok(Less)", "Err(_)"]),
        ("tuple[Val[int32], Val[bool]]", ["(Num, Truth)", "(Less, _)", "(_, Less)"]),
        ("Pair[bool]", ["Pair { a: Truth }", "Pair { a: Less }"]),
        ("Result[Val[T], string]", ["Ok(Num)", "Ok(Truth)", "Ok(Less)", "Err(_)"]),
        # A variant in one place says which variants another place can have.
        ("tuple[Val[T], Val[T]]", ["(Num, Num)", "(Truth, Truth)", "(Less, _)", "(_, Less)"]),
        ("Pair[T]", ["Pair { a: Num, b: Num }", "Pair { a: Less }", "Pair { a: Truth, b: Truth }", "Pair { b: Less }"]),
        (
            "tuple[Val[T], Result[Option[Val[T]], string]]",
            ["(Num, Ok(Num))", "(Truth, _)", "(Less, _)", "(Num, Err(_))", "(_, Ok(None))", "(_, Ok(Less))"],
        ),
        (
            "tuple[Option[Val[T]], Val[T]]",
            ["(None, _)", "(_: Val[int32], Num)", "(_, Less)", "(Truth, Truth)", "(Less, _)"],
        ),
        # A written `T` is the type that the arm knows, wherever in the pattern the variant that says it is.
        (
            "tuple[Option[Val[T]], Val[T]]",
            ["(None, _)", "(_: Val[T], Num)", "(_: Val[T], Truth)", "(other: Val[T], Less)"],
        ),
        ("tuple[Val[T], Option[T]]", ["(_, None)", "(Num, given: T)", "(Truth, given: T)", "(Less, given: T)"]),
        (
            "tuple[Val[T], Result[Union[list[T], Val[T]], T]]",
            [
                "(_, Err(_))",
                "(Num, Ok(many: list[T]))",
                "(Num, Ok(one: Val[T]))",
                "(Truth, Ok(_: Union[list[T], Val[T]]))",
                "(Less, _)",
            ],
        ),
        ("Option[Val[T]]", ["None", "Num: Val[T]", "Truth { yes }: Val[T]", "Less: Val[T]"]),
    ],
)
def test_variants_that_a_type_cannot_have_need_no_arm(subject: str, arms: list[str]) -> None:
    assert _gadt_errors(subject, arms) == []
    assert _gadt_errors(subject, [*arms, "_"]) == []


@pytest.mark.parametrize(
    ("subject", "arms", "missing"),
    [
        ("Result[string, Val[int32]]", ["Ok(_)", "Err(Num)"], "Err(Less)"),
        ("tuple[Val[T], Val[T]]", ["(Num, Num)", "(Less, _)", "(_, Less)"], "(Truth, Truth)"),
        # No arm names `Num` or `Less` at the right, and only `Num` says that `T` is `int32`.
        ("tuple[Val[T], Val[T]]", ["(_, Truth)", "(Num, _)", "(Less, _)"], "(Truth, Less)"),
        # `a` can still be another variant: only the second arm knows that `T` is `int32`.
        (
            "tuple[Val[T], Pair[T]]",
            ["(_, Pair { a: Num })", "(Num, Pair { a: _ })", "(Less, _)"],
            "(Truth, Pair { a: Less })",
        ),
    ],
)
def test_what_one_arm_knows_does_not_cover_the_others(subject: str, arms: list[str], missing: str) -> None:
    assert _gadt_errors(subject, arms) == [("E0320", f"missing case: {missing}")]


HELD_NOTE = "A value of protocol Named can hold other types"
HELD = """protocol Named:
    name: string

record Dog:
    name: string

record Cat:
    name: string

"""


# docs/examples/03-advanced/16l-errors-of-several-types.sl
@pytest.mark.parametrize(
    ("subject", "arms", "code", "note"),
    [
        ("Named", ["Dog { name }"], "E0376", HELD_NOTE),
        ("Named", ["Dog { name }", "_: Cat"], "E0376", HELD_NOTE),
        ("Result[int32, Named]", ["Ok(_)", "Err(Dog { name })"], "E0320", "missing case: Err(_)"),
        ("tuple[Union[Dog, Cat], int32]", ["(Dog { name }, _)"], "E0320", "missing case: (_: Cat, _)"),
        ("tuple[Option[Dog], int32]", ["(Dog { name }, _)"], "E0320", "missing case: (None, _)"),
    ],
)
def test_a_record_does_not_cover_the_other_values_of_a_place(
    subject: str, arms: list[str], code: str, note: str
) -> None:
    def errors(written: list[str]) -> list:
        rows = "".join(f"        {arm} => {index}\n" for index, arm in enumerate(written))
        found = _analyze(f"{HELD}fn inspect(value: {subject}) -> int32:\n    return match value:\n{rows}")
        return [(error.code, error.note) for error in found]

    assert errors(arms) == [(code, note)]
    assert errors([*arms, "_"]) == []


@pytest.mark.parametrize(
    "arms",
    [
        ["(Dog { name }, _)", "(cat: Cat, _)"],
        ["(_: Dog, _)", "(Cat { name }, 1)", "(Cat { name }, _)"],
    ],
)
def test_the_members_of_a_union_cover_an_item_of_a_tuple(arms: list[str]) -> None:
    rows = "".join(f"        {arm} => {index}\n" for index, arm in enumerate(arms))
    source = f"{HELD}fn inspect(value: tuple[Union[Dog, Cat], int32]) -> int32:\n    return match value:\n{rows}"
    assert [(error.code, error.message) for error in _analyze(source)] == []


def _wide(count: int) -> str:
    return "enum Wide:\n" + "".join(f"    V{index}\n" for index in range(count)) + "\n"


def _seconds(source: str) -> float:
    start = time.process_time()
    assert _analyze(source) == []
    return time.process_time() - start


def test_the_cost_of_wide_enums_grows_with_the_arms() -> None:
    def source(count: int) -> str:
        arms = "".join(f"        (V{index}, V{index}) => 1\n        (_, V{index}) => 2\n" for index in range(count))
        return f"{_wide(count)}fn f(value: tuple[Wide, Wide]) -> int32:\n    return match value:\n{arms}"

    _seconds(source(5))
    assert _seconds(source(80)) < 20 * _seconds(source(20)) + 0.2


def test_many_combinations_need_a_wildcard_and_little_time() -> None:
    # Each arm looks at two of the columns, so the arms leave a number of combinations that doubles with each column.
    columns = 26
    kind = ", ".join(["Wide"] * columns)
    arms = "".join(
        "        ("
        + ", ".join("V0" if place == first else "V1" if place == second else "_" for place in range(columns))
        + f") => {first}\n"
        for first in range(columns)
        for second in range(columns)
        if first != second
    )
    source = f"{_wide(3)}fn f(value: tuple[{kind}]) -> int32:\n    return match value:\n{arms}        _ => 0\n"
    assert _seconds(source) < 20
