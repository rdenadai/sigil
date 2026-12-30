from std.chrono.time import milliseconds, sleep

effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn two_choices() -> int32 & {Choice}:
    let first = perform Choice.pick(1)
    let second = perform Choice.pick(2)
    return first + second

test 'ternary arms can resume directly at the end of a handler':
    let total = handle two_choices():
        effect Choice.pick(value):
            return value == 1 ? (resume 7) : resume 9
    assert_eq(total, 16)

test 'a guarded match arm can resume with its bound value':
    let total = handle two_choices():
        effect Choice.pick(value):
            return match (value, value * 10):
                (1, selected) if selected > 0 => resume selected
                (_, selected) => resume selected + 1
    assert_eq(total, 31)

class Root:
    root: int32 = 0
    fn new(amount: int32 = 1):
        self.root := amount

class Left(Root):
    value: int32 = 0
    fn new() & {Choice}:
        super(amount=4)
        self.value := perform Choice.pick(1)

class Right(Root):
    other: int32 = 0
    fn new(amount: int32 = 3):
        self.other := amount

class Both(Left, Right):
    fn new() & {Choice}:
        let unused: int32 = 0

test 'only the first matching constructor in C3 order takes a super argument':
    let result: Both = handle Both():
        effect Choice.pick(value) => resume 7
    assert_eq(result.other, 4)
    assert_eq(result.value, 7)
    assert_eq(result.root, 1)

async fn append_after_sleep(items: list[int32]) -> None:
    await sleep(milliseconds(1))
    items.append(1)

async fn count_when_handle_finishes(abort_effect: bool) -> int64:
    let items: list[int32] = []
    let result = handle perform Choice.pick(7):
        effect Choice.pick(value):
            let _ = spawn(append_after_sleep(items))
            if abort_effect:
                return abort value
            return resume value
    assert_eq(result, 7)
    return items.len()

test 'tasks spawned by a handler join after resume and abort':
    assert_eq(await count_when_handle_finishes(false), int64(1))
    assert_eq(await count_when_handle_finishes(true), int64(1))

effect Read:
    fn value(number: int32) -> int32:
        ...

fn read(number: int32) -> Result[int32, string] & {Read}:
    return Ok(perform Read.value(number))

fn checked(number: int32) -> Result[int32, string]:
    return number == 1 ? Err('missing') : Ok(number + 1)

fn recover_in_handler(number: int32) -> Result[int32, string]:
    return handle read(number):
        effect Read.value(value):
            try:
                return resume (try checked(value))
            catch error:
                assert_eq(error, 'missing')
                return resume 5

test 'a local catch uses the result of its handled computation':
    let restored: Result[int32, string] = Ok(5)
    let unchanged: Result[int32, string] = Ok(3)
    assert_eq(recover_in_handler(1), restored)
    assert_eq(recover_in_handler(2), unchanged)

fn read_next_valid() -> Result[int32, string]:
    return handle read(1):
        effect Read.value(value):
            for i in 0..3:
                try:
                    return resume (try checked(value + int32(i)))
                catch error:
                    assert_eq(error, 'missing')
                    continue
            return abort Err('exhausted')

test 'a tail resume in a loop can retry a failed argument':
    let expected: Result[int32, string] = Ok(3)
    assert_eq(read_next_valid(), expected)

effect PairChoice:
    fn pick() -> tuple[Option[string], int32]:
        ...

fn pick_pair() -> string & {PairChoice}:
    let (label, count) = perform PairChoice.pick()
    let name = label ?? 'missing'
    return `{name}{count}`

test 'a cloned continuation destructures a managed tuple on each resume':
    let present: Option[string] = 'item'
    let absent: Option[string] = None
    let answer: string = handle pick_pair():
        effect PairChoice.pick():
            let first = resume (present, 1)
            let second = resume (absent, 2)
            return `{first}{second}`
    assert_eq(answer, 'item1missing2')

fn note_prefix(events: list[string]) -> string:
    events.append('prefix')
    return events.get(0)

fn record_choice(events: list[string], label: string, value: int32) -> None:
    events.append(`{label}{value}`)

fn choose_twice(events: list[string]) -> int32 & {Choice}:
    record_choice(events, note_prefix(events), perform Choice.pick(0))
    return 1

