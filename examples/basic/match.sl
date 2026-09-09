fn main() -> none:
    let value: int32 = 1
    # Match arms use Rust-style `=>`; `_` is the fallback pattern.
    match value:
        0 => 'zero'
        1 => 'one'
        _ => 'other'
