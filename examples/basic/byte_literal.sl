fn inspect(label: string, b: byte) -> none:
    print(`{label}: {b}`)


fn main() -> none:
    # Byte literal bodies preserve escape text until later compiler stages.
    inspect('newline', b'\x0a')
    inspect('ascii-a', b'a')
    inspect('empty', b'')
    inspect('escape', b'\\x0a')
