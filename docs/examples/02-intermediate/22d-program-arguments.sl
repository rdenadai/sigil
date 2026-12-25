# Program arguments and environment variables

import std.system.env as env

fn main() -> None:
    # `sigil run 22d-program-arguments.sl -- Ana Bia` greets Ana and Bia.
    let names = env.args()
    if names.len() == 0:
        print('no arguments')
    for name in names:
        print(`hello, {name}`)

    # A variable that is not set is None.
    print(env.get('SIGIL_EXAMPLE_GREETING') ?? 'hi')

    # vars() copies every variable into a map.
    let variables = env.vars()
    print(variables.get('HOME', 'none') == (env.get('HOME') ?? 'none'))
