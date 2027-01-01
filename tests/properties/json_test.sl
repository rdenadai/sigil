# Facts about std.formats.json that hold for every value. `tests/e2e/properties` runs this file.

import std.formats.json as json
from std.formats.json import Json, JsonError
from std.language.testing import Draw

fn float_value() -> float64 & {Draw}:
    let parts: list[float64] = [0.0, -0.0, 0.1, 1.5, 2.0, 1e22, 1e23, 5e-324, 1.7976931348623157e308, 9007199254740993.0]
    let choice = perform Draw.choice(12)
    return choice < 10 ? parts.get(choice) : perform Draw.float64(-1e9, 1e9)

fn text_value() -> string & {Draw}:
    let parts = ['a', '"', '\\', '/', '\n', '\u{0}', '\u{1f}', '\u{7f}', 'é', '\u{2028}', '\u{fffd}', '\u{1f600}']
    let text = ''
    for _ in 0..perform Draw.choice(4):
        text := `{text}{parts.get(perform Draw.choice(12))}`
    return text

fn list_value(levels: int32) -> list[Json] & {Draw}:
    let found: list[Json] = []
    for _ in 0..perform Draw.choice(4):
        found.append(any_value(levels - 1))
    return found

fn map_value(levels: int32) -> map[string, Json] & {Draw}:
    let found: map[string, Json] = {}
    for _ in 0..perform Draw.choice(4):
        found.set(text_value(), any_value(levels - 1))
    return found

fn any_value(levels: int32) -> Json & {Draw}:
    let kind = perform Draw.choice(levels > 0 ? 8 : 5)
    if kind == 0:
        return None
    if kind == 1:
        return perform Draw.bool()
    if kind == 2:
        return perform Draw.int64(-9223372036854775808, 9223372036854775807)
    if kind == 3:
        return float_value()
    if kind == 4:
        return text_value()
    if kind == 5:
        return list_value(levels)
    return map_value(levels)

fn spaces() -> int32 & {Draw}:
    return perform Draw.int32(0, 8)

test 'a value that was written reads back to an equal one'(value: Json from any_value(5), indent: int32 from spaces()):
    let text = json.dump(value, indent) |> text_of()
    let again = json.parse_value(text) |> value_of()
    assert_eq(again, value)
    # `==` takes 1 and 1.0, and 0.0 and -0.0, for the same number. The text does not.
    assert_eq(json.dump(again, indent) |> text_of(), text)

test 'an object reads back as a map'(value: map[string, Json] from map_value(3)):
    assert_eq(json.parse(json.dump(value) |> text_of()) |> map_of(), value)

test 'generated JSON values can be copied recursively'(value: Json, fields: map[string, Json], items: list[Json]):
    assert_eq(value.clone(), value)
    assert_eq(fields.clone(), fields)
    assert_eq(string(items.clone()), string(items))

fn tokens() -> string & {Draw}:
    let parts = ['{', '}', '[', ']', ',', ':', '"a"', '"', '\\', '\\u00e9', '\\ud83d', '1', '-', '.', 'e', '0', 'null', ' ', 'é', '\u{0}']
    let text = ''
    for _ in 0..perform Draw.size():
        text := `{text}{parts.get(perform Draw.choice(20))}`
    return text

test 'no text stops the program'(text: string from tokens()):
    assert_eq(json.parse_value(text) |> place_is_right(), true)

fn place_is_right(found: Result[Json, JsonError]) -> bool:
    return match found:
        Ok(_) => true
        Err(error) => error.line > 0 and error.column > 0

fn text_of(found: Result[string, JsonError]) -> string:
    return match found:
        Ok(text) => text
        Err(error) => error.message

fn value_of(found: Result[Json, JsonError]) -> Json:
    return match found:
        Ok(value) => value
        Err(error) => [error.message]

fn map_of(found: Result[map[string, Json], JsonError]) -> map[string, Json]:
    return match found:
        Ok(value) => value
        Err(error) => {'error': error.message}