test 'arguments before a suspension run once and survive both resumes':
    let events: list[string] = []
    let total: int32 = handle choose_twice(events):
        effect Choice.pick(value):
            let first = resume 1
            let second = resume 2
            return first + second
    assert_eq(total, 2)
    assert_eq(events, ['prefix', 'prefix1', 'prefix2'])

fn routed_choice() -> int32 & {Choice}:
    return perform Choice.pick(2) + 1

fn via_callback(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.pick(value):
            resume value
            let answer = resume value + 1
            return answer

test 'a private parameter can resume the same named computation twice':
    let answer = handle via_callback(routed_choice):
        effect Choice.pick(value) => resume 0
    assert_eq(answer, 4)

effect MissingName:
    fn ask() -> string:
        ...

fn optional_name(value: Option[string]) -> string & {MissingName}:
    return value ?? perform MissingName.ask()

fn pick_name(value: Option[string], requests: list[string]) -> string:
    return handle optional_name(value):
        effect MissingName.ask():
            requests.append('asked')
            let first = resume 'one'
            let second = resume 'two'
            return `{first}/{second}`

test 'a present option skips a fallback which resumes twice':
    let requests: list[string] = []
    let present: Option[string] = 'already'
    assert_eq(pick_name(present, requests), 'already')
    assert_eq(requests.len(), int64(0))
    assert_eq(pick_name(None, requests), 'one/two')
    assert_eq(requests.len(), int64(1))

test 'an optional Result supplies both branches to Ok and Err':
    let present: Option[Result[complex, string]] = Ok(complex(1.0, 2.0))
    let failed: Option[Result[complex, string]] = Err('missing')
    let fallback: Result[complex, string] = Err('empty')
    let expected: Result[complex, string] = Ok(complex(1.0, 2.0))
    let error: Result[complex, string] = Err('missing')
    assert_eq(present ?? fallback, expected)
    assert_eq(failed ?? fallback, error)

record Greeting:
    prefix: string

fn forwarded_name() -> string & {MissingName}:
    return perform MissingName.ask()

fn greet() -> string & {MissingName}:
    let greeting = Greeting {prefix: 'hello'}
    let who: Option[string] = forwarded_name()
    let name = who ?? 'nobody'
    return `{greeting.prefix} {name}`

test 'a forwarded request retains a record and wraps the resumed value':
    let result = handle greet():
        effect MissingName.ask():
            let first = resume 'Ada'
            let second = resume 'Bob'
            return `{first}, {second}`
    assert_eq(result, 'hello Ada, hello Bob')

effect Prompt:
    fn size(text: string) -> int32:
        ...

fn describe_prompt() -> string & {Prompt}:
    let size = perform Prompt.size('abc')
    return `{size}`

fn ask_for_name() -> string & {MissingName}:
    return handle describe_prompt():
        effect Prompt.size(text):
            let name: string = match int32(len(text)):
                3 => perform MissingName.ask()
                _ => 'unavailable'
            return resume int32(len(name))

test 'an outer clause resumes a conditional request in the inner clause':
    let result = handle ask_for_name():
        effect MissingName.ask():
            let first = resume 'Bob'
            let second = resume 'Carol'
            return `{first}/{second}`
    assert_eq(result, '3/5')

fn known_name(enabled: bool) -> Option[string]:
    return enabled ? 'Bob' : None

fn lookup_name() -> string & {MissingName}:
    return handle describe_prompt():
        effect Prompt.size(text):
            let name = known_name(true) ?? match int32(len(text)):
                3 => perform MissingName.ask()
                _ => 'unavailable'
            return resume int32(len(name))

test 'an earlier optional operand can skip a nested request':
    let result = handle lookup_name():
        effect MissingName.ask():
            let first = resume 'Alice'
            let second = resume 'Carol'
            return `{first}/{second}`
    assert_eq(result, '3')

fn ask_twice() -> string & {MissingName}:
    return handle describe_prompt():
        effect Prompt.size(text):
            let first = perform MissingName.ask()
            let second = perform MissingName.ask()
            return `{first}{second}`

test 'each outer answer starts a fresh cursor for the next request':
    let result = handle ask_twice():
        effect MissingName.ask():
            let first = resume 'a'
            let second = resume 'b'
            return `{first}/{second}`
    assert_eq(result, 'aa/ab/ba/bb')

fn ask_until_full() -> string & {MissingName}:
    return handle describe_prompt():
        effect Prompt.size(text):
            let answer = ''
            loop len(answer) < 3:
                let next = perform MissingName.ask()
                answer := `{answer}{next}`
            return answer

test 'a loop continues from the complete sequence of earlier answers':
    let result = handle ask_until_full():
        effect MissingName.ask():
            let first = resume 'a'
            let second = resume 'b'
            return `{first}/{second}`
    assert_eq(result, 'aaa/aab/aba/abb/baa/bab/bba/bbb')

fn forward_choice(amount: int32) -> int32 & {Choice}:
    let picked = perform Choice.pick(1)
    return picked + amount

fn replace_choice(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32] & {Choice}):
    let alias: Callable[int32, int32] & {Choice} = callback
    alias := forward_choice
    return alias

