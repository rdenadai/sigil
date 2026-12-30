fn cleanup() -> Result[int32, string]:
    try:
        let ignored: int32 = try Err('failed')
        print(ignored)
    catch _:
        'text'
        ['left', 'right']
        ('managed', 2)
        12
    return Ok(1)

test 'discarded temporary expressions in a catch release all their values':
    assert_eq(cleanup(), Ok(1))
