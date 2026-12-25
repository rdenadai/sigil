# Effects

effect IO:
    fn read(prompt: string) -> string:
        ...
    fn write(text: string) -> None:
        ...

fn greet() -> None & {IO}:
    let name: string = perform IO.read('name?')
    perform IO.write(`hello, {name}`)

fn fail() -> string & {IO}:
    perform IO.read('unused')
    return 'unreachable'

effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick() + 10
    finally:
        print('choice cleanup')

effect Limit:
    fn check(value: int32) -> int32:
        ...

fn guarded() -> int32 & {Choice, Limit}:
    try:
        let picked: int32 = perform Choice.pick()
        if picked == 2:
            return perform Limit.check(picked)
        return picked
    finally:
        print('guarded cleanup')

fn main() -> None:
    # A handler intercepts each effect operation.
    handle greet():
        effect IO.read(prompt) => resume 'mocked'
        effect IO.write(text):
            print(text)
            return resume None

    # `abort` exits the handled computation with a compatible return value.
    let fallback: string = handle fail():
        effect IO.read(prompt) => abort 'fallback'
        effect IO.write(text) => resume None
    print(fallback)

    # The only resume, as the last step of its clause, makes no copy: the
    # computation goes on, and choice cleanup runs once.
    let once: int32 = handle choose():
        effect Choice.pick() => resume 5
    print(once)

    # Multi-shot resume copies locals after the perform, then joins the two
    # completed branches in the handler; no OS threads are needed. Each
    # resumed branch and the discarded original frame run choice cleanup.
    let total: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(total)

    # An abort after earlier resumes runs cleanup once per continuation copy.
    # The first resumed branch completes and runs it; the abort then discards
    # the second branch and the original frame, and each of them runs it too.
    let stopped: int32 = handle guarded():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Limit.check(value) => abort -value
    print(stopped)
