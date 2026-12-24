# Variants with a result type in functions that perform effects. For docs/examples/03-advanced/15h-gadts.sl.

effect Log:
    fn note(text: string) -> int64:
        ...

effect Ask:
    fn word(hint: string) -> string:
        ...

enum Value[T]:
    Num { value: int64 } -> Value[int64]
    Text { text: string } -> Value[string]
    Items { items: list[string] } -> Value[list[string]]
    Flag -> Value[bool]
    Pick { test: Value[bool], then: Value[T], other: Value[T] } -> Value[T]

enum Only[T]:
    One -> Only[int64]
    Two { value: int64 } -> Only[int64]

fn only[T](value: Option[Only[T]], spare: T) -> T & {Log}:
    match value:
        One => perform Log.note('one')
        Two { value: held } if perform Log.note('two') > held => print('large')
        Two => print('small')
        None => print('none')
    return match value:
        One => perform Log.note('one') + spare
        Two { value: held } if perform Log.note('two') > held => held
        Two => spare
        None => spare

fn all_dead[T](value: Only[T], spare: T) -> T & {Log}:
    return match value:
        One => perform Log.note('one') + spare
        Two { value: held } => held + perform Log.note('two') + spare

fn eval[T](expr: Value[T]) -> T & {Log, Ask}:
    return match expr:
        Num { value } => value + perform Log.note(`num {value}`)
        Text { text } => `{text}-{perform Ask.word(text)}`
        Items { items } => [...items, perform Ask.word('last')]
        Flag => perform Log.note('flag') > 1
        Pick { test, then, other } => eval(test) ? eval(then) : eval(other)

fn kept[T](expr: Value[T], extra: T, spare: list[T]) -> list[T] & {Log, Ask}:
    let result: T = match expr:
        Num { value } if perform Log.note('guard') > 2 => value + extra
        Num { value } => value + perform Log.note('no') + extra
        Text => `{extra}{perform Ask.word(extra)}`
        _ => extra
    perform Log.note('after')
    return [result, ...spare]

fn told[T](expr: Value[T], start: T) -> T & {Log, Ask}:
    let total: T = start
    match expr:
        Num { value } if perform Log.note('told') > 100 => total := value
        Num => total := total + perform Log.note('sum')
        Text { text } => total := `{text}{perform Ask.word(total)}`
        _ => perform Log.note('other')
    return total

fn asked[T](expr: Value[T], fallback: T) -> T & {Ask}:
    return handle eval(expr):
        effect Log.note(text):
            return match expr:
                Num { value } if value > 100 => abort value + fallback
                Text { text: inner } if inner == 'stop' => abort `{fallback}!`
                _ => resume 2

fn show[T](expr: Value[T], extra: T, spare: list[T]) -> None & {Log, Ask}:
    print(eval(expr))
    print(kept(expr, extra, spare))
    print(told(expr, extra))
    print(asked(expr, extra))

fn everything() -> None & {Log, Ask}:
    let word = Value.Text { text: 'a' }
    let five = Value.Num { value: 5 }
    let absent: Option[Only[string]] = None
    print(only(absent, 'spare'))
    print(only(Only.One, int64(5)))
    print(only(Only.Two { value: 2 }, int64(5)))
    print(only(Only.Two { value: 20 }, int64(5)))
    print(all_dead(Only.One, int64(5)))
    let dead: list[Only[string]] = []
    for value in dead:
        print(all_dead(value, 'never'))
    show(five, int64(1), [int64(9)])
    show(Value.Num { value: 500 }, int64(1), [])
    show(word, 'extra', ['spare'])
    show(Value.Text { text: 'stop' }, 'extra', [])
    show(Value.Items { items: ['x', 'y'] }, ['z'], [['w']])
    show(Value.Flag, false, [true])
    show(Value.Pick { test: Value.Flag, then: word, other: Value.Text { text: 'b' } }, 'e', ['f'])

fn main() -> None:
    let seen = 0
    handle everything():
        effect Log.note(text):
            seen := seen + 1
            return resume int64(len(text))
        effect Ask.word(hint):
            let answer = `<{hint}>`
            return resume answer
    print(seen)