test 'a factory can replace its callback before the caller resumes it twice':
    let operation = replace_choice(forward_choice)
    let result = handle operation(3):
        effect Choice.pick(value):
            let first = resume value
            let second = resume 2
            return first + second
    assert_eq(result, 9)

class OptionalLabel:
    pub fn label(self, prefix: string, name: string) -> string:
        return `{prefix}-{name}`

fn ask_optional(target: Option[OptionalLabel], events: list[string]) -> string & {MissingName}:
    return target?.label(note_prefix(events), perform MissingName.ask()) ?? 'absent'

fn run_optional(target: Option[OptionalLabel], events: list[string]) -> string:
    return handle ask_optional(target, events):
        effect MissingName.ask():
            events.append('request')
            let first = resume 'Alice'
            let second = resume 'Carol'
            return `{first}/{second}`

test 'an optional receiver guards both captured arguments and the request':
    let events: list[string] = []
    assert_eq(run_optional(None, events), 'absent')
    assert_eq(events.len(), 0)
    assert_eq(run_optional(OptionalLabel(), events), 'prefix-Alice/prefix-Carol')
    assert_eq(events, ['prefix', 'request'])

fn fallback_label() -> string & {MissingName}:
    return perform MissingName.ask()

fn assign_label(value: Option[string]) -> string & {MissingName}:
    let label = 'original'
    label := value ?? perform MissingName.ask()
    return label

fn forwarded_label(value: Option[string]) -> string & {MissingName}:
    return value ?? fallback_label()

test 'a coalescing assignment restores the original slot for each resumed value':
    let result = handle assign_label(None):
        effect MissingName.ask():
            let first = resume 'one'
            let second = resume 'two'
            return `{first}/{second}`
    assert_eq(result, 'one/two')
    let present = handle forwarded_label('kept'):
        effect MissingName.ask():
            let first = resume 'wrong'
            let second = resume 'wrong'
            return `{first}/{second}`
    assert_eq(present, 'kept')

test 'direct construction produces a retained receiver in the suspended frame':
    let events: list[string] = []
    let result = handle ask_optional(OptionalLabel(), events):
        effect MissingName.ask():
            let first = resume 'A'
            let second = resume 'B'
            return `{first}/{second}`
    assert_eq(result, 'prefix-A/prefix-B')
    assert_eq(events, ['prefix'])

fn carry_choice[T](value: T, prompt: int32) -> T & {Choice}:
    perform Choice.pick(prompt)
    return value

test 'generic resumptions keep concrete result types and operation inputs':
    let text = handle carry_choice[string]('owned', 7):
        effect Choice.pick(value):
            let first = resume 1
            let second = resume 2
            return `{value}:{first}/{second}`
    let number = handle carry_choice[int32](21, 3):
        effect Choice.pick(value):
            let first = resume value
            let second = resume 4
            return first + second
    assert_eq(text, '7:owned/owned')
    assert_eq(number, 42)

effect RepeatedChoice:
    fn pick() -> int32:
        ...

fn paired_defaults(left: Option[int32], right: Option[int32]) -> int32 & {RepeatedChoice}:
    let first = left ?? perform RepeatedChoice.pick()
    let second = right ?? perform RepeatedChoice.pick()
    return first + second

fn pair_sum(left: Option[int32], right: Option[int32]) -> int32:
    return handle paired_defaults(left, right):
        effect RepeatedChoice.pick():
            let a = resume 2
            let b = resume 3
            return a + b

