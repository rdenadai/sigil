# Every record that was written as JSON reads back to an equal one. `tests/e2e/properties` runs this file.

import std.formats.json as json
from std.formats.json import FromJson, Json, JsonError, ToJson

type Port = int32 where 1 <= value <= 65535

@derive(FromJson, ToJson)
record Address:
    city: string
    number: Option[int32]

@derive(FromJson, ToJson)
record Pair[T]:
    first: T
    others: map[string, list[Option[T]]]

@derive(FromJson, ToJson)
record Numbers:
    flag: bool
    small: byte
    tiny: int8
    big: int64
    single: float32
    double: float64 = 0.5
    port: Port

@derive(FromJson, ToJson)
record Person:
    homes: list[Address]
    maybe: Option[Address]
    pair: Pair[Address]
    numbers: Pair[int64]

fn same[T: FromJson & ToJson](value: T) -> Result[T, JsonError]:
    return json.parse_as[T](try json.dump(value))

fn problem[T: FromJson & ToJson & Equatable](value: T) -> string:
    return match same(value):
        Ok(again) => again == value ? '' : 'the record is another one'
        Err(error) => error.message

test 'a record with every type of number reads back'(
    flag: bool, small: byte, tiny: int8, big: int64, single: float32, double: float64, port: Port
):
    # NaN and infinity have no JSON form.
    let one = single - single == 0.0 ? single : float32(0.0)
    let two = double - double == 0.0 ? double : float64(0.0)
    let value = Numbers { flag: flag, small: small, tiny: tiny, big: big, single: one, double: two, port: port }
    assert_eq(problem(value), '')

test 'records inside a record read back'(
    city: string, number: Option[int32], cities: list[string], named: map[string, list[Option[int64]]]
):
    let address = Address { city: city, number: number }
    let homes: list[Address] = []
    for name in cities:
        homes.append(Address { city: name, number: None })
    let numbers: Pair[int64] = Pair { first: 7, others: named }
    let pair = Pair { first: address, others: {city: [address, None]} }
    let person = Person { homes: homes, maybe: number is None ? None : address, pair: pair, numbers: numbers }
    assert_eq(problem(person), '')
    assert_eq(problem(homes), '')
    assert_eq(problem(numbers), '')
