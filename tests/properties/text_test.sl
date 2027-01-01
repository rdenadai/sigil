# Facts about strings, numbers and their text that hold for every value. `tests/e2e/properties` runs this file.

test 'split then join gives the text back'(text: string, separator: string):
    if separator != '':
        assert separator.join(text.split(separator)) == text

test 'join then split gives the parts back'(numbers: list[int32]):
    let parts: list[string] = []
    for number in numbers:
        parts.append(`{number}`)
    let comma = ','
    if parts.len() > 0:
        assert comma.join(parts).split(comma) == parts

test 'the parts of a text are found in it'(before: string, middle: string, after: string):
    let text = `{before}{middle}{after}`
    assert text.len() == before.len() + middle.len() + after.len()
    assert text.starts_with(before)
    assert text.ends_with(after)
    assert text.contains(middle)
    assert middle in text
    let at = text.find(middle) ?? -1
    assert at >= 0 and at <= before.len()

test 'replace leaves nothing behind'(text: string, old: char):
    let gone = `{old}`
    assert not text.replace(gone, '').contains(gone)

test 'trim is done at once'(text: string):
    assert text.trim().trim() == text.trim()
    assert text.contains(text.trim())

test 'an integer survives its text'(small: int8, number: int32, large: int64):
    assert int8(`{small}`) == small
    assert int32(`{number}`) == number
    assert int64(string(large)) == large

test 'a float survives its text'(single: float32, double: float64):
    assert float32(string(single)) == single
    assert float64(string(double)) == double

test 'a character is one scalar of a string'(letter: char):
    let text = `{letter}`
    assert text.len() == int64(1)
    for found in text:
        assert found == letter

test 'division and remainder fit together'(a: int32, b: int32):
    if b != 0 and not (a == -2147483648 and b == -1):
        assert int64(a // b) * int64(b) + int64(a % b) == int64(a)

test 'widening keeps the value'(small: int8, bits: byte, number: int32):
    assert int8(int64(small)) == small
    assert byte(int32(bits)) == bits
    assert int32(int64(number)) == number
    assert int32(float64(number)) == number
