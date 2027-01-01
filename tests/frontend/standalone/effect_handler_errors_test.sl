effect Read:
    fn next() -> int32:
        ...

fn work() -> Result[int32, string] & {Read}:
    return Ok(perform Read.next())

fn parse(ok: bool) -> Result[int32, string]:
    return ok ? Ok(7) : Err('no value')

fn run(ok: bool) -> Result[int32, string]:
    return handle work():
        effect Read.next():
            let value = try parse(ok)
            return resume value

test 'a failed handler argument returns Err to the handled expression':
    let result = run(false)
    match result:
        Ok(_) => assert_eq(true, false)
        Err(reason) => assert_eq(reason, 'no value')

test 'a successful handler argument resumes the operation':
    let result = run(true)
    match result:
        Ok(value) => assert_eq(value, 7)
        Err(_) => assert_eq(true, false)
