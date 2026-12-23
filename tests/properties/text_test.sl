# Facts about strings, numbers and their text that hold for every value. `tests/e2e/properties` runs this file.

test 'split then join gives the text back'(text: string, separator: string):
    if separator != '':
        assert_eq(separator.join(text.split(separator)), text)

test 'join then split gives the parts back'(numbers: list[int32]):
    let parts: list[string] = []
    for number in numbers:
        parts.append(`{number}`)
    let comma = ','
    if parts.len() > 0:
        assert_eq(comma.join(parts).split(comma), parts)

test 'the parts of a text are found in it'(before: string, middle: string, after: string):
    let text = `{before}{middle}{after}`
    assert_eq(text.len(), before.len() + middle.len() + after.len())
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
    assert_eq(text.trim().trim(), text.trim())
    assert text.contains(text.trim())

test 'an integer survives its text'(small: int8, number: int32, large: int64):
    assert_eq(int8(`{small}`), small)
    assert_eq(int32(`{number}`), number)
    assert_eq(int64(string(large)), large)

test 'a float survives its text'(single: float32, double: float64):
    assert_eq(float32(string(single)), single)
    assert_eq(float64(string(double)), double)

test 'a character is one scalar of a string'(letter: char):
    let text = `{letter}`
    assert_eq(text.len(), int64(1))
    for found in text:
        assert_eq(found, letter)

test 'division and remainder fit together'(a: int32, b: int32):
    if b != 0 and not (a == -2147483648 and b == -1):
        assert_eq(int64(a // b) * int64(b) + int64(a % b), int64(a))

test 'widening keeps the value'(small: int8, bits: byte, number: int32):
    assert_eq(int8(int64(small)), small)
    assert_eq(byte(int32(bits)), bits)
    assert_eq(int32(int64(number)), number)
    assert_eq(int32(float64(number)), number)
