record Meter:
    value: int32

literal m: Meter = Meter { value: $value }
literal k: int32 = $value

fn first(value: Meter) -> int32:
    return match value:
        1m => 1
        _ => 0

fn second(value: int32) -> int32:
    return match value:
        1k..=2k => 1
        _ => 0

fn third(value: Option[int32]) -> int32:
    return match value:
        1k..=2k => 1
        _ => 0

fn main() -> None:
    let c = 1zz
