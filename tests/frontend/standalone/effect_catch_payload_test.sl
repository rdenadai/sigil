effect Probe:
    fn next() -> int32:
        ...

fn get() -> int32 & {Probe}:
    return perform Probe.next() + 2

fn maybe() -> Result[int32, string] & {Probe}:
    let n = perform Probe.next()
    return Ok(n)

test 'resume returning a scalar bypasses the catch':
    let result = handle get():
        effect Probe.next():
            try:
                return resume 3
            catch _:
                return 9
    assert_eq(result, 5)

test 'Err wraps each alternative of a catch payload':
    let result = handle maybe():
        effect Probe.next():
            try:
                let n: int32 = try Err('right')
                return resume n
            catch Err('left') or Err('right'):
                return Ok(7)
            catch _:
                return Ok(0)
    assert_eq(result, Ok(7))
