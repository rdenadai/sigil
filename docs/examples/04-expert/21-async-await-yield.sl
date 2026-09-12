# Async, await, and yield

async fn fetch_user(id: int32) -> string:
    let response: string = await http_get(`/users/{id}`)
    return await parse_json(response)

# A generator yields values incrementally.
fn counter(start: int32) -> int32:
    let current: int32 = start
    loop current < start + 3:
        yield current
        current := current + 1

fn parse_json(text: string) -> string:
    return text

fn http_get(url: string) -> string:
    return 'response'

fn main() -> none:
    let user: string = fetch_user(1)
    print(user)

    # Iterate over generator output.
    for v in counter(10):
        print(v)
