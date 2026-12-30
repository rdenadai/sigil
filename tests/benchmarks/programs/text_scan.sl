# Each character of a text, mostly ASCII, with a few letters of two bytes.

import std.system.env as env

fn scan(text: string) -> int64:
    let checksum: int64 = 0
    for index, letter in text:
        if letter == c' ':
            checksum := (checksum * 31 + index) % 1000000007
        if letter == c'ç':
            checksum := (checksum * 31 + 1) % 1000000007
    return checksum

fn main() -> None:
    let rounds = int32(env.args().get(0))
    let text = 'the quick brown fox jumps over the lazy dog, maçã '.repeat(2000)
    let checksum: int64 = 0
    for round in 0..rounds:
        checksum := (checksum * 31 + scan(text) + int64(round)) % 1000000007
    print(checksum)