test 'each optional binding checks its own tag after earlier resumes':
    assert_eq(pair_sum(5, None), 15)
    assert_eq(pair_sum(None, 5), 15)
    assert_eq(pair_sum(None, None), 20)
    assert_eq(pair_sum(5, 5), 10)

fn next_choice() -> int32 & {RepeatedChoice}:
    return perform RepeatedChoice.pick()

fn triple_choice() -> int32 & {RepeatedChoice}:
    let first = next_choice()
    let second = next_choice()
    let third = next_choice()
    return first * 100 + second * 10 + third

test 'a resumed binding cannot overwrite earlier branches of the same operation':
    let total = handle triple_choice():
        effect RepeatedChoice.pick():
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(total, 1332)

fn saved_value[T](value: T) -> T & {Choice}:
    let copy: T = value
    perform Choice.pick(4)
    return copy

fn finally_value[T](value: T, events: list[T]) -> T & {Choice}:
    try:
        perform Choice.pick(4)
        return value
    finally:
        let copy: T = value
        events.append(copy)

test 'generic local bindings and cleanup keep the owning specialization':
    let total = handle saved_value[string]('item'):
        effect Choice.pick(value):
            let left = resume value
            let right = resume 1
            return `{left}/{right}`
    assert_eq(total, 'item/item')
    let events: list[string] = []
    let result = handle finally_value[string]('copy', events):
        effect Choice.pick(value):
            let left = resume 2
            let right = resume 3
            return left
    assert_eq(result, 'copy')
    assert_eq(events, ['copy', 'copy', 'copy'])

fn discard_name(events: list[string]) -> None:
    events.append('discarded')
    return None

test 'discarded optional expressions skip fallbacks and release their payloads':
    let events: list[string] = []
    let label: Option[string] = 'kept'
    let absent: Option[string] = None
    let empty: Option[None] = None
    label ?? note_prefix(events)
    absent ?? note_prefix(events)
    empty ?? discard_name(events)
    assert_eq(events, ['prefix', 'discarded'])

class OptionalAnswer:
    pub fn add(self, number: int32) -> int32:
        return number + 1

effect OptionalChoice:
    fn receiver() -> Option[OptionalAnswer]:
        ...
    fn number() -> int32:
        ...

fn optional_receiver() -> int32 & {OptionalChoice}:
    return (perform OptionalChoice.receiver())?.add(perform OptionalChoice.number()) ?? 0

fn choose_enabled(target: Option[OptionalAnswer], enabled: bool) -> bool & {OptionalChoice}:
    return enabled and (target?.add(perform OptionalChoice.number()) ?? 0) > 0

test 'the receiver is obtained once and shared across resumed arguments':
    let result = handle optional_receiver():
        effect OptionalChoice.receiver() => resume OptionalAnswer()
        effect OptionalChoice.number():
            let first = resume 2
            let second = resume 3
            return first + second
    assert_eq(result, 7)

test 'a short circuit skips both the optional call and its argument':
    let events: list[string] = []
    let result = handle choose_enabled(OptionalAnswer(), false):
        effect OptionalChoice.receiver() => resume None
        effect OptionalChoice.number():
            events.append('unexpected')
            let first = resume 1
            let second = resume 2
            return first or second
    assert_eq(result, false)
    assert_eq(events.len(), 0)

fn fixed_choice(callback: Callable[int32] & {RepeatedChoice}) -> (Callable[int32] & {RepeatedChoice}):
    let selected: Callable[int32] & {RepeatedChoice} = callback
    selected := next_choice
    return selected

fn choices_from(callback: Callable[int32] & {RepeatedChoice}) -> int32 & {RepeatedChoice}:
    let first = callback()
    let second = callback()
    return first + second

test 'a fixed callback can perform independently at two call sites':
    let selected = fixed_choice(next_choice)
    let total = handle choices_from(selected):
        effect RepeatedChoice.pick():
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(total, 12)

fn append_answer(label: string, answer: int32, suffix: string) -> string:
    return `{label}{answer}{suffix}`

fn note_suffix(events: list[string]) -> string:
    events.append('suffix')
    return '!'

fn label_choice(events: list[string]) -> string & {Choice}:
    return append_answer(note_prefix(events), perform Choice.pick(1), note_suffix(events))

