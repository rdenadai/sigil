fn protected_work(events: list[string]) -> Result[int32, string]:
    try:
        return Ok(4)
    finally:
        for index in 0..2:
            try:
                let n: int32 = try Err('failed')
                events.append(`bad:{n}`)
            catch _:
                events.append(`caught:{index}`)
                continue
            finally:
                events.append(`cleanup:{index}`)

test 'an exhaustive nested catch contains propagation during cleanup':
    let events: list[string] = []
    let value = protected_work(events)
    assert_eq(value, Ok(4))
    assert_eq(events, ['caught:0', 'cleanup:0', 'caught:1', 'cleanup:1'])
