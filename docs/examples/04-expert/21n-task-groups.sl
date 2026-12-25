# Groups of Tasks: a page starts two loads at once, and nothing of it goes on after the page has ended.
import std.concurrent.tasks as tasks
import std.chrono.time as time

record Missing:
    message: string

async fn load(name: string, length: int64) -> Result[string, Error]:
    try:
        await time.sleep(time.milliseconds(length))
        if name == 'user 0':
            return Err(Missing { message: 'no such user' })
        return Ok(name)
    finally:
        print(`{name}: closed`)

# Nobody waits for this one. The group does.
async fn count_visit() -> None:
    await time.sleep(time.milliseconds(50))
    print('visit counted')

async fn page(user: int64, length: int64) -> Result[string, Error]:
    let rights = spawn(load(`rights of {user}`, length))
    let profile = spawn(load(`user {user}`, 1))
    let _ = spawn(count_visit())
    let name = try await profile  # Err: the others are cancelled
    return Ok(`{name}, {try await rights}`)

async fn show(user: int64, length: int64) -> None:
    # One limit for the page and for all that it starts.
    match await time.timeout(tasks.group(page(user, length)), time.milliseconds(500)):
        Ok(Ok(text)) => print(text)
        Ok(Err(error)) => print(error.message)
        Err(error) => print(error.message)

async fn main() -> None:
    await show(7, 10)
    await show(0, 100000)
    await show(8, 100000)