test 'only arguments after a suspended operand are evaluated on every resume':
    let events: list[string] = []
    let text = handle label_choice(events):
        effect Choice.pick(value):
            let first = resume 1
            let second = resume 2
            return `{first}/{second}`
    assert_eq(text, 'prefix1!/prefix2!')
    assert_eq(events, ['prefix', 'suffix', 'suffix'])

fn mark_offset(events: list[string]) -> int32:
    events.append('before')
    return 10

fn offset_choice(events: list[string]) -> int32 & {Choice}:
    try:
        return (mark_offset(events) + perform Choice.pick(0)) * 2
    finally:
        events.append('closed')

test 'a suspended operand stays inside the cleanup scope after replacement':
    let events: list[string] = []
    let total = handle offset_choice(events):
        effect Choice.pick(value):
            let first = resume 1
            let second = resume 2
            return first + second
    assert_eq(total, 46)
    assert_eq(events, ['before', 'closed', 'closed', 'closed'])

fn forwarded_value[T](value: T) -> T & {Choice}:
    let result: T = saved_value[T](value)
    return result

test 'generic wrappers preserve optional managed results on every resume':
    let initial: Option[string] = 'hello'
    let result = handle forwarded_value[Option[string]](initial):
        effect Choice.pick(value):
            let first = resume 1
            let second = resume value
            return first
    assert_eq(result ?? 'missing', 'hello')

fn repeated_sum(count: int32) -> int32 & {RepeatedChoice}:
    let total: int32 = 0
    for index in 0..count:
        total := total + perform RepeatedChoice.pick()
    return total

fn finish_sum(count: int32, seen: list[int32]) -> int32:
    return handle repeated_sum(count):
        effect RepeatedChoice.pick():
            let answer = resume 1
            seen.append(answer)
            return answer + 1

test 'each pending loop suffix sees the result returned by the preceding suffix':
    let seen: list[int32] = []
    assert_eq(finish_sum(0, seen), 0)
    assert_eq(finish_sum(4, seen), 8)
    assert_eq(seen, [4, 5, 6, 7])

fn combine_answers(a: int32, b: int32, c: int32) -> int32:
    return a * 100 + b * 10 + c

fn collect_answers() -> int32 & {RepeatedChoice}:
    return combine_answers(perform RepeatedChoice.pick(), perform RepeatedChoice.pick(), perform RepeatedChoice.pick())

test 'each suspended argument sees only the answers from its own branch':
    let result = handle collect_answers():
        effect RepeatedChoice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    assert_eq(result, 1332)

fn repeat_offsets(events: list[string]) -> int32 & {RepeatedChoice}:
    let a = mark_offset(events) + perform RepeatedChoice.pick()
    let b = mark_offset(events) + perform RepeatedChoice.pick()
    return a + b

test 'an operand prefix is evaluated once before its own stage':
    let events: list[string] = []
    let result = handle repeat_offsets(events):
        effect RepeatedChoice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    assert_eq(result, 92)
    assert_eq(events, ['before', 'before', 'before'])

effect Exchange:
    fn change(previous: string) -> string:
        ...

fn alternate_words() -> string & {Exchange}:
    let first = perform Exchange.change(`a{1}`)
    let second = perform Exchange.change(first)
    return `{first}{second}`

test 'managed operation arguments are distinct on each continuation':
    let result = handle alternate_words():
        effect Exchange.change(previous):
            let left = resume `{previous}b`
            let right = resume previous
            return `[{left}|{right}]`
    assert_eq(result, '[[a1ba1bb|a1ba1b]|[a1a1b|a1a1]]')

fn feed_word(value: string) -> string & {Exchange}:
    let word = value
    for i in range(3):
        word := perform Exchange.change(word)
    return word

test 'a feedback loop continues from the branch answer without mutating the original countdown':
    let result = handle feed_word(`a{1}`):
        effect Exchange.change(previous):
            let left = resume `{previous}b`
            let right = resume previous
            return `[{left}|{right}]`
    assert_eq(result, '[[[a1bbb|a1bb]|[a1bb|a1b]]|[[a1bb|a1b]|[a1b|a1]]]')

fn nested_choice() -> int32 & {RepeatedChoice}:
    return perform RepeatedChoice.pick() == 1 ? perform RepeatedChoice.pick() : 5

