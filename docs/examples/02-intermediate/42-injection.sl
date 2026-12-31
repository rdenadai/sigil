# SEP-123: `@inject` builds what a function needs and releases it when the call ends.
# The native compiler builds this program; the Python reference compiler does not.

class Ledger:
    pub entries: list[int32] = []

class Failed:
    pub text: string = 'the ledger could not be closed'

fn name() -> string:
    print('name')
    return 'sales'

@inject(label=name)
fn ledger(label: string) -> Resource[Ledger]:
    print(`open {label}`)
    yield Ledger()
    print(`close {label}`)

@inject(book=ledger)
fn record_sale(amount: int32, book: Ledger) -> int64:
    book.entries.append(amount)
    return book.entries.len()

fn check(fail: bool) -> Result[None, Failed]:
    if fail:
        return Err(Failed())
    return Ok(None)

fn journal() -> Resource[list[int32], Failed]:
    let lines: list[int32] = []
    yield lines
    print('flush')
    try check(true)

@inject(lines=journal)
fn write_line(value: int32, lines: list[int32]) -> Result[int64, Failed]:
    lines.append(value)
    return Ok(lines.len())

fn main() -> None:
    print(record_sale(10))
    let mine = Ledger()
    print(record_sale(20, book=mine))
    match write_line(1):
        Ok(count) => print(count)
        Err(problem) => print(problem.text)
