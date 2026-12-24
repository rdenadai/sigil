# `true` and `false` cover a `bool`, alone and as a part of another value.
enum Task:
    Waiting { urgent: bool, name: string }
    Done { result: Result[string, bool] }

record Flags:
    on: bool
    name: string

fn word(value: bool) -> string:
    return match value:
        true => 'yes'
        false => 'no'

fn pair(value: tuple[bool, Option[bool]]) -> string:
    return match value:
        (true, true) => 'both'
        (true, None) => 'first alone'
        (false, _) => 'no first'
        (_, false) => 'no second'

fn task(value: Task) -> string:
    return match value:
        Waiting { urgent: true, name } => `{name}!`
        Waiting { urgent: false, name } => name
        Done { result: Ok(text) } => text
        Done { result: Err(true) } => 'again'
        Done { result: Err(false) } => 'never'

fn flags(value: Flags) -> string:
    return match value:
        Flags { on: false, name } => `{name} off`
        Flags { on: true, name } => `{name} on`

fn mixed(value: Union[bool, list[string]]) -> string:
    return match value:
        true => 'true'
        items: list[string] => items.get(0)
        false => 'false'

type Known = bool where value or 1 < 2

fn known(value: Known) -> string:
    return match value:
        true => 'known yes'
        false => 'known no'

effect Ask:
    fn sure(name: string) -> Result[bool, string]:
        ...

fn asked(name: string) -> string & {Ask}:
    return match perform Ask.sure(name):
        Ok(true) => `{name} sure`
        Err(why) => why
        Ok(false) => `{name} not sure`

fn main() -> None:
    print(word(true))
    print(word(1 > 2))
    for first in [true, false]:
        print(pair((first, None)))
        print(pair((first, true)))
        print(pair((first, false)))
    print(task(Task.Waiting { urgent: true, name: 'a' }))
    print(task(Task.Waiting { urgent: false, name: 'b' }))
    print(task(Task.Done { result: Ok('c') }))
    print(task(Task.Done { result: Err(true) }))
    print(task(Task.Done { result: Err(false) }))
    print(flags(Flags { on: true, name: 'd' }))
    print(flags(Flags { on: false, name: 'e' }))
    print(mixed(true))
    print(mixed(['item']))
    print(mixed(false))
    print(known(false))
    for name in ['f', 'g', 'h']:
        print(handle asked(name):
            effect Ask.sure(given):
                return resume(given == 'h' ? Err(`{given} failed`) : Ok(given == 'f')))