test 'the unselected arm does not resume a nested request':
    let result = handle nested_choice():
        effect RepeatedChoice.pick():
            let left = resume 1
            let right = resume 2
            return left + right
    assert_eq(result, 8)

fn both_words() -> None & {RepeatedChoice}:
    let first = perform RepeatedChoice.pick()
    let second = perform RepeatedChoice.pick()
    assert_eq(first, 1)
    assert_eq(second, 2)
    return None

test 'each stage reads the same lexical slot when the computation returns None':
    let visits = 0
    handle both_words():
        effect RepeatedChoice.pick():
            visits := visits + 1
            resume visits
            visits := visits + 10
            return
    assert_eq(visits, 22)

test 'repeated handlers capture a string by reference across managed stages':
    let trace: string = 'start'
    let result = handle alternate_words():
        effect Exchange.change(previous):
            trace := `{trace}/{previous}`
            let answer = resume `{previous}x`
            return answer
    assert_eq(trace, 'start/a1/a1x')
    assert_eq(result, 'a1xa1xx')

fn offset_default(left: int32, right: int32 = perform RepeatedChoice.pick()) -> int32:
    return left + right

test 'a default suspends after the explicit arguments have been saved':
    let events: list[string] = []
    let result = handle offset_default(mark_offset(events)):
        effect RepeatedChoice.pick():
            let left = resume 1
            let right = resume 2
            return left + right
    assert_eq(result, 23)
    assert_eq(events, ['before'])

fn exchange_factory(word: string) -> (Callable[string] & {Exchange}):
    let callback: Callable[string] & {Exchange} = lambda -> string & {Exchange} => perform Exchange.change(word)
    return callback

test 'a returned closure keeps its creation time string during both resumptions':
    let word = `a{1}`
    let operation: Callable[string] & {Exchange} = exchange_factory(word)
    word := 'later'
    let result = handle operation():
        effect Exchange.change(previous):
            let left = resume `{previous}x`
            let right = resume previous
            return `{left}|{right}`
    assert_eq(result, 'a1x|a1')
    assert_eq(word, 'later')

fn sum_choices(values: list[int32]) -> int32 & {RepeatedChoice}:
    let total: int32 = 0
    for index, item in values:
        let number: int32 = perform RepeatedChoice.pick()
        total := total + int32(index) + item + number
    return total

test 'resuming a list loop restores the cursor and the partial sum independently':
    let result = handle sum_choices([1, 2]):
        effect RepeatedChoice.pick():
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(result, 28)

class SharedReceiver[T]:
    item: T
    choice: int32 = 0

    fn new(item: T) & {RepeatedChoice}:
        self.item = item
        self.choice := perform RepeatedChoice.pick()

test 'constructor continuations share the allocated object and its managed fields':
    let instance = handle SharedReceiver[string](`note{1}`):
        effect RepeatedChoice.pick():
            let a = resume 3
            let b = resume 4
            assert_eq(a.item, b.item)
            return a
    assert_eq(instance.item, 'note1')
    assert_eq(instance.choice, 4)

test 'every arm of a terminal handler match aborts':
    let result = handle two_choices():
        effect Choice.pick(value):
            match value:
                1 => abort 41
                _ => abort 42
    assert_eq(result, 41)

fn count_choices() -> int32 & {RepeatedChoice}:
    let total: int32 = 0
    for i in 0..10000:
        total := total + perform RepeatedChoice.pick()
    return total

test 'singleton clause loops defer their suffix without consuming the native stack':
    let calls: int32 = 0
    let result = handle count_choices():
        effect RepeatedChoice.pick():
            calls := calls + 1
            let best: int32 = 0
            for k in 2..3:
                let value: int32 = resume k
                if value > best:
                    best := value
            return best
    assert_eq(result, 20000)
    assert_eq(calls, 10000)

fn staged_cleanup(events: list[int32]) -> int32 & {RepeatedChoice}:
    try:
        let a = perform RepeatedChoice.pick()
        let b = perform RepeatedChoice.pick()
        return a + b
    finally:
        events.append(1)

test 'completed and abandoned stages each release the original cleanup':
    let events: list[int32] = []
    let total = handle staged_cleanup(events):
        effect RepeatedChoice.pick():
            return (resume 1) + (resume 2)
    assert_eq(total, 12)
    assert_eq(events.len(), 7)
