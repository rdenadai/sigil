import std.concurrent.worker as worker

fn main() -> Result[None, Error]:
    let value = try (Ok(1) |> worker.sendable())
    print(value)
    return Ok(None)
