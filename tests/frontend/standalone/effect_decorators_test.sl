effect Select:
    fn number() -> int32:
        ...

fn ask(callback: Callable[int32]) -> (Callable[int32] & {Select}):
    return lambda -> int32 & {Select} => perform Select.number()

fn fixed(callback: Callable[int32] & {Select}) -> Callable[int32]:
    return lambda -> int32 => 8

fn forward() -> int32 & {Select}:
    return decorated()

@ask
fn decorated() -> int32:
    return 1

@fixed
@ask
fn layered() -> int32:
    return 0

test 'an earlier caller uses the effects of the final callable':
    let value = handle forward():
        effect Select.number() => resume 12
    assert_eq(value, 12)
    assert_eq(layered(), 8)

fn pure_identity(callback: Callable[int32, int32] & {Select}) -> Callable[int32, int32]:
    return lambda value: int32 -> int32 => value

@pure_identity
fn with_default(value: int32 = perform Select.number()) -> int32 & {Select}:
    return perform Select.number()

test 'omitted arguments retain their effects after a replacement removes body effects':
    let value = handle with_default():
        effect Select.number() => resume 3
    assert_eq(value, 3)
    assert_eq(with_default(7), 7)

fn keep[T](callback: Callable[T, T] & {Select}) -> (Callable[T, T] & {Select}):
    return callback

@keep
fn echo[U](value: U) -> U & {Select}:
    perform Select.number()
    return value

test 'generic identity decorators preserve their effect and specialization':
    let value = handle echo[string]('abc'):
        effect Select.number() => resume 2
    assert_eq(value, 'abc')

fn direct[T](op: Callable[T, T]) -> Callable[T, T]:
    return op

@direct
fn plain_echo[U](item: U) -> U:
    return item

test 'empty effect lists keep a generic identity at both concrete types':
    assert_eq(plain_echo[string]('hello'), 'hello')
    assert_eq(plain_echo[int32](37), 37)

fn factory() -> Callable[Callable[int32], Callable[int32] & {Select}]:
    return ask

fn earlier() -> int32 & {Select}:
    return through_factory()

@factory()
fn through_factory() -> int32:
    return 0

test 'a decorator factory exposes the effects of its returned callback':
    let value = handle earlier():
        effect Select.number() => resume 27
    assert_eq(value, 27)
